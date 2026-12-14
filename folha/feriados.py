"""Feriados para os prazos e o DSR. Desligado (FOLHA_FERIADOS) até o dono conferir com cliente real.

Nacionais confirmados pelo dono em 14/12/2026: 1/1, 21/4, 1/5, 7/9, 12/10, 2/11, 15/11, 20/11 (Lei 14.759/2023,
a partir de 2024) e 25/12. Carnaval e Corpus Christi não entram. Sexta-feira da Paixão e os feriados da cidade o
escritório digita por empresa.
"""

import calendar
import re
from datetime import date

from django.conf import settings

NACIONAIS = [(1, 1), (21, 4), (1, 5), (7, 9), (12, 10), (2, 11), (15, 11), (25, 12)]
CONSCIENCIA_NEGRA_DESDE = 2024


def nacionais(ano: int) -> set[date]:
    dias = {date(ano, m, d) for d, m in NACIONAIS}
    if ano >= CONSCIENCIA_NEGRA_DESDE:
        dias.add(date(ano, 11, 20))
    return dias


def locais(texto: str, ano: int) -> tuple[set[date], list[str]]:
    """Uma data por linha: "dd/mm" vale todo ano; "dd/mm/aaaa" só naquele ano. Devolve as datas e as linhas com erro."""
    dias, erros = set(), []
    for linha in (texto or "").splitlines():
        item = linha.split("-")[0].split("(")[0].strip()  # aceita "08/04 - aniversário de Cuiabá"
        if not item:
            continue
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", item)
        try:
            if not m:
                raise ValueError
            d, mes, a = int(m[1]), int(m[2]), int(m[3]) if m[3] else ano
            dia = date(a, mes, d)
        except ValueError:
            erros.append(linha.strip())
            continue
        if dia.year == ano:
            dias.add(dia)
    return dias, erros


def feriados(ano: int, empresa=None) -> set[date]:
    """Feriados de ``ano`` e dos anos vizinhos (prazos que viram o ano). Vazio com a chave desligada."""
    if not settings.FOLHA_FERIADOS:
        return set()
    dias = set()
    for a in (ano - 1, ano, ano + 1):
        dias |= nacionais(a)
        if empresa is not None:
            dias |= locais(empresa.feriados_locais, a)[0]
    return dias


def em_dias_uteis(ano: int, mes: int, empresa=None) -> int:
    """Quantos feriados caem de segunda a sábado no mês (o número que vai para o DSR)."""
    ultimo = calendar.monthrange(ano, mes)[1]
    return sum(1 for d in feriados(ano, empresa) if (d.year, d.month) == (ano, mes) and d.day <= ultimo
               and d.weekday() != 6)
