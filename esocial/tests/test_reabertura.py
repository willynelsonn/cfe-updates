"""S-1298: reabrir a folha já fechada no eSocial e mandar de novo como retificação."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from esocial.models import Evento
from esocial.servico import ErroESocial, fechar_competencia, reabrir_competencia, transmitir_pendentes
from folha.servico import calcular_competencia
from folha.tests import fabrica

from .test_eventos import _sem_erros


class ReaberturaTest(TestCase):
    def setUp(self):
        self.emp = fabrica.empresa()
        self.func = fabrica.funcionario(self.emp, esocial_ja_cadastrado=True)  # admissão já aceita antes
        self.comp = fabrica.competencia(self.emp)
        calcular_competencia(self.comp)
        fechar_competencia(self.comp)

    def aceitar_tudo(self):
        for i, ev in enumerate(Evento.objects.filter(status__in=["pendente", "enviado"])):
            ev.status, ev.recibo = "aceito", f"1.1.000000000000000{i:04d}"
            ev.save()

    def test_so_reabre_com_fechamento_aceito(self):
        with self.assertRaisesMessage(ErroESocial, "ainda não foi aceito"):
            reabrir_competencia(self.comp)
        self.aceitar_tudo()
        ev = reabrir_competencia(self.comp)
        _sem_erros(self, [ev])
        self.assertEqual(ev.tipo, "S-1298")
        self.assertEqual(ev.depende, [])
        self.assertIn("<perApur>2026-10</perApur>", ev.xml)
        self.comp.refresh_from_db()
        self.assertEqual(self.comp.status, "aberta")
        with self.assertRaisesMessage(ErroESocial, "fechada"):
            reabrir_competencia(self.comp)

    def test_fechar_de_novo_retifica_e_espera_a_reabertura(self):
        self.aceitar_tudo()
        recibo_s1200 = Evento.objects.get(tipo="S-1200").recibo
        s1298 = reabrir_competencia(self.comp)
        calcular_competencia(self.comp)
        novos = fechar_competencia(self.comp)
        _sem_erros(self, novos)
        s1200 = next(e for e in novos if e.tipo == "S-1200")
        self.assertIn("<indRetif>2</indRetif>", s1200.xml)
        self.assertIn(f"<nrRecibo>{recibo_s1200}</nrRecibo>", s1200.xml)
        self.assertIn("S-1298:2026-10", s1200.depende)

        # Na fila, o aceite antigo do S-1200 não vale: só a reabertura sai agora.
        enviados = []
        with mock.patch("esocial.servico._enviar", side_effect=lambda emp, g, evs, cert: enviados.extend(evs)):
            transmitir_pendentes(self.emp, cert=object())
        self.assertEqual([e.pk for e in enviados], [s1298.pk])

        # Reabertura aceita: as retificações saem; o fechamento novo ainda espera por elas.
        Evento.objects.filter(pk=s1298.pk).update(status="aceito", recibo="1.1.0000000000000009999")
        enviados.clear()
        with mock.patch("esocial.servico._enviar", side_effect=lambda emp, g, evs, cert: enviados.extend(evs)):
            transmitir_pendentes(self.emp, cert=object())
        self.assertEqual(sorted({e.tipo for e in enviados}), ["S-1200"])


    def test_guias_nao_ficam_prontas_com_o_aceite_antigo(self):
        from folha.guias import fechamento_aceito

        self.aceitar_tudo()
        self.assertTrue(fechamento_aceito(self.comp))
        reabrir_competencia(self.comp)
        self.assertFalse(fechamento_aceito(self.comp))
        calcular_competencia(self.comp)
        fechar_competencia(self.comp)
        self.assertFalse(fechamento_aceito(self.comp))  # S-1299 novo ainda na fila

    def test_outras_chaves_seguem_a_regra_antiga(self):
        # S-1000 aceito e depois um S-1000 rejeitado com a mesma chave: quem depende dele continua saindo.
        Evento.objects.all().delete()
        base = dict(empresa=self.emp, ambiente=self.emp.ambiente_esocial, xml="<x/>")
        Evento.objects.create(tipo="S-1000", chave="S-1000", status="aceito", recibo="1", id_evento="A", **base)
        Evento.objects.create(tipo="S-1000", chave="S-1000", status="rejeitado", id_evento="B", **base)
        pend = Evento.objects.create(tipo="S-1005", chave="S-1005", status="pendente", depende=["S-1000"],
                                     id_evento="C", **base)
        enviados = []
        with mock.patch("esocial.servico._enviar", side_effect=lambda emp, g, evs, cert: enviados.extend(evs)):
            transmitir_pendentes(self.emp, cert=object())
        self.assertEqual([e.pk for e in enviados], [pend.pk])


class ReaberturaTelaTest(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("dp", password="x", is_staff=True))
        self.emp = fabrica.empresa()
        fabrica.funcionario(self.emp)
        self.comp = fabrica.competencia(self.emp)
        calcular_competencia(self.comp)
        fechar_competencia(self.comp)
        Evento.objects.update(status="aceito", recibo="1.1.0000000000000000001")
        self.url = reverse("folha:reabrir", args=[self.comp.pk])

    def test_desligada_por_padrao(self):
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertNotContains(self.client.get(reverse("folha:competencia", args=[self.comp.pk])), self.url)

    @override_settings(FOLHA_REABRIR=True)
    def test_escritorio_reabre(self):
        self.assertContains(self.client.get(reverse("folha:competencia", args=[self.comp.pk])), self.url)
        self.client.post(self.url)
        self.comp.refresh_from_db()
        self.assertEqual(self.comp.status, "aberta")
        self.assertTrue(Evento.objects.filter(tipo="S-1298").exists())

    @override_settings(FOLHA_REABRIR=True)
    def test_cliente_do_portal_nao_reabre(self):
        from empresas.models import Acesso

        dona = get_user_model().objects.create_user("dona", password="x")
        Acesso.objects.create(usuario=dona, empresa=self.emp)
        self.client.force_login(dona)
        self.client.post(self.url)
        self.comp.refresh_from_db()
        self.assertEqual(self.comp.status, "fechada")
        self.assertFalse(Evento.objects.filter(tipo="S-1298").exists())
