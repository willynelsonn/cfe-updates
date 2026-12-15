from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.views.generic import RedirectView

from . import dois_fatores
from .seguranca import LoginView, PedirSenhaView
from .views import AlterarSenhaView, dashboard, salvar_preferencias

urlpatterns = [
    path("", dashboard, name="dashboard"),
    path("entrar/", LoginView.as_view(), name="login"),
    path("entrar/codigo/", dois_fatores.entrar_codigo, name="login_codigo"),
    path("conta/codigo/", dois_fatores.configurar, name="conta_codigo"),
    path("sair/", auth_views.LogoutView.as_view(), name="logout"),
    path("conta/senha/", AlterarSenhaView.as_view(), name="alterar_senha"),
    path("senha/", PedirSenhaView.as_view(), name="password_reset"),
    path("senha/enviado/", auth_views.PasswordResetDoneView.as_view(template_name="portal/senha.html", extra_context={
        "titulo": "Confira seu e-mail",
        "texto": "Se houver uma conta com esse e-mail, o link chega em alguns minutos. Olhe também o spam."}),
        name="password_reset_done"),
    path("senha/nova/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="portal/senha.html", extra_context={"titulo": "Criar nova senha", "botao": "Salvar a senha",
        "texto": "Pelo menos 8 caracteres, sem ser só números nem parecida com o seu e-mail."}),
        name="password_reset_confirm"),
    path("senha/pronto/", auth_views.PasswordResetCompleteView.as_view(template_name="portal/senha.html", extra_context={
        "titulo": "Senha trocada", "texto": "Agora é só entrar com a senha nova."}), name="password_reset_complete"),
    path("conta/preferencias/", salvar_preferencias, name="salvar_preferencias"),
    path("empresas/", include("empresas.urls")),
    path("funcionarios/", include("pessoal.urls")),
    path("folha/", include("folha.urls")),
    path("esocial/", include("esocial.urls")),
    path("", include("portal.urls")),
    # O login do admin passa pela mesma tela com bloqueio de tentativas.
    path("admin/login/", RedirectView.as_view(url="/entrar/?next=/admin/", query_string=False)),
    path("admin/", admin.site.urls),
]
