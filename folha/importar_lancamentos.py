"""Importa os lançamentos do mês (horas extras, faltas, comissões...) de uma planilha, com prévia.

Colunas: CPF ou Matrícula, Rubrica (código ou nome), Quantidade, Valor, Observação.
Cada linha passa pelo mesmo LancamentoForm da tela; nada é gravado enquanto houver erro.
"""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction

from empresas.validators import so_digitos
from pessoal.models import Funcionario
from pessoal.planilha import MAX_LINHAS, ErroPlanilha, _chave, _ler, _texto

from .forms import LancamentoForm

COLUNAS = {"cpf": "cpf", "matricula": "matricula", "rubrica": "rubrica", "quantidade": "quantidade",
           "horas": "quantidade", "dias": "quantidade", "valor": "valor", "observacao": "observacao"}


@dataclass
class Linha:
    numero: int
    funcionario: str = ""
    rubrica: str = ""
    quantidade: Decimal | None = None
    valor: Decimal | None = None
    acao: str = "incluir"  # incluir | ja_existe
    erros: list = field(default_factory=list)
    form: LancamentoForm | None = None


def _decimal(v):
    if v is None or _texto(v) == "":
        return None
    if isinstance(v, (int, float)):
        return round(Decimal(str(v)), 2)
    t = _texto(v).replace("R$", "").strip()
    t = t.replace(".", "").replace(",", ".") if "," in t else t
    try:
        return Decimal(t)
    except InvalidOperation:
        raise ValueError(f"“{_texto(v)}” não é número.") from None


def analisar(conteudo: bytes, nome_arquivo: str, comp) -> list[Linha]:
    linhas = [r for r in _ler(conteudo, nome_arquivo) if any(_texto(v) for v in r)]
    if len(linhas) < 2:
        raise ErroPlanilha("A planilha está vazia: precisa do cabeçalho e de ao menos um lançamento.")
    if len(linhas) > MAX_LINHAS + 1:
        raise ErroPlanilha(f"São no máximo {MAX_LINHAS} lançamentos por arquivo.")
    colunas = [COLUNAS.get(_chave(c)) for c in linhas[0]]
    if "rubrica" not in colunas or not {"cpf", "matricula"} & set(colunas):
        raise ErroPlanilha("A planilha precisa das colunas “CPF” (ou “Matrícula”) e “Rubrica”.")

    form_base = LancamentoForm(competencia=comp)
    rubricas = form_base.fields["rubrica"].queryset
    por_rubrica = {**{_chave(r.descricao): r for r in rubricas}, **{_chave(r.codigo): r for r in rubricas}}
    funcs = Funcionario.objects.filter(empresa=comp.empresa)
    por_cpf = {so_digitos(f.cpf): f for f in funcs}
    por_matricula = {_chave(f.matricula).lstrip("0"): f for f in funcs if f.matricula}
    ja_lancados = set(comp.lancamentos.values_list("funcionario_id", "rubrica_id"))
    vistos, resultado = {}, []
    for numero, valores in enumerate(linhas[1:], start=2):
        c = {col: v for col, v in zip(colunas, valores) if col}
        linha = Linha(numero)
        resultado.append(linha)
        ident = _texto(c.get("cpf")) or _texto(c.get("matricula"))
        func = por_cpf.get(so_digitos(ident).zfill(11)) or por_matricula.get(_chave(ident).lstrip("0"))
        rub = por_rubrica.get(_chave(c.get("rubrica")))
        linha.funcionario = func.nome if func else ident
        linha.rubrica = str(rub) if rub else _texto(c.get("rubrica"))
        if not ident:
            func = None
            linha.erros.append("Informe o CPF ou a matrícula.")
        elif not func:
            linha.erros.append(f"Funcionário “{ident}” não encontrado nesta empresa.")
        if not rub:
            linha.erros.append(f"Rubrica “{_texto(c.get('rubrica'))}” não existe ou é calculada sozinha.")
        try:
            linha.quantidade, linha.valor = _decimal(c.get("quantidade")), _decimal(c.get("valor"))
        except ValueError as exc:
            linha.erros.append(str(exc))
        if linha.erros:
            continue
        chave = (func.pk, rub.pk)
        if chave in vistos:
            linha.erros.append(f"Repete a linha {vistos[chave]} (mesmo funcionário e rubrica): some numa linha só.")
            continue
        vistos[chave] = numero
        if chave in ja_lancados:
            linha.acao = "ja_existe"
            continue
        linha.form = LancamentoForm({
            "funcionario": func.pk, "rubrica": rub.pk, "quantidade": linha.quantidade or "",
            "valor": "" if linha.valor is None else linha.valor, "observacao": _texto(c.get("observacao"))[:200],
        }, competencia=comp)
        if not linha.form.is_valid():
            linha.erros += [e for erros in linha.form.errors.values() for e in erros]
    return resultado


@transaction.atomic
def gravar(linhas: list[Linha], comp) -> int:
    novas = [l for l in linhas if l.acao == "incluir" and l.form]
    for l in novas:
        l.form.instance.competencia = comp
        l.form.save()
    if novas:
        comp.status = "aberta"
        comp.save(update_fields=["status"])
    return len(novas)
