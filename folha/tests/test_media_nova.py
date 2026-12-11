"""Média de variáveis nova (FOLHA_MEDIA_NOVA): horas x valor da hora atual, rubricas marcadas e período por verba."""

from datetime import date
from decimal import Decimal as D

from django.test import TestCase, override_settings

from folha import calculo as c
from folha.models import ItemHolerite, Lancamento, Rescisao, Rubrica
from folha.rescisao import calcular_rescisao
from folha.servico import calcular_competencia, media_variaveis, rubricas_por_papel

from . import fabrica


class MediaNovaTests(TestCase):
    def setUp(self):
        self.e = fabrica.empresa()
        self.f = fabrica.funcionario(self.e, salario=D("2200.00"))  # 44h: divisor 220, hora R$ 10
        self.rub = rubricas_por_papel(self.e)
        self.comissao = Rubrica.objects.create(empresa=self.e, codigo="1500", descricao="Comissão", tipo=1,
                                               natureza="1003", entra_na_media=True)
        self.set = fabrica.competencia(self.e, ano=2026, mes=9)
        self.out = fabrica.competencia(self.e, ano=2026, mes=10)
        Lancamento.objects.create(competencia=self.set, funcionario=self.f, rubrica=self.rub["he50"],
                                  quantidade=D("10"))
        Lancamento.objects.create(competencia=self.out, funcionario=self.f, rubrica=self.comissao, valor=D("600"))
        calcular_competencia(self.set)
        calcular_competencia(self.out)

    def _soma(self, papel):
        return sum((i.valor for i in ItemHolerite.objects.filter(holerite__funcionario=self.f, rubrica__papel=papel)),
                   D("0"))

    @override_settings(FOLHA_MEDIA_NOVA=False)
    def test_desligada_continua_media_dos_valores(self):
        antiga = media_variaveis(self.f, date(2026, 9, 1), date(2026, 10, 31))
        com_data = media_variaveis(self.f, date(2026, 9, 1), date(2026, 10, 31), date(2026, 11, 5))
        self.assertEqual(antiga, com_data)
        self.assertEqual(antiga, c.r2((self._soma("he50") + self._soma("dsr_he")) / 2))

    @override_settings(FOLHA_MEDIA_NOVA=True)
    def test_ligada_usa_horas_com_o_salario_novo_e_a_comissao(self):
        self.f.salario = D("3300.00")  # hora passa a R$ 15
        self.f.save()
        media = media_variaveis(self.f, date(2026, 9, 1), date(2026, 10, 31), date(2026, 11, 5))
        horas = D("10") / 2 * D("1.5") * D("15")  # 5 h/mês em média x 15 x 1,5 = 112,50
        dsr = horas * self._soma("dsr_he") / self._soma("he50")
        self.assertEqual(media, c.r2(horas + dsr + D("600") / 2))

    @override_settings(FOLHA_MEDIA_NOVA=True)
    def test_rescisao_13_usa_so_os_meses_do_ano(self):
        dez = fabrica.competencia(self.e, ano=2025, mes=12)
        Lancamento.objects.create(competencia=dez, funcionario=self.f, rubrica=self.comissao, valor=D("1200"))
        calcular_competencia(dez)
        r = calcular_rescisao(Rescisao.objects.create(
            funcionario=self.f, motivo="02", tipo_aviso="indenizado", data_aviso=date(2026, 2, 15),
            data_desligamento=date(2026, 2, 15), data_pagamento=date(2026, 2, 20), saldo_fgts=D("0")))
        # Últimos 12 meses (usados no aviso) têm a comissão de dezembro; o 13º de 2026 (jan a fev) não.
        self.assertGreater(D(r.memoria["remuneracao"]), D(r.memoria["remuneracao_13"]))
        self.assertEqual(D(r.memoria["remuneracao_13"]), D("2200.00"))


@override_settings(FOLHA_MEDIA_NOVA=True)
class MediaNovaIgualAntigaSemAumentoTests(TestCase):
    def test_mesmo_salario_da_o_mesmo_valor_da_media_antiga(self):
        e = fabrica.empresa()
        f = fabrica.funcionario(e, salario=D("2537.40"))
        rub = rubricas_por_papel(e)
        for mes, (h50, h100, noturno) in ((9, ("7.5", "4", "12")), (10, ("13", "0", "20.5"))):
            comp = fabrica.competencia(e, ano=2026, mes=mes)
            for papel, qtd in (("he50", h50), ("he100", h100), ("ad_noturno", noturno)):
                if D(qtd):
                    Lancamento.objects.create(competencia=comp, funcionario=f, rubrica=rub[papel], quantidade=D(qtd))
            calcular_competencia(comp)
        from folha.servico import PAPEIS_VARIAVEIS

        soma = sum((i.valor for i in ItemHolerite.objects.filter(holerite__funcionario=f,
                                                                  rubrica__papel__in=PAPEIS_VARIAVEIS)), D("0"))
        nova = media_variaveis(f, date(2026, 9, 1), date(2026, 10, 31), date(2026, 11, 5))
        self.assertLessEqual(abs(nova - c.r2(soma / 2)), D("0.02"))

    def test_campo_entra_na_media_so_aparece_ligada(self):
        from folha.forms import RubricaForm

        self.assertIn("entra_na_media", RubricaForm().fields)
        with self.settings(FOLHA_MEDIA_NOVA=False):
            self.assertNotIn("entra_na_media", RubricaForm().fields)
