"""Estagiário (FOLHA_ESTAGIARIO) e pagamento a autônomo (FOLHA_RPA)."""

from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from esocial.servico import ErroESocial, fechar_competencia
from folha.models import Holerite, PagamentoAutonomo, Rubrica
from folha.servico import calcular_competencia, calcular_rpa, resumo_encargos
from folha.tabelas import tabelas_do_ano
from pessoal.forms import FuncionarioForm

from . import fabrica


class DesligadosTests(TestCase):
    @override_settings(FOLHA_ESTAGIARIO=False, FOLHA_RPA=False)
    def test_desligado_nao_calcula_nem_mostra(self):
        e = fabrica.empresa()
        est = fabrica.funcionario(e, categoria="901", matricula="0002", cpf="529.982.247-25")
        comp = fabrica.competencia(e)
        r = calcular_competencia(comp)
        self.assertFalse(Holerite.objects.filter(funcionario=est).exists())
        self.assertTrue(any("estagiário fora da folha" in a for a in r))
        self.assertFalse(Rubrica.objects.filter(empresa=e, codigo="1095").exists())
        self.assertNotIn("901", [c for c, _ in FuncionarioForm(empresa=e).fields["categoria"].choices])
        User.objects.create_superuser("adm", "a@example.com", "x")
        self.client.login(username="adm", password="x")
        self.client.post(reverse("empresas:selecionar", args=[e.pk]))
        self.assertEqual(self.client.get(reverse("folha:autonomos", args=[comp.pk])).status_code, 404)


@override_settings(FOLHA_ESTAGIARIO=True)
class EstagiarioTests(TestCase):
    def setUp(self):
        self.e = fabrica.empresa()
        self.est = fabrica.funcionario(self.e, categoria="901", salario=D("1500"), vale_transporte=D("200"))
        self.comp = fabrica.competencia(self.e)
        calcular_competencia(self.comp)
        self.h = Holerite.objects.get(competencia=self.comp, funcionario=self.est)

    def test_bolsa_sem_inss_nem_fgts_com_auxilio(self):
        papeis = {i.rubrica.papel: i.valor for i in self.h.itens.select_related("rubrica")}
        self.assertEqual(papeis["bolsa_estagio"], D("1500.00"))
        self.assertEqual(papeis["aux_transporte"], D("200.00"))
        self.assertNotIn("vale_transporte", papeis)
        self.assertNotIn("inss", papeis)
        self.assertEqual((self.h.valor_inss, self.h.base_fgts, self.h.valor_fgts), (0, 0, 0))

    def test_fora_de_ferias_rescisao_e_esocial(self):
        from folha.forms import FeriasForm, RescisaoForm

        self.assertNotIn(self.est, FeriasForm(empresa=self.e).fields["funcionario"].queryset)
        self.assertNotIn(self.est, RescisaoForm(empresa=self.e).fields["funcionario"].queryset)
        with self.assertRaisesMessage(ErroESocial, "estagiário"):
            fechar_competencia(self.comp)


@override_settings(FOLHA_RPA=True)
class AutonomoTests(TestCase):
    def setUp(self):
        self.e = fabrica.empresa()
        self.comp = fabrica.competencia(self.e)
        self.teto = tabelas_do_ano(2026).teto_inss

    def test_inss_11_ate_o_teto_somando_o_mes(self):
        inss, _ = calcular_rpa(D("1000"), 2026)
        self.assertEqual(inss, D("110.00"))
        inss, _ = calcular_rpa(D("1000"), 2026, ja_valor=self.teto - D("500"))
        self.assertEqual(inss, D("55.00"))
        inss, _ = calcular_rpa(D("1000"), 2026, ja_valor=self.teto)
        self.assertEqual(inss, D("0"))

    def test_irrf_de_dois_rpa_soma_o_mes(self):
        i1, r1 = calcular_rpa(D("3000"), 2026)
        i2, r2 = calcular_rpa(D("3000"), 2026, D("3000"), i1, r1)
        inss, irrf = calcular_rpa(D("6000"), 2026)
        self.assertEqual(r1 + r2, irrf)

    def test_rpa_trava_o_fechamento(self):
        PagamentoAutonomo.objects.create(competencia=self.comp, nome="A", cpf="52998224725", servico="x",
                                         data=date(2026, 10, 1), valor=D("1000"), inss=D("110"))
        fabrica.funcionario(self.e)
        calcular_competencia(self.comp)
        with self.assertRaisesMessage(ErroESocial, "autônomo"):
            fechar_competencia(self.comp)

    def test_tela_grava_e_entra_no_resumo(self):
        User.objects.create_superuser("adm", "a@example.com", "x")
        self.client.login(username="adm", password="x")
        self.client.post(reverse("empresas:selecionar", args=[self.e.pk]))
        r = self.client.post(reverse("folha:autonomos", args=[self.comp.pk]), {
            "nome": "José Pintor", "cpf": "529.982.247-25", "servico": "Pintura da loja",
            "data": "2026-10-20", "valor": "2000"})
        self.assertEqual(r.status_code, 302)
        p = PagamentoAutonomo.objects.get()
        self.assertEqual(p.inss, D("220.00"))
        res = resumo_encargos(self.comp)
        self.assertEqual((res.rpa_valor, res.rpa_inss, res.rpa_cpp), (D("2000"), D("220.00"), D("400.00")))
        self.assertContains(self.client.get(reverse("folha:autonomos_recibos", args=[self.comp.pk])), "RPA")

    def test_simples_nao_soma_patronal(self):
        self.e.class_trib = "01"
        self.e.save()
        PagamentoAutonomo.objects.create(competencia=self.comp, nome="A", cpf="52998224725", servico="x",
                                         data=date(2026, 10, 1), valor=D("1000"), inss=D("110"))
        self.assertEqual(resumo_encargos(self.comp).rpa_cpp, 0)
