"""Página aberta "Quanto custa um funcionário?" e os contadores de visitas e cliques."""

import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from folha.tests.fabrica import empresa
from empresas.models import Acesso
from portal.models import Contador

URL = "/quanto-custa-um-funcionario/"


def total(evento):
    return sum(Contador.objects.filter(evento=evento).values_list("total", flat=True))


class CalculadoraTest(TestCase):
    def test_abre_sem_login_e_conta_a_visita(self):
        r = self.client.get(URL)
        self.client.get(URL)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Quanto custa <em>de verdade</em> um funcionário?")
        self.assertContains(r, "Regras de 2026")  # sem ponto de milhar no ano
        self.assertContains(r, 'min="1621"')
        self.assertEqual(total("visita"), 2)

    def test_tabelas_saem_da_conta_do_folhaweb(self):
        t = self.client.get(URL).context["tabelas"]
        self.assertEqual(t["aliq"], {"mei": 3.0, "simples": 0.0, "outros": 26.8})
        self.assertEqual(t["minimo"], 1621.0)
        self.assertIsNone(t["irrf"][-1][0])  # última faixa sem teto vira null no JSON
        json.dumps(t)

    @override_settings(FOLHA_WHATSAPP="5565999990000")
    def test_whatsapp_conta_o_clique_e_leva_ao_numero(self):
        self.assertContains(self.client.get(URL), "Falar no WhatsApp")
        r = self.client.get(URL + "ir/whatsapp/")
        self.assertTrue(r["Location"].startswith("https://wa.me/5565999990000?text="))
        self.assertEqual(total("whatsapp"), 1)

    @override_settings(FOLHA_WHATSAPP="")
    def test_sem_numero_nao_mostra_whatsapp_nem_conta(self):
        self.assertNotContains(self.client.get(URL), "Falar no WhatsApp")
        r = self.client.get(URL + "ir/whatsapp/")
        self.assertRedirects(r, URL)
        self.assertEqual(total("whatsapp"), 0)

    def test_cadastro_conta_o_clique(self):
        r = self.client.get(URL + "ir/cadastro/")
        self.assertRedirects(r, "/cadastro/")
        self.assertEqual(total("cadastro"), 1)

    def test_destino_desconhecido_da_404(self):
        self.assertEqual(self.client.get(URL + "ir/outro/").status_code, 404)

    def test_dona_logada_tambem_abre(self):
        dona = User.objects.create_user("dona@ex.com", password="x")
        Acesso.objects.create(usuario=dona, empresa=empresa())
        self.client.force_login(dona)
        self.assertEqual(self.client.get(URL).status_code, 200)

    def test_tela_de_entrar_tem_o_link(self):
        self.assertContains(self.client.get("/entrar/"), URL)
