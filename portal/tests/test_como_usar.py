import re
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from folha.models import Competencia
from portal import guias

from .fabrica import dona, duas_empresas


class ComoUsarTest(TestCase):
    def setUp(self):
        self.empresa, _ = duas_empresas()

    def ids(self):
        resposta = self.client.get(reverse("portal:como_usar"))
        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, 'id="guias"')
        return [g["id"] for g in resposta.context["tutoriais"]]

    def test_sem_login_vai_para_a_entrada(self):
        self.assertEqual(self.client.get(reverse("portal:como_usar")).status_code, 302)

    def test_cliente_so_ve_o_que_pode_fazer(self):
        self.client.force_login(dona(self.empresa))
        self.assertEqual(self.ids(), ["passeio", "pedido", "holerites"])
        self.empresa.cliente_completo = True
        self.empresa.save()
        self.assertEqual(self.ids(), ["passeio", "pedido", "holerites", "folha", "holerite", "admitir", "ferias",
                                      "rescisao", "cargo", "senha"])

    def test_telas_que_usam_guias_de_imposto_continuam_abrindo(self):
        competencia = Competencia.objects.create(empresa=self.empresa, ano=2026, mes=11, data_pagamento=date(2026, 12, 4))
        self.client.force_login(User.objects.create_superuser("chefe", "chefe@exemplo.com", "Senha-do-chefe-2026"))
        for url in (reverse("dashboard"), reverse("folha:competencia", args=[competencia.pk])):
            self.assertContains(self.client.get(url), 'id="guias"')

    def test_cliente_sem_envio_nao_e_mandado_enviar(self):
        _, _, _, passos = guias._folha(False)
        self.assertNotIn("/fechar/", str(passos))
        self.assertIn("/fechar/", str(guias._folha(True)))

    def test_expressoes_de_pagina_sao_validas(self):
        todos = guias.ESCRITORIO + guias.ROTINA + [guias.ADMITIR, guias.HOLERITE, guias.PEDIDO, guias.HOLERITES_DA_DONA]
        for _, _, _, passos in todos + [guias.SENHA, guias.PASSEIO_PORTAL, guias._passeio_sistema(True)]:
            self.assertEqual(passos[0][0], ".")  # o 1º passo existe em qualquer tela (menu ou conta)
            for pagina, _, _ in passos:
                re.compile(pagina)
