"""Afastamentos (FOLHA_AFASTAMENTOS): dias pagos pelo INSS saem do salário; maternidade e FGTS do acidente."""

from datetime import date
from decimal import Decimal as D

from django.test import TestCase, override_settings

from esocial.servico import ErroESocial, fechar_competencia
from folha import calculo as c
from folha.models import Holerite, Rubrica
from folha.servico import calcular_competencia, dias_afastado, resumo_encargos
from pessoal.models import Afastamento

from . import fabrica


class AfastamentoDesligadoTests(TestCase):
    @override_settings(FOLHA_AFASTAMENTOS=False)
    def test_desligado_nao_muda_a_folha(self):
        e = fabrica.empresa()
        f = fabrica.funcionario(e)
        comp = fabrica.competencia(e, ano=2026, mes=10)
        calcular_competencia(comp)
        antes = Holerite.objects.get(competencia=comp, funcionario=f).liquido
        Afastamento.objects.create(funcionario=f, motivo="03", inicio=date(2026, 10, 1))
        calcular_competencia(comp)
        self.assertEqual(Holerite.objects.get(competencia=comp, funcionario=f).liquido, antes)
        self.assertFalse(Rubrica.objects.filter(empresa=e, codigo="4050").exists())


@override_settings(FOLHA_AFASTAMENTOS=True)
class AfastamentoTests(TestCase):
    def setUp(self):
        self.e = fabrica.empresa()
        self.f = fabrica.funcionario(self.e)  # R$ 3.000

    def _folha(self, ano, mes):
        comp = fabrica.competencia(self.e, ano=ano, mes=mes)
        calcular_competencia(comp)
        return comp, Holerite.objects.get(competencia=comp, funcionario=self.f, tipo="folha")

    def test_contagem_em_mes_comercial(self):
        Afastamento.objects.create(funcionario=self.f, motivo="03", inicio=date(2026, 10, 1),
                                   retorno=date(2026, 12, 10))
        self.assertEqual(dias_afastado(self.f, 2026, 10)["inss"], 15)  # 1 a 15 empresa, 16 a 31 INSS
        self.assertEqual(dias_afastado(self.f, 2026, 11)["inss"], 30)
        self.assertEqual(dias_afastado(self.f, 2026, 12)["inss"], 9)  # 1 a 9; volta dia 10
        Afastamento.objects.all().delete()
        Afastamento.objects.create(funcionario=self.f, motivo="03", inicio=date(2026, 2, 1))
        self.assertEqual(dias_afastado(self.f, 2026, 2)["inss"], 15)  # 16 a 28 conta como 16 a 30

    def test_doenca_empresa_paga_so_15_dias(self):
        Afastamento.objects.create(funcionario=self.f, motivo="03", inicio=date(2026, 10, 1))
        _, h = self._folha(2026, 10)
        self.assertEqual(h.dias_trabalhados, 15)
        self.assertEqual(h.base_fgts, D("1500.00"))

    def test_acidente_mantem_fgts_do_periodo_do_inss(self):
        Afastamento.objects.create(funcionario=self.f, motivo="01", inicio=date(2026, 10, 1))
        _, h = self._folha(2026, 10)
        self.assertEqual(h.dias_trabalhados, 15)
        self.assertEqual(h.base_fgts, D("3000.00"))

    def test_maternidade_paga_e_abate_do_inss_a_recolher(self):
        Afastamento.objects.create(funcionario=self.f, motivo="17", inicio=date(2026, 10, 1))
        comp, h = self._folha(2026, 10)
        mat = h.itens.get(rubrica__papel="sal_maternidade")
        self.assertEqual(mat.valor, D("3000.00"))
        self.assertEqual(h.base_inss, D("3000.00"))
        self.assertEqual(h.base_fgts, D("3000.00"))
        r = resumo_encargos(comp)
        self.assertEqual(r.salario_maternidade, D("3000.00"))
        self.assertEqual(r.previdencia_a_recolher, r.inss_segurados + r.cpp_patronal + r.rat + r.terceiros
                         - r.salario_familia - D("3000.00"))

    def test_mes_inteiro_no_inss_nao_baixa_a_media(self):
        from folha.models import Lancamento
        from folha.servico import media_variaveis, rubricas_por_papel

        set_ = fabrica.competencia(self.e, ano=2026, mes=9)
        Lancamento.objects.create(competencia=set_, funcionario=self.f, rubrica=rubricas_por_papel(self.e)["he50"],
                                  quantidade=D("10"))
        calcular_competencia(set_)
        Afastamento.objects.create(funcionario=self.f, motivo="03", inicio=date(2026, 9, 16))  # outubro todo no INSS
        _, h = self._folha(2026, 10)
        self.assertEqual(h.dias_trabalhados, 0)
        so_setembro = media_variaveis(self.f, date(2026, 9, 1), date(2026, 9, 30), date(2026, 11, 5))
        self.assertEqual(media_variaveis(self.f, date(2026, 9, 1), date(2026, 10, 31), date(2026, 11, 5)),
                         so_setembro)

    def test_aviso_de_doenca_que_volta_em_60_dias(self):
        from django.contrib.auth.models import User
        from django.urls import reverse

        User.objects.create_superuser("adm2", "b@example.com", "x")
        self.client.login(username="adm2", password="x")
        self.client.post(reverse("empresas:selecionar", args=[self.e.pk]))
        Afastamento.objects.create(funcionario=self.f, motivo="03", inicio=date(2026, 8, 1), retorno=date(2026, 9, 1))
        r = self.client.post(reverse("pessoal:afastamento_novo", args=[self.f.pk]),
                             {"motivo": "03", "inicio": "2026-10-01"}, follow=True)
        self.assertContains(r, "menos de 60 dias")

    def test_copia_leva_os_afastamentos(self):
        import io
        import zipfile

        from django.contrib.auth.models import User

        Afastamento.objects.create(funcionario=self.f, motivo="17", inicio=date(2026, 10, 1), observacao="Bebê")
        User.objects.create_superuser("adm3", "c@example.com", "x")
        self.client.login(username="adm3", password="x")
        z = zipfile.ZipFile(io.BytesIO(self.client.post(f"/empresas/{self.e.pk}/copia/").content))
        self.assertIn("Bebê", z.read("afastamentos.csv").decode("utf-8-sig"))

    def test_esocial_trava_folha_com_afastamento(self):
        Afastamento.objects.create(funcionario=self.f, motivo="03", inicio=date(2026, 10, 1))
        comp, _ = self._folha(2026, 10)
        with self.assertRaisesMessage(ErroESocial, "afastamento"):
            fechar_competencia(comp)

    def test_tela_so_aparece_ligada(self):
        from django.contrib.auth.models import User
        from django.urls import reverse

        User.objects.create_superuser("adm", "a@example.com", "x")
        self.client.login(username="adm", password="x")
        self.client.post(reverse("empresas:selecionar", args=[self.e.pk]))
        url = reverse("pessoal:detalhe", args=[self.f.pk])
        self.assertContains(self.client.get(url), "Registrar afastamento")
        r = self.client.post(reverse("pessoal:afastamento_novo", args=[self.f.pk]),
                             {"motivo": "03", "inicio": "2026-10-01"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.f.afastamentos.count(), 1)
        with self.settings(FOLHA_AFASTAMENTOS=False):
            self.assertNotContains(self.client.get(url), "Registrar afastamento")
