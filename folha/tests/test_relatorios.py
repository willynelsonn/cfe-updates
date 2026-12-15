"""Relatórios da folha: todos abrem, exportam para Excel e batem com os holerites."""

from django.contrib.auth import get_user_model

from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase

from folha.models import Competencia, Holerite
from folha.relatorios import RELATORIOS
from folha.servico import calcular_competencia


class RelatoriosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("dados_demo", verbosity=0)
        get_user_model().objects.create_superuser("admin", "", "admin")  # o demo não cria mais usuário
        for comp in Competencia.objects.filter(status="aberta"):
            calcular_competencia(comp)
        cls.comp = Competencia.objects.filter(tipo="mensal", holerites__isnull=False).distinct().first()

    def setUp(self):
        self.client.login(username="admin", password="admin")

    def test_central_lista_todos_os_relatorios(self):
        r = self.client.get("/folha/relatorios/")
        self.assertEqual(r.status_code, 200)
        for t in RELATORIOS:
            self.assertContains(r, f"/folha/relatorios/{t.slug}/")

    def test_todos_abrem_e_exportam_para_excel(self):
        for t in RELATORIOS:
            with self.subTest(t.slug):
                r = self.client.get(f"/folha/relatorios/{t.slug}/")
                self.assertEqual(r.status_code, 200)
                r = self.client.get(f"/folha/relatorios/{t.slug}/?formato=csv")
                self.assertEqual(r.status_code, 200)
                self.assertIn("attachment", r["Content-Disposition"])
                self.assertTrue(r.content.startswith("﻿".encode()))

    def test_resumo_bate_com_os_holerites(self):
        hs = Holerite.objects.filter(competencia=self.comp)
        liquido = sum((h.liquido for h in hs), Decimal("0"))
        texto = f"{liquido:.2f}".replace(".", ",")
        r = self.client.get(f"/folha/relatorios/resumo-folha/?competencia={self.comp.pk}&formato=csv")
        self.assertIn(f"Líquido a pagar;{texto}", r.content.decode("utf-8-sig"))

    def test_liquidos_somam_o_total_da_folha(self):
        hs = Holerite.objects.filter(competencia=self.comp)
        total = sum((h.liquido for h in hs), Decimal("0"))
        csv = self.client.get(f"/folha/relatorios/liquidos/?competencia={self.comp.pk}&formato=csv").content
        ultima = [l for l in csv.decode("utf-8-sig").splitlines() if l.startswith(";Total")][0]
        self.assertTrue(ultima.endswith(f"{total:.2f}".replace(".", ",")))

    def test_filtros_invalidos_nao_quebram(self):
        r = self.client.get("/folha/relatorios/ficha-financeira/?ano=abc&mes=99&funcionario=x&competencia=999999")
        self.assertEqual(r.status_code, 200)

    def test_relatorio_inexistente_404(self):
        self.assertEqual(self.client.get("/folha/relatorios/nao-existe/").status_code, 404)

    def test_exige_login(self):
        self.client.logout()
        r = self.client.get("/folha/relatorios/resumo-folha/")
        self.assertEqual(r.status_code, 302)


class RelatoriosDeRotinaTests(RelatoriosTests):
    """Vale-transporte, salário-família, horas extras e tempo de serviço batem com os holerites."""

    def _soma_itens(self, *papeis):
        from folha.models import ItemHolerite

        itens = ItemHolerite.objects.filter(holerite__competencia=self.comp, holerite__tipo="folha",
                                            rubrica__papel__in=papeis)
        return sum((i.valor for i in itens), Decimal("0"))

    def _total(self, funcao, coluna):
        from folha.relatorios import Filtros

        rel = funcao(self.comp.empresa, Filtros(competencia=self.comp, ano=self.comp.ano))
        total = rel.secoes[0].total
        return total[coluna] if total else Decimal("0")

    def test_vale_transporte_bate_com_o_desconto_do_holerite(self):
        from folha.relatorios import relatorio_vale_transporte

        self.assertEqual(self._total(relatorio_vale_transporte, 3), self._soma_itens("vale_transporte"))

    def test_salario_familia_bate_com_os_holerites(self):
        from folha.relatorios import relatorio_salario_familia

        esperado = sum((h.salario_familia for h in Holerite.objects.filter(competencia=self.comp, tipo="folha")),
                       Decimal("0"))
        self.assertEqual(self._total(relatorio_salario_familia, 3), esperado)

    def test_horas_extras_bate_com_os_holerites(self):
        from folha.relatorios import relatorio_horas_extras

        self.assertEqual(self._total(relatorio_horas_extras, 8),
                         self._soma_itens("he50", "he100", "dsr_he", "ad_noturno"))

    def test_proximo_aniversario_de_admissao(self):
        from datetime import date

        from folha.relatorios import _proximo_aniversario

        self.assertEqual(_proximo_aniversario(date(2020, 3, 10), date(2026, 3, 10)), date(2026, 3, 10))
        self.assertEqual(_proximo_aniversario(date(2020, 3, 10), date(2026, 3, 11)), date(2027, 3, 10))
        self.assertEqual(_proximo_aniversario(date(2020, 2, 29), date(2026, 3, 1)), date(2027, 2, 28))

