"""Prova: o adiantamento salarial (rubrica 9200) já funciona como lançamento manual, sem mexer no cálculo."""

from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase

from folha.models import Competencia, Holerite, Lancamento, Rubrica
from folha.servico import calcular_competencia


class AdiantamentoManualTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("dados_demo", verbosity=0)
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
