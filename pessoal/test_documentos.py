from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from empresas.models import Empresa
from folha.tests.fabrica import empresa as nova_empresa
from folha.tests.fabrica import funcionario
from portal.tests.fabrica import dona

from .models import Dependente, Funcionario
from .views import DOCUMENTOS


class DocumentosDoFuncionarioTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("dados_demo", verbosity=0)
        get_user_model().objects.create_superuser("admin", "", "admin")  # o demo não cria mais usuário
        cls.empresa = Empresa.objects.get(razao_social__icontains="Padaria")
        cls.pessoa = Funcionario.objects.filter(empresa=cls.empresa).first()
        Dependente.objects.create(funcionario=cls.pessoa, nome="Filho de Teste", data_nascimento="2015-05-05",
                                  dependente_irrf=True, dependente_salario_familia=True)

    def url(self, doc, pessoa=None):
        return reverse("pessoal:documento", args=[(pessoa or self.pessoa).pk, doc])

    def test_escritorio_abre_todos_com_os_dados_da_pessoa(self):
        self.client.login(username="admin", password="admin")
        for doc, (titulo, _) in DOCUMENTOS.items():
            with self.subTest(doc):
                r = self.client.get(self.url(doc))
                self.assertContains(r, self.pessoa.nome)
                self.assertContains(r, self.empresa.razao_social)
                self.assertContains(r, titulo.upper())

    def test_declaracao_lista_os_dependentes(self):
        self.client.login(username="admin", password="admin")
        self.assertContains(self.client.get(self.url("declaracao-dependentes")), "Filho de Teste")

    def test_documento_que_nao_existe_da_404(self):
        self.client.login(username="admin", password="admin")
        self.assertEqual(self.client.get(self.url("inventado")).status_code, 404)

    def test_funcionario_de_outra_empresa_da_404(self):
        outra = nova_empresa(razao_social="Outra LTDA", nr_insc="42.127.447/0001-76")
        estranho = funcionario(outra)
        self.client.login(username="admin", password="admin")
        self.client.post(reverse("empresas:selecionar", args=[self.empresa.pk]))  # trabalhando na Padaria
        self.assertEqual(self.client.get(self.url("aviso-previo", estranho)).status_code, 404)
        self.assertEqual(self.client.get(self.url("aviso-previo")).status_code, 200)

    def test_cliente_nao_abre(self):
        self.client.force_login(dona(self.empresa))
        self.assertIn(self.client.get(self.url("aviso-previo")).status_code, (302, 403))

    def test_botoes_na_ficha_so_para_o_escritorio(self):
        self.client.login(username="admin", password="admin")
        r = self.client.get(reverse("pessoal:detalhe", args=[self.pessoa.pk]))
        self.assertContains(r, self.url("carta-dispensa"))
