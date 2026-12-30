"""Pró-labore com natureza 3508 e sócio antigo como cadastramento inicial."""

from datetime import date
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.test import SimpleTestCase, TestCase, override_settings

from empresas.models import Empresa
from esocial.models import Evento
from esocial.servico import (eventos_do_ambiente, fechar_competencia, gerar_admissao, regerar, sincronizar_tabelas,
                             transmitir_pendentes)
from folha.models import Rubrica
from folha.servico import calcular_competencia
from folha.tests import fabrica

CHAVE = "S-1010:1090"


@override_settings(FOLHA_PRO_LABORE=True)
class NaturezaProLaboreTest(TestCase):
    def setUp(self):
        self.e = fabrica.empresa()
        Rubrica.objects.filter(empresa=self.e, codigo="1090").update(natureza="1000")
        sincronizar_tabelas(self.e)  # como estava no ar: S-1010 com 1000

    def eventos(self):
        return eventos_do_ambiente(self.e).filter(chave=CHAVE).order_by("pk")

    def migrar(self):
        import_module("folha.migrations.0013_natureza_pro_labore").corrigir(apps, None)

    def test_na_fila_e_refeito_como_inclusao(self):
        self.migrar()
        self.assertFalse(self.eventos().exists())
        sincronizar_tabelas(self.e)
        ev = self.eventos().get()
        self.assertIn("<natRubr>3508</natRubr>", ev.xml)
        self.assertIn("<inclusao>", ev.xml)

    def test_aceito_recebe_uma_alteracao_so(self):
        self.eventos().update(status="aceito")
        self.migrar()
        sincronizar_tabelas(self.e)
        sincronizar_tabelas(self.e)
        antigo, novo = self.eventos()
        self.assertEqual((antigo.status, novo.status), ("aceito", "pendente"), novo.mensagens)
        self.assertIn("<alteracao>", novo.xml)
        self.assertIn("<natRubr>3508</natRubr>", novo.xml)
        novo.status = "rejeitado"
        novo.save()
        self.assertIn("<alteracao>", regerar(novo).xml)
        self.eventos().update(status="aceito")
        sincronizar_tabelas(self.e)
        self.assertEqual(self.eventos().count(), 2)

    @override_settings(FOLHA_S2300=True)
    def test_folha_do_socio_espera_a_alteracao(self):
        socio = fabrica.funcionario(self.e, categoria="723", esocial_ja_cadastrado=True)
        Evento.objects.update(status="aceito")
        self.migrar()
        comp = fabrica.competencia(self.e)
        calcular_competencia(comp)
        fechar_competencia(comp)

        def enviados():
            saida = []
            with mock.patch("esocial.servico._enviar", side_effect=lambda emp, g, evs, cert: saida.extend(evs)):
                transmitir_pendentes(self.e, cert=object())
            return {(ev.tipo, ev.funcionario_id) for ev in saida}

        primeira = enviados()
        self.assertIn(("S-1010", None), primeira)
        self.assertNotIn(("S-1200", socio.pk), primeira)
        Evento.objects.filter(tipo="S-1010").update(status="aceito")
        self.assertIn(("S-1200", socio.pk), enviados())

    def test_outras_rubricas_nao_mudam(self):
        antes = Evento.objects.exclude(chave=CHAVE).count()
        Evento.objects.update(status="aceito")
        self.migrar()
        sincronizar_tabelas(self.e)
        self.assertEqual(Evento.objects.exclude(chave=CHAVE).count(), antes)
        self.assertEqual(Rubrica.objects.get(empresa=self.e, codigo="1000").natureza, "1000")


class CadastramentoInicialTest(SimpleTestCase):
    def test_datas_por_grupo(self):
        for grupo, inicio, esperado in (
            (None, date(2018, 2, 28), True), (None, date(2018, 3, 1), None), (None, date(2019, 4, 9), None),
            (None, date(2019, 4, 10), False), (1, date(2018, 3, 1), False), (2, date(2018, 10, 9), True),
            (2, date(2018, 10, 10), False), (3, date(2019, 4, 9), True),
        ):
            with self.subTest(grupo=grupo, inicio=inicio):
                self.assertIs(Empresa(grupo_esocial=grupo).cadastramento_inicial(inicio), esperado)


@override_settings(FOLHA_PRO_LABORE=True, FOLHA_S2300=True)
class SocioAntigoTest(TestCase):
    def socio(self, inicio, grupo=None):
        e = fabrica.empresa(grupo_esocial=grupo)
        return fabrica.funcionario(e, categoria="723", data_admissao=inicio)

    def test_antigo_vai_como_cadastramento_inicial(self):
        ev = gerar_admissao(self.socio(date(2012, 5, 2)))
        self.assertEqual(ev.status, "pendente", ev.mensagens)
        self.assertIn("<cadIni>S</cadIni>", ev.xml)

    def test_sem_grupo_no_periodo_de_duvida_nao_envia(self):
        ev = gerar_admissao(self.socio(date(2018, 12, 1)))
        self.assertEqual(ev.status, "erro")
        self.assertTrue(any("grupo do eSocial" in m for m in ev.mensagens), ev.mensagens)
