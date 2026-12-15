"""Testes da publicação no servidor: bloqueio de login, backup e .env de produção."""

import os
import tempfile
import zipfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(LOGIN_TENTATIVAS_MAX=3, LOGIN_BLOQUEIO_MINUTOS=15)
class BloqueioLoginTests(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_user("ana", password="senha-forte-123")
        User.objects.create_user("bruno", password="outra-senha-456")

    def entrar(self, usuario, senha, ip="203.0.113.10"):
        return self.client.post("/entrar/", {"username": usuario, "password": senha}, HTTP_CF_CONNECTING_IP=ip)

    def test_bloqueia_apos_tentativas_erradas_mesmo_com_senha_certa(self):
        for _ in range(3):
            r = self.entrar("ana", "errada")
            self.assertContains(r, "Usuário ou senha incorretos")
        r = self.entrar("ana", "senha-forte-123")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Muitas tentativas erradas")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_bloqueio_por_ip_atinge_outros_usuarios_do_mesmo_ip(self):
        for _ in range(3):
            self.entrar("ana", "errada")
        r = self.entrar("bruno", "outra-senha-456")
        self.assertContains(r, "Muitas tentativas erradas")

    def test_outro_ip_e_outro_usuario_nao_ficam_bloqueados(self):
        for _ in range(3):
            self.entrar("ana", "errada")
        r = self.entrar("bruno", "outra-senha-456", ip="198.51.100.7")
        self.assertEqual(r.status_code, 302)

    def test_login_certo_zera_as_tentativas(self):
        for _ in range(2):
            self.entrar("ana", "errada")
        self.assertEqual(self.entrar("ana", "senha-forte-123").status_code, 302)
        self.client.logout()
        for _ in range(2):
            self.entrar("ana", "errada")
        self.assertEqual(self.entrar("ana", "senha-forte-123").status_code, 302)

    def test_variacoes_do_mesmo_usuario_contam_juntas(self):
        User.objects.filter(username="ana").update(email="ana@exemplo.com")
        self.entrar(" ana", "errada", ip="198.51.100.1")
        self.entrar("ana ", "errada", ip="198.51.100.2")
        self.entrar("ANA@exemplo.com", "errada", ip="198.51.100.3")
        r = self.entrar("ana", "senha-forte-123", ip="198.51.100.4")
        self.assertContains(r, "Muitas tentativas erradas")

    def test_cabecalho_de_ip_forjado_nao_escapa_do_bloqueio(self):
        # Fora do túnel (Render), o IP vale o da conexão; o CF-Connecting-IP vem do próprio visitante.
        for i in range(3):
            self.client.post("/entrar/", {"username": f"x{i}", "password": "e"},
                             REMOTE_ADDR="203.0.113.50", HTTP_CF_CONNECTING_IP=f"10.0.0.{i}")
        r = self.client.post("/entrar/", {"username": "bruno", "password": "outra-senha-456"},
                             REMOTE_ADDR="203.0.113.50", HTTP_CF_CONNECTING_IP="10.0.0.99")
        self.assertContains(r, "Muitas tentativas erradas")

    def test_login_do_admin_passa_pela_tela_com_bloqueio(self):
        r = self.client.get("/admin/login/")
        self.assertRedirects(r, "/entrar/?next=/admin/", fetch_redirect_response=False)


class AcessoNoAdminTests(TestCase):
    def test_escritorio_ve_e_corta_o_acesso_da_cliente(self):
        from empresas.models import Acesso, Empresa
        emp = Empresa.objects.create(razao_social="Empresa Teste LTDA", tp_insc=1, nr_insc="11222333000181")
        cliente = User.objects.create_user("cliente-teste", password="senha-forte-123")
        acesso = Acesso.objects.create(usuario=cliente, empresa=emp, termos_versao="1")
        self.client.force_login(User.objects.create_superuser("gestor-teste", "", "senha-forte-123"))
        self.assertContains(self.client.get("/admin/empresas/acesso/"), "cliente-teste")
        r = self.client.post(f"/admin/empresas/acesso/{acesso.pk}/delete/", {"post": "yes"})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Acesso.objects.exists())


class ComandosServidorTests(TestCase):
    def test_dados_demo_nao_cria_usuario_com_senha_conhecida(self):
        call_command("dados_demo", stdout=StringIO())
        self.assertFalse(User.objects.filter(username="admin").exists())

    def test_garantir_superusuario_cria_mantem_e_so_redefine_quando_pedido(self):
        amb = {"DJANGO_SUPERUSER_USERNAME": "dono", "DJANGO_SUPERUSER_PASSWORD": "primeira-123"}
        with patch.dict(os.environ, amb):
            call_command("garantir_superusuario", stdout=StringIO())
        dono = User.objects.get(username="dono")
        self.assertTrue(dono.is_superuser)
        self.assertTrue(dono.check_password("primeira-123"))
        # Senha trocada pela tela não volta a ser a do painel numa nova publicação.
        dono.set_password("trocada-na-tela-789")
        dono.save()
        with patch.dict(os.environ, {**amb, "DJANGO_SUPERUSER_PASSWORD": "segunda-456"}):
            call_command("garantir_superusuario", stdout=StringIO())
        self.assertTrue(User.objects.get(username="dono").check_password("trocada-na-tela-789"))
        with patch.dict(os.environ, {**amb, "DJANGO_SUPERUSER_PASSWORD": "segunda-456", "FOLHA_REDEFINIR_SENHA": "sim"}):
            call_command("garantir_superusuario", stdout=StringIO())
        self.assertTrue(User.objects.get(username="dono").check_password("segunda-456"))
        self.assertEqual(User.objects.count(), 1)

    def test_tela_alterar_senha_troca_a_senha_e_mantem_logado(self):
        User.objects.create_user("carla", password="antiga-senha-123")
        self.client.login(username="carla", password="antiga-senha-123")
        self.assertContains(self.client.get("/conta/senha/"), "Alterar senha")
        r = self.client.post("/conta/senha/", {"old_password": "antiga-senha-123",
                                               "new_password1": "NovaSenhaForte2026", "new_password2": "NovaSenhaForte2026"})
        self.assertRedirects(r, "/", fetch_redirect_response=False)
        self.assertTrue(User.objects.get(username="carla").check_password("NovaSenhaForte2026"))
        self.assertIn("_auth_user_id", self.client.session)

    def test_tema_escolhido_fica_na_conta_depois_de_sair(self):
        User.objects.create_user("dani", password="senha-da-dani-123", is_staff=True)
        self.client.login(username="dani", password="senha-da-dani-123")
        self.assertEqual(self.client.post("/conta/preferencias/", {"cor": "verde", "tema": "dark"}).status_code, 204)
        self.client.post("/conta/preferencias/", {"cor": "invalida", "tema": "x"})  # valores fora da lista são ignorados
        self.client.logout()
        self.client.login(username="dani", password="senha-da-dani-123")
        html = self.client.get("/").content.decode()
        self.assertIn('data-cor="verde"', html)
        self.assertIn('data-theme="dark"', html)
        self.client.post("/conta/preferencias/", {"cor": "verde", "tema": ""})  # automático
        self.assertNotIn("data-theme=", self.client.get("/").content.decode())
        self.client.logout()
        self.assertEqual(self.client.post("/conta/preferencias/", {"cor": "azul"}).status_code, 302)

    def test_preparar_servidor_cria_env_uma_vez_so(self):
        with tempfile.TemporaryDirectory() as tmp, override_settings(BASE_DIR=Path(tmp)):
            call_command("preparar_servidor", stdout=StringIO())
            env = Path(tmp) / ".env"
            conteudo = env.read_text(encoding="utf-8")
            self.assertIn("FOLHA_DEBUG=false", conteudo)
            chave = next(l for l in conteudo.splitlines() if l.startswith("FOLHA_SECRET_KEY="))
            self.assertGreater(len(chave.split("=", 1)[1]), 50)
            env.write_text("FOLHA_SECRET_KEY=minha\n", encoding="utf-8")
            call_command("preparar_servidor", stdout=StringIO())
            self.assertEqual(env.read_text(encoding="utf-8"), "FOLHA_SECRET_KEY=minha\n")

    def test_backup_gera_zip_com_banco_certificados_e_env_e_guarda_os_recentes(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            banco = raiz / "db.sqlite3"
            import sqlite3

            con = sqlite3.connect(banco)
            con.execute("create table t (x)")
            con.execute("insert into t values (42)")
            con.commit()
            con.close()
            privado = raiz / "privado" / "certificados"
            privado.mkdir(parents=True)
            (privado / "empresa.pfx").write_bytes(b"certificado")
            (raiz / ".env").write_text("FOLHA_SECRET_KEY=x\n", encoding="utf-8")
            pasta = raiz / "backups"
            pasta.mkdir()
            for i in range(3):
                (pasta / f"folhaweb-2000010{i}-0000.zip").write_bytes(b"")

            dbs = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": banco}}
            with override_settings(BASE_DIR=raiz, PRIVATE_MEDIA_ROOT=raiz / "privado"), \
                    self.settings(DATABASES=dbs):
                call_command("backup", "--pasta", str(pasta), "--manter", "2", stdout=StringIO())

            zips = sorted(pasta.glob("folhaweb-*.zip"))
            self.assertEqual(len(zips), 2)
            with zipfile.ZipFile(zips[-1]) as z:
                nomes = set(z.namelist())
                self.assertIn("db.sqlite3", nomes)
                self.assertIn(".env", nomes)
                self.assertIn("private_media/certificados/empresa.pfx", nomes)
                copia = Path(tmp) / "copia.sqlite3"
                copia.write_bytes(z.read("db.sqlite3"))
            con = sqlite3.connect(copia)
            self.assertEqual(con.execute("select x from t").fetchone()[0], 42)
            con.close()


class ConfigurarDominioTests(TestCase):
    def test_grava_tunel_libera_dominio_e_salva_endereco(self):
        import json

        from django.core.management.base import CommandError

        with tempfile.TemporaryDirectory() as tmp, override_settings(BASE_DIR=Path(tmp)):
            raiz = Path(tmp)
            (raiz / ".env").write_text(
                "FOLHA_SECRET_KEY=x\nFOLHA_ALLOWED_HOSTS=localhost,127.0.0.1\nFOLHA_CSRF_TRUSTED_ORIGINS=\n",
                encoding="utf-8")
            cred = raiz / "cred.json"
            cred.write_text(json.dumps({"TunnelID": "abc-123"}), encoding="utf-8")
            for _ in range(2):  # rodar de novo não duplica
                call_command("configurar_dominio", "https://Folha.Exemplo.com.br/", "--credenciais", str(cred),
                             stdout=StringIO())
            env = (raiz / ".env").read_text(encoding="utf-8")
            self.assertIn("FOLHA_ALLOWED_HOSTS=localhost,127.0.0.1,folha.exemplo.com.br\n", env)
            self.assertIn("FOLHA_CSRF_TRUSTED_ORIGINS=https://folha.exemplo.com.br\n", env)
            yml = (raiz / "tools" / "cloudflared.yml").read_text(encoding="utf-8")
            self.assertIn("tunnel: abc-123", yml)
            self.assertIn("hostname: folha.exemplo.com.br", yml)
            self.assertIn("service: http://127.0.0.1:8000", yml)
            self.assertEqual((raiz / "ENDERECO.txt").read_text(), "https://folha.exemplo.com.br\n")
            with self.assertRaises(CommandError):
                call_command("configurar_dominio", "não é domínio", "--credenciais", str(cred), stdout=StringIO())


class NuvemTests(TestCase):
    def test_endereco_do_supabase_vira_configuracao_do_banco(self):
        from config.settings import _banco_pela_url

        b = _banco_pela_url("postgresql://postgres.abc:S3nh%40%23@aws-0-sa-east-1.pooler.supabase.com:5432/postgres")
        self.assertEqual(b["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(b["USER"], "postgres.abc")
        self.assertEqual(b["PASSWORD"], "S3nh@#")
        self.assertEqual(b["HOST"], "aws-0-sa-east-1.pooler.supabase.com")
        self.assertEqual(b["OPTIONS"]["sslmode"], "require")
        self.assertGreater(b["CONN_MAX_AGE"], 0)
        t = _banco_pela_url("postgres://u:p@h:6543/postgres?sslmode=verify-full")
        self.assertEqual(t["CONN_MAX_AGE"], 0)
        self.assertTrue(t["DISABLE_SERVER_SIDE_CURSORS"])
        self.assertEqual(t["OPTIONS"]["sslmode"], "verify-full")

    def test_certificado_guardado_no_banco(self):
        from django.core.files.base import ContentFile

        from empresas.armazenamento import BancoStorage
        from empresas.models import ArquivoPrivado

        st = BancoStorage()
        nome = st.save("certificados/empresa_1_cert.pfx", ContentFile(b"\x30\x82conteudo"))
        self.assertTrue(st.exists(nome))
        self.assertEqual(st.size(nome), len(b"\x30\x82conteudo"))
        with st.open(nome, "rb") as fh:
            self.assertEqual(fh.read(), b"\x30\x82conteudo")
        self.assertEqual(st.listdir("certificados"), ([], ["empresa_1_cert.pfx"]))
        outro = st.save("certificados/empresa_1_cert.pfx", ContentFile(b"novo"))
        self.assertNotEqual(outro, nome)  # não sobrescreve sem querer: gera outro nome
        st.delete(nome)
        self.assertFalse(st.exists(nome))
        self.assertEqual(ArquivoPrivado.objects.count(), 1)


class EscolherEmpresaAoEntrarTest(TestCase):
    """O escritório entra e cai na lista de empresas; a dona vai direto ao que é dela."""

    def setUp(self):
        from folha.tests import fabrica
        self.emp = fabrica.empresa()
        get_user_model().objects.create_user("escritorio", password="Senha-Teste-1", is_staff=True)
        get_user_model().objects.create_user("dona", password="Senha-Teste-1")

    def entrar(self, nome, url="/entrar/"):
        return self.client.post(url, {"username": nome, "password": "Senha-Teste-1"})

    def test_escritorio_cai_na_lista_e_ve_escritorio_no_menu_da_conta(self):
        self.assertRedirects(self.entrar("escritorio"), reverse("empresas:lista"))
        self.assertContains(self.client.get(reverse("empresas:lista")), "Escolha a empresa</option>")
        self.client.post(reverse("empresas:selecionar", args=[self.emp.pk]))
        lista = self.client.get(reverse("empresas:lista"))
        self.assertContains(lista, "Aberta agora")
        self.assertNotContains(lista, "Escolha a empresa</option>")
        self.assertContains(self.client.get("/"), "Escritório")

    def test_link_com_next_continua_valendo(self):
        self.assertRedirects(self.entrar("escritorio", "/entrar/?next=/funcionarios/"), "/funcionarios/",
                             fetch_redirect_response=False)

    def test_dona_nao_vai_para_a_lista(self):
        self.assertNotEqual(self.entrar("dona")["Location"], reverse("empresas:lista"))


class BuscarNaReceitaTest(TestCase):
    """Nova empresa com ?cnpj= preenche os campos com a consulta; o CNPJ não sai sem ser válido."""

    DADOS = {"razao_social": "DOCES DA ANA LTDA", "nome_fantasia": "", "cnae": "1091102", "municipio": "CUIABA",
             "uf": "MT", "logradouro": "RUA DAS FLORES", "numero": "10", "complemento": "", "bairro": "CENTRO",
             "cep": "78005000"}

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("escritorio", password="x", is_staff=True))

    def test_preenche_com_a_receita(self):
        with patch("empresas.views.consultar_cnpj", return_value=self.DADOS) as consulta:
            resp = self.client.get(reverse("empresas:nova"), {"cnpj": "11.222.333/0001-81"})
        consulta.assert_called_once_with("11222333000181")
        self.assertContains(resp, 'value="DOCES DA ANA LTDA"')
        self.assertContains(resp, 'value="RUA DAS FLORES"')

    def test_cnpj_invalido_nao_consulta(self):
        with patch("empresas.views.consultar_cnpj") as consulta:
            resp = self.client.get(reverse("empresas:nova"), {"cnpj": "11.111.111/1111-11"})
        consulta.assert_not_called()
        self.assertContains(resp, "CNPJ inválido")
