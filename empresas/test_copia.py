from django.contrib.auth import get_user_model
import io
import zipfile

from django.core.management import call_command
from django.test import TestCase

from pessoal.models import Funcionario
from portal.tests.fabrica import dona

from .models import Empresa


class CopiaDosDadosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("dados_demo", verbosity=0)
        get_user_model().objects.create_superuser("admin", "", "admin")  # o demo não cria mais usuário
        cls.empresa = Empresa.objects.first()

    def baixar(self):
        return self.client.post(f"/empresas/{self.empresa.pk}/copia/")

    def test_escritorio_baixa_um_zip_com_os_cadastros(self):
        self.client.login(username="admin", password="admin")
        r = self.baixar()
        self.assertEqual(r["Content-Type"], "application/zip")
        z = zipfile.ZipFile(io.BytesIO(r.content))
        self.assertIn("LEIA-ME.txt", z.namelist())
        linhas = z.read("funcionarios.csv").decode("utf-8-sig").splitlines()
        self.assertEqual(len(linhas) - 1, Funcionario.objects.filter(empresa=self.empresa).count())
        self.assertTrue(z.read("holerites.csv"))

    def test_nunca_leva_certificado_nem_senha(self):
        self.client.login(username="admin", password="admin")
        z = zipfile.ZipFile(io.BytesIO(self.baixar().content))
        cabecalho = z.read("empresa.csv").decode("utf-8-sig").splitlines()[0]
        self.assertNotIn("certificado", cabecalho)
        for nome in (n for n in z.namelist() if n.endswith(".csv")):
            colunas = z.read(nome).decode("utf-8-sig").splitlines()[0].split(";")
            self.assertFalse({"xml", "xml_assinado", "pdf", "certificado_senha_cifrada"} & set(colunas), nome)

    def test_so_o_escritorio_baixa_e_so_por_post(self):
        self.client.login(username="admin", password="admin")
        self.assertEqual(self.client.get(f"/empresas/{self.empresa.pk}/copia/").status_code, 405)
        self.client.logout()
        self.assertIn(self.baixar().status_code, (302, 403))
        self.client.force_login(dona(self.empresa))
        self.assertEqual(self.baixar().status_code, 403)
