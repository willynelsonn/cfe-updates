"""Cliente usando o sistema: só o que foi liberado, só da própria empresa, sem envio sem autorização."""

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import get_resolver, reverse
from django.utils import timezone

from empresas.acesso import ROTAS_DA_CLIENTE, ROTAS_DE_ENVIO, ROTAS_DO_SISTEMA
from empresas.forms import EmpresaForm
from empresas.models import Empresa
from esocial.servico import passo_automatico, processar_fila, tentar_processar
from folha.tests.fabrica import funcionario
from pessoal.forms import FuncionarioForm

from .fabrica import dona, duas_empresas


def _rotas(resolver=None, prefixo=""):
    """(nome completo, argumentos) de todas as telas dos apps do sistema, direto do roteador."""
    for item in (resolver or get_resolver()).url_patterns:
        if hasattr(item, "url_patterns"):
            if item.namespace != "admin":
                yield from _rotas(item, f"{item.namespace}:" if item.namespace else prefixo)
        elif item.name:
            yield prefixo + item.name, list(item.pattern.converters)


def _url(nome, args, pk):
    valores = {"pk": pk, "anexo": pk, "doc": "aviso", "slug": "resumo-folha", "tipo": "duvida", "codigo": "x",
               "destino": "x", "uidb64": "x", "token": "x", "cep": "78005000"}
    return reverse(nome, kwargs={a: valores[a] for a in args})


def _liberar(emp, envia=False):
    Empresa.objects.filter(pk=emp.pk).update(cliente_completo=True, cliente_envia=envia, situacao="ativa", ativa=True)
    emp.refresh_from_db()


class BloqueioTests(TestCase):
    def setUp(self):
        self.a, self.b = duas_empresas()
        self.cliente = dona(self.a)
        self.client.force_login(self.cliente)

    def _fora_do_permitido(self, permitidas):
        for nome, args in _rotas():
            url = _url(nome, args, self.a.pk)
            if nome not in permitidas and not url.startswith(ROTAS_DA_CLIENTE + ("/entrar/",)):
                yield nome, url

    def test_sem_liberacao_nada_do_sistema_abre(self):
        for nome, url in self._fora_do_permitido(set()):
            with self.subTest(nome):
                self.assertRedirects(self.client.get(url), "/cliente/", fetch_redirect_response=False)
                self.assertEqual(self.client.post(url).status_code, 403)

    def test_com_as_duas_chaves_o_que_e_do_escritorio_continua_fechado(self):
        _liberar(self.a, envia=True)
        fechadas = list(self._fora_do_permitido(ROTAS_DO_SISTEMA | ROTAS_DE_ENVIO))
        nomes = {n for n, _ in fechadas}
        self.assertLessEqual({"empresas:lista", "empresas:certificado", "folha:rubricas", "folha:gerar_guias",
                              "folha:ferias_cancelar", "folha:rescisao_cancelar", "pessoal:importar",
                              "esocial:gerar_iniciais", "portal:escritorio_pedidos"}, nomes)
        for nome, url in fechadas:
            with self.subTest(nome):
                self.assertRedirects(self.client.get(url), "/", fetch_redirect_response=False)
                self.assertEqual(self.client.post(url).status_code, 403)

    def test_envio_so_com_a_segunda_chave(self):
        _liberar(self.a)
        for nome, args in _rotas():
            if nome in ROTAS_DE_ENVIO:
                with self.subTest(nome):
                    self.assertEqual(self.client.post(_url(nome, args, self.a.pk)).status_code, 403)

    def test_telas_liberadas_abrem(self):
        _liberar(self.a, envia=True)
        funcionario(self.a)
        for nome in ("dashboard", "pessoal:lista", "pessoal:novo", "pessoal:cargos", "folha:competencias",
                     "folha:competencia_nova", "folha:ferias", "folha:ferias_nova", "folha:rescisoes",
                     "folha:rescisao_nova", "folha:custos", "folha:simulador", "folha:relatorios",
                     "folha:decimo_terceiro", "esocial:eventos"):
            with self.subTest(nome):
                resposta = self.client.get(reverse(nome), follow=True)
                self.assertEqual(resposta.status_code, 200)
                self.assertNotContains(resposta, "Essa parte fica com o escritório")
                self.assertNotContains(resposta, reverse("empresas:lista") + '"')

    def test_nada_de_outra_empresa(self):
        _liberar(self.a, envia=True)
        _liberar(self.b, envia=True)
        outro = funcionario(self.b)
        for nome in ("pessoal:detalhe", "pessoal:editar"):
            with self.subTest(nome):
                self.assertEqual(self.client.get(reverse(nome, args=[outro.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("empresas:selecionar", args=[self.b.pk])).status_code, 404)

    def test_empresa_em_analise_fica_so_no_portal(self):
        Empresa.objects.filter(pk=self.a.pk).update(cliente_completo=True, situacao="em_analise", ativa=False)
        self.assertRedirects(self.client.get("/folha/"), "/cliente/", fetch_redirect_response=False)

    def test_next_para_fora_do_site_e_ignorado(self):
        _liberar(self.a)
        resposta = self.client.post(reverse("empresas:selecionar", args=[self.a.pk]), {"next": "https://mau.exemplo/"})
        self.assertRedirects(resposta, "/", fetch_redirect_response=False)

    def test_portal_oferece_entrar_no_sistema(self):
        self.assertNotContains(self.client.get("/cliente/"), "Abrir o sistema")
        _liberar(self.a)
        self.assertContains(self.client.get("/cliente/"), "Abrir o sistema")


class FilaTests(TestCase):
    def setUp(self):
        self.a, _ = duas_empresas()
        self.a.envio_automatico = True
        self.a.save()

    def test_sem_a_segunda_chave_nada_sai_sozinho(self):
        _liberar(self.a)
        with mock.patch("esocial.servico._processar") as envio:
            self.assertIn("escritório", tentar_processar(self.a))
            self.assertTrue(passo_automatico(self.a)["pausado"])
        envio.assert_not_called()

    def test_envio_automatico_desligado_o_navegador_nao_envia(self):
        self.a.envio_automatico = False
        self.a.save()
        self.client.force_login(User.objects.create_user("escritorio", is_staff=True))
        with mock.patch("esocial.servico._processar") as envio:
            self.assertEqual(self.client.post(reverse("esocial:processar_json")).status_code, 200)
        envio.assert_not_called()

    def test_um_envio_de_cada_vez(self):
        Empresa.objects.filter(pk=self.a.pk).update(envio_em_andamento=timezone.now())
        with mock.patch("esocial.servico._processar") as envio:
            self.assertEqual(processar_fila(self.a)["lotes_enviados"], 0)
        envio.assert_not_called()

    def test_trava_velha_nao_prende_a_fila(self):
        Empresa.objects.filter(pk=self.a.pk).update(envio_em_andamento=timezone.now() - timedelta(minutes=11))
        with mock.patch("esocial.servico._processar", return_value={}) as envio:
            processar_fila(self.a)
        envio.assert_called_once()
        self.a.refresh_from_db()
        self.assertIsNone(self.a.envio_em_andamento)


class FormulariosTests(TestCase):
    def test_cliente_nao_marca_ja_cadastrado(self):
        self.assertNotIn("esocial_ja_cadastrado", FuncionarioForm(escritorio=False).fields)
        self.assertIn("esocial_ja_cadastrado", FuncionarioForm().fields)

    def test_envio_exige_sistema_completo(self):
        self.assertIn("cliente_envia", EmpresaForm(data={"cliente_envia": "on"}).errors)
