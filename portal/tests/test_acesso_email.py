"""Entrar com o e-mail, recuperar a senha e não fingir que mandou e-mail."""

import os
import re
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from empresas.models import Convite

from .fabrica import duas_empresas

SENHA = "padaria-azul-47"
SEM_EMAIL = "django.core.mail.backends.dummy.EmailBackend"


class AcessoPorEmailTest(TestCase):
    def setUp(self):
        cache.clear()
        self.gestor = User.objects.create_user("gestor", "gestor@exemplo.com", SENHA, is_staff=True)

    def entrar(self, usuario, senha=SENHA):
        self.client.post(reverse("login"), {"username": usuario, "password": senha})
        return self.client.session.get("_auth_user_id")

    def test_gestor_entra_com_email_ou_usuario(self):
        self.assertEqual(self.entrar("Gestor@Exemplo.com"), str(self.gestor.pk))
        self.client.logout()
        self.assertEqual(self.entrar("gestor"), str(self.gestor.pk))

    def test_email_repetido_nao_escolhe_ninguem(self):
        User.objects.create_user("outro", "gestor@exemplo.com", SENHA)
        self.assertIsNone(self.entrar("gestor@exemplo.com"))

    def test_recuperar_senha(self):
        existe = self.client.post(reverse("password_reset"), {"email": "gestor@exemplo.com"})
        nao_existe = self.client.post(reverse("password_reset"), {"email": "ninguem@exemplo.com"})
        self.assertEqual((existe.status_code, existe.url), (nao_existe.status_code, nao_existe.url))
        [m] = mail.outbox
        link = re.search(r"http://testserver(\S+)", m.body).group(1)
        pagina = self.client.get(link, follow=True)
        nova = "queijo-verde-93"
        self.client.post(pagina.redirect_chain[-1][0], {"new_password1": nova, "new_password2": nova})
        self.assertEqual(self.entrar("gestor@exemplo.com", nova), str(self.gestor.pk))
        self.client.logout()
        self.assertContains(self.client.get(link, follow=True), "já foi usado ou venceu")

    def test_limite_de_pedidos(self):
        for _ in range(7):
            r = self.client.post(reverse("password_reset"), {"email": "gestor@exemplo.com"})
        self.assertEqual(len(mail.outbox), 5)
        self.assertContains(r, "Muitos pedidos")

    def test_cliente_logada_abre_a_tela_de_senha(self):
        self.client.force_login(User.objects.create_user("c@exemplo.com", "c@exemplo.com", SENHA))
        self.assertEqual(self.client.get(reverse("password_reset")).status_code, 200)

    def test_sem_servidor_de_email_nao_oferece(self):
        self.assertContains(self.client.get(reverse("login")), "Esqueci minha senha")
        with override_settings(EMAIL_BACKEND=SEM_EMAIL):
            self.assertNotContains(self.client.get(reverse("login")), "Esqueci minha senha")
            self.assertRedirects(self.client.get(reverse("password_reset")), reverse("login"))

    def test_comando_grava_o_email_sem_trocar_a_senha(self):
        User.objects.create_superuser("chefe", "", SENHA)
        env = {"DJANGO_SUPERUSER_USERNAME": "chefe", "DJANGO_SUPERUSER_PASSWORD": "outra-senha-qualquer",
               "DJANGO_SUPERUSER_EMAIL": "Chefe@Exemplo.com", "FOLHA_REDEFINIR_SENHA": ""}
        with mock.patch.dict(os.environ, env):
            call_command("garantir_superusuario", stdout=mock.Mock())
        chefe = User.objects.get(username="chefe")
        self.assertEqual(chefe.email, "chefe@exemplo.com")
        self.assertTrue(chefe.check_password(SENHA))

    @override_settings(EMAIL_BACKEND=SEM_EMAIL)
    def test_convite_nao_diz_que_mandou_sem_servidor(self):
        empresa, _ = duas_empresas()
        self.client.force_login(self.gestor)
        _, codigo = Convite.criar(empresa, self.gestor)
        r = self.client.post(f"/empresas/{empresa.pk}/convite/email/",
                             {"codigo": codigo, "email": "dona@exemplo.com"}, follow=True)
        self.assertContains(r, "não está configurado")
        self.assertNotContains(r, "Convite mandado")
        self.assertEqual(mail.outbox, [])
        self.assertNotContains(self.client.post(f"/empresas/{empresa.pk}/convidar/"), "/convite/email/")

    def test_comando_nao_repete_email_de_outra_conta(self):
        User.objects.create_superuser("chefe", "", SENHA)
        env = {"DJANGO_SUPERUSER_USERNAME": "chefe", "DJANGO_SUPERUSER_PASSWORD": SENHA,
               "DJANGO_SUPERUSER_EMAIL": "gestor@exemplo.com", "FOLHA_REDEFINIR_SENHA": ""}
        with mock.patch.dict(os.environ, env):
            call_command("garantir_superusuario", stdout=mock.Mock())
        self.assertEqual(User.objects.get(username="chefe").email, "")

    def test_telas_de_senha_em_portugues(self):
        self.client.post(reverse("password_reset"), {"email": "gestor@exemplo.com"})
        link = re.search(r"http://testserver(\S+)", mail.outbox[0].body).group(1)
        pagina = self.client.get(link, follow=True)
        r = self.client.post(pagina.redirect_chain[-1][0], {"new_password1": "12345678", "new_password2": "12345678"})
        self.assertContains(r, "Esta senha é muito comum")
