"""Código do celular no login do escritório (TOTP). Desligado por padrão."""

import time

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings

from config.dois_fatores import codigo, confere
from empresas.cripto import cifrar
from empresas.models import SegundaEtapa

SEGREDO = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890" da RFC 6238


def agora():
    return codigo(SEGREDO, int(time.time() // 30))


class TotpTests(TestCase):
    def test_vetor_da_rfc_6238(self):
        self.assertEqual(codigo(SEGREDO, 59 // 30), "287082")
        self.assertTrue(confere(SEGREDO, "287 082", agora=59))
        self.assertFalse(confere(SEGREDO, "287083", agora=59))
        self.assertFalse(confere(SEGREDO, "287082", agora=59 + 120))


class LoginComCodigoTests(TestCase):
    def setUp(self):
        cache.clear()
        self.gestor = User.objects.create_user("gestor-teste", password="senha-forte-123", is_staff=True)

    def entrar(self, usuario="gestor-teste", senha="senha-forte-123"):
        return self.client.post("/entrar/", {"username": usuario, "password": senha})

    def ligar_celular(self):
        SegundaEtapa.objects.create(usuario=self.gestor, segredo_cifrado=cifrar(SEGREDO))

    def test_desligado_entra_so_com_senha(self):
        self.ligar_celular()
        self.assertRedirects(self.entrar(), "/empresas/", fetch_redirect_response=False)
        self.assertIn("_auth_user_id", self.client.session)

    @override_settings(FOLHA_DOIS_FATORES=True)
    def test_ligado_pede_o_codigo_antes_de_abrir_a_sessao(self):
        self.ligar_celular()
        self.assertRedirects(self.entrar(), "/entrar/codigo/", fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        r = self.client.post("/entrar/codigo/", {"codigo": "000000" if agora() != "000000" else "111111"})
        self.assertContains(r, "Código errado")
        self.assertNotIn("_auth_user_id", self.client.session)
        r = self.client.post("/entrar/codigo/", {"codigo": agora()})
        self.assertRedirects(r, "/empresas/", fetch_redirect_response=False)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.gestor.pk))

    @override_settings(FOLHA_DOIS_FATORES=True)
    def test_codigo_sem_senha_antes_volta_para_entrar(self):
        self.assertRedirects(self.client.post("/entrar/codigo/", {"codigo": "123456"}), "/entrar/",
                             fetch_redirect_response=False)

    @override_settings(FOLHA_DOIS_FATORES=True)
    def test_cinco_codigos_errados_pedem_a_senha_de_novo(self):
        self.ligar_celular()
        self.entrar()
        errado = "000000" if agora() != "000000" else "111111"
        for _ in range(4):
            self.client.post("/entrar/codigo/", {"codigo": errado})
        self.assertRedirects(self.client.post("/entrar/codigo/", {"codigo": errado}), "/entrar/",
                             fetch_redirect_response=False)
        self.assertRedirects(self.client.post("/entrar/codigo/", {"codigo": agora()}), "/entrar/",
                             fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(FOLHA_DOIS_FATORES=True)
    def test_escritorio_sem_celular_cadastra_ao_entrar(self):
        self.assertRedirects(self.entrar(), "/conta/codigo/", fetch_redirect_response=False)
        r = self.client.get("/conta/codigo/")
        self.assertContains(r, "Chave:")
        segredo = self.client.session["dois_fatores_novo"]
        r = self.client.post("/conta/codigo/", {"codigo": codigo(segredo, int(time.time() // 30))})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(SegundaEtapa.objects.get(usuario=self.gestor).segredo, segredo)

    @override_settings(FOLHA_DOIS_FATORES=True)
    def test_cliente_nao_usa_codigo(self):
        User.objects.create_user("cliente-teste", password="senha-forte-123")
        r = self.entrar("cliente-teste")
        self.assertEqual(r.status_code, 302)
        self.assertNotEqual(r.url, "/entrar/codigo/")
        self.assertIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get("/conta/codigo/").status_code, 404)
