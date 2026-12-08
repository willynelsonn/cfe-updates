"""Ajustar a jornada de várias pessoas: prévia sem gravar, salário intacto, S-2206 em 16/12/2026."""

from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from esocial.models import Evento
from folha.conformidade import verificar
from folha.models import Competencia
from folha.tests.fabrica import funcionario
from portal.tests.fabrica import duas_empresas


class JornadaEmLoteTests(TestCase):
    def setUp(self):
        self.a, self.b = duas_empresas()
        self.f = funcionario(self.a, esocial_ja_cadastrado=True)
        self.client.force_login(User.objects.create_user("escritorio", is_staff=True))
        self.client.post(reverse("empresas:selecionar", args=[self.a.pk]))
        self.url = reverse("pessoal:jornada")

    def _enviar(self, quem=None, confirmar=True, horas="42"):
        dados = {"funcionarios": quem or [self.f.pk], "horas_semanais": horas,
                 "descricao_jornada": "Segunda a sexta 08:00-17:24 (1h intervalo)"}
        if confirmar:
            dados["confirmar"] = "1"
        with mock.patch("pessoal.views.tentar_processar", return_value=None):
            return self.client.post(self.url, dados)

    def _horas(self):
        self.f.refresh_from_db()
        return self.f.horas_semanais

    def test_previa_nao_grava(self):
        self.assertContains(self._enviar(confirmar=False), "Nada foi gravado ainda")
        self.assertEqual(self._horas(), Decimal("44"))

    def test_confirmar_muda_so_a_jornada_e_gera_o_s2206(self):
        salario = self.f.salario
        self._enviar()
        self.assertEqual(self._horas(), Decimal("42"))
        self.assertEqual(self.f.salario, salario)
        self.assertEqual([e.chave for e in Evento.objects.filter(tipo="S-2206")],
                         [f"S-2206:func:{self.f.pk}:2026-12-16"])
        self.assertFalse(any("jornada passa a ter limite" in a.titulo for a in verificar(self.a, date(2026, 12, 7))))

    def test_sem_envio_automatico_nao_gera_evento(self):
        self.a.envio_automatico = False
        self.a.save()
        self._enviar()
        self.assertEqual(self._horas(), Decimal("42"))
        self.assertFalse(Evento.objects.exists())

    def test_pessoa_de_outra_empresa_e_recusada(self):
        outra = funcionario(self.b)
        self._enviar([self.f.pk, outra.pk])
        outra.refresh_from_db()
        self.assertEqual((outra.horas_semanais, self._horas()), (Decimal("44"), Decimal("44")))

    def test_acima_do_limite_e_recusado(self):
        self.assertContains(self._enviar(horas="43"), "O limite a partir de 16/12/2026")
        self.assertEqual(self._horas(), Decimal("44"))

    def test_folha_de_novembro_aberta_trava(self):
        Competencia.objects.create(empresa=self.a, ano=2026, mes=11, data_pagamento=date(2026, 12, 4))
        self.assertContains(self._enviar(), "Feche antes a folha")
        self.assertEqual(self._horas(), Decimal("44"))

    def test_dezembro_aberto_nao_trava(self):
        Competencia.objects.create(empresa=self.a, ano=2026, mes=12, data_pagamento=date(2027, 1, 7))
        self._enviar()
        self.assertEqual(self._horas(), Decimal("42"))
