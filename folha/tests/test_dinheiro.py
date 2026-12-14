"""Campos em reais aceitam 1.800,00 (e 1800.00) e aparecem sempre com duas casas e vírgula."""

from decimal import Decimal

from django import forms
from django.test import SimpleTestCase

from pessoal.models import Funcionario


class FormDinheiro(forms.ModelForm):
    class Meta:
        model = Funcionario
        fields = ["salario", "vale_transporte", "horas_semanais"]


class DinheiroTest(SimpleTestCase):
    def test_aceita_formato_brasileiro_e_ponto(self):
        for digitado, esperado in (("1.800,00", "1800.00"), ("1800,5", "1800.50"), ("1800.00", "1800.00"),
                                   ("230", "230")):
            f = FormDinheiro({"salario": digitado, "vale_transporte": "0,00", "horas_semanais": "42"})
            self.assertTrue(f.is_valid(), (digitado, f.errors))
            self.assertEqual(f.cleaned_data["salario"], Decimal(esperado))

    def test_mostra_com_virgula(self):
        f = FormDinheiro(instance=Funcionario(salario=Decimal("1800"), vale_transporte=Decimal("0"),
                                              horas_semanais=Decimal("42")))
        self.assertIn('value="1.800,00"', str(f["salario"]))
        self.assertIn('value="0,00"', str(f["vale_transporte"]))
        self.assertIn('type="number"', str(f["horas_semanais"]))
