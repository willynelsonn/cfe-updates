"""Pensão alimentícia: % da sentença sobre (bruto - INSS - IRRF), com o IRRF deduzindo a própria pensão."""

from decimal import Decimal

from django.test import TestCase, override_settings

from esocial.servico import ErroESocial, fechar_competencia
from folha import calculo as c
from folha.models import Holerite, Rubrica
from folha.servico import calcular_competencia
from folha.tabelas import tabelas_do_ano
from pessoal.forms import DependenteForm

from .fabrica import competencia, empresa, filho, funcionario


def _itens(hol, papel):
    return [i for i in hol.itens.select_related("rubrica") if i.rubrica.papel == papel]


class PensaoDesligadaTests(TestCase):
    def test_desligada_nao_cria_rubrica_nao_desconta_e_avisa(self):
        e = empresa()
        f = funcionario(e)
        comp = competencia(e)
        calcular_competencia(comp)
        antes = Holerite.objects.get(competencia=comp, funcionario=f)
        liq, irrf = antes.liquido, antes.valor_irrf

        filho(f, dependente_irrf=False, pensao_percentual=Decimal("30"))
        avisos = calcular_competencia(comp)
        depois = Holerite.objects.get(competencia=comp, funcionario=f)
        self.assertEqual((depois.liquido, depois.valor_irrf), (liq, irrf))
        self.assertFalse(Rubrica.objects.filter(empresa=e, codigo="9213").exists())
        self.assertTrue(any("cálculo automático está desligado" in a for a in avisos))


@override_settings(FOLHA_PENSAO=True)
class PensaoLigadaTests(TestCase):
    def _confere(self, salario, percentuais):
        e = empresa()
        f = funcionario(e, salario=Decimal(salario))
        for i, pct in enumerate(percentuais):
            filho(f, nome=f"Filho {i}", cpf=["111.444.777-35", "390.533.447-05"][i],
                  dependente_irrf=False, pensao_percentual=Decimal(pct))
        comp = competencia(e)
        calcular_competencia(comp)
        hol = Holerite.objects.get(competencia=comp, funcionario=f)
        pens = _itens(hol, "pensao")
        self.assertEqual(len(pens), len(percentuais))
        p = sum(i.valor for i in pens)
        # Identidade: P = soma r2(pct_i x (bruto - INSS - IRRF(P))), com IRRF calculado deduzindo P.
        tab = tabelas_do_ano(comp.ano)
        bruto = Decimal(salario)
        inss = hol.valor_inss
        irrf = c.calcular_irrf(bruto, inss, 0, tab, pensao=p)
        self.assertEqual(hol.valor_irrf, irrf.valor)
        base = bruto - inss - irrf.valor
        self.assertEqual(p, sum(c.r2(base * Decimal(x) / 100) for x in percentuais))
        return hol, p

    def test_salario_baixo(self):
        hol, p = self._confere("3000.00", ["30"])
        self.assertGreater(p, 0)

    def test_salario_alto_o_irrf_cai_com_a_pensao(self):
        hol, p = self._confere("15000.00", ["30"])
        tab = tabelas_do_ano(2026)
        sem = c.calcular_irrf(Decimal("15000.00"), hol.valor_inss, 0, tab)
        self.assertLess(hol.valor_irrf, sem.valor)

    def test_dois_beneficiarios(self):
        self._confere("9000.00", ["20", "15"])

    def test_esocial_nao_fecha_folha_com_pensao(self):
        hol, _ = self._confere("3000.00", ["30"])
        with self.assertRaises(ErroESocial):
            fechar_competencia(hol.competencia)


@override_settings(FOLHA_PENSAO=True)
class FormularioDoDependenteTests(TestCase):
    def _form(self, **kw):
        dados = {"nome": "Ana", "cpf": "111.444.777-35", "data_nascimento": "2015-01-01", "tipo": "03",
                 "dependente_irrf": "", "pensao_percentual": "30"}
        dados.update(kw)
        return DependenteForm(dados)

    def test_pensao_valida(self):
        self.assertTrue(self._form().is_valid(), self._form().errors)

    def test_pensao_com_dependente_irrf_e_recusada(self):
        self.assertIn("dependente_irrf", self._form(dependente_irrf="on").errors)

    def test_pensao_sem_cpf_e_recusada(self):
        self.assertIn("cpf", self._form(cpf="").errors)


class PensaoDesligadaNaoMudaNadaTests(TestCase):
    def test_formulario_sem_o_campo_quando_desligada(self):
        self.assertNotIn("pensao_percentual", DependenteForm().fields)
        dados = {"nome": "Ana", "cpf": "111.444.777-35", "data_nascimento": "2015-01-01", "tipo": "03",
                 "dependente_irrf": "on", "pensao_percentual": "30"}
        form = DependenteForm(dados)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.cleaned_data["dependente_irrf"])
        self.assertNotIn("pensao_percentual", form.cleaned_data)

    def test_rubrica_manual_de_pensao_nao_trava_o_fechamento(self):
        from folha.models import Lancamento

        e = empresa()
        f = funcionario(e)
        rub = Rubrica.objects.create(empresa=e, codigo="9800", descricao="Pensão manual", tipo=2, natureza="9213",
                                     inc_cp="00", inc_irrf="9", inc_fgts="00", papel="pensao")
        comp = competencia(e)
        Lancamento.objects.create(competencia=comp, funcionario=f, rubrica=rub, valor=Decimal("300"))
        calcular_competencia(comp)
        try:
            fechar_competencia(comp)
        except ErroESocial as exc:
            self.assertNotIn("pensão", str(exc).lower())
