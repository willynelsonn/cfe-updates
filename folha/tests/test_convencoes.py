"""Convenções coletivas: guardar o que foi achado no Mediador e avisar, sem mexer no cálculo."""

from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from empresas.armazenamento import BancoStorage
from empresas.models import ArquivoPrivado, Empresa
from folha.conformidade import verificar
from folha.models import Convencao
from portal.tests.fabrica import dona, duas_empresas

from .fabrica import funcionario


class ConvencaoTests(TestCase):
    def setUp(self):
        p = mock.patch.object(Convencao._meta.get_field("arquivo"), "storage", BancoStorage())
        p.start()
        self.addCleanup(p.stop)
        self.a, self.b = duas_empresas()
        self.client.force_login(User.objects.create_user("escritorio", is_staff=True))
        self.client.post(reverse("empresas:selecionar", args=[self.a.pk]))
        self.hoje = timezone.localdate()

    def _dados(self, **kw):
        return {"sindicato": "Sindicato Exemplo", "vigencia_inicio": "2026-01-01", "vigencia_fim": "2027-12-31",
                **kw}

    def _conv(self, **kw):
        dados = dict(empresa=self.a, sindicato="Sindicato Exemplo", vigencia_inicio=date(2026, 1, 1),
                     vigencia_fim=self.hoje + timedelta(days=365))
        return Convencao.objects.create(**{**dados, **kw})

    def _titulos(self):
        return [a.titulo for a in verificar(self.a)]

    def test_cadastra_com_pdf_baixa_troca_e_exclui(self):
        pdf = SimpleUploadedFile("cct.pdf", b"%PDF-1.4 um")
        self.client.post(reverse("folha:convencao_nova"), self._dados(arquivo=pdf, piso="1.800,50"))
        conv = Convencao.objects.get()
        self.assertEqual((conv.empresa, conv.piso), (self.a, Decimal("1800.50")))
        baixado = self.client.get(reverse("folha:convencao_pdf", args=[conv.pk]))
        self.assertEqual(b"".join(baixado.streaming_content), b"%PDF-1.4 um")

        self.client.post(reverse("folha:convencao_editar", args=[conv.pk]), self._dados())  # sem arquivo: mantém
        self.assertEqual(ArquivoPrivado.objects.count(), 1)
        self.client.post(reverse("folha:convencao_editar", args=[conv.pk]),
                         self._dados(arquivo=SimpleUploadedFile("nova.pdf", b"%PDF-1.4 dois")))
        self.assertEqual(ArquivoPrivado.objects.count(), 1)  # o antigo saiu

        self.client.post(reverse("folha:convencao_excluir", args=[conv.pk]))
        self.assertFalse(Convencao.objects.exists() or ArquivoPrivado.objects.exists())

    def test_recusa_o_que_nao_e_pdf_e_datas_trocadas(self):
        r = self.client.post(reverse("folha:convencao_nova"), self._dados(
            arquivo=SimpleUploadedFile("cct.pdf", b"\x89PNG\r\n\x1a\nx"), vigencia_fim="2025-01-01",
            conferir_piso="on"))
        self.assertEqual(set(r.context["form"].errors), {"arquivo", "vigencia_fim", "piso"})
        self.assertFalse(Convencao.objects.exists())

    def test_outra_empresa_nao_alcanca(self):
        outra = self._conv(empresa=self.b)
        for nome in ("convencao_editar", "convencao_pdf"):
            self.assertEqual(self.client.get(reverse(f"folha:{nome}", args=[outra.pk])).status_code, 404)

    def test_cliente_so_ve(self):
        Empresa.objects.filter(pk=self.a.pk).update(cliente_completo=True, situacao="ativa", ativa=True)
        conv = self._conv()
        self.client.force_login(dona(self.a))
        r = self.client.get(reverse("folha:convencoes"))
        self.assertContains(r, "Sindicato Exemplo")
        self.assertNotContains(r, "Nova convenção")
        self.assertEqual(self.client.post(reverse("folha:convencao_excluir", args=[conv.pk])).status_code, 403)

    def test_aviso_de_vigencia_so_pela_mais_nova_de_cada_sindicato(self):
        self._conv(vigencia_fim=self.hoje - timedelta(days=1))
        self.assertTrue(any("Convenção coletiva venceu" in t for t in self._titulos()))
        self._conv()  # renovada
        self.assertFalse(any("Convenção coletiva" in t for t in self._titulos()))

    def test_piso_so_avisa_quando_ligado(self):
        f = funcionario(self.a)
        conv = self._conv(piso=f.salario + 1)
        self.assertFalse(any("abaixo do piso" in t for t in self._titulos()))
        conv.conferir_piso = True
        conv.save()
        self.assertTrue(any("abaixo do piso" in t for t in self._titulos()))
