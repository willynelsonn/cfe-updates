"""Tabela oficial da CBO 2002 (Ministério do Trabalho, layout do Novo CAGED) e busca pela função."""

import csv
import unicodedata
from functools import lru_cache
from pathlib import Path

ARQUIVO = Path(__file__).parent / "dados" / "cbo2002.csv"


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")


@lru_cache(maxsize=1)
def tabela() -> list[tuple[str, str, str]]:
    with ARQUIVO.open(encoding="utf-8") as f:
        return [(r["cbo"], r["ocupacao"], _sem_acento(r["ocupacao"])) for r in csv.DictReader(f, delimiter=";")]


def buscar(funcao: str, limite: int = 8) -> list[dict]:
    """Primeiro as ocupações com mais palavras digitadas (no começo de uma palavra do nome oficial)."""
    # "vendedora" acha "Vendedor": a tabela oficial traz os títulos no masculino
    termos = [t[:-1] if t.endswith("a") and len(t) > 5 else t
              for t in _sem_acento(funcao).replace(",", " ").split() if len(t) > 2]
    if not termos:
        return []
    achados = []
    for cbo, nome, chave in tabela():
        palavras = chave.replace(",", " ").split()
        acertos = sum(any(p.startswith(t) for p in palavras) for t in termos)
        if acertos:
            achados.append((-acertos, not chave.startswith(termos[0]), len(nome), cbo, nome))
    return [{"cbo": cbo, "ocupacao": nome} for *_, cbo, nome in sorted(achados)[:limite]]


def ocupacao(cbo: str) -> str:
    return next((nome for c, nome, _ in tabela() if c == cbo), "")
