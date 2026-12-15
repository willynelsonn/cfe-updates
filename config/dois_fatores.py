"""Segunda etapa no login do escritório: código de 6 números do aplicativo autenticador (TOTP, RFC 6238).

Só vale com FOLHA_DOIS_FATORES ligado. Feito com a biblioteca padrão (hmac), sem dependência nova.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse

from empresas.cripto import cifrar
from empresas.models import SegundaEtapa

TENTATIVAS = 5


def novo_segredo() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def codigo(segredo: str, passo: int) -> str:
    h = hmac.new(base64.b32decode(segredo), struct.pack(">Q", passo), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def confere(segredo: str, digitado: str, agora: float | None = None) -> bool:
    # shortcut: aceita o mesmo código de novo dentro dos 90 s; guardar o último passo usado se precisar barrar repetição.
    digitado = "".join(c for c in (digitado or "") if c.isdigit())
    passo = int((time.time() if agora is None else agora) // 30)
    return len(digitado) == 6 and any(hmac.compare_digest(codigo(segredo, passo + d), digitado) for d in (-1, 0, 1))


def ligado_para(user) -> bool:
    return settings.FOLHA_DOIS_FATORES and user.is_staff


class CodigoForm(forms.Form):
    codigo = forms.CharField(label="Código de 6 números do aplicativo", max_length=7,
                             widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code",
                                                           "autofocus": True}))


def entrar_codigo(request):
    """Depois da senha certa: pede o código antes de abrir a sessão."""
    pendente = request.session.get("dois_fatores")
    if not pendente:
        return redirect("login")
    form = CodigoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        usuario = get_user_model().objects.filter(pk=pendente["usuario"], is_active=True).first()
        etapa = SegundaEtapa.objects.filter(usuario=usuario).first()
        chave = f"login-codigo:{pendente['usuario']}"
        if etapa and confere(etapa.segredo, form.cleaned_data["codigo"]):
            cache.delete(chave)
            del request.session["dois_fatores"]
            login(request, usuario, backend="django.contrib.auth.backends.ModelBackend")
            return redirect(pendente["destino"])
        erros = cache.get(chave, 0) + 1
        cache.set(chave, erros, settings.LOGIN_BLOQUEIO_MINUTOS * 60)
        if erros >= TENTATIVAS:
            del request.session["dois_fatores"]
            messages.error(request, "Muitos códigos errados. Entre de novo com a senha.")
            return redirect("login")
        form.add_error("codigo", "Código errado. Confira o horário do celular e digite o código que aparece agora.")
    return render(request, "portal/senha.html", {
        "form": form, "titulo": "Código do celular", "botao": "Entrar",
        "texto": "Abra o aplicativo autenticador no celular e digite o código de 6 números da FolhaWeb."})


@login_required
def configurar(request):
    """Liga ou desliga o código do celular da própria conta (só escritório)."""
    if not request.user.is_staff:
        raise Http404
    etapa = SegundaEtapa.objects.filter(usuario=request.user).first()
    form = CodigoForm(request.POST or None)
    if etapa:
        if request.method == "POST" and form.is_valid():
            if confere(etapa.segredo, form.cleaned_data["codigo"]):
                etapa.delete()
                messages.success(request, "Código do celular desligado para a sua conta.")
                return redirect("dashboard")
            form.add_error("codigo", "Código errado.")
        return render(request, "form.html", {"form": form, "titulo": "Código do celular", "botao": "Desligar",
                                             "explicacao": "Está ligado. Para desligar, digite o código que aparece agora."})
    segredo = request.session.get("dois_fatores_novo") or novo_segredo()
    request.session["dois_fatores_novo"] = segredo
    if request.method == "POST" and form.is_valid():
        if confere(segredo, form.cleaned_data["codigo"]):
            SegundaEtapa.objects.create(usuario=request.user, segredo_cifrado=cifrar(segredo))
            del request.session["dois_fatores_novo"]
            messages.success(request, "Código do celular ligado. A partir de agora ele é pedido depois da senha.")
            return redirect("dashboard")
        form.add_error("codigo", "Código errado. Confira se digitou a chave inteira no aplicativo.")
    chave = " ".join(segredo[i:i + 4] for i in range(0, len(segredo), 4))
    return render(request, "form.html", {
        "form": form, "titulo": "Código do celular", "botao": "Ligar",
        "explicacao": "No aplicativo autenticador (Google Authenticator ou Microsoft Authenticator), toque em "
                      "adicionar, escolha digitar a chave e use o nome FolhaWeb. Depois digite aqui o código que aparecer.",
        "aviso": f"Chave: {chave}"})


def destino_depois_da_senha(view, user) -> str | None:
    """Para o LoginView: se o código vale para esta conta, guarda a espera e devolve a tela do código."""
    if not ligado_para(user):
        return None
    if not SegundaEtapa.objects.filter(usuario=user).exists():
        return None
    view.request.session["dois_fatores"] = {"usuario": user.pk,
                                            "destino": view.get_redirect_url() or reverse("empresas:lista")}
    return reverse("login_codigo")
