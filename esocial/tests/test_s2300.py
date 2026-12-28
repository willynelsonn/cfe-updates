"""S-2300 do sócio (categoria 723): entra pela chave FOLHA_S2300, desligada por padrão."""

from decimal import Decimal as D

from django.test import TestCase, override_settings

from esocial.servico import ErroESocial, fechar_competencia, gerar_admissao, regerar
from folha.servico import calcular_competencia
from folha.tests import fabrica


@override_settings(FOLHA_PRO_LABORE=True)
class S2300SocioTest(TestCase):
    def setUp(self):
        self.e = fabrica.empresa()
        self.emp = fabrica.funcionario(self.e)
        self.s = fabrica.funcionario(self.e, nome="Sócio", cpf="390.533.447-05", matricula="0002",
                                     categoria="723", salario=D("5000.00"))
        self.comp = fabrica.competencia(self.e)
        calcular_competencia(self.comp)

    def test_chave_desligada_nao_gera_e_nao_cita_o_dominio(self):
        with self.assertRaises(ErroESocial) as ctx:
            gerar_admissao(self.s)
        self.assertNotIn("Domínio", str(ctx.exception))
        with self.assertRaises(ErroESocial):
            fechar_competencia(self.comp)

    @override_settings(FOLHA_S2300=True)
    def test_s2300_valido_no_xsd(self):
        ev = gerar_admissao(self.s)
        self.assertEqual((ev.tipo, ev.status, ev.chave), ("S-2300", "pendente", f"S-2300:func:{self.s.pk}"),
                         ev.mensagens)
        for trecho in ("<cadIni>N</cadIni>", "<matricula>0002</matricula>", "<codCateg>723</codCateg>",
                       f"<dtInicio>{self.s.data_admissao:%Y-%m-%d}</dtInicio>", "<cargoFuncao>"):
            self.assertIn(trecho, ev.xml)
        for proibido in ("<FGTS>", "<natAtividade>", "<sexoDep>"):
            self.assertNotIn(proibido, ev.xml)
        ev.status = "rejeitado"
        ev.save()
        self.assertEqual(regerar(ev).tipo, "S-2300")

    @override_settings(FOLHA_S2300=True)
    def test_fechamento_com_socio(self):
        eventos = {(e.tipo, e.funcionario_id): e for e in fechar_competencia(self.comp)}
        s1200 = eventos[("S-1200", self.s.pk)]
        self.assertEqual(s1200.status, "pendente", s1200.mensagens)
        self.assertIn(f"S-2300:func:{self.s.pk}", s1200.depende)
        self.assertIn("<matricula>0002</matricula>", s1200.xml)
        self.assertNotIn("infoAgNocivo", s1200.xml)  # leiaute: só para 1XX, 2XX, 3XX, 731, 734 e 738
        self.assertIn("infoAgNocivo", eventos[("S-1200", self.emp.pk)].xml)

    @override_settings(FOLHA_S2300=True)
    def test_socio_ja_cadastrado_nao_espera_s2300(self):
        self.s.esocial_ja_cadastrado = True
        self.s.save()
        s1200 = next(e for e in fechar_competencia(self.comp) if e.tipo == "S-1200" and e.funcionario_id == self.s.pk)
        self.assertFalse([d for d in s1200.depende if d.startswith("S-2300")])

    @override_settings(FOLHA_S2300=True)
    def test_socio_ja_no_cadastro_vai_pelo_botao(self):
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        from esocial.models import Evento

        self.client.force_login(get_user_model().objects.create_user("dp", password="x", is_staff=True))
        self.assertContains(self.client.get(reverse("pessoal:detalhe", args=[self.s.pk])), "Enviar ao eSocial (S-2300)")
        self.client.post(reverse("esocial:admissao", args=[self.s.pk]))
        self.assertTrue(Evento.objects.filter(tipo="S-2300", funcionario=self.s, status="pendente").exists())



@override_settings(FOLHA_ESTAGIARIO=True, FOLHA_S2300_ESTAGIARIO=True)
class S2300EstagiarioTest(TestCase):
    def setUp(self):
        from datetime import date

        self.e = fabrica.empresa()
        self.est = fabrica.funcionario(
            self.e, nome="Estagiária", cpf="111.444.777-35", matricula="0003", categoria="901", salario=D("1500"),
            estagio_obrigatorio=True, estagio_nivel=4, estagio_termino_previsto=date(2027, 12, 31),
            estagio_cnpj_instituicao="11.222.333/0001-81", estagio_cpf_supervisor="529.982.247-25",
        )

    def test_s2300_do_estagiario_valido_no_xsd(self):
        ev = gerar_admissao(self.est)
        self.assertEqual((ev.tipo, ev.status), ("S-2300", "pendente"), ev.mensagens)
        for trecho in ("<codCateg>901</codCateg>", "<natEstagio>O</natEstagio>", "<nivEstagio>4</nivEstagio>",
                       "<dtPrevTerm>2027-12-31</dtPrevTerm>", "<cnpjInstEnsino>11222333000181</cnpjInstEnsino>",
                       "<cpfSupervisor>52998224725</cpfSupervisor>"):
            self.assertIn(trecho, ev.xml)
        self.assertNotIn("<ageIntegracao>", ev.xml)

    def test_sem_dados_do_estagio_entra_com_erro(self):
        self.est.estagio_nivel = None
        self.est.estagio_cnpj_instituicao = ""
        self.est.save()
        ev = gerar_admissao(self.est)
        self.assertEqual(ev.status, "erro")
        self.assertTrue(any("nível do estágio" in m for m in ev.mensagens), ev.mensagens)
        self.assertTrue(any("instituição de ensino" in m for m in ev.mensagens), ev.mensagens)

    def test_folha_com_estagiario_fecha(self):
        comp = fabrica.competencia(self.e)
        calcular_competencia(comp)
        s1200 = next(e for e in fechar_competencia(comp) if e.tipo == "S-1200")
        self.assertEqual(s1200.status, "pendente", s1200.mensagens)
        self.assertIn(f"S-2300:func:{self.est.pk}", s1200.depende)


@override_settings(FOLHA_PRO_LABORE=True, FOLHA_ESTAGIARIO=True, FOLHA_S2300=True, FOLHA_S2300_ESTAGIARIO=True)
class TerminoEAlteracaoTsvTest(TestCase):
    def setUp(self):
        from datetime import date

        from esocial.models import Evento

        self.e = fabrica.empresa()
        self.s = fabrica.funcionario(self.e, nome="Sócio", cpf="390.533.447-05", matricula="0002", categoria="723")
        self.est = fabrica.funcionario(
            self.e, nome="Estagiária", cpf="111.444.777-35", matricula="0003", categoria="901",
            estagio_nivel=2, estagio_termino_previsto=date(2027, 12, 31), estagio_cnpj_instituicao="11222333000181")
        for f in (self.s, self.est):
            gerar_admissao(f)
        Evento.objects.update(status="aceito", recibo="1.1.0000000000000000001")

    def test_s2300_leva_o_local_de_trabalho(self):
        from esocial.models import Evento

        self.assertIn("<localTrabGeral>", Evento.objects.get(tipo="S-2300", funcionario=self.s).xml)

    def test_termino_do_socio_e_do_estagiario(self):
        from datetime import date

        from esocial.servico import gerar_desligamento

        for f in (self.s, self.est):
            f.data_desligamento = date(2026, 11, 30)
            f.save()
            ev = gerar_desligamento(f)
            self.assertEqual((ev.tipo, ev.status), ("S-2399", "pendente"), ev.mensagens)
            self.assertIn("<dtTerm>2026-11-30</dtTerm>", ev.xml)
            self.assertIn(f"<matricula>{f.matricula}</matricula>", ev.xml)
            self.assertIn(f"S-2300:func:{f.pk}", ev.depende)
            for proibido in ("mtvDesligTSV", "pensAlim", "verbasResc"):  # leiaute: só para 721 (e 201/202)
                self.assertNotIn(proibido, ev.xml)

    def test_alteracao_do_estagiario_e_dados_pessoais_do_socio(self):
        from datetime import date

        from esocial.servico import gerar_alteracoes

        evs = gerar_alteracoes(self.est, {"estagio_termino_previsto"}, date(2026, 12, 1))
        self.assertEqual([(e.tipo, e.status) for e in evs], [("S-2306", "pendente")], [e.mensagens for e in evs])
        self.assertIn("<infoEstagiario>", evs[0].xml)
        evs = gerar_alteracoes(self.s, {"logradouro", "cargo"}, date(2026, 12, 1))
        self.assertEqual(sorted((e.tipo, e.status) for e in evs), [("S-2205", "pendente"), ("S-2306", "pendente")],
                         [e.mensagens for e in evs])

    def test_s2300_pendente_e_refeito_ao_mudar_o_cadastro(self):
        from datetime import date

        from esocial.models import Evento
        from esocial.servico import gerar_alteracoes

        Evento.objects.filter(tipo="S-2300", funcionario=self.s).update(status="pendente", recibo="")
        evs = gerar_alteracoes(self.s, {"logradouro"}, date(2026, 12, 1))
        self.assertEqual([e.tipo for e in evs], ["S-2300"])

    def test_desligar_socio_sem_motivo_da_clt(self):
        from pessoal.forms import DesligamentoForm

        form = DesligamentoForm(data={"data_desligamento": "2026-11-30"}, instance=self.s)
        self.assertTrue(form.is_valid(), form.errors)


class TsvChaveDesligadaTest(TestCase):
    @override_settings(FOLHA_PRO_LABORE=True, FOLHA_ESTAGIARIO=True, FOLHA_S2300=True)
    def test_chave_do_socio_nao_libera_o_estagiario(self):
        e = fabrica.empresa()
        est = fabrica.funcionario(e, nome="Estagiária", cpf="111.444.777-35", matricula="0003", categoria="901",
                                  salario=D("1500"))
        with self.assertRaises(ErroESocial):
            gerar_admissao(est)
        comp = fabrica.competencia(e)
        calcular_competencia(comp)
        with self.assertRaisesMessage(ErroESocial, "estagiário"):
            fechar_competencia(comp)

    @override_settings(FOLHA_PRO_LABORE=True, FOLHA_S2300=True)
    def test_botao_de_saida_do_socio(self):
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        from esocial.models import Evento

        self.client.force_login(get_user_model().objects.create_user("dp", password="x", is_staff=True))
        e = fabrica.empresa()
        s = fabrica.funcionario(e, nome="Sócio", cpf="390.533.447-05", matricula="0002", categoria="723")
        self.assertContains(self.client.get(reverse("pessoal:detalhe", args=[s.pk])), reverse("pessoal:desligar", args=[s.pk]))
        self.client.post(reverse("pessoal:desligar", args=[s.pk]), {"data_desligamento": "2026-11-30"})
        self.assertTrue(Evento.objects.filter(tipo="S-2399", funcionario=s).exists())

    def test_campos_do_estagio_fora_da_edicao_de_empregado(self):
        from pessoal.forms import FuncionarioForm

        e = fabrica.empresa()
        f = fabrica.funcionario(e)
        with self.settings(FOLHA_ESTAGIARIO=True):
            self.assertFalse([c for c in FuncionarioForm(instance=f, empresa=e).fields if c.startswith("estagio_")])

    @override_settings(FOLHA_PRO_LABORE=True)
    def test_sem_chave_termino_e_alteracao_nao_saem(self):
        from datetime import date

        from esocial.servico import gerar_alteracoes, gerar_desligamento

        e = fabrica.empresa()
        s = fabrica.funcionario(e, nome="Sócio", cpf="390.533.447-05", matricula="0002", categoria="723",
                                data_desligamento=date(2026, 11, 30))
        self.assertEqual(gerar_alteracoes(s, {"logradouro"}, date(2026, 12, 1)), [])
        with self.assertRaises(ErroESocial):
            gerar_desligamento(s)
