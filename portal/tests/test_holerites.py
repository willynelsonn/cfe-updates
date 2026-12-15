from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from empresas.models import Empresa
from folha.models import Competencia
from folha.tests.fabrica import empresa as nova_empresa

from .fabrica import dona


class HoleritesNoPortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("dados_demo", verbosity=0)
        cls.empresa = Empresa.objects.get(razao_social__icontains="Padaria")
        cls.fechada = Competencia.objects.filter(empresa=cls.empresa, holerites__isnull=False).first()
        cls.fechada.status = "fechada"
        cls.fechada.save()
        cls.aberta = Competencia.objects.filter(empresa=cls.empresa, holerites__isnull=False).exclude(
            pk=cls.fechada.pk).first()
        cls.aberta.status = "calculada"
        cls.aberta.save()
        cls.usuaria = dona(cls.empresa)

    def test_dona_ve_so_as_folhas_fechadas(self):
        self.client.force_login(self.usuaria)
        r = self.client.get(reverse("portal:holerites"))
        self.assertContains(r, reverse("portal:holerites_mes", args=[self.fechada.pk]))
        self.assertNotContains(r, reverse("portal:holerites_mes", args=[self.aberta.pk]))

    def test_abre_os_holerites_da_folha_fechada(self):
        self.client.force_login(self.usuaria)
        r = self.client.get(reverse("portal:holerites_mes", args=[self.fechada.pk]))
        self.assertContains(r, "Recibo de Pagamento de Salário")
        self.assertEqual(self.client.get(reverse("portal:holerites_mes", args=[self.aberta.pk])).status_code, 404)

    def test_dona_de_outra_empresa_nao_ve(self):
        outra = nova_empresa(razao_social="Outra LTDA", nr_insc="42.127.447/0001-76")
        self.client.force_login(dona(outra, email="outra@exemplo.com"))
        self.assertEqual(self.client.get(reverse("portal:holerites_mes", args=[self.fechada.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("portal:holerites")), "holerites/%d/" % self.fechada.pk)

    def test_sem_login_vai_para_a_entrada(self):
        self.assertEqual(self.client.get(reverse("portal:holerites")).status_code, 302)
