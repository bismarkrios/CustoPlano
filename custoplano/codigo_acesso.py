"""Código de acesso de 6 dígitos (TOTP, RFC 6238), o mesmo do Microsoft Authenticator e do Google Authenticator.

Obrigatório para a equipe Custo Plano e opcional para o cliente. O segredo de cada pessoa fica cifrado no banco
(chave derivada de CP_SECRET) e os códigos de recuperação ficam só como hash.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
import urllib.parse

from cryptography.fernet import Fernet, InvalidToken

PASSO_S = 30
EMISSOR = "Custo Plano"
_ALFABETO = "abcdefghjkmnpqrstuvwxyz23456789"  # sem 0/o, 1/l/i, para ler e digitar sem erro


def novo_segredo() -> str:
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def _codigo(segredo: str, passo: int) -> str:
    chave = base64.b32decode(segredo + "=" * (-len(segredo) % 8))
    h = hmac.new(chave, struct.pack(">Q", passo), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def so_digitos(codigo) -> str:
    return "".join(c for c in str(codigo or "") if c.isdigit())


def conferir(segredo: str, codigo, ultimo_passo: int = 0, agora: float | None = None) -> int | None:
    """Devolve o passo de 30 s do código certo (aceita o anterior e o seguinte, por relógio atrasado) ou None.
    Um código já usado (passo <= ultimo_passo) não vale de novo."""
    codigo = so_digitos(codigo)
    if len(codigo) != 6:
        return None
    atual = int((time.time() if agora is None else agora) // PASSO_S)
    for p in (atual, atual - 1, atual + 1):
        if p > ultimo_passo and hmac.compare_digest(_codigo(segredo, p), codigo):
            return p
    return None


def endereco(segredo: str, email: str) -> str:
    rotulo = urllib.parse.quote(f"{EMISSOR}:{email}")
    return f"otpauth://totp/{rotulo}?secret={segredo}&issuer={urllib.parse.quote(EMISSOR)}&digits=6&period={PASSO_S}"


def qr(texto: str) -> str | None:
    """QR code como imagem (data URI em SVG). Sem a biblioteca segno, a tela mostra só a chave para digitar."""
    try:
        import segno
    except ImportError:
        return None
    return segno.make(texto, error="m").svg_data_uri(scale=5, dark="#002455", light="#ffffff")


def chave_legivel(segredo: str) -> str:
    return " ".join(segredo[i:i + 4] for i in range(0, len(segredo), 4))


def codigos_recuperacao(n: int = 8) -> list[str]:
    return [f"{''.join(secrets.choice(_ALFABETO) for _ in range(4))}-{''.join(secrets.choice(_ALFABETO) for _ in range(4))}"
            for _ in range(n)]


def hash_recuperacao(codigo: str) -> str:
    limpo = "".join(c for c in str(codigo or "").lower() if c.isalnum())
    return hashlib.sha256(("cp-rec|" + limpo).encode()).hexdigest()


def parece_recuperacao(codigo: str) -> bool:
    limpo = "".join(c for c in str(codigo or "").lower() if c.isalnum())
    return len(limpo) == 8 and not limpo.isdigit()


def _fernet(segredo_app: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("cp-codigo|" + segredo_app).encode()).digest()))


def cifrar(segredo: str, segredo_app: str) -> str:
    return _fernet(segredo_app).encrypt(segredo.encode()).decode()


def decifrar(cifrado: str, segredo_app: str) -> str | None:
    try:
        return _fernet(segredo_app).decrypt(cifrado.encode()).decode()
    except (InvalidToken, ValueError, AttributeError):
        return None
