"""Fim da escala 6x1 (EC 141/2026): limites por data, divisor e avisos."""

from datetime import date
from decimal import Decimal as D

from django.test import SimpleTestCase, TestCase

from folha import calculo as c
from folha.conformidade import verificar
from folha.tests import fabrica


class JornadaEC141Test(SimpleTestCase):
    def test_limite_muda_nos_dias_certos(self):
        for dia, horas in [(date(2026, 12, 15), 44), (date(2026, 12, 16), 42),
                           (date(2027, 12, 15), 42), (date(2027, 12, 16), 40)]:
            self.assertEqual(c.jornada_maxima(dia), horas, dia)

    def test_divisor(self):
        self.assertEqual(c.divisor_horas(D("44"), date(2026, 11, 30)), D("220"))
        self.assertEqual(c.divisor_horas(D("44"), date(2026, 12, 31)), D("210"))  # cadastro não ajustado
        self.assertEqual(c.divisor_horas(D("36"), date(2026, 12, 31)), D("180"))
        self.assertEqual(c.divisor_horas(D("42"), date(2027, 12, 31)), D("200"))


class AvisosJornadaTest(TestCase):
    def test_avisa_antes_e_cobra_depois(self):
        emp = fabrica.empresa()
        fabrica.funcionario(emp)  # 44h

        def titulos(dia):
            return " | ".join(a.titulo for a in verificar(emp, hoje=dia))

        antes = titulos(date(2026, 12, 7))
        self.assertIn("limite de 42h em 16/12/2026", antes)
        self.assertIn("Fim da escala 6x1", antes)
        self.assertNotIn("acima de", antes)
        self.assertIn("acima de 42h", titulos(date(2026, 12, 16)))
