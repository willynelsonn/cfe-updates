"""Troca de testes (produção restrita) para produção: nada feito em testes conta como enviado."""

from datetime import date
from unittest import mock

from django.test import TestCase

from esocial.models import Evento
from esocial.servico import (
    fechar_competencia,
    gerar_admissao,
    gerar_alteracao_cadastral,
    gerar_eventos_iniciais,
    regerar,
    sincronizar_tabelas,
    situacao_fila,
    transmitir_pendentes,
    trocar_ambiente,
)
from folha.conformidade import verificar
from folha.guias import fechamento_aceito
from folha.servico import calcular_competencia
from folha.tests import fabrica


class TrocaDeAmbienteTest(TestCase):
    def setUp(self):
        self.emp = fabrica.empresa(ambiente_esocial=2)
        self.func = fabrica.funcionario(self.emp)
        gerar_eventos_iniciais(self.emp)
        self.adm = gerar_admissao(self.func)
        self.alt = gerar_alteracao_cadastral(self.func, date(2026, 10, 10))
        self.comp = fabrica.competencia(self.emp)
        calcular_competencia(self.comp)
        fechar_competencia(self.comp)
        # Tudo aceito em testes, menos um S-1200 que ficou na fila.
        Evento.objects.exclude(tipo="S-1200").update(status="aceito", recibo="R-TESTE")
        self.emp.ambiente_esocial = 1
        self.emp.save()
        self.reabertas = trocar_ambiente(self.emp, 2)

    def test_eventos_guardam_o_ambiente(self):
        self.assertEqual(set(Evento.objects.values_list("ambiente", flat=True)), {2})

    def test_nada_de_testes_conta_em_producao(self):
        self.assertEqual(situacao_fila(self.emp)["aceitos"], 0)
        self.assertEqual(situacao_fila(self.emp)["pendentes"], 0)
        self.assertFalse(fechamento_aceito(self.comp))
        titulos = [a.titulo for a in verificar(self.emp, date(2026, 11, 1))]
        self.assertIn(f"{self.func.nome}: admissão (S-2200) não enviada", titulos)

    def test_folha_fechada_em_testes_volta_para_calculada(self):
        self.comp.refresh_from_db()
        self.assertEqual(self.comp.status, "calculada")
        self.assertEqual(self.reabertas, [self.comp])
        self.assertEqual(trocar_ambiente(self.emp, 1), [])  # sem troca de testes para produção, nada muda

    def test_tabelas_saem_de_novo_em_producao_e_pendente_de_testes_fica(self):
        novos = sincronizar_tabelas(self.emp)
        self.assertIn("S-1000", [e.tipo for e in novos])
        self.assertTrue(all("<tpAmb>1</tpAmb>" in e.xml and e.ambiente == 1 for e in novos))
        with mock.patch("esocial.servico._enviar") as enviar:
            transmitir_pendentes(self.emp, cert=object())
        enviados = [ev for chamada in enviar.call_args_list for ev in chamada.args[2]]
        self.assertIn("S-1000", [e.tipo for e in enviados])
        self.assertFalse(any(e.ambiente == 2 for e in enviados))

    def test_recibo_de_testes_nao_vira_retificacao(self):
        nova = gerar_alteracao_cadastral(self.func, date(2026, 10, 10))
        self.assertNotIn("R-TESTE", nova.xml)
        self.assertEqual(nova.ambiente, 1)

    def test_gerar_de_novo_admissao_feita_em_testes(self):
        self.adm.refresh_from_db()
        self.assertTrue(self.adm.de_outro_ambiente)
        nova = regerar(self.adm)
        self.assertEqual((nova.tipo, nova.ambiente), ("S-2200", 1))
        self.assertTrue(Evento.objects.filter(pk=self.adm.pk, status="aceito").exists())  # histórico fica
