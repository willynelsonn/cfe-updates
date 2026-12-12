"""Pró-labore de sócio (categoria 723): INSS 11% até o teto, IRRF progressivo, sem FGTS e fora da CLT."""

from datetime import date
from decimal import Decimal as D

from django.test import TestCase, override_settings

from esocial.servico import ErroESocial, fechar_competencia, gerar_admissao
from folha import calculo as c
from folha.models import Ferias, Holerite, Rescisao, Rubrica
from folha.rescisao import ErroRescisao, calcular_rescisao
from folha.servico import ErroCalculo, calcular_competencia, calcular_ferias, resumo_encargos
from folha.tabelas import tabelas_do_ano
from pessoal.forms import FuncionarioForm

from . import fabrica


@override_settings(FOLHA_PRO_LABORE=False)
class ProLaboreDesligadoTests(TestCase):
    def test_desligado_socio_fica_fora_e_sem_rubrica(self):
        e = fabrica.empresa()
        fabrica.funcionario(e)
        s = fabrica.funcionario(e, nome="Sócio", cpf="390.533.447-05", matricula="0002", categoria="723")
        comp = fabrica.competencia(e)
        avisos = calcular_competencia(comp)
        self.assertFalse(Holerite.objects.filter(funcionario=s).exists())
        self.assertTrue(any("pró-labore desligado" in a for a in avisos))
        self.assertFalse(Rubrica.objects.filter(empresa=e, codigo="1090").exists())
        self.assertNotIn("723", [k for k, _ in FuncionarioForm(empresa=e).fields["categoria"].choices])


@override_settings(FOLHA_PRO_LABORE=True)
class ProLaboreTests(TestCase):
    def setUp(self):
        self.e = fabrica.empresa()  # class_trib 99: recolhe 20% patronal
        self.emp = fabrica.funcionario(self.e)
        self.s = fabrica.funcionario(self.e, nome="Sócio", cpf="390.533.447-05", matricula="0002",
                                     categoria="723", salario=D("5000.00"))
        self.comp = fabrica.competencia(self.e)
        calcular_competencia(self.comp)
        self.h = Holerite.objects.get(competencia=self.comp, funcionario=self.s)

    def test_recibo_do_socio(self):
        tab = tabelas_do_ano(self.comp.ano)
        self.assertEqual(self.h.valor_inss, D("550.00"))
        self.assertEqual(self.h.valor_irrf, c.calcular_irrf(D("5000.00"), D("550.00"), 0, tab).valor)
        self.assertEqual((self.h.base_fgts, self.h.valor_fgts, self.h.salario_familia), (0, 0, 0))
        self.assertEqual(self.h.liquido, D("5000.00") - D("550.00") - self.h.valor_irrf)

    def test_inss_limitado_ao_teto(self):
        self.s.salario = D("20000.00")
        self.s.save()
        calcular_competencia(self.comp)
        h = Holerite.objects.get(competencia=self.comp, funcionario=self.s)
        self.assertEqual(h.valor_inss, c.r2(tabelas_do_ano(self.comp.ano).teto_inss * D("0.11")))

    def test_encargos_rat_e_terceiros_so_sobre_empregados(self):
        r = resumo_encargos(self.comp)
        h_emp = Holerite.objects.get(competencia=self.comp, funcionario=self.emp, tipo="folha")
        self.assertEqual(r.rat, c.r2(h_emp.base_inss * self.e.aliq_rat_ajustada / 100))
        self.assertEqual(r.terceiros, c.r2(h_emp.base_inss * self.e.aliq_terceiros / 100))
        self.assertEqual(r.cpp_patronal, c.r2((h_emp.base_inss + self.h.base_inss) * tabelas_do_ano(2026).cpp_patronal
                                              / 100))

    def test_fora_de_ferias_rescisao_e_esocial(self):
        with self.assertRaises(ErroESocial):
            gerar_admissao(self.s)
        with self.assertRaises(ErroESocial):
            fechar_competencia(self.comp)
        with self.assertRaises(ErroRescisao):
            calcular_rescisao(Rescisao(funcionario=self.s, motivo="02", data_desligamento=date(2026, 10, 31),
                                       data_pagamento=date(2026, 11, 5)))
        with self.assertRaises(ErroCalculo):
            calcular_ferias(Ferias(funcionario=self.s, inicio=date(2026, 11, 1), dias=30))

    def test_adiantamento_desconta_so_o_liquido_do_socio(self):
        from folha.models import Lancamento

        antes = (self.h.liquido, self.h.valor_inss, self.h.valor_irrf)
        Lancamento.objects.create(competencia=self.comp, funcionario=self.s,
                                  rubrica=Rubrica.objects.get(empresa=self.e, codigo="9200"), valor=D("1000"))
        calcular_competencia(self.comp)
        h = Holerite.objects.get(competencia=self.comp, funcionario=self.s)
        self.assertEqual((h.liquido, h.valor_inss, h.valor_irrf), (antes[0] - D("1000"), antes[1], antes[2]))

    def test_socio_nao_entra_no_13(self):
        dec = fabrica.competencia(self.e, ano=2026, mes=12, tipo="13")
        calcular_competencia(dec)
        self.assertFalse(Holerite.objects.filter(competencia=dec, funcionario=self.s).exists())
