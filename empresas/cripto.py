"""Criptografia simétrica para guardar o certificado digital (arquivo e senha) no banco ou no disco."""

import base64
import hashlib

from cryptography.fernet import Fernet
from django.conf import settings


def _fernet() -> Fernet:
    chave = hashlib.sha256(("folhaweb-cert:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(chave))


def cifrar(texto: str) -> str:
    return _fernet().encrypt(texto.encode()).decode() if texto else ""


def decifrar(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode() if token else ""


def cifrar_bytes(dados: bytes) -> bytes:
    return _fernet().encrypt(dados)


def decifrar_bytes(dados: bytes) -> bytes:
    """Arquivo guardado antes da cifra (o .pfx começa com 0x30) volta como está."""
    return _fernet().decrypt(dados) if dados.startswith(b"gAAAAA") else dados
