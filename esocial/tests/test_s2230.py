"""S-2230 do afastamento (doença, acidente, maternidade): entra pela chave FOLHA_S2230, desligada por padrão."""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from esocial.models import Evento
from esocial.servico import fechar_competencia
from folha.servico import calcular_competencia
from folha.tests import fabrica
from pessoal.models import Afastamento


@override_settings(FOLHA_AFASTAMENTOS=True, FOLHA_S2230=True)
class S2230Test(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("dp", password="x", is_staff=True))
        self.e = fabrica.empresa()
        self.f = fabrica.funcionario(self.e)

    def _novo(self, **dados):
        dados = {"motivo": "03", "inicio": "2026-11-03", "retorno": "", "observacao": "", "mesma_doenca": "", **dados}
        self.client.post(reverse("pessoal:afastamento_novo", args=[self.f.pk]), dados)
        return Afastamento.objects.filter(funcionario=self.f).order_by("-pk").first()

    def test_com_volta_vai_inicio_e_fim_juntos(self):
        a = self._novo(retorno="2026-11-20")
        ev = Evento.objects.get(tipo="S-2230", chave=f"S-2230:afast:{a.pk}")
        self.assertEqual(ev.status, "pendente", ev.mensagens)
        for trecho in ("<dtIniAfast>2026-11-03</dtIniAfast>", "<codMotAfast>03</codMotAfast>",
                       "<dtTermAfast>2026-11-19</dtTermAfast>"):
            self.assertIn(trecho, ev.xml)
        self.assertNotIn("infoMesmoMtv", ev.xml)

    def test_volta_informada_depois(self):
        a = self._novo()
        ini = Evento.objects.get(chave=f"S-2230:afast:{a.pk}")
        self.assertNotIn("fimAfastamento", ini.xml)
        Evento.objects.update(status="aceito", recibo="1.1.0000000000000000001")
        self.client.post(reverse("pessoal:afastamento_volta", args=[a.pk]), {"retorno": "2026-11-20"})
        fim = Evento.objects.get(chave=f"S-2230:afast:{a.pk}:fim")
        self.assertEqual(fim.status, "pendente", fim.mensagens)
        self.assertNotIn("iniAfastamento", fim.xml)
        self.assertIn("<dtTermAfast>2026-11-19</dtTermAfast>", fim.xml)
        self.assertIn(f"S-2230:afast:{a.pk}", fim.depende)

    def test_volta_com_inicio_ainda_na_fila_refaz_o_mesmo_evento(self):
        a = self._novo()
        self.client.post(reverse("pessoal:afastamento_volta", args=[a.pk]), {"retorno": "2026-11-20"})
        evs = Evento.objects.filter(tipo="S-2230")
        self.assertEqual(evs.count(), 1)
        self.assertIn("<dtTermAfast>", evs.get().xml)

    def test_mesma_doenca_dentro_de_60_dias(self):
        Afastamento.objects.create(funcionario=self.f, motivo="03", inicio=date(2026, 10, 1), retorno=date(2026, 10, 10))
        sem = self._novo()
        self.assertEqual(Evento.objects.get(chave=f"S-2230:afast:{sem.pk}").status, "erro")
        Afastamento.objects.filter(pk=sem.pk).delete()
        Evento.objects.all().delete()
        com = self._novo(mesma_doenca="true")
        ev = Evento.objects.get(chave=f"S-2230:afast:{com.pk}")
        self.assertEqual(ev.status, "pendente", ev.mensagens)
        self.assertIn("<infoMesmoMtv>S</infoMesmoMtv>", ev.xml)

    def test_inicio_no_futuro_entra_com_erro(self):
        a = self._novo(inicio="2099-01-10")
        self.assertEqual(Evento.objects.get(chave=f"S-2230:afast:{a.pk}").status, "erro")

    def test_nao_exclui_afastamento_ja_aceito(self):
        a = self._novo()
        Evento.objects.update(status="aceito", recibo="1.1.0000000000000000001")
        self.client.post(reverse("pessoal:afastamento_excluir", args=[a.pk]))
        self.assertTrue(Afastamento.objects.filter(pk=a.pk).exists())

    def test_exclui_e_tira_da_fila_o_que_nao_foi_enviado(self):
        a = self._novo()
        self.client.post(reverse("pessoal:afastamento_excluir", args=[a.pk]))
        self.assertFalse(Afastamento.objects.filter(pk=a.pk).exists())
        self.assertFalse(Evento.objects.filter(tipo="S-2230").exists())

    def test_folha_com_afastamento_fecha_e_espera_o_s2230(self):
        a = self._novo(inicio="2026-10-01", retorno="2026-11-15")
        comp = fabrica.competencia(self.e)
        calcular_competencia(comp)
        s1200 = next(e for e in fechar_competencia(comp) if e.tipo == "S-1200")
        self.assertIn(f"S-2230:afast:{a.pk}", s1200.depende)


@override_settings(FOLHA_AFASTAMENTOS=True)
class S2230DesligadoTest(TestCase):
    def test_sem_chave_nada_vai_e_a_folha_trava(self):
        from esocial.servico import ErroESocial

        self.client.force_login(get_user_model().objects.create_user("dp", password="x", is_staff=True))
        e = fabrica.empresa()
        f = fabrica.funcionario(e)
        self.client.post(reverse("pessoal:afastamento_novo", args=[f.pk]),
                         {"motivo": "03", "inicio": "2026-10-01", "retorno": "2026-11-15"})
        self.assertTrue(Afastamento.objects.exists())
        self.assertFalse(Evento.objects.filter(tipo="S-2230").exists())
        comp = fabrica.competencia(e)
        calcular_competencia(comp)
        with self.assertRaises(ErroESocial):
            fechar_competencia(comp)
