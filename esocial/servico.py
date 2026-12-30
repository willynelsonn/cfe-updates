"""Orquestra geração, assinatura, envio e consulta dos eventos do eSocial.

Fluxo automático
----------------
Cada evento guarda uma ``chave`` (o que ele representa) e a lista ``depende`` (chaves que
precisam estar ACEITAS antes de ele ser enviado). ``processar_fila`` consulta os lotes
já enviados e transmite apenas os eventos cujas dependências foram aceitas. Chamado
repetidamente (pela tela, a cada poucos segundos, ou pelo comando ``processar_esocial``
no agendador do servidor), ele leva tudo até o fim sem intervenção:

    S-1000 → S-1005/S-1020/S-1010 → S-2200 → S-2205/S-2206/S-2230/S-2299
                                           → S-1200 → S-1210 → S-1299 → DCTFWeb / FGTS Digital
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from lxml import etree

from empresas.models import Empresa
from folha.models import Competencia, Ferias, Holerite, Rubrica, criar_rubricas_padrao
from pessoal.models import problema_jornada
from folha.tabelas import tabela_atualizada

from . import xml_eventos as xe
from .assinatura import Certificado, ErroCertificado, assinar, carregar_pfx
from .models import Evento, Lote
from .validacao import validar_evento, validar_lote
from .webservice import MAX_EVENTOS_LOTE, ErroWebservice, consultar_lote, enviar_lote, montar_lote

ATIVOS = ("pendente", "enviado", "aceito")  # eventos que "contam" (não descartados)


class ErroESocial(Exception):
    pass


# ---------------------------------------------------------------------------
# Chaves e dependências
# ---------------------------------------------------------------------------
def chave_tabela(tipo: str, sufixo: str = "") -> str:
    return f"{tipo}:{sufixo}" if sufixo else tipo


def chave_admissao(funcionario) -> str:
    return f"S-2200:func:{funcionario.pk}"


def chave_tsv(funcionario) -> str:
    return f"S-2300:func:{funcionario.pk}"


def _s2300_ligado(funcionario) -> bool:
    from django.conf import settings

    return ((settings.FOLHA_S2300 and funcionario.categoria == "723")
            or (settings.FOLHA_S2300_ESTAGIARIO and funcionario.categoria == "901"))


def chave_s1010(rubrica) -> str:
    return f"S-1010:{rubrica.codigo}"


def chave_s1010_codigo(codigo: str) -> str:
    return f"S-1010:{codigo}"


def chave_s1200(competencia, funcionario) -> str:
    return f"S-1200:{competencia.per_apur}:func:{funcionario.pk}"


def _deps_empresa(empresa, *tipos) -> list[str]:
    return [] if empresa.esocial_ja_iniciado else list(tipos)


def _dep_admissao(funcionario) -> list[str]:
    if funcionario.esocial_ja_cadastrado:
        return []
    return [chave_tsv(funcionario) if _s2300_ligado(funcionario) else chave_admissao(funcionario)]


def _registrar(empresa, tipo, descricao, id_evento, root, *, chave="", depende=(), problemas=(), **extra) -> Evento:
    """``problemas``: o que o eSocial recusaria; o evento entra com erro e a mensagem diz o que corrigir."""
    xml = xe.para_bytes(root)
    erros = [*problemas, *(f"Schema: {e}" for e in validar_evento(tipo, xml, assinado=False))]
    # Um novo evento com a mesma chave substitui os anteriores que ainda não foram aceitos.
    if chave:
        Evento.objects.filter(empresa=empresa, chave=chave, status__in=["pendente", "erro", "rejeitado"]).delete()
    return Evento.objects.create(
        empresa=empresa, tipo=tipo, descricao=descricao, id_evento=id_evento, xml=xml.decode(),
        status="erro" if erros else "pendente", mensagens=erros,
        chave=chave, depende=list(depende), **extra,
    )


def eventos_do_ambiente(empresa):
    """Só valem os eventos do ambiente atual: o aceito em testes não conta em produção."""
    return Evento.objects.filter(empresa=empresa, ambiente=empresa.ambiente_esocial)


def _ultimo(empresa, chave: str):
    return eventos_do_ambiente(empresa).filter(chave=chave).order_by("-criado_em", "-pk").first()


def _recibo_aceito(empresa, chave: str) -> str:
    """Recibo do último aceito com essa chave: o novo evento sai como retificação dele."""
    ev = eventos_do_ambiente(empresa).filter(chave=chave, status="aceito").order_by("-criado_em", "-pk").first()
    return ev.recibo if ev else ""


def _ja_existe(empresa, chave: str) -> bool:
    return eventos_do_ambiente(empresa).filter(chave=chave, status__in=ATIVOS).exists()


# ---------------------------------------------------------------------------
# Geração
# ---------------------------------------------------------------------------
@transaction.atomic
def sincronizar_tabelas(empresa) -> list[Evento]:
    """Gera o que faltar dos eventos de tabela: S-1000, S-1005, S-1020 e S-1010 de cada rubrica ativa."""
    if not empresa.cnae or len(empresa.cnae) != 7:
        raise ErroESocial("Complete o CNAE (7 dígitos) no cadastro da empresa.")
    criar_rubricas_padrao(empresa)
    eventos = []
    if not empresa.esocial_ja_iniciado:
        for tipo, desc, fn, deps in (
            ("S-1000", "Informações do empregador", xe.s1000, []),
            ("S-1005", "Estabelecimento matriz", xe.s1005, ["S-1000"]),
            ("S-1020", f"Lotação {empresa.cod_lotacao_padrao}", xe.s1020, ["S-1000"]),
        ):
            if not _ja_existe(empresa, tipo):
                eventos.append(_registrar(empresa, tipo, desc, *fn(empresa), chave=tipo, depende=deps))
    for rub in Rubrica.objects.filter(empresa=empresa, ativa=True):
        chave = chave_s1010(rub)
        if not _ja_existe(empresa, chave):
            eventos.append(_registrar(empresa, "S-1010", f"Rubrica {rub}", *xe.s1010(empresa, rub),
                                      chave=chave, depende=_deps_empresa(empresa, "S-1000")))
        elif rub.papel == "pro_labore":  # foi ao eSocial com a natureza 1000: corrige com uma alteração
            ultimo = (eventos_do_ambiente(empresa).filter(chave=chave, status__in=ATIVOS)
                      .order_by("-criado_em", "-pk").first())
            if ultimo.status == "aceito" and f"<natRubr>{rub.natureza}</natRubr>" not in ultimo.xml:
                eventos.append(_registrar(empresa, "S-1010", f"Alteração da rubrica {rub}",
                                          *xe.s1010(empresa, rub, "alteracao"), chave=chave))
    return eventos


# Compatibilidade com a versão anterior
gerar_eventos_iniciais = sincronizar_tabelas


SOCIO_SEM_ESOCIAL = ("Sócio e estagiário vão ao eSocial pelo S-2300, que ainda não está liberado no sistema. "
                     "Por isso o envio fica travado aqui.")


def gerar_admissao(funcionario) -> Evento:
    if _s2300_ligado(funcionario):
        return gerar_inicio_tsv(funcionario)
    if funcionario.fora_da_clt:
        raise ErroESocial(SOCIO_SEM_ESOCIAL)
    if not funcionario.empresa.cnpj_sindicato:
        raise ErroESocial("Informe o CNPJ do sindicato no cadastro da empresa (obrigatório no S-2200).")
    if funcionario.esocial_ja_cadastrado:
        raise ErroESocial("Este funcionário está marcado como já cadastrado no eSocial por outro sistema.")
    empresa = funcionario.empresa
    return _registrar(
        empresa, "S-2200", f"Admissão de {funcionario.nome}", *xe.s2200(funcionario),
        chave=chave_admissao(funcionario), depende=_deps_empresa(empresa, "S-1000", "S-1005", "S-1020"),
        problemas=[p for p in [problema_jornada(funcionario.tipo_jornada, funcionario.data_admissao)] if p],
        funcionario=funcionario,
    )


def _problemas_estagio(f) -> list[str]:
    """O que o leiaute exige do estagiário e falta no cadastro."""
    if f.categoria != "901":
        return []
    faltas = [rotulo for rotulo, ok in (
        ("o nível do estágio", f.estagio_nivel),
        ("o término previsto do estágio", f.estagio_termino_previsto),
        ("o CNPJ da instituição de ensino", f.estagio_cnpj_instituicao),
    ) if not ok]
    problemas = [f"Complete no cadastro {r}." for r in faltas]
    if f.estagio_termino_previsto and f.estagio_termino_previsto <= f.data_admissao:
        problemas.append("O término previsto do estágio deve ser depois do início.")
    return problemas


def _problemas_inicio(f) -> list[str]:
    if f.empresa.cadastramento_inicial(f.data_admissao) is None:
        return ["Informe o grupo do eSocial no cadastro da empresa: a data de início desta pessoa fica entre "
                "01/03/2018 e 09/04/2019, e o grupo diz se ela entra como cadastramento inicial."]
    return []


def gerar_inicio_tsv(funcionario) -> Evento:
    """S-2300 do sócio ou do estagiário: o S-1200 dele espera este evento ser aceito."""
    quem = "sócio" if funcionario.categoria == "723" else "estagiário"
    if funcionario.esocial_ja_cadastrado:
        raise ErroESocial(f"Este {quem} está marcado como já cadastrado no eSocial por outro sistema.")
    empresa = funcionario.empresa
    return _registrar(
        empresa, "S-2300", f"Início do {quem} {funcionario.nome}", *xe.s2300(funcionario),
        chave=chave_tsv(funcionario), depende=_deps_empresa(empresa, "S-1000", "S-1005", "S-1020"),
        problemas=_problemas_estagio(funcionario) + _problemas_inicio(funcionario), funcionario=funcionario,
    )


def exigir_tabela_do_ano(ano: int):
    """Sem a tabela legal do ano o cálculo é só prévia (usa a do ano anterior): nada vai ao eSocial."""
    if not tabela_atualizada(ano):
        raise ErroESocial(f"Tabelas legais de {ano} não cadastradas (salário mínimo, INSS, IRRF, salário-família). "
                          "O cálculo é só prévia; o envio ao eSocial fica travado até a tabela do ano entrar no sistema.")


def gerar_desligamento(funcionario) -> Evento:
    from folha.models import Rescisao

    if _s2300_ligado(funcionario):
        if not funcionario.data_desligamento:
            raise ErroESocial("Informe a data de saída no cadastro.")
        return _registrar(
            funcionario.empresa, "S-2399", f"Término de {funcionario.nome}", *xe.s2399(funcionario),
            chave=f"S-2399:func:{funcionario.pk}", depende=_dep_admissao(funcionario), funcionario=funcionario,
        )
    if funcionario.fora_da_clt:
        raise ErroESocial(SOCIO_SEM_ESOCIAL)
    if not funcionario.data_desligamento or not funcionario.motivo_desligamento:
        raise ErroESocial("Informe a data e o motivo do desligamento no cadastro do funcionário.")
    exigir_tabela_do_ano(funcionario.data_desligamento.year)
    resc = Rescisao.objects.filter(funcionario=funcionario).exclude(status="cancelada").first()
    if resc:
        sincronizar_tabelas(funcionario.empresa)  # rubricas de rescisão precisam estar no eSocial
    deps = _dep_admissao(funcionario) + (
        sorted({chave_s1010_codigo(i["codigo"]) for i in resc.itens}) if resc else []
    )
    return _registrar(
        funcionario.empresa, "S-2299", f"Desligamento de {funcionario.nome}", *xe.s2299(funcionario, resc),
        chave=f"S-2299:func:{funcionario.pk}", depende=deps, funcionario=funcionario,
    )


CAMPOS_S2205 = {"nome", "sexo", "raca_cor", "estado_civil", "grau_instrucao", "nome_social", "cep", "logradouro",
                "numero", "complemento", "bairro", "cod_municipio", "uf", "telefone", "email"}
CAMPOS_S2306 = {"cargo", "estagio_obrigatorio", "estagio_nivel", "estagio_area", "estagio_apolice",
                "estagio_termino_previsto", "estagio_cnpj_instituicao", "estagio_cnpj_agente", "estagio_cpf_supervisor"}
CAMPOS_S2206 = {"cargo", "salario", "categoria", "tipo_contrato", "data_termino", "horas_semanais", "tipo_jornada",
                "descricao_jornada"}


def gerar_alteracoes(funcionario, campos: set[str], data: date) -> list[Evento]:
    """Leva ao eSocial o que mudou no cadastro: S-2205 (dados pessoais) e/ou S-2206 (contrato).

    Admissão ainda não transmitida é gerada de novo com os dados novos; sem admissão no eSocial, nada sai.
    Banco, Pix, VT e benefícios não vão ao eSocial."""
    f = funcionario
    tsv = _s2300_ligado(f)
    if f.fora_da_clt and not tsv:
        return []
    pessoais, contrato = bool(campos & CAMPOS_S2205), bool(campos & (CAMPOS_S2306 if tsv else CAMPOS_S2206))
    if not (pessoais or contrato):
        return []
    if not f.esocial_ja_cadastrado:
        chave = chave_tsv(f) if tsv else chave_admissao(f)
        adm = eventos_do_ambiente(f.empresa).filter(chave=chave).order_by("-criado_em", "-pk").first()
        if adm is None:
            return []
        if adm.corrigivel or adm.status == "pendente":
            return [gerar_admissao(f)]
    return [*([gerar_alteracao_cadastral(f, data)] if pessoais else []),
            *([(_alteracao("S-2306", "Contrato", xe.s2306, f, data, _problemas_estagio(f)) if tsv
                else gerar_alteracao_contratual(f, data))] if contrato else [])]


def _alteracao(tipo, descricao, montar, f, data, problemas) -> Evento:
    chave = f"{tipo}:func:{f.pk}:{data:%Y-%m-%d}"
    # Mesma data já aceita: o eSocial só aceita outra como retificação daquele recibo.
    aceito = eventos_do_ambiente(f.empresa).filter(chave=chave, status="aceito").order_by("-criado_em", "-pk").first()
    return _registrar(
        f.empresa, tipo, f"{descricao} de {f.nome} ({data:%d/%m/%Y})", *montar(f, data, aceito.recibo if aceito else ""),
        chave=chave, depende=_dep_admissao(f), problemas=problemas, funcionario=f,
    )


def gerar_alteracao_cadastral(funcionario, data: date) -> Evento:
    problemas = ['Raça/cor: o eSocial não aceita "Não informado". Corrija no cadastro da pessoa e clique em '
                 '"Gerar de novo".'] if funcionario.raca_cor == 6 else []
    return _alteracao("S-2205", "Dados pessoais", xe.s2205, funcionario, data, problemas)


def gerar_alteracao_contratual(funcionario, data: date) -> Evento:
    problemas = [] if funcionario.empresa.cnpj_sindicato else [
        'Informe o CNPJ do sindicato no cadastro da empresa e clique em "Gerar de novo".']
    if jornada := problema_jornada(funcionario.tipo_jornada, data):
        problemas.append(jornada)
    return _alteracao("S-2206", "Contrato", xe.s2206, funcionario, data, problemas)


def chave_afastamento(afast, fim=False) -> str:
    return f"S-2230:afast:{afast.pk}" + (":fim" if fim else "")


def gerar_afastamento(afast) -> Evento:
    """S-2230 de doença, acidente ou maternidade. Com o início ainda na fila, refaz o mesmo evento (já com a volta);
    com o início já enviado, a volta sai num S-2230 só com o fim."""
    f = afast.funcionario
    empresa = f.empresa
    ini = _ultimo(empresa, chave_afastamento(afast))
    if ini and ini.status not in ("pendente", "erro", "rejeitado"):
        if not afast.retorno:
            raise ErroESocial("O início deste afastamento já foi enviado. Informe a volta para mandar o fim.")
        chave = chave_afastamento(afast, fim=True)
        return _registrar(
            empresa, "S-2230", f"Volta do afastamento de {f.nome}",
            *xe.s2230_afastamento(afast, so_fim=True, recibo=_recibo_aceito(empresa, chave)),
            chave=chave, depende=[chave_afastamento(afast)], funcionario=f,
        )
    problemas = []
    if afast.inicio > timezone.localdate():
        problemas.append("O eSocial só aceita o afastamento a partir do primeiro dia dele. "
                         'Nesse dia, clique em "Gerar de novo".')
    if afast.mesma_doenca is None and afast.anterior_mesmo_motivo():
        problemas.append("Houve afastamento pelo mesmo motivo há menos de 60 dias: diga no afastamento se é a "
                         'mesma doença e clique em "Gerar de novo".')
    return _registrar(
        empresa, "S-2230", f"Afastamento de {f.nome} ({afast.get_motivo_display()})", *xe.s2230_afastamento(afast),
        chave=chave_afastamento(afast), depende=_dep_admissao(f), problemas=problemas, funcionario=f,
    )


def excluir_afastamento(afast):
    """Só exclui o que o eSocial não recebeu; o que ainda está na fila sai junto."""
    evs = eventos_do_ambiente(afast.funcionario.empresa).filter(chave__in=[chave_afastamento(afast), chave_afastamento(afast, fim=True)])
    if evs.exclude(status__in=["pendente", "erro", "rejeitado"]).exists():
        raise ErroESocial("Este afastamento já foi enviado ao eSocial e não pode ser excluído aqui. "
                          "Se a data está errada, fale com o escritório.")
    evs.delete()
    afast.delete()


def gerar_ferias(ferias: Ferias) -> Evento:
    f = ferias.funcionario
    return _registrar(
        f.empresa, "S-2230", f"Férias de {f.nome} ({ferias.inicio:%d/%m} a {ferias.fim:%d/%m/%Y})",
        *xe.s2230_ferias(ferias), chave=f"S-2230:ferias:{ferias.pk}", depende=_dep_admissao(f),
        funcionario=f, ferias=ferias,
    )


@transaction.atomic
def fechar_competencia(competencia: Competencia, transmitir_dctfweb: bool = False) -> list[Evento]:
    """Gera S-1200 (um por trabalhador), S-1210 (pagamentos feitos neste mês) e S-1299.

    O S-1210 segue o regime de CAIXA: entra no mês em que o dinheiro foi pago. Por isso o
    salário de outubro pago em 05/11 é informado no S-1210 de novembro, junto com férias e
    1ª parcela do 13º pagas em novembro.
    """
    if competencia.status != "calculada":
        raise ErroESocial("Calcule a folha antes de fechar a competência.")
    empresa = competencia.empresa
    holerites = list(competencia.holerites.select_related("funcionario", "competencia"))
    if not holerites:
        raise ErroESocial("Nenhum holerite calculado nesta competência.")
    exigir_tabela_do_ano(competencia.ano)
    from django.conf import settings

    if (settings.FOLHA_AFASTAMENTOS and not settings.FOLHA_S2230
            and any((h.memoria or {}).get("afastamento") for h in holerites)):
        # shortcut: o S-2230 de doença, acidente e maternidade ainda não é gerado; conferir o leiaute antes.
        raise ErroESocial("Folha com afastamento: o sistema ainda não envia o afastamento (S-2230) ao eSocial, "
                          "por isso o fechamento desta folha fica travado aqui.")
    if settings.FOLHA_RPA and competencia.autonomos.exists():
        raise ErroESocial("Folha com pagamento a autônomo (RPA): o sistema ainda não envia o S-1200 do autônomo, "
                          "por isso o fechamento desta folha fica travado aqui.")
    travadas = [c for c, ligada in (("723", settings.FOLHA_S2300), ("901", settings.FOLHA_S2300_ESTAGIARIO)) if not ligada]
    if competencia.holerites.filter(funcionario__categoria__in=travadas).exists():
        raise ErroESocial("Folha com sócio ou estagiário: " + SOCIO_SEM_ESOCIAL)
    if settings.FOLHA_PENSAO and competencia.holerites.filter(itens__rubrica__papel="pensao").exists():
        # shortcut: o S-1210 ainda não leva o detalhe da pensão (CPF do alimentando); conferir o leiaute S-1.3.
        raise ErroESocial("Folha com pensão alimentícia calculada: o envio ao eSocial ainda não leva os dados da "
                          "pensão. Fale com o suporte antes de fechar.")

    pagos_no_mes: list = []
    if not competencia.decimo_terceiro:
        pagos_no_mes = list(
            Holerite.objects.filter(
                competencia__empresa=empresa,
                data_pagamento__gte=competencia.inicio,
                data_pagamento__lte=competencia.fim,
            ).select_related("funcionario", "competencia")
        )
        abertas = {str(h.competencia) for h in pagos_no_mes
                   if h.competencia_id != competencia.pk and h.competencia.status != "fechada"}
        if abertas:
            raise ErroESocial(
                f"Há pagamentos feitos em {competencia} que pertencem a folhas ainda não fechadas "
                f"({', '.join(sorted(abertas))}). Feche essas folhas primeiro."
            )

    sincronizar_tabelas(empresa)  # garante S-1010 de rubricas novas
    # Período reaberto (S-1298): as retificações só saem depois do aceite da reabertura.
    reabertura = [c for c in [f"S-1298:{competencia.per_apur}"] if _ultimo(empresa, c)]
    eventos = []
    por_func: dict[int, list[Holerite]] = defaultdict(list)
    for h in holerites:
        por_func[h.funcionario_id].append(h)
    for hs in por_func.values():
        func = hs[0].funcionario
        rubricas = {i.rubrica for h in hs for i in h.itens.select_related("rubrica")}
        deps = _dep_admissao(func) + sorted(chave_s1010(r) for r in rubricas)
        if settings.FOLHA_S2230:  # o afastamento do mês vai antes da remuneração
            deps += [chave_afastamento(a) for a in func.afastamentos.filter(inicio__lte=competencia.fim)
                     if a.ultimo_dia is None or a.ultimo_dia >= competencia.inicio]
        chave = chave_s1200(competencia, func)
        eventos.append(_registrar(
            empresa, "S-1200", f"Remuneração {competencia} - {func.nome}",
            *xe.s1200(competencia, func, hs, recibo=_recibo_aceito(empresa, chave)),
            chave=chave, depende=deps + reabertura,
            funcionario=func, competencia=competencia, per_apur=competencia.per_apur,
        ))

    if not competencia.decimo_terceiro:
        from folha.models import Rescisao

        pagos_no_mes += list(Rescisao.objects.filter(
            funcionario__empresa=empresa, data_pagamento__gte=competencia.inicio,
            data_pagamento__lte=competencia.fim,
        ).exclude(status="cancelada").select_related("funcionario"))
    pg_por_cpf: dict[str, list] = defaultdict(list)
    for h in pagos_no_mes:
        pg_por_cpf[h.funcionario.cpf].append(h)
    for cpf, hs in pg_por_cpf.items():
        func = hs[0].funcionario
        deps = sorted({
            f"S-2299:func:{func.pk}" if getattr(h, "eh_rescisao", False) else chave_s1200(h.competencia, func)
            for h in hs
        })
        chave = f"S-1210:{competencia.per_apur}:cpf:{cpf}"
        id_evento, root = xe.s1210(empresa, competencia.per_apur, cpf, hs, recibo=_recibo_aceito(empresa, chave))
        eventos.append(_registrar(
            empresa, "S-1210", f"Pagamentos de {competencia} - {func.nome}", id_evento, root,
            chave=chave, depende=deps + reabertura,
            funcionario=func, competencia=competencia, per_apur=competencia.per_apur,
        ))

    deps_fech = [e.chave for e in eventos]
    eventos.append(_registrar(
        empresa, "S-1299", f"Fechamento {competencia}",
        *xe.s1299(empresa, competencia.per_apur, True, bool(pg_por_cpf), transmitir_dctfweb,
                  competencia.ind_apuracao),
        chave=f"S-1299:{competencia.per_apur}", depende=deps_fech,
        competencia=competencia, per_apur=competencia.per_apur,
    ))
    competencia.status = "fechada"
    competencia.save(update_fields=["status"])
    return eventos


@transaction.atomic
def reabrir_competencia(competencia: Competencia) -> Evento:
    """S-1298: reabre no eSocial o período já fechado e aceito; a folha volta a ficar aberta para
    corrigir, calcular e fechar de novo (o S-1200 e o S-1210 saem como retificação)."""
    if competencia.status != "fechada":
        raise ErroESocial("Só dá para reabrir uma folha fechada.")
    empresa = competencia.empresa
    chave_fech = f"S-1299:{competencia.per_apur}"
    fech = _ultimo(empresa, chave_fech)
    if fech is None or fech.status != "aceito":
        raise ErroESocial("O fechamento desta folha ainda não foi aceito pelo eSocial; não há o que reabrir.")
    evento = _registrar(
        empresa, "S-1298", f"Reabertura {competencia}", *xe.s1298(empresa, competencia.per_apur, competencia.ind_apuracao),
        # Sem dependência: o aceite do S-1299 já foi conferido acima, e o S-1299 novo terá a mesma chave.
        chave=f"S-1298:{competencia.per_apur}",
        competencia=competencia, per_apur=competencia.per_apur,
    )
    competencia.status = "aberta"
    competencia.save(update_fields=["status"])
    return evento


def regerar(evento: Evento) -> Evento:
    """Gera de novo um evento rejeitado (ou feito no outro ambiente), com os dados atuais do cadastro."""
    if not (evento.corrigivel or evento.de_outro_ambiente):
        raise ErroESocial("Só eventos com erro ou rejeitados podem ser gerados novamente.")
    if evento.tipo in ("S-2200", "S-2300") and evento.funcionario:
        return gerar_admissao(evento.funcionario)
    if evento.tipo in ("S-2299", "S-2399") and evento.funcionario:
        return gerar_desligamento(evento.funcionario)
    if evento.tipo in ("S-2205", "S-2206", "S-2306") and evento.funcionario:
        data = date.fromisoformat(evento.chave.rsplit(":", 1)[1])
        if evento.tipo == "S-2306":
            f = evento.funcionario
            return _alteracao("S-2306", "Contrato", xe.s2306, f, data, _problemas_estagio(f))
        gerar = gerar_alteracao_cadastral if evento.tipo == "S-2205" else gerar_alteracao_contratual
        return gerar(evento.funcionario, data)
    if evento.tipo == "S-2230" and evento.ferias:
        return gerar_ferias(evento.ferias)
    if evento.tipo == "S-2230" and evento.chave.startswith("S-2230:afast:"):
        from pessoal.models import Afastamento

        afast = Afastamento.objects.filter(pk=int(evento.chave.split(":")[2])).first()
        if afast is None:
            raise ErroESocial("O afastamento deste evento foi excluído.")
        if not evento.de_outro_ambiente:
            evento.delete()
        return gerar_afastamento(afast)
    if evento.tipo in {"S-1000", "S-1005", "S-1020", "S-1010"}:
        if not evento.de_outro_ambiente:  # o de testes fica como histórico
            evento.delete()
        sincronizar_tabelas(evento.empresa)
        return eventos_do_ambiente(evento.empresa).filter(chave=evento.chave).first()
    if evento.de_outro_ambiente:
        raise ErroESocial("Este evento da folha foi feito no outro ambiente. Abra a folha, confira e feche de novo.")
    raise ErroESocial(
        "Eventos da folha (S-1200/S-1210/S-1299) com erro exigem corrigir o cadastro e reenviar o evento "
        "como está (botão Reenviar) ou retificar a folha com o contador."
    )


# ---------------------------------------------------------------------------
# Envio e consulta
# ---------------------------------------------------------------------------
def certificado_da_empresa(empresa) -> Certificado:
    if not empresa.tem_certificado:
        raise ErroESocial("Cadastre o certificado digital A1 (.pfx) e a senha na empresa.")
    return carregar_pfx(empresa.bytes_do_certificado(), empresa.senha_certificado)


def _assinar_evento(evento: Evento, cert: Certificado) -> etree._Element:
    assinado = assinar(etree.fromstring(evento.xml.encode()), cert)
    evento.xml_assinado = etree.tostring(assinado, encoding="unicode")
    return assinado


def _dependencias_faltando(evento: Evento, aceitas: set[str]) -> list[str]:
    return [d for d in evento.depende if d not in aceitas]


def _descrever(chave: str) -> str:
    return chave.split(":")[0]


def transmitir_pendentes(empresa, cert: Certificado | None = None) -> list[Lote]:
    """Assina e envia os eventos da fila cujas dependências já foram aceitas (lotes de até 50)."""
    cert = cert or certificado_da_empresa(empresa)
    meus = eventos_do_ambiente(empresa)  # pendente gerado em testes nunca vai à produção (o XML diz tpAmb 2)
    aceitas = set(meus.filter(status="aceito").values_list("chave", flat=True))
    # Eventos da folha (reabertura S-1298) e rubricas (alteração): vale o último de cada chave; o aceite antigo não conta
    # enquanto a retificação não for aceita. As demais chaves seguem a regra de sempre.
    periodicos = dict(meus.filter(tipo__in=("S-1010", "S-1200", "S-1210", "S-1299")).exclude(chave="")
                      .order_by("criado_em", "pk").values_list("chave", "status"))
    aceitas -= {chave for chave, status in periodicos.items() if status != "aceito"}
    prontos: dict[int, list[Evento]] = defaultdict(list)
    for ev in meus.filter(status="pendente").order_by("criado_em", "pk"):
        faltam = _dependencias_faltando(ev, aceitas)
        if faltam:
            msg = "Aguardando aceite de: " + ", ".join(sorted({_descrever(f) for f in faltam}))
            if ev.mensagens != [msg]:
                ev.mensagens = [msg]
                ev.save(update_fields=["mensagens"])
            continue
        prontos[ev.grupo].append(ev)
    lotes = []
    for grupo in (1, 2, 3):
        evs = prontos[grupo]
        for i in range(0, len(evs), MAX_EVENTOS_LOTE):
            lotes.append(_enviar(empresa, grupo, evs[i : i + MAX_EVENTOS_LOTE], cert))
    return lotes


def _enviar(empresa, grupo, eventos: list[Evento], cert: Certificado) -> Lote:
    assinados = [(ev.id_evento, _assinar_evento(ev, cert)) for ev in eventos]
    lote_xml = montar_lote(grupo, empresa, assinados)
    erros = validar_lote(lote_xml)
    lote = Lote.objects.create(
        empresa=empresa, grupo=grupo, ambiente=empresa.ambiente_esocial,
        xml_envio=etree.tostring(lote_xml, encoding="unicode"),
    )
    if erros:
        lote.status, lote.desc_resposta = "erro", "; ".join(erros)
        lote.save()
        return lote
    try:
        ret = enviar_lote(empresa.ambiente_esocial, lote_xml, cert)
    except ErroWebservice as exc:
        lote.status, lote.desc_resposta = "erro", str(exc)
        lote.save()
        return lote  # eventos continuam na fila e serão tentados de novo
    lote.xml_retorno_envio = ret.xml.decode(errors="replace")
    lote.cd_resposta, lote.desc_resposta, lote.protocolo = ret.cd_resposta, ret.desc_resposta, ret.protocolo
    lote.status = "enviado" if ret.aceito else "rejeitado"
    lote.save()
    for ev in eventos:
        ev.lote = lote
        if ret.aceito:
            ev.status, ev.mensagens = "enviado", []
        else:
            ev.status = "rejeitado"
            ev.mensagens = [f"Lote recusado: {ret.cd_resposta} {ret.desc_resposta}", *ret.ocorrencias]
        ev.save()
    return lote


def consultar_lotes_enviados(empresa, cert: Certificado | None = None) -> list[Lote]:
    cert = cert or certificado_da_empresa(empresa)
    atualizados = []
    for lote in Lote.objects.filter(empresa=empresa, status="enviado").exclude(protocolo=""):
        try:
            ret = consultar_lote(lote.ambiente, lote.protocolo, cert)
        except ErroWebservice as exc:
            lote.desc_resposta = str(exc)
            lote.save(update_fields=["desc_resposta"])
            continue
        lote.xml_retorno_consulta = ret.xml.decode(errors="replace")
        lote.consultado_em = timezone.now()
        lote.cd_resposta, lote.desc_resposta = ret.cd_resposta, ret.desc_resposta
        if not ret.em_processamento:
            lote.status = "processado"
            por_id = {r.id_evento: r for r in ret.eventos}
            for ev in lote.eventos.all():
                r = por_id.get(ev.id_evento)
                if r is None:
                    continue
                ev.status = "aceito" if r.sucesso else "rejeitado"
                ev.recibo = r.recibo
                ev.mensagens = [f"{r.cd_resposta} {r.desc_resposta}", *r.ocorrencias]
                ev.save()
        lote.save()
        atualizados.append(lote)
    return atualizados


def trocar_ambiente(empresa, antigo: int) -> list[Competencia]:
    """Depois de mudar de testes para produção: folha fechada só em testes volta para "calculada",
    para ser conferida e fechada de novo (o S-1299 de testes não vale em produção).
    Nada é enviado sozinho; cadastro da empresa e rubricas são gerados de novo no próximo envio."""
    if not (antigo == 2 and empresa.ambiente_esocial == 1):
        return []
    reabrir = [c for c in Competencia.objects.filter(empresa=empresa, status="fechada", evento__ambiente=antigo).distinct()
               if not c.evento_set.filter(tipo="S-1299", ambiente=empresa.ambiente_esocial).exists()]
    for c in reabrir:
        c.status = "calculada"
        c.save(update_fields=["status"])
    return reabrir


TRAVA_DE_ENVIO = timedelta(minutes=10)


def processar_fila(empresa) -> dict:
    """Um "passo" da automação: consulta o que foi enviado e envia o que ficou liberado.

    Só um envio por empresa de cada vez: dois ao mesmo tempo mandariam o mesmo evento duas vezes."""
    agora = timezone.now()
    livre = Q(envio_em_andamento__isnull=True) | Q(envio_em_andamento__lt=agora - TRAVA_DE_ENVIO)
    trava = Empresa.objects.filter(pk=empresa.pk)
    if not trava.filter(livre).update(envio_em_andamento=agora):
        return {"consultados": 0, "lotes_enviados": 0, **situacao_fila(empresa)}
    try:
        return _processar(empresa)
    finally:
        trava.update(envio_em_andamento=None)


def passo_automatico(empresa) -> dict:
    """O que roda sem ninguém clicar: envia só se a empresa permitir; senão apenas consulta o já enviado."""
    if empresa.envia_sozinho:
        return processar_fila(empresa)
    consultados = []
    if Lote.objects.filter(empresa=empresa, status="enviado").exists():
        consultados = consultar_lotes_enviados(empresa)
    return {"consultados": len(consultados), "lotes_enviados": 0, "pausado": True, **situacao_fila(empresa)}


def _processar(empresa) -> dict:
    cert = certificado_da_empresa(empresa)
    if not eventos_do_ambiente(empresa).filter(chave="S-1000").exists() and not empresa.esocial_ja_iniciado:
        sincronizar_tabelas(empresa)  # primeiro uso: cadastra a empresa e as rubricas sozinho
    consultados = consultar_lotes_enviados(empresa, cert)
    enviados = transmitir_pendentes(empresa, cert)
    return {"consultados": len(consultados), "lotes_enviados": len(enviados), **situacao_fila(empresa)}


def situacao_fila(empresa) -> dict:
    qs = eventos_do_ambiente(empresa)
    return {
        "pendentes": qs.filter(status="pendente").count(),
        "enviados": qs.filter(status="enviado").count(),
        "aceitos": qs.filter(status="aceito").count(),
        "problemas": qs.filter(status__in=["erro", "rejeitado"]).count(),
        "lotes_aguardando": Lote.objects.filter(empresa=empresa, status="enviado").count(),
    }


def tentar_processar(empresa) -> str | None:
    """Usado pelos gatilhos automáticos: nunca levanta exceção, devolve a mensagem de problema."""
    if not empresa.envio_automatico:
        return None
    if not empresa.envia_sozinho:
        return "Ficou na fila do eSocial: o escritório confere e envia."
    try:
        processar_fila(empresa)
    except (ErroESocial, ErroCertificado) as exc:
        return f"Envio automático ao eSocial pausado: {exc}"
    return None


def reenviar(evento: Evento) -> Evento:
    """Volta um evento com erro de comunicação para a fila, sem alterar o XML."""
    if evento.corrigivel and not evento.de_outro_ambiente:
        evento.status = "pendente"
        evento.lote = None
        evento.save()
    return evento


def data_pagamento_padrao(ano: int, mes: int, dia: int = 5, empresa=None) -> date:
    """Dia ``dia`` do mês seguinte, limitado ao 5º dia útil (CLT art. 459, §1º)."""
    from folha.calculo import quinto_dia_util
    from folha.feriados import feriados

    proximo_ano, proximo_mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    limite = quinto_dia_util(proximo_ano, proximo_mes, feriados(proximo_ano, empresa))
    return min(date(proximo_ano, proximo_mes, min(dia, 28)), limite)
