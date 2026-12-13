"""Cálculo da folha usando os dados do banco: folha mensal, férias e 13º salário."""

from __future__ import annotations

from dataclasses import dataclass, field
import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from pessoal.models import Funcionario

from . import calculo as c
from .models import Competencia, Ferias, Holerite, ItemHolerite, Lancamento, Rubrica, criar_rubricas_padrao
from .tabelas import tabela_atualizada, tabelas_do_ano

PAPEIS_AUTOMATICOS = {
    "salario", "dsr_he", "insalubridade", "periculosidade", "salario_familia", "inss", "irrf", "vale_transporte",
    "ferias", "ferias_terco", "ferias_ant", "ferias_terco_ant", "ferias_adiant", "ferias_abono", "ferias_comp",
    "irrf_ferias", "adiant13", "dec13", "desc_adiant13", "inss13", "irrf13", "pro_labore",
    "sal_maternidade", "bolsa_estagio", "aux_transporte",
}
ALIQUOTA_INSS_SOCIO = Decimal("11")  # contribuinte individual com retenção pela empresa, até o teto
PAPEIS_VARIAVEIS = {"he50", "he100", "dsr_he", "ad_noturno"}


class ErroCalculo(Exception):
    pass


@dataclass
class _Item:
    rubrica: Rubrica
    referencia: Decimal | None
    valor: Decimal


@dataclass
class Demonstrativo:
    """Holerite ainda em memória."""

    tipo: str
    funcionario: Funcionario
    data_pagamento: date
    dias: int = 30
    ferias: Ferias | None = None
    itens: list[_Item] = field(default_factory=list)
    memoria: dict = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    resumo: dict = field(default_factory=dict)

    def add(self, rubrica: Rubrica, referencia, valor) -> Decimal:
        valor = c.r2(valor)
        if valor > 0:
            ref = c.r2(referencia) if referencia is not None else None
            self.itens.append(_Item(rubrica, ref, valor))
        return valor

    def soma(self, filtro) -> Decimal:
        return sum((i.valor * i.rubrica.sinal() for i in self.itens if filtro(i.rubrica)), c.ZERO)


def rubricas_por_papel(empresa) -> dict[str, Rubrica]:
    criar_rubricas_padrao(empresa)
    return {r.papel: r for r in Rubrica.objects.filter(empresa=empresa, ativa=True).exclude(papel="")}


def valor_hora(funcionario: Funcionario, dia: date) -> tuple[Decimal, Decimal]:
    """(valor da hora, divisor) na data: salário + periculosidade, dividido pelas horas do mês."""
    divisor = c.divisor_horas(funcionario.horas_semanais, dia)
    salario = funcionario.salario
    return (salario + (salario * Decimal("0.30") if funcionario.periculosidade else 0)) / divisor, divisor


def _mes_todo_no_inss(h: Holerite) -> bool:
    """Mês inteiro pago pelo INSS (afastamento) não entra no divisor da média. Só existe com FOLHA_AFASTAMENTOS."""
    return bool((h.memoria or {}).get("afastamento")) and h.dias_trabalhados == 0


def afastado_entre(funcionario: Funcionario, inicio: date, fim: date) -> bool:
    if not settings.FOLHA_AFASTAMENTOS:
        return False
    return any(a.inicio <= fim and (a.ultimo_dia is None or a.ultimo_dia >= inicio)
               for a in funcionario.afastamentos.all())


def media_variaveis(funcionario: Funcionario, inicio: date, fim: date, data_ref: date | None = None) -> Decimal:
    """Média mensal de horas extras e adicional noturno no período (integram férias e 13º)."""
    if settings.FOLHA_MEDIA_NOVA and data_ref:
        return media_variaveis_nova(funcionario, inicio, fim, data_ref)
    hs = Holerite.objects.filter(
        funcionario=funcionario, tipo="folha", competencia__tipo="mensal",
        competencia__ano__gte=inicio.year, competencia__ano__lte=fim.year,
    ).select_related("competencia")
    meses, total = 0, c.ZERO
    for h in hs:
        if not (inicio <= h.competencia.inicio <= fim) or _mes_todo_no_inss(h):
            continue
        meses += 1
        total += h.itens.filter(rubrica__papel__in=PAPEIS_VARIAVEIS).aggregate(t=Sum("valor"))["t"] or c.ZERO
    return c.r2(total / meses) if meses else c.ZERO


def media_variaveis_nova(funcionario: Funcionario, inicio: date, fim: date, data_ref: date) -> Decimal:
    """Média por horas (Súmula 347 TST): média das horas do período x valor da hora em ``data_ref``.

    O DSR entra como reflexo, na proporção que teve sobre as horas no período. Rubricas marcadas
    "entra na média" (comissões, prêmios) entram pela média do valor. Divisor: meses com folha.
    """
    hs = [h for h in Holerite.objects.filter(
        funcionario=funcionario, tipo="folha", competencia__tipo="mensal",
        competencia__ano__gte=inicio.year, competencia__ano__lte=fim.year,
    ).select_related("competencia").prefetch_related("itens__rubrica")
        if inicio <= h.competencia.inicio <= fim and not _mes_todo_no_inss(h)]
    if not hs:
        return c.ZERO
    horas = {"he50": c.ZERO, "he100": c.ZERO, "ad_noturno": c.ZERO}
    valor_horas = dsr = outros = c.ZERO
    for h in hs:
        for i in h.itens.all():
            p = i.rubrica.papel
            if p in horas:
                horas[p] += i.referencia or c.ZERO
                valor_horas += i.valor
            elif p == "dsr_he":
                dsr += i.valor
            elif not p and i.rubrica.entra_na_media and i.rubrica.tipo == 1:
                outros += i.valor
    vh, _ = valor_hora(funcionario, data_ref)
    meses = len(hs)
    media_horas = (horas["he50"] * Decimal("1.5") + horas["he100"] * 2 + horas["ad_noturno"] * Decimal("0.2")) \
        * vh / meses
    reflexo_dsr = media_horas * dsr / valor_horas if valor_horas else c.ZERO
    return c.r2(media_horas + reflexo_dsr + outros / meses)


def remuneracao_fixa(funcionario: Funcionario, tabela) -> Decimal:
    """Salário + adicionais fixos (periculosidade e insalubridade integram férias e 13º)."""
    valor = funcionario.salario
    if funcionario.periculosidade:
        valor += funcionario.salario * Decimal("0.30")
    if funcionario.insalubridade:
        valor += tabela.salario_minimo * funcionario.insalubridade / 100
    return c.r2(valor)


# ---------------------------------------------------------------------------
# Férias
# ---------------------------------------------------------------------------
def calcular_ferias(ferias: Ferias) -> Ferias:
    """Calcula o recibo de férias e a divisão do gozo por mês.

    INSS: as férias integram o salário de contribuição do mês de GOZO. O recibo já retém o
    INSS estimado de cada mês (diferença entre o INSS do mês com e sem as férias) e a folha
    do mês desconta só o restante — assim o líquido da folha nunca fica negativo.
    IRRF: tributado em separado no pagamento (regime de caixa), com dedução do INSS retido.
    """
    f = ferias.funcionario
    if f.fora_da_clt:
        raise ErroCalculo("Sócio e estagiário não têm férias pela CLT.")
    tab = tabelas_do_ano(ferias.inicio.year)
    base = remuneracao_fixa(f, tab)
    media = media_variaveis(f, ferias.aquisitivo_inicio, ferias.aquisitivo_fim, ferias.data_pagamento)
    mensal = base + media
    diaria = mensal / 30
    valor_ferias = c.r2(diaria * ferias.dias)
    terco = c.r2(valor_ferias / 3)
    abono = c.r2(diaria * ferias.dias_abono * Decimal(4) / 3) if ferias.dias_abono else c.ZERO

    parcelas = []
    acumulado_f = acumulado_t = inss_total = c.ZERO
    partes = c.dividir_por_mes(ferias.inicio, ferias.dias)
    for i, (ano, mes, dias) in enumerate(partes):
        if i == len(partes) - 1:
            vf, vt = valor_ferias - acumulado_f, terco - acumulado_t  # evita diferença de centavos
        else:
            vf, vt = c.r2(diaria * dias), c.r2(diaria * dias / 3)
        acumulado_f += vf
        acumulado_t += vt
        ultimo = c.calendar.monthrange(ano, mes)[1]
        dias_trab = 0 if dias >= ultimo else 30 - dias
        salario_mes = base * dias_trab / 30
        tab_mes = tabelas_do_ano(ano)
        inss = c.calcular_inss(salario_mes + vf + vt, tab_mes).valor - c.calcular_inss(salario_mes, tab_mes).valor
        inss_total += inss
        parcelas.append({"ano": ano, "mes": mes, "dias": dias, "ferias": str(vf), "terco": str(vt),
                         "inss": str(inss)})

    deps = f.dependentes.filter(dependente_irrf=True).count()
    irrf = c.calcular_irrf(valor_ferias + terco, inss_total, deps, tab, aplicar_redutor=tab.redutor_irrf_ferias)

    ferias.remuneracao_base = base
    ferias.media_variaveis = media
    ferias.valor_ferias = valor_ferias
    ferias.valor_terco = terco
    ferias.valor_abono = abono
    ferias.valor_inss = inss_total
    ferias.valor_irrf = irrf.valor
    ferias.liquido = valor_ferias + terco + abono - inss_total - irrf.valor
    ferias.parcelas = parcelas
    ferias.memoria = {
        "remuneracao_mensal": str(mensal), "valor_dia": str(c.r2(diaria)),
        "irrf": {"base": str(irrf.base), "aliquota": str(irrf.aliquota), "imposto": str(irrf.imposto_tabela),
                 "reducao_lei_15270": str(irrf.reducao_lei_15270), "simplificado": irrf.usou_desconto_simplificado},
    }
    ferias.status = "calculada"
    ferias.save()
    return ferias


def _recibo_ferias(ferias: Ferias, competencia: Competencia, rub: dict[str, Rubrica]) -> Demonstrativo:
    """Demonstrativo de férias no mês do pagamento.

    Parcelas de gozo no próprio mês do pagamento: rubricas 1016/1017 e INSS (CP 31) do mês.
    Parcelas de gozo em meses seguintes: adiantamento de férias (natureza 1015, NT S-1.3 04/2025)
    e retenção antecipada do INSS, compensada na folha do mês do gozo (natureza 9221).
    """
    d = Demonstrativo("ferias", ferias.funcionario, ferias.data_pagamento, dias=ferias.dias, ferias=ferias)
    for p in ferias.parcelas:
        valor_f, valor_t, inss = Decimal(p["ferias"]), Decimal(p["terco"]), Decimal(p.get("inss", "0"))
        if (p["ano"], p["mes"]) == (competencia.ano, competencia.mes):
            d.add(rub["ferias"], p["dias"], valor_f)
            d.add(rub["ferias_terco"], p["dias"], valor_t)
            d.add(rub["inss_ferias"], None, inss)
        else:
            d.add(rub["ferias_adiant"], p["dias"], valor_f + valor_t)
            d.add(rub["inss_ferias_ant"], None, inss)
    d.add(rub["ferias_abono"], ferias.dias_abono, ferias.valor_abono)
    d.add(rub["irrf_ferias"], None, ferias.valor_irrf)
    d.memoria = {"ferias": ferias.memoria, "parcelas": ferias.parcelas}
    base_fgts = d.soma(lambda r: r.inc_fgts == "11")
    tab = tabelas_do_ano(competencia.ano)
    d.resumo = {
        "valor_irrf": ferias.valor_irrf,
        "valor_inss": d.soma(lambda r: r.papel == "inss_ferias") * -1,
        "base_fgts": c.r2(base_fgts),
        "valor_fgts": c.fgts(base_fgts, tab, ferias.funcionario.aprendiz),
    }
    return d


# ---------------------------------------------------------------------------
# Folha mensal
# ---------------------------------------------------------------------------
def _folha_mensal(
    funcionario: Funcionario,
    competencia: Competencia,
    lancamentos: list[Lancamento],
    rub: dict[str, Rubrica],
    ferias_do_mes: list[Ferias],
    base_inss_outros: Decimal,
    inss_ja_retido: Decimal = Decimal("0"),
) -> Demonstrativo | None:
    ano, mes = competencia.ano, competencia.mes
    tab = tabelas_do_ano(ano)
    dias = c.dias_trabalhados(ano, mes, funcionario.data_admissao, funcionario.data_desligamento)
    if dias == 0:
        return None
    dias_ferias = sum(fe.dias_no_mes(ano, mes) for fe in ferias_do_mes)
    if dias_ferias:
        # Mês comercial: se as férias cobrem o mês inteiro não há salário a pagar.
        ultimo = competencia.fim.day
        dias = max(0, dias - (30 if dias_ferias >= ultimo else dias_ferias))
    afast = dias_afastado(funcionario, ano, mes) if settings.FOLHA_AFASTAMENTOS else None
    if afast and (afast["inss"] or afast["maternidade"]):
        dias = max(0, dias - min(30, afast["inss"] + afast["maternidade"]))
    else:
        afast = None

    d = Demonstrativo("folha", funcionario, competencia.data_pagamento, dias=dias)
    salario = funcionario.salario
    salario_mes = d.add(rub["salario"], dias, salario * dias / 30)
    if afast:
        d.memoria["afastamento"] = afast
        d.avisos.append("Afastamento no mês: confira vale-transporte, horas extras, salário-família, férias e 13º.")
        if afast["maternidade"]:
            if "sal_maternidade" in rub:
                d.add(rub["sal_maternidade"], afast["maternidade"],
                      remuneracao_fixa(funcionario, tab) / 30 * afast["maternidade"])
            else:
                d.avisos.append("Rubrica de salário-maternidade (4050) inativa ou ausente: valor não calculado.")
    if funcionario.periculosidade:
        d.add(rub["periculosidade"], 30, salario_mes * Decimal("0.30"))
    if funcionario.insalubridade:
        d.add(rub["insalubridade"], funcionario.insalubridade,
              tab.salario_minimo * funcionario.insalubridade / 100 * dias / 30)

    # Mês em que o limite muda: vale o do fim do mês (hora extra a favor do funcionário). A confirmar.
    valor_hora_mes, divisor = valor_hora(funcionario, competencia.fim)
    d.memoria["divisor_horas"] = str(divisor)
    d.memoria["valor_hora"] = str(c.r2(valor_hora_mes))

    total_variaveis_dsr = c.ZERO
    for lanc in lancamentos:
        r = lanc.rubrica
        qtd = lanc.quantidade or c.ZERO
        if r.papel == "pensao" and settings.FOLHA_PENSAO:
            d.avisos.append(f"Lançamento de '{r}' ignorado: a pensão é calculada pelo cadastro do dependente.")
            continue
        if r.papel in PAPEIS_AUTOMATICOS:
            d.avisos.append(f"Lançamento de '{r}' ignorado: essa rubrica é calculada automaticamente.")
            continue
        if r.papel == "he50":
            total_variaveis_dsr += d.add(r, qtd, valor_hora_mes * Decimal("1.5") * qtd)
        elif r.papel == "he100":
            total_variaveis_dsr += d.add(r, qtd, valor_hora_mes * 2 * qtd)
        elif r.papel == "ad_noturno":
            total_variaveis_dsr += d.add(r, qtd, valor_hora_mes * Decimal("0.2") * qtd)
        elif r.papel in ("faltas", "dsr_faltas"):
            d.add(r, qtd, salario / 30 * qtd)
        elif lanc.valor is None:
            d.avisos.append(f"Lançamento de '{r}' sem valor foi ignorado.")
        else:
            d.add(r, lanc.quantidade, lanc.valor)

    if total_variaveis_dsr > 0:
        uteis, dsr = c.dias_uteis_e_dsr(ano, mes, competencia.feriados)
        d.add(rub["dsr_he"], dsr, total_variaveis_dsr / uteis * dsr)
        d.memoria["dsr"] = {"dias_uteis": uteis, "dias_repouso": dsr}

    # Férias gozadas neste mês que foram pagas em mês anterior (NT S-1.3 04/2025):
    # informa-se 1016/1017 na competência do gozo e compensa-se o valor adiantado (9221).
    for fe in ferias_do_mes:
        if (fe.data_pagamento.year, fe.data_pagamento.month) == (ano, mes):
            continue
        for p in fe.parcelas:
            if (p["ano"], p["mes"]) == (ano, mes):
                vf, vt = Decimal(p["ferias"]), Decimal(p["terco"])
                d.add(rub["ferias_ant"], p["dias"], vf)
                d.add(rub["ferias_terco_ant"], p["dias"], vt)
                # Compensa o que já foi pago no recibo (bruto menos a retenção antecipada do INSS).
                d.add(rub["ferias_comp"], p["dias"], vf + vt - Decimal(p.get("inss", "0")))

    # INSS: base do mês = este demonstrativo + férias pagas no mês (base_inss_outros).
    # Desconta-se aqui o total do mês menos o INSS já retido no recibo de férias do mês.
    base_inss = d.soma(lambda r: r.inc_cp in ("11", "21")) + base_inss_outros
    inss = c.calcular_inss(base_inss, tab)
    d.add(rub["inss"], inss.aliquota_efetiva, max(inss.valor - inss_ja_retido, c.ZERO))
    d.memoria["inss"] = {
        "base": str(inss.base), "faixas": [[str(b), str(a), str(v)] for b, a, v in inss.faixas],
        "valor": str(inss.valor), "inclui_ferias": str(base_inss_outros), "retido_nas_ferias": str(inss_ja_retido),
    }

    rend_irrf = d.soma(lambda r: r.inc_irrf == "11")
    deps_irrf = funcionario.dependentes.filter(dependente_irrf=True).count()
    irrf = c.calcular_irrf(rend_irrf, inss.valor, deps_irrf, tab)
    pensoes = [dep for dep in funcionario.dependentes.all() if dep.pensao_percentual > 0]
    if pensoes and not settings.FOLHA_PENSAO:
        d.avisos.append("Pensão alimentícia cadastrada, mas o cálculo automático está desligado: lance à mão.")
    elif pensoes:
        irrf = _pensao(d, pensoes, rend_irrf, inss.valor, deps_irrf, tab, rub, base_inss_outros)
    d.add(rub["irrf"], irrf.aliquota, irrf.valor)
    d.memoria["irrf"] = {
        "rendimento_tributavel": str(irrf.rendimento_tributavel), "dependentes": deps_irrf,
        "desconto_simplificado": irrf.usou_desconto_simplificado, "base": str(irrf.base),
        "aliquota": str(irrf.aliquota), "imposto_tabela": str(irrf.imposto_tabela),
        "reducao_lei_15270": str(irrf.reducao_lei_15270), "valor": str(irrf.valor),
    }

    cotas = sum(1 for dep in funcionario.dependentes.all() if dep.da_direito_salario_familia(competencia.inicio))
    dias_vinculo = c.dias_trabalhados(ano, mes, funcionario.data_admissao, funcionario.data_desligamento)
    sf = c.salario_familia(base_inss, cotas, tab, dias_vinculo)
    d.add(rub["salario_familia"], cotas, sf)

    if funcionario.vale_transporte > 0 and salario_mes > 0:
        d.add(rub["vale_transporte"], 6, min(salario_mes * Decimal("0.06"), funcionario.vale_transporte))

    base_fgts = d.soma(lambda r: r.inc_fgts == "11")
    if afast and afast["acidente"]:
        # Acidente do trabalho: FGTS continua sobre a remuneração dos dias pagos pelo INSS.
        base_fgts += remuneracao_fixa(funcionario, tab) / 30 * afast["acidente"]
    d.resumo = {
        "base_inss": inss.base, "valor_inss": inss.valor,
        "base_irrf": irrf.base, "valor_irrf": irrf.valor, "reducao_irrf": irrf.reducao_lei_15270,
        "dependentes_irrf": deps_irrf, "base_fgts": c.r2(base_fgts),
        "valor_fgts": c.fgts(base_fgts, tab, funcionario.aprendiz), "salario_familia": sf,
    }
    if not tabela_atualizada(ano):
        d.avisos.append(f"Tabelas legais de {ano} não cadastradas: usadas as de {tab.ano}.")
    return d


def valores_pensao(pensoes, bruto, inss, deps_irrf, tab, inicial=c.ZERO):
    """Pensão sobre (bruto - INSS - IRRF), com o IRRF já deduzindo a própria pensão.

    Como a pensão reduz o IRRF e o IRRF reduz a base da pensão, repete até estabilizar.
    Devolve (valores por beneficiário, resultado do IRRF, convergiu).
    """
    total = inicial
    for _ in range(50):
        irrf = c.calcular_irrf(bruto, inss, deps_irrf, tab, pensao=total)
        base = max(bruto - inss - irrf.valor, c.ZERO)
        valores = [c.r2(base * dep.pensao_percentual / 100) for dep in pensoes]
        if sum(valores) == total:
            return valores, irrf, True
        total = sum(valores)
    return valores, c.calcular_irrf(bruto, inss, deps_irrf, tab, pensao=sum(valores)), False


def _pensao(d, pensoes, bruto, inss, deps_irrf, tab, rub, base_inss_outros):
    """Lança a pensão de cada beneficiário e devolve o IRRF recalculado com a dedução."""
    if "pensao" not in rub:
        d.avisos.append("Rubrica de pensão alimentícia (9213) inativa ou ausente: pensão não calculada.")
        return c.calcular_irrf(bruto, inss, deps_irrf, tab)
    valores, irrf, ok = valores_pensao(pensoes, bruto, inss, deps_irrf, tab)
    pct = sum(dep.pensao_percentual for dep in pensoes)
    outra, _, _ = valores_pensao(pensoes, bruto, inss, deps_irrf, tab, inicial=c.r2((bruto - inss) * pct / 100))
    if not ok or sum(outra) != sum(valores):
        d.avisos.append("Confira a pensão: o cálculo não fechou um valor único "
                        f"({sum(valores)} ou {sum(outra)}).")
    if base_inss_outros:
        d.avisos.append("Mês com férias pagas: confira se a sentença manda descontar pensão sobre as férias.")
    for dep, valor in zip(pensoes, valores):
        d.add(rub["pensao"], dep.pensao_percentual, valor)
    d.memoria["pensao"] = {
        "base": str(bruto), "inss": str(inss), "irrf": str(irrf.valor),
        "beneficiarios": [[dep.nome, str(dep.pensao_percentual), str(v)] for dep, v in zip(pensoes, valores)],
        "alternativa": str(sum(outra)),
    }
    return irrf


def _adiantamento_13(funcionario: Funcionario, competencia: Competencia, rub) -> Demonstrativo | None:
    """1ª parcela: metade da remuneração proporcional aos avos até o mês (Lei 4.749, art. 2º). Sem INSS/IRRF."""
    tab = tabelas_do_ano(competencia.ano)
    if Holerite.objects.filter(funcionario=funcionario, tipo="adiant13", competencia__ano=competencia.ano).exclude(
        competencia=competencia
    ).exists():
        return None  # já recebeu (ex.: junto com as férias)
    avos = c.avos_13(competencia.ano, funcionario.data_admissao, funcionario.data_desligamento, competencia.mes)
    if avos == 0:
        return None
    mensal = remuneracao_fixa(funcionario, tab) + media_variaveis(
        funcionario, date(competencia.ano, 1, 1), competencia.fim, competencia.data_adiantamento_13
    )
    valor = c.r2(mensal * avos / 12 / 2)
    d = Demonstrativo("adiant13", funcionario, competencia.data_adiantamento_13)
    d.add(rub["adiant13"], avos, valor)
    d.resumo = {"base_fgts": valor, "valor_fgts": c.fgts(valor, tab, funcionario.aprendiz)}
    d.memoria = {"avos": avos, "remuneracao": str(mensal)}
    return d


def _decimo_terceiro(funcionario: Funcionario, competencia: Competencia, rub) -> Demonstrativo | None:
    """2ª parcela (até 20/12): 13º integral com INSS e IRRF exclusivos, menos o adiantamento."""
    ano = competencia.ano
    tab = tabelas_do_ano(ano)
    avos = c.avos_13(ano, funcionario.data_admissao, funcionario.data_desligamento)
    if avos == 0:
        return None
    media = media_variaveis(funcionario, date(ano, 1, 1), date(ano, 11, 30), competencia.data_pagamento)
    mensal = remuneracao_fixa(funcionario, tab) + media
    total = c.r2(mensal * avos / 12)
    adiantado = (
        ItemHolerite.objects.filter(
            holerite__funcionario=funcionario, holerite__tipo="adiant13", holerite__competencia__ano=ano
        ).aggregate(t=Sum("valor"))["t"]
        or c.ZERO
    )
    d = Demonstrativo("dec13", funcionario, competencia.data_pagamento, dias=avos)
    d.add(rub["dec13"], avos, total)
    d.add(rub["desc_adiant13"], None, adiantado)
    inss = c.calcular_inss(total, tab)
    d.add(rub["inss13"], inss.aliquota_efetiva, inss.valor)
    deps = funcionario.dependentes.filter(dependente_irrf=True).count()
    irrf = c.irrf_13(total, inss.valor, deps, tab)
    d.add(rub["irrf13"], irrf.aliquota, irrf.valor)
    base_fgts = total - adiantado
    d.memoria = {
        "avos": avos, "remuneracao": str(mensal), "media_variaveis": str(media), "adiantado": str(adiantado),
        "inss": {"base": str(inss.base), "faixas": [[str(b), str(a), str(v)] for b, a, v in inss.faixas],
                 "valor": str(inss.valor)},
        "irrf": {"base": str(irrf.base), "aliquota": str(irrf.aliquota), "imposto_tabela": str(irrf.imposto_tabela),
                 "reducao_lei_15270": str(irrf.reducao_lei_15270), "valor": str(irrf.valor), "dependentes": deps},
    }
    d.resumo = {
        "base_inss": inss.base, "valor_inss": inss.valor, "base_irrf": irrf.base, "valor_irrf": irrf.valor,
        "reducao_irrf": irrf.reducao_lei_15270, "dependentes_irrf": deps, "base_fgts": c.r2(base_fgts),
        "valor_fgts": c.fgts(base_fgts, tab, funcionario.aprendiz),
    }
    return d


def calcular_rpa(valor: Decimal, ano: int, ja_valor: Decimal = Decimal("0"), ja_inss: Decimal = Decimal("0"),
                 ja_irrf: Decimal = Decimal("0")) -> tuple[Decimal, Decimal]:
    """INSS de 11% retido do autônomo até o teto e IRRF da tabela mensal, somando o que já se pagou a ele no mês.

    shortcut: não considera INSS retido por outras empresas no mês nem dependentes; informar à mão se houver.
    """
    tab = tabelas_do_ano(ano)
    base = max(c.ZERO, min(valor, tab.teto_inss - ja_valor))
    inss = c.r2(base * ALIQUOTA_INSS_SOCIO / 100)
    irrf = c.calcular_irrf(ja_valor + valor, ja_inss + inss, 0, tab).valor - ja_irrf
    return inss, max(c.ZERO, irrf)


def _descontos_livres(d: Demonstrativo, lancamentos, onde: str) -> None:
    """Descontos livres (adiantamento, descontos fixos) entram; não mudam INSS nem IRRF, calculados antes."""
    for lanc in lancamentos:
        if lanc.rubrica.tipo == 2 and not lanc.rubrica.papel and lanc.valor:
            d.add(lanc.rubrica, lanc.quantidade, lanc.valor)
        else:
            d.avisos.append(f"Lançamento de '{lanc.rubrica}' ignorado: o recibo de {onde} só aceita descontos.")


def _bolsa_estagio(f: Funcionario, competencia: Competencia, rub, lancamentos) -> Demonstrativo | None:
    """Bolsa de estágio: só IRRF pela tabela. Sem INSS, FGTS, 13º nem desconto de VT; auxílio-transporte à parte."""
    ano, mes = competencia.ano, competencia.mes
    tab = tabelas_do_ano(ano)
    dias = c.dias_trabalhados(ano, mes, f.data_admissao, f.data_desligamento)
    if dias == 0:
        return None
    d = Demonstrativo("folha", f, competencia.data_pagamento, dias=dias)
    if "bolsa_estagio" not in rub:
        d.avisos.append("Rubrica da bolsa de estágio (1095) inativa ou ausente: bolsa não calculada.")
        return d
    bolsa = d.add(rub["bolsa_estagio"], dias, f.salario * dias / 30)
    if f.vale_transporte > 0:
        if "aux_transporte" in rub:
            d.add(rub["aux_transporte"], dias, f.vale_transporte * dias / 30)
        else:
            d.avisos.append("Rubrica do auxílio-transporte (1096) inativa ou ausente: auxílio não calculado.")
    deps = f.dependentes.filter(dependente_irrf=True).count()
    irrf = c.calcular_irrf(bolsa, c.ZERO, deps, tab)
    d.add(rub["irrf"], irrf.aliquota, irrf.valor)
    _descontos_livres(d, lancamentos, "estágio")
    if f.data_admissao <= date(ano - 1, mes, min(f.data_admissao.day, 28)):
        d.avisos.append("Estágio com 1 ano ou mais: confira o recesso remunerado (lance à mão).")
    d.memoria = {"bolsa": str(bolsa), "irrf": {"base": str(irrf.base), "valor": str(irrf.valor), "dependentes": deps}}
    d.resumo = {
        "base_inss": c.ZERO, "valor_inss": c.ZERO, "base_irrf": irrf.base, "valor_irrf": irrf.valor,
        "reducao_irrf": irrf.reducao_lei_15270, "dependentes_irrf": deps, "base_fgts": c.ZERO,
        "valor_fgts": c.ZERO, "salario_familia": c.ZERO,
    }
    return d


def _pro_labore(f: Funcionario, competencia: Competencia, rub, lancamentos) -> Demonstrativo | None:
    """Recibo de pró-labore: INSS de 11% até o teto e IRRF da tabela progressiva. Sem FGTS, VT nem 13º."""
    ano, mes = competencia.ano, competencia.mes
    tab = tabelas_do_ano(ano)
    dias = c.dias_trabalhados(ano, mes, f.data_admissao, f.data_desligamento)
    if dias == 0:
        return None
    d = Demonstrativo("folha", f, competencia.data_pagamento, dias=dias)
    if "pro_labore" not in rub:
        d.avisos.append("Rubrica de pró-labore (1090) inativa ou ausente: pró-labore não calculado.")
        return d
    valor = d.add(rub["pro_labore"], dias, f.salario * dias / 30)
    base_inss = min(valor, tab.teto_inss)
    inss = d.add(rub["inss"], ALIQUOTA_INSS_SOCIO, base_inss * ALIQUOTA_INSS_SOCIO / 100)
    deps = f.dependentes.filter(dependente_irrf=True).count()
    irrf = c.calcular_irrf(valor, inss, deps, tab)
    d.add(rub["irrf"], irrf.aliquota, irrf.valor)
    _descontos_livres(d, lancamentos, "pró-labore")
    d.memoria = {"pro_labore": str(valor), "inss": {"base": str(base_inss), "aliquota": "11", "valor": str(inss)},
                 "irrf": {"base": str(irrf.base), "valor": str(irrf.valor), "dependentes": deps}}
    d.resumo = {
        "base_inss": base_inss, "valor_inss": inss, "base_irrf": irrf.base, "valor_irrf": irrf.valor,
        "reducao_irrf": irrf.reducao_lei_15270, "dependentes_irrf": deps, "base_fgts": c.ZERO,
        "valor_fgts": c.ZERO, "salario_familia": c.ZERO,
    }
    return d


def dias_afastado(funcionario: Funcionario, ano: int, mes: int) -> dict[str, int]:
    """Dias do mês pagos pelo INSS: doença e acidente a partir do 16º dia; maternidade desde o 1º.

    ``acidente`` repete os dias de acidente do trabalho, em que o FGTS continua devido.
    """
    ultimo = calendar.monthrange(ano, mes)[1]
    ini_mes, fim_mes = date(ano, mes, 1), date(ano, mes, ultimo)
    saida = {"inss": 0, "maternidade": 0, "acidente": 0}
    for a in funcionario.afastamentos.all():
        ini = a.inicio + timedelta(days=15) if a.motivo in ("01", "03") else a.inicio
        a0, a1 = max(ini, ini_mes), min(a.ultimo_dia or fim_mes, fim_mes)
        if a1 < a0:
            continue
        # Mês comercial: o último dia do mês conta como dia 30 (como em dias_trabalhados).
        n = max(0, (30 if a1 == fim_mes else min(a1.day, 30)) - min(a0.day, 30) + 1)
        saida["maternidade" if a.motivo == "17" else "inss"] += n
        if a.motivo == "01":
            saida["acidente"] += n
    return saida


def _gravar(competencia: Competencia, d: Demonstrativo) -> Holerite:
    proventos = sum((i.valor for i in d.itens if i.rubrica.tipo == 1), c.ZERO)
    descontos = sum((i.valor for i in d.itens if i.rubrica.tipo == 2), c.ZERO)
    d.memoria["avisos"] = d.avisos
    hol = Holerite.objects.create(
        competencia=competencia, funcionario=d.funcionario, tipo=d.tipo, ferias=d.ferias,
        data_pagamento=d.data_pagamento, dias_trabalhados=d.dias, salario_contratual=d.funcionario.salario,
        total_proventos=proventos, total_descontos=descontos, liquido=proventos - descontos,
        memoria=d.memoria, **d.resumo,
    )
    ItemHolerite.objects.bulk_create(
        [ItemHolerite(holerite=hol, rubrica=i.rubrica, referencia=i.referencia, valor=i.valor) for i in d.itens]
    )
    return hol


def ferias_que_tocam(funcionario_ids, competencia: Competencia):
    """Férias calculadas com gozo ou pagamento dentro do mês da competência."""
    qs = Ferias.objects.filter(funcionario_id__in=funcionario_ids, status="calculada")
    return [
        fe for fe in qs
        if fe.dias_no_mes(competencia.ano, competencia.mes)
        or (fe.data_pagamento.year, fe.data_pagamento.month) == (competencia.ano, competencia.mes)
    ]


@transaction.atomic
def calcular_competencia(competencia: Competencia) -> list[str]:
    if not competencia.editavel:
        raise ErroCalculo("Competência fechada não pode ser recalculada.")
    empresa = competencia.empresa
    rub = rubricas_por_papel(empresa)
    opcionais = {"he50", "he100", "ad_noturno", "faltas", "dsr_faltas", "pensao", "pro_labore", "sal_maternidade",
                 "bolsa_estagio", "aux_transporte"}
    faltando = {p for p, _ in Rubrica.PAPEL if p} - set(rub) - opcionais
    if faltando:
        raise ErroCalculo(f"Rubricas obrigatórias inativas ou ausentes: {', '.join(sorted(faltando))}.")

    competencia.holerites.all().delete()
    avisos: list[str] = []
    from .models import Rescisao

    # Quem foi desligado no mês recebe o saldo de salário na rescisão (S-2299), não na folha.
    rescindidos = set(Rescisao.objects.filter(
        funcionario__empresa=empresa, data_desligamento__gte=competencia.inicio,
        data_desligamento__lte=competencia.fim,
    ).exclude(status="cancelada").values_list("funcionario_id", flat=True)) if not competencia.decimo_terceiro else set()
    funcionarios = [
        f for f in Funcionario.objects.filter(empresa=empresa).prefetch_related("dependentes")
        if f.ativo_na_competencia(competencia.ano, competencia.mes) and f.pk not in rescindidos
    ]

    fora = [f for f in funcionarios if f.fora_da_clt]
    funcionarios = [f for f in funcionarios if not f.fora_da_clt]
    for s in fora:
        ligado, calculo, nome, de_que = ((settings.FOLHA_PRO_LABORE, _pro_labore, "sócio", "do pró-labore") if s.socio
                                 else (settings.FOLHA_ESTAGIARIO, _bolsa_estagio, "estagiário", "da bolsa"))
        if not ligado:
            avisos.append(f"{s.nome}: {nome} fora da folha (cálculo {de_que} desligado).")
        elif not competencia.decimo_terceiro:
            meus = list(competencia.lancamentos.filter(funcionario=s).select_related("rubrica"))
            if d := calculo(s, competencia, rub, meus):
                _gravar(competencia, d)
                avisos += [f"{s.nome}: {a}" for a in d.avisos]

    def _sem_pensao(func, onde):
        if any(dep.pensao_percentual > 0 for dep in func.dependentes.all()):
            avisos.append(f"{func.nome}: pensão alimentícia não é calculada sobre {onde}; lance à mão se a "
                          "sentença mandar.")

    if competencia.decimo_terceiro:
        for func in funcionarios:
            _sem_pensao(func, "o 13º")
            if afastado_entre(func, date(competencia.ano, 1, 1), competencia.fim):
                avisos.append(f"{func.nome}: teve afastamento no ano; confira os avos do 13º.")
            if d := _decimo_terceiro(func, competencia, rub):
                _gravar(competencia, d)
                avisos += [f"{func.nome}: {a}" for a in d.avisos]
    else:
        lancs_por_func: dict[int, list[Lancamento]] = {}
        for lanc in competencia.lancamentos.select_related("rubrica"):
            lancs_por_func.setdefault(lanc.funcionario_id, []).append(lanc)
        ferias = ferias_que_tocam([f.pk for f in funcionarios], competencia)
        for func in funcionarios:
            minhas = [fe for fe in ferias if fe.funcionario_id == func.pk]
            base_inss_ferias = inss_retido = c.ZERO
            for fe in minhas:
                if (fe.data_pagamento.year, fe.data_pagamento.month) == (competencia.ano, competencia.mes):
                    recibo = _recibo_ferias(fe, competencia, rub)
                    _sem_pensao(func, "o recibo de férias")
                    if afastado_entre(func, fe.aquisitivo_inicio, fe.aquisitivo_fim):
                        avisos.append(f"{func.nome}: teve afastamento no período aquisitivo; confira o direito e os "
                                      "dias de férias.")
                    base_inss_ferias += recibo.soma(lambda r: r.inc_cp == "11")
                    inss_retido += -recibo.soma(lambda r: r.papel == "inss_ferias")
                    _gravar(competencia, recibo)
            gozo_no_mes = [fe for fe in minhas if fe.dias_no_mes(competencia.ano, competencia.mes)]
            d = _folha_mensal(func, competencia, lancs_por_func.get(func.pk, []), rub, gozo_no_mes,
                              base_inss_ferias, inss_retido)
            if d is not None:
                hol = _gravar(competencia, d)
                if hol.liquido < 0:
                    avisos.append(f"{func.nome}: líquido negativo.")
                avisos += [f"{func.nome}: {a}" for a in d.avisos]
            if competencia.data_adiantamento_13 and afastado_entre(func, date(competencia.ano, 1, 1), competencia.fim):
                avisos.append(f"{func.nome}: teve afastamento no ano; confira o adiantamento do 13º.")
            if competencia.data_adiantamento_13 and (ad := _adiantamento_13(func, competencia, rub)):
                _gravar(competencia, ad)

    competencia.status = "calculada"
    competencia.calculada_em = timezone.now()
    competencia.save(update_fields=["status", "calculada_em"])
    return avisos


# ---------------------------------------------------------------------------
# Resumo de encargos (prévia DCTFWeb / FGTS)
# ---------------------------------------------------------------------------
@dataclass
class ResumoEncargos:
    funcionarios: int
    total_proventos: Decimal
    total_descontos: Decimal
    total_liquido: Decimal
    base_inss: Decimal
    inss_segurados: Decimal
    cpp_patronal: Decimal
    rat: Decimal
    terceiros: Decimal
    salario_familia: Decimal
    irrf: Decimal
    base_fgts: Decimal
    fgts: Decimal
    salario_maternidade: Decimal = Decimal("0")
    rpa_valor: Decimal = Decimal("0")
    rpa_inss: Decimal = Decimal("0")
    rpa_cpp: Decimal = Decimal("0")
    rpa_irrf: Decimal = Decimal("0")

    @property
    def previdencia_a_recolher(self) -> Decimal:
        """Estimativa da DCTFWeb: segurados + patronal + RAT + terceiros - salário-família - salário-maternidade."""
        return (self.inss_segurados + self.cpp_patronal + self.rat + self.terceiros - self.salario_familia
                - self.salario_maternidade + self.rpa_inss + self.rpa_cpp)

    @property
    def darf_estimado(self) -> Decimal:
        return self.previdencia_a_recolher + self.irrf + self.rpa_irrf

    @property
    def custo_total_empresa(self) -> Decimal:
        return self.total_proventos + self.cpp_patronal + self.rat + self.terceiros + self.fgts


def resumo_encargos(competencia: Competencia) -> ResumoEncargos:
    empresa = competencia.empresa
    hs = list(competencia.holerites.select_related("funcionario"))
    soma = lambda attr: sum((getattr(h, attr) for h in hs), c.ZERO)  # noqa: E731
    base_inss = soma("base_inss")
    # Pró-labore: cota patronal de 20%, sem RAT e sem terceiros (só empregados).
    base_empregados = base_inss - sum((h.base_inss for h in hs if h.funcionario.socio), c.ZERO)
    tab = tabelas_do_ano(competencia.ano)
    aliq_cpp = tab.cpp_patronal if empresa.recolhe_cpp_patronal else tab.cpp_mei if empresa.class_trib == "04" else c.ZERO
    cpp = c.r2(base_inss * aliq_cpp / 100)
    rat = c.r2(base_empregados * empresa.aliq_rat_ajustada / 100) if empresa.recolhe_cpp_patronal else c.ZERO
    terceiros = c.ZERO if empresa.optante_simples else c.r2(base_empregados * empresa.aliq_terceiros / 100)
    rpa = (competencia.autonomos.aggregate(v=Sum("valor"), i=Sum("inss"), r=Sum("irrf"))
           if settings.FOLHA_RPA else {})
    rpa_valor = rpa.get("v") or c.ZERO
    # Autônomo: 20% patronal fora do Simples e no Anexo IV; nos demais anexos a CPP está no DAS.
    rpa_cpp = c.r2(rpa_valor * tab.cpp_patronal / 100) if empresa.recolhe_cpp_patronal else c.ZERO
    return ResumoEncargos(
        rpa_valor=rpa_valor, rpa_inss=rpa.get("i") or c.ZERO, rpa_irrf=rpa.get("r") or c.ZERO, rpa_cpp=rpa_cpp,
        funcionarios=len({h.funcionario_id for h in hs}),
        total_proventos=soma("total_proventos"),
        total_descontos=soma("total_descontos"),
        total_liquido=soma("liquido"),
        base_inss=base_inss,
        inss_segurados=soma("valor_inss"),
        cpp_patronal=cpp,
        rat=rat,
        terceiros=terceiros,
        salario_familia=soma("salario_familia"),
        irrf=soma("valor_irrf"),
        base_fgts=soma("base_fgts"),
        fgts=soma("valor_fgts"),
        salario_maternidade=ItemHolerite.objects.filter(
            holerite__competencia=competencia, rubrica__papel="sal_maternidade").aggregate(t=Sum("valor"))["t"]
        or c.ZERO,
    )
