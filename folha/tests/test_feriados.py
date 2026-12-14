"""Feriados nos prazos: desligados não mudam nada; ligados pulam nacionais e os da empresa."""

from datetime import date

from django.test import SimpleTestCase, override_settings

from folha import calculo as c
from folha.feriados import em_dias_uteis, feriados, locais


class Empresa:
    feriados_locais = "08/04 - aniversário de Cuiabá\n03/04/2026 (Paixão)"


class FeriadosTest(SimpleTestCase):
    @override_settings(FOLHA_FERIADOS=False)
    def test_desligado_fica_como_antes(self):
        self.assertEqual(feriados(2027, Empresa()), set())
        self.assertEqual(c.quinto_dia_util(2027, 1, feriados(2027)), date(2027, 1, 6))

    @override_settings(FOLHA_FERIADOS=True)
    def test_quinto_dia_util_pula_1_de_janeiro(self):
        # jan/2027: 1 (sex, feriado), 2 (sáb), 4, 5, 6, 7 -> 5º dia útil é 07/01
        self.assertEqual(c.quinto_dia_util(2027, 1, feriados(2027)), date(2027, 1, 7))

    @override_settings(FOLHA_FERIADOS=True)
    def test_vencimento_antecipa_feriado_nacional(self):
        # 20/11/2026 é sexta e feriado: DCTFWeb de outubro antecipa para quinta 19/11
        self.assertEqual(c.vencimento_dia_20(2026, 10, feriados(2026)), date(2026, 11, 19))

    @override_settings(FOLHA_FERIADOS=True)
    def test_locais_e_dsr(self):
        self.assertIn(date(2026, 4, 8), feriados(2026, Empresa()))
        self.assertIn(date(2026, 4, 3), feriados(2026, Empresa()))
        self.assertNotIn(date(2027, 4, 3), feriados(2027, Empresa()))
        # abril/2026: 03 (sex), 08 (qua), 21 (ter) caem em dias úteis
        self.assertEqual(em_dias_uteis(2026, 4, Empresa()), 3)

    def test_linha_errada_vira_erro(self):
        self.assertEqual(locais("31/02\nabc\n15/08", 2026), ({date(2026, 8, 15)}, ["31/02", "abc"]))
