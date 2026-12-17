from decimal import Decimal as D
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from folha.models import Lancamento, criar_rubricas_padrao

from . import fabrica

PLANILHA = (
    "CPF;Rubrica;Quantidade;Valor;Observação\n"
    "529.982.247-25;1010;5,5;;plantão\n"
    "0001;Outros proventos;;1.234,56;\n"
).encode("utf-8")


@override_settings(FOLHA_IMPORTAR_LANCAMENTOS=True)
class ImportarLancamentosTest(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("dp", password="x", is_staff=True))
        self.emp = fabrica.empresa()
        criar_rubricas_padrao(self.emp)
        self.func = fabrica.funcionario(self.emp)  # CPF 529.982.247-25, matrícula 0001
        self.comp = fabrica.competencia(self.emp)
        self.url = reverse("folha:importar_lancamentos", args=[self.comp.pk])

    def enviar(self, conteudo=PLANILHA, nome="mes.csv"):
        return self.client.post(self.url, {"arquivo": SimpleUploadedFile(nome, conteudo)})

    def test_previa_nao_grava_e_confirmar_grava(self):
        resp = self.enviar()
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Lancamento.objects.exists())
        self.assertEqual(resp.context["resumo"]["incluir"], 2)
        resp = self.client.post(self.url, {"confirmar": "1"})
        self.assertRedirects(resp, reverse("folha:competencia", args=[self.comp.pk]))
        he = Lancamento.objects.get(rubrica__codigo="1010")
        self.assertEqual(he.quantidade, D("5.5"))
        self.assertEqual(he.observacao, "plantão")
        self.assertEqual(Lancamento.objects.get(rubrica__codigo="1099").valor, D("1234.56"))
        self.comp.refresh_from_db()
        self.assertEqual(self.comp.status, "aberta")

    def test_mesmo_arquivo_duas_vezes_nao_duplica(self):
        self.enviar()
        self.client.post(self.url, {"confirmar": "1"})
        resp = self.enviar()
        self.assertEqual(resp.context["resumo"]["incluir"], 0)
        self.assertEqual(resp.context["resumo"]["ja_existe"], 2)
        self.client.post(self.url, {"confirmar": "1"})
        self.assertEqual(Lancamento.objects.count(), 2)

    def test_linha_com_erro_trava_tudo(self):
        ruim = PLANILHA + "999.999.999-99;1010;2;;\n".encode() + "0001;1010;;;\n".encode()
        resp = self.enviar(ruim)
        erros = [l.erros for l in resp.context["linhas"] if l.erros]
        self.assertEqual(len(erros), 2)  # funcionário que não existe e hora extra sem quantidade
        self.client.post(self.url, {"confirmar": "1"})
        self.assertFalse(Lancamento.objects.exists())

    def test_planilha_xlsx(self):
        from openpyxl import Workbook

        wb = Workbook()
        wb.active.append(["Matrícula", "Rubrica", "Quantidade"])
        wb.active.append(["0001", "1010", 3])
        arq = BytesIO()
        wb.save(arq)
        self.enviar(arq.getvalue(), "mes.xlsx")
        self.client.post(self.url, {"confirmar": "1"})
        self.assertEqual(Lancamento.objects.get().quantidade, D("3"))

    def test_folha_fechada_nao_aceita(self):
        self.comp.status = "fechada"
        self.comp.save()
        self.enviar()
        self.client.post(self.url, {"confirmar": "1"})
        self.assertFalse(Lancamento.objects.exists())

    @override_settings(FOLHA_IMPORTAR_LANCAMENTOS=False)
    def test_desligada_por_padrao(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_linha_sem_cpf_nem_matricula(self):
        resp = self.enviar(PLANILHA + ";1010;2;;\n".encode())
        self.assertIn("Informe o CPF ou a matrícula.", resp.context["linhas"][-1].erros)

    def test_cliente_do_portal_nao_importa(self):
        from empresas.models import Acesso

        dona = get_user_model().objects.create_user("dona", password="x")
        Acesso.objects.create(usuario=dona, empresa=self.emp)
        self.client.force_login(dona)
        self.assertNotEqual(self.enviar().status_code, 200)
        self.assertFalse(Lancamento.objects.exists())
