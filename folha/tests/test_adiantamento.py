"""Prova: o adiantamento salarial (rubrica 9200) já funciona como lançamento manual, sem mexer no cálculo."""

from django.contrib.auth import get_user_model

from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase

from folha.models import Competencia, Holerite, Lancamento, Rubrica
from folha.servico import calcular_competencia


class AdiantamentoManualTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("dados_demo", verbosity=0)
        get_user_model().objects.create_superuser("admin", "", "admin")  # o demo não cria mais usuário
        cls.comp = Competencia.objects.filter(tipo="mensal", status="aberta").first() \
            or Competencia.objects.filter(tipo="mensal").first()
        cls.comp.status = "aberta"
        cls.comp.save(update_fields=["status"])
        cls.comp.lancamentos.all().delete()

    def _folha(self, func):
        return Holerite.objects.get(competencia=self.comp, funcionario=func, tipo="folha")

    def test_desconta_so_o_liquido_e_nao_muda_as_bases(self):
        calcular_competencia(self.comp)
        hol = Holerite.objects.filter(competencia=self.comp, tipo="folha").first()
        func = hol.funcionario
        antes = {"liq": hol.liquido, "inss": hol.base_inss, "irrf": hol.base_irrf, "fgts": hol.base_fgts}

        rub = Rubrica.objects.get(empresa=self.comp.empresa, codigo="9200")
        Lancamento.objects.create(competencia=self.comp, funcionario=func, rubrica=rub, valor=Decimal("400.00"))
        calcular_competencia(self.comp)

        dep = self._folha(func)
        self.assertEqual(antes["liq"] - dep.liquido, Decimal("400.00"))
        self.assertEqual((dep.base_inss, dep.base_irrf, dep.base_fgts), (antes["inss"], antes["irrf"], antes["fgts"]))


class AdiantamentoEmLoteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("dados_demo", verbosity=0)
        get_user_model().objects.create_superuser("admin", "", "admin")  # o demo não cria mais usuário
        cls.comp = Competencia.objects.filter(tipo="mensal").first()
        cls.comp.status = "aberta"
        cls.comp.save(update_fields=["status"])

    def setUp(self):
        self.client.login(username="admin", password="admin")
        self.client.post(f"/empresas/{self.comp.empresa_id}/selecionar/")

    def test_lanca_percentual_so_para_os_marcados_e_substitui_o_anterior(self):
        from django.urls import reverse

        from pessoal.models import Funcionario

        url = reverse("folha:adiantamento", args=[self.comp.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        pessoas = [f for f in Funcionario.objects.filter(empresa=self.comp.empresa)
                   if f.ativo_na_competencia(self.comp.ano, self.comp.mes)][:2]
        self.client.post(url, {"percentual": "40", "funcionario": [pessoas[0].pk]})
        self.client.post(url, {"percentual": "30", "funcionario": [pessoas[0].pk]})
        lancs = Lancamento.objects.filter(competencia=self.comp, rubrica__codigo="9200")
        self.assertEqual(lancs.count(), 1)
        self.assertEqual(lancs.get().valor, (pessoas[0].salario * Decimal("0.30")).quantize(Decimal("0.01")))
        r = self.client.get(reverse("folha:adiantamento_recibos", args=[self.comp.pk]))
        self.assertContains(r, "RECIBO DE ADIANTAMENTO SALARIAL")
        self.assertContains(r, pessoas[0].nome)
        self.assertNotContains(r, pessoas[1].nome)
