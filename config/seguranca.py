"""Entrada no site: bloqueio após tentativas erradas e recuperação de senha por e-mail."""

import logging

from django.urls import reverse
from django.conf import settings
from django.contrib.auth import views as auth_views
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme

PEDIDOS_DE_SENHA_POR_HORA = 5
logger = logging.getLogger(__name__)


def email_ligado() -> bool:
    """Sem servidor configurado o Django finge que mandou; as telas não podem oferecer e-mail."""
    return not settings.EMAIL_BACKEND.endswith("dummy.EmailBackend")


def destino_seguro(request, padrao: str) -> str:
    """O campo "next" só vale se apontar para este mesmo site."""
    destino = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(destino, {request.get_host()}, require_https=request.is_secure()):
        return destino
    return padrao


def ip_do_cliente(request) -> str:
    # Só atrás do Cloudflare Tunnel (conexão vinda de 127.0.0.1) o IP real vem da Cloudflare.
    # Na nuvem o Waitress já põe o IP do visitante no REMOTE_ADDR, e o CF-Connecting-IP seria forjável.
    remoto = (request.META.get("REMOTE_ADDR") or "?").strip()
    if remoto == "127.0.0.1":
        return (request.META.get("HTTP_CF_CONNECTING_IP") or remoto).strip()
    return remoto


def _chaves(request, usuario: str) -> list[str]:
    return [f"login-falhas:ip:{ip_do_cliente(request)}", f"login-falhas:usuario:{(usuario or '').lower()}"]


class LoginComBloqueioForm(AuthenticationForm):
    def clean_username(self):
        usuario = self.cleaned_data.get("username", "")
        if "@" not in usuario:
            return usuario
        # Vale o e-mail da conta (gestor e clientes), em qualquer caixa. E-mail repetido não escolhe ninguém.
        contas = list(User.objects.filter(email__iexact=usuario).values_list("username", flat=True)[:2])
        return contas[0] if len(contas) == 1 else usuario.lower()

    def clean(self):
        # Conta pelo usuário já resolvido (sem espaços, e-mail trocado pelo usuário): variações não ganham tentativas novas.
        usuario = (self.cleaned_data.get("username") or self.data.get("username", "")).strip()
        chaves = _chaves(self.request, usuario)
        limite = settings.LOGIN_TENTATIVAS_MAX
        if any(cache.get(c, 0) >= limite for c in chaves):
            logger.warning("Login bloqueado: usuário %r, IP %s", usuario[:150], ip_do_cliente(self.request))
            raise ValidationError(
                f"Muitas tentativas erradas. Aguarde {settings.LOGIN_BLOQUEIO_MINUTOS} minutos e tente de novo.",
                code="bloqueado",
            )
        try:
            return super().clean()
        except ValidationError:
            segundos = settings.LOGIN_BLOQUEIO_MINUTOS * 60
            logger.info("Login errado: usuário %r, IP %s", usuario[:150], ip_do_cliente(self.request))
            for c in chaves:
                cache.set(c, cache.get(c, 0) + 1, segundos)
            raise


class LoginView(auth_views.LoginView):
    template_name = "login.html"
    authentication_form = LoginComBloqueioForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        from .dois_fatores import destino_depois_da_senha

        cache.delete_many(_chaves(self.request, (form.cleaned_data.get("username") or "").strip()))
        if codigo := destino_depois_da_senha(self, form.get_user()):
            return redirect(codigo)  # a sessão só abre depois do código do celular
        return super().form_valid(form)

    def get_success_url(self):
        from .dois_fatores import ligado_para
        from empresas.models import SegundaEtapa

        # O escritório começa escolhendo a empresa, como no Domínio; um link com ?next= continua valendo.
        destino = self.get_redirect_url()
        if (self.request.method == "POST" and ligado_para(self.request.user)
                and not SegundaEtapa.objects.filter(usuario=self.request.user).exists()):
            return reverse("conta_codigo")  # com a chave ligada, quem é do escritório cadastra o celular primeiro
        if self.request.method == "POST" and self.request.user.is_staff and destino in ("", "/"):
            return reverse("empresas:lista")
        return destino or super().get_success_url()

    def get_context_data(self, **kwargs):
        return super().get_context_data(email_ligado=email_ligado(), **kwargs)


class PedirSenhaView(auth_views.PasswordResetView):
    """Manda o link para trocar a senha. A resposta é a mesma exista ou não a conta."""

    template_name = "portal/senha.html"
    email_template_name = "portal/senha_email.txt"
    subject_template_name = "portal/senha_assunto.txt"
    extra_context = {"titulo": "Esqueci minha senha", "botao": "Mandar o link",
                     "texto": "Digite o e-mail da sua conta. Mandamos um link para você criar outra senha."}

    def dispatch(self, request, *args, **kwargs):
        if not email_ligado():
            return redirect("login")
        return super().dispatch(request, *args, **kwargs)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["email"].label = "E-mail"
        return form

    def form_valid(self, form):
        chave = f"senha:ip:{ip_do_cliente(self.request)}"
        pedidos = cache.get(chave, 0) + 1
        cache.set(chave, pedidos, 3600)
        if pedidos > PEDIDOS_DE_SENHA_POR_HORA:
            form.add_error(None, "Muitos pedidos seguidos. Aguarde 1 hora e tente de novo.")
            return self.form_invalid(form)
        return super().form_valid(form)
