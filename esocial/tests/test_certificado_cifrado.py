"""O arquivo do certificado A1 fica cifrado onde é guardado (banco ou disco); o envio decifra só na hora."""

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from esocial.servico import certificado_da_empresa
from folha.tests import fabrica

from .certificado_teste import gerar_pfx


@override_settings(PRIVATE_MEDIA_ROOT="/tmp/folhaweb-testes-media")
class CertificadoCifradoTest(TestCase):
    def setUp(self):
        self.emp = fabrica.empresa()
        self.pfx = gerar_pfx("1234")

    def guardado(self) -> bytes:
        self.emp.refresh_from_db()
        with self.emp.certificado.open("rb") as fh:
            return fh.read()

    def test_tela_guarda_cifrado_e_o_envio_abre(self):
        self.client.force_login(User.objects.create_user("escritorio-teste", password="x", is_staff=True))
        r = self.client.post(f"/empresas/{self.emp.pk}/certificado/",
                             {"arquivo": SimpleUploadedFile("a1.pfx", self.pfx), "senha": "1234"})
        self.assertEqual(r.status_code, 302)
        self.assertNotEqual(self.guardado(), self.pfx)
        self.assertNotIn(self.pfx[:64], self.guardado())
        self.assertFalse(certificado_da_empresa(self.emp).vencido)

    def test_certificado_antigo_sem_cifra_abre_e_passa_a_ser_cifrado(self):
        self.emp.certificado.save("antigo.pfx", ContentFile(self.pfx), save=False)
        self.emp.definir_senha_certificado("1234")
        self.emp.save()
        self.assertEqual(self.guardado(), self.pfx)
        self.assertFalse(certificado_da_empresa(self.emp).vencido)
        self.assertNotEqual(self.guardado(), self.pfx)
        self.assertFalse(certificado_da_empresa(self.emp).vencido)
