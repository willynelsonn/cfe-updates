from django.contrib import messages
from django.http import HttpResponseForbidden
from django.shortcuts import redirect

from .acesso import ROTAS_DA_CLIENTE, cliente_pode, eh_escritorio, empresas_do_usuario, usa_sistema
from .models import Empresa


class EmpresaAtivaMiddleware:
    """Disponibiliza ``request.empresa`` com a empresa selecionada na sessão."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.empresa = None
        user = getattr(request, "user", None)
        if user and user.is_authenticated:
            # Escritório escolhe entre as ativas; a dona, só entre as dela (nunca "a primeira do sistema").
            permitidas = Empresa.objects.filter(ativa=True) if eh_escritorio(user) else empresas_do_usuario(user)
            empresa_id = request.session.get("empresa_id")
            empresa = permitidas.filter(pk=empresa_id).first() if empresa_id else None
            if empresa is None:
                empresa = permitidas.first()
                if empresa:
                    request.session["empresa_id"] = empresa.pk
            request.empresa = empresa
        return self.get_response(request)


class PortalMiddleware:
    """Bloqueio por padrão: quem não é do escritório abre o portal e, se liberado, parte do sistema."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = getattr(request, "user", None)
        if not (user and user.is_authenticated) or eh_escritorio(user) or request.path.startswith(ROTAS_DA_CLIENTE):
            return None
        if cliente_pode(request, request.resolver_match.view_name):
            return None
        if request.method not in ("GET", "HEAD"):
            return HttpResponseForbidden("Esta área é do escritório.")
        if usa_sistema(request.empresa):
            messages.info(request, "Essa parte fica com o escritório.")
            return redirect("dashboard")
        return redirect("/cliente/")
