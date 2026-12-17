"""Exportar e importar funcionários por planilha. Só dados inventados: o repositório é público."""

import io
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from esocial.models import Evento
from esocial.servico import gerar_admissao
from folha.tests import fabrica
from pessoal.models import Funcionario

CABECALHO = ["matricula", "Nome", "CPF", "Data de nascimento", "Sexo", "CEP", "Logradouro",
             "Código IBGE do município", "UF", "Data de admissão", "Cargo", "Salário mensal"]
NOVA = ["0002", "Ana Teste", "123.456.789-09", "15/08/1995", "Feminino", "1310100", "Rua Exemplo",
        "3550308", "SP", "01/09/2026", "padeiro", "2.500,00"]


def csv_arquivo(*linhas, nome="funcionarios.csv"):
    texto = "\n".join(";".join(l) for l in linhas)
    return SimpleUploadedFile(nome, texto.encode("utf-8-sig"), content_type="text/csv")


class PlanilhaFuncionariosTest(TestCase):
    def setUp(self):
        self.emp = fabrica.empresa(envio_automatico=True)
        self.maria = fabrica.funcionario(self.emp, tipo_jornada=9)  # mudança de contrato depois de 16/12/2026: tipo 3 é recusado
        self.user = get_user_model().objects.create_user("escritorio", password="x", is_staff=True)
        self.client.force_login(self.user)
        self.ativar(self.emp)
        self.url = reverse("pessoal:importar")

    def ativar(self, emp):
        sessao = self.client.session
        sessao["empresa_id"] = emp.pk
        sessao.save()

    def enviar(self, arquivo, **extra):
        return self.client.post(self.url, {"arquivo": arquivo, **extra})

    def confirmar(self):
        return self.client.post(self.url, {"confirmar": "1"})

    def test_exporta_xlsx_e_csv_so_da_empresa_ativa(self):
        self.maria.complemento = "=2+3"  # texto que o Excel executaria como fórmula
        self.maria.save()
        outra = fabrica.empresa(razao_social="Outra LTDA", nr_insc="11.444.777/0001-61")
        fabrica.funcionario(outra, nome="Pessoa De Outra Empresa", cpf="111.444.777-35")
        resp = self.client.get(reverse("pessoal:exportar"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("attachment", resp["Content-Disposition"])
        linhas = list(load_workbook(io.BytesIO(resp.content)).active.iter_rows(values_only=True))
        self.assertIn("CPF", linhas[0])
        self.assertEqual(len(linhas), 2)
        self.assertIn("Maria da Silva", linhas[1])
        self.assertIn("529.982.247-25", linhas[1])
        self.assertIn("Padeiro", linhas[1])
        self.assertIn("'=2+3", linhas[1])

        texto = self.client.get(reverse("pessoal:exportar"), {"formato": "csv"}).content.decode("utf-8-sig")
        self.assertIn("Matrícula;Nome;CPF", texto)
        self.assertIn("529.982.247-25", texto)
        self.assertIn("3000,00", texto)
        self.assertIn("01/03/2025", texto)
        self.assertIn(";'=2+3;", texto)
        self.assertNotIn("Outra Empresa", texto)

    def test_importa_novo_com_previa_e_sem_mandar_ao_esocial(self):
        resp = self.enviar(csv_arquivo(CABECALHO, NOVA), ja_no_esocial="on")
        self.assertContains(resp, "Cadastrar")
        self.assertContains(resp, "Confirmar e gravar")
        self.assertFalse(Funcionario.objects.filter(cpf="12345678909").exists())  # prévia não grava

        resp = self.confirmar()
        self.assertRedirects(resp, reverse("pessoal:lista"))
        ana = Funcionario.objects.get(empresa=self.emp, cpf="12345678909")
        self.assertEqual(ana.salario, Decimal("2500.00"))
        self.assertEqual(ana.cep, "01310100")  # zero da frente devolvido
        self.assertEqual(ana.sexo, "F")
        self.assertEqual(ana.cargo, self.maria.cargo)
        self.assertTrue(ana.esocial_ja_cadastrado)
        self.assertEqual(Evento.objects.count(), 0)  # envio automático ligado, mas importar não envia

    def test_atualiza_pelo_cpf_sem_apagar_o_que_esta_vazio(self):
        resp = self.enviar(csv_arquivo(["CPF", "Salário mensal", "E-mail"], ["52998224725", "3.500,00", ""]))
        self.assertContains(resp, "Atualizar")
        self.assertContains(resp, "Salário mensal")
        self.confirmar()
        self.maria.refresh_from_db()
        self.assertEqual(self.maria.salario, Decimal("3500.00"))
        self.assertEqual(self.maria.email, "maria@example.com")
        self.assertEqual(Funcionario.objects.count(), 1)

    def test_previa_mostra_erros_por_linha_e_nao_grava(self):
        cpf_errado = NOVA[:2] + ["111.111.111-12"] + NOVA[3:]
        data_errada = ["0003", "Bia Teste", "111.444.777-35", "31/02/1990"] + NOVA[4:]
        sem_cargo = NOVA[:10] + ["Astronauta", "2000"]
        resp = self.enviar(csv_arquivo(CABECALHO, cpf_errado, data_errada, sem_cargo))
        self.assertContains(resp, "CPF inválido")
        self.assertContains(resp, "Data de nascimento")
        self.assertContains(resp, "Astronauta")
        self.assertContains(resp, "Matrícula repetida na planilha")
        self.assertNotContains(resp, "Confirmar e gravar")
        linhas = resp.context["linhas"]
        self.assertEqual([l.numero for l in linhas if l.erros], [2, 3, 4])

        self.confirmar()  # mesmo forçando, nada é gravado enquanto houver erro
        self.assertEqual(Funcionario.objects.count(), 1)

    def test_importa_a_planilha_exportada_em_xlsx(self):
        wb = load_workbook(io.BytesIO(self.client.get(reverse("pessoal:exportar")).content))
        ws = wb.active
        ws.cell(row=2, column=list(ws[1]).index(next(c for c in ws[1] if c.value == "Salário mensal")) + 1, value=4100)
        saida = io.BytesIO()
        wb.save(saida)
        resp = self.enviar(SimpleUploadedFile("funcionarios.xlsx", saida.getvalue()))
        self.assertEqual([(l.acao, l.erros) for l in resp.context["linhas"]], [("atualizar", [])])
        self.assertEqual(resp.context["linhas"][0].mudancas, ["Salário mensal"])
        self.confirmar()
        self.maria.refresh_from_db()
        self.assertEqual(self.maria.salario, Decimal("4100.00"))

    def test_nunca_mistura_empresas(self):
        outra = fabrica.empresa(razao_social="Outra LTDA", nr_insc="11.444.777/0001-61")
        # Mesmo CPF em outra empresa não é atualizado: na empresa ativa é um cadastro novo.
        fabrica.funcionario(outra, cpf="123.456.789-09", salario=Decimal("1000"))
        resp = self.enviar(csv_arquivo(CABECALHO, NOVA))
        self.assertEqual(resp.context["linhas"][0].acao, "criar")

        # Trocou a empresa ativa entre a prévia e a confirmação: não grava.
        self.ativar(outra)
        resp = self.confirmar()
        self.assertRedirects(resp, self.url)
        self.assertFalse(Funcionario.objects.filter(empresa=self.emp, cpf="12345678909").exists())
        self.assertEqual(Funcionario.objects.get(empresa=outra, cpf="12345678909").salario, Decimal("1000"))

    def test_so_equipe_do_escritorio(self):
        # Quem não é do escritório nem chega às telas (PortalMiddleware): abrir vai para o portal, enviar dá 403.
        self.client.force_login(get_user_model().objects.create_user("cliente", password="x"))
        for url in (reverse("pessoal:exportar"), self.url, reverse("pessoal:lista")):
            self.assertRedirects(self.client.get(url), "/cliente/", fetch_redirect_response=False)
        self.assertEqual(self.enviar(csv_arquivo(CABECALHO, NOVA)).status_code, 403)


class EdicaoVaiAoESocialTest(TestCase):
    """Salvar a edição manda ao eSocial o que mudou: S-2205 (dados pessoais) ou S-2206 (contrato)."""

    def setUp(self):
        self.emp = fabrica.empresa()
        self.func = fabrica.funcionario(self.emp)
        Evento.objects.filter(pk=gerar_admissao(self.func).pk).update(status="aceito")
        self.client.force_login(get_user_model().objects.create_user("escritorio", password="x", is_staff=True))
        sessao = self.client.session
        sessao["empresa_id"] = self.emp.pk
        sessao.save()
        self.url = f"/funcionarios/{self.func.pk}/editar/"

    def dados(self, **mudar):
        form = self.client.get(self.url).context["form"]
        return {**{n: v for n in form.fields if (v := form[n].value()) is not None}, **mudar}

    def test_salario_vai_como_s2206_na_data_da_mudanca(self):
        r = self.client.post(self.url, self.dados(salario="3300.00", alteracao_em="2026-11-01"))
        self.assertEqual(r.status_code, 302)
        ev = Evento.objects.get(tipo="S-2206")
        self.assertEqual(ev.chave, f"S-2206:func:{self.func.pk}:2026-11-01")
        self.assertIn("<vrSalFx>3300.00</vrSalFx>", ev.xml)

    def test_endereco_vai_como_s2205(self):
        self.client.post(self.url, self.dados(logradouro="Rua Nova"))
        self.assertEqual(list(Evento.objects.filter(tipo__in=["S-2205", "S-2206"]).values_list("tipo", flat=True)),
                         ["S-2205"])

    def test_pix_nao_vai_ao_esocial(self):
        self.client.post(self.url, self.dados(chave_pix="pix-inventado"))
        self.assertFalse(Evento.objects.filter(tipo__in=["S-2205", "S-2206"]).exists())

    def test_sem_envio_automatico_nada_vai(self):
        self.emp.envio_automatico = False
        self.emp.save()
        self.client.post(self.url, self.dados(salario="3300.00"))
        self.assertFalse(Evento.objects.filter(tipo="S-2206").exists())

    def test_data_da_mudanca_antes_da_admissao(self):
        r = self.client.post(self.url, self.dados(salario="3300.00", alteracao_em="2025-02-28"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("alteracao_em", r.context["form"].errors)


class ContratoDeTrabalhoTest(TestCase):
    def setUp(self):
        from datetime import date
        self.emp = fabrica.empresa()
        self.f = fabrica.funcionario(self.emp)
        self.f.data_admissao, self.f.tipo_contrato, self.f.data_termino = date(2026, 12, 15), 2, date(2027, 1, 28)
        self.f.save()
        self.client.force_login(get_user_model().objects.create_user("escritorio", password="x", is_staff=True))
        sessao = self.client.session
        sessao["empresa_id"] = self.emp.pk
        sessao.save()

    def abrir(self, doc):
        return self.client.get(reverse("pessoal:documento", args=[self.f.pk, doc])).content.decode()

    def test_experiencia_traz_prazo_e_prorrogacao(self):
        html = self.abrir("contrato-experiencia")
        self.assertIn("45 dias", html)
        self.assertIn("28/01/2027", html)
        self.assertIn("Prorrogação", html)
        self.assertIn(self.f.cargo.cbo, html)

    def test_prazo_indeterminado_sem_clausula_de_experiencia(self):
        html = self.abrir("contrato-trabalho")
        self.assertIn("por prazo indeterminado", html)
        self.assertNotIn("Prorrogação", html)

    def test_endereco_da_empresa_no_contrato(self):
        self.assertIn("com sede em ____", self.abrir("contrato-trabalho"))
        self.emp.logradouro, self.emp.numero, self.emp.bairro, self.emp.cep = "Rua das Flores", "10", "Centro", "78005-000"
        self.emp.municipio, self.emp.uf = "Cuiabá", "MT"
        self.emp.save()
        self.assertIn("com sede em Rua das Flores, 10, Centro, Cuiabá/MT, CEP 78005-000", self.abrir("contrato-trabalho"))

    def test_cliente_nao_abre(self):
        self.client.force_login(get_user_model().objects.create_user("cliente", password="x"))
        resp = self.client.get(reverse("pessoal:documento", args=[self.f.pk, "contrato-trabalho"]))
        self.assertNotEqual(resp.status_code, 200)


class BuscarCepTest(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("escritorio", password="x", is_staff=True))

    def test_devolve_endereco_com_codigo_ibge(self):
        from unittest import mock
        resposta = mock.Mock(status_code=200, json=lambda: {
            "cep": "78005-000", "logradouro": "Rua das Flores", "bairro": "Centro", "localidade": "Cuiabá",
            "uf": "MT", "ibge": "5103403"})
        with mock.patch("requests.get", return_value=resposta) as get:
            d = self.client.get(reverse("pessoal:cep", args=["78005-000"])).json()
        self.assertIn("/78005000/", get.call_args.args[0])
        self.assertEqual(d["cod_municipio"], "5103403")
        self.assertEqual(d["logradouro"], "Rua das Flores")

    def test_cep_inexistente_ou_fora_do_ar(self):
        from unittest import mock
        with mock.patch("requests.get", return_value=mock.Mock(status_code=200, json=lambda: {"erro": "true"})):
            self.assertEqual(self.client.get(reverse("pessoal:cep", args=["99999999"])).json(), {})
        with mock.patch("requests.get", side_effect=OSError):
            self.assertEqual(self.client.get(reverse("pessoal:cep", args=["78005000"])).json(), {})
        self.assertEqual(self.client.get(reverse("pessoal:cep", args=["123"])).status_code, 400)


class NomeProprioTest(TestCase):
    def test_arruma_maiusculas_e_minusculas(self):
        from pessoal.models import nome_proprio
        self.assertEqual(nome_proprio("GABRIELLY DA SILVA DOS SANTOS"), "Gabrielly da Silva dos Santos")
        self.assertEqual(nome_proprio("sofia  lemes soares"), "Sofia Lemes Soares")
        self.assertEqual(nome_proprio("ana-maria DE souza e silva"), "Ana-Maria de Souza e Silva")
        self.assertEqual(nome_proprio("DA COSTA JOÃO"), "Da Costa João")

    def test_grava_arrumado(self):
        f = fabrica.funcionario(fabrica.empresa(), nome="CARLA MENDES")
        f.refresh_from_db()
        self.assertEqual(f.nome, "Carla Mendes")


class CboTest(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("escritorio", password="x", is_staff=True))

    def test_busca_pela_funcao_sem_acento(self):
        from pessoal.cbo import buscar
        self.assertIn("411005", [r["cbo"] for r in buscar("auxiliar escritório")])
        self.assertIn("521110", [r["cbo"] for r in buscar("vendedor varejista")])
        self.assertEqual(buscar("x"), [])
        d = self.client.get(reverse("pessoal:cbo"), {"q": "cozinheiro"}).json()
        self.assertIn("513205", [r["cbo"] for r in d["resultados"]])

    def test_cbo_fora_da_tabela_nao_entra(self):
        from pessoal.forms import CargoForm
        self.assertFalse(CargoForm({"nome": "Caixa", "cbo": "123456"}).is_valid())
        self.assertTrue(CargoForm({"nome": "Caixa", "cbo": "421125"}).is_valid())


class MudarDeEmpresaTest(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("escritorio", password="x", is_staff=True))
        self.errada = fabrica.empresa()
        self.certa = fabrica.empresa(razao_social="Empresa Certa LTDA", nr_insc="42.127.447/0001-76")
        self.f = fabrica.funcionario(self.errada)
        self.client.post(reverse("empresas:selecionar", args=[self.errada.pk]))

    def test_leva_cadastro_e_apaga_folha_aberta(self):
        from folha.models import Holerite
        comp = fabrica.competencia(self.errada)
        Holerite.objects.create(competencia=comp, funcionario=self.f, salario_contratual=1800)
        r = self.client.post(reverse("pessoal:mudar_empresa", args=[self.f.pk]), {"empresa": self.certa.pk})
        self.f.refresh_from_db()
        self.assertEqual(self.f.empresa, self.certa)
        self.assertEqual(self.f.cargo.empresa, self.certa)
        self.assertFalse(Holerite.objects.filter(funcionario=self.f).exists())
        self.assertRedirects(r, reverse("pessoal:detalhe", args=[self.f.pk]))

    def test_so_muda_para_empresa_ativa_e_liberada(self):
        self.certa.situacao, self.certa.ativa = "em_analise", False
        self.certa.save()
        self.assertNotContains(self.client.get(reverse("pessoal:detalhe", args=[self.f.pk])), "Empresa Certa LTDA")
        r = self.client.post(reverse("pessoal:mudar_empresa", args=[self.f.pk]), {"empresa": self.certa.pk})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.post(reverse("pessoal:mudar_empresa", args=[self.f.pk]), {"empresa": "abc"}).status_code, 404)
        self.f.refresh_from_db()
        self.assertEqual(self.f.empresa, self.errada)

    def test_trava_depois_de_ir_ao_esocial(self):
        Evento.objects.create(empresa=self.errada, tipo="S-2200", descricao="x", id_evento="ID1", funcionario=self.f,
                              xml="<x/>", status="aceito", ambiente=2)
        self.client.post(reverse("pessoal:mudar_empresa", args=[self.f.pk]), {"empresa": self.certa.pk})
        self.f.refresh_from_db()
        self.assertEqual(self.f.empresa, self.errada)

    def test_cliente_nao_muda(self):
        self.client.force_login(get_user_model().objects.create_user("cliente", password="x"))
        r = self.client.post(reverse("pessoal:mudar_empresa", args=[self.f.pk]), {"empresa": self.certa.pk})
        self.assertIn(r.status_code, (302, 403, 404))
        self.f.refresh_from_db()
        self.assertEqual(self.f.empresa, self.errada)


class FeriasQuitadasFormTest(TestCase):
    def test_data_fora_do_contrato_e_recusada(self):
        from pessoal.forms import FuncionarioForm

        f = fabrica.funcionario(fabrica.empresa())
        dados = {campo: v for campo, v in FuncionarioForm(instance=f).initial.items() if v is not None}
        form = FuncionarioForm({**dados, "ferias_quitadas_ate": "2020-01-01"}, instance=f, empresa=f.empresa)
        form.is_valid()
        self.assertIn("ferias_quitadas_ate", form.errors)
        meio = FuncionarioForm({**dados, "ferias_quitadas_ate": "2025-09-30"}, instance=f, empresa=f.empresa)
        meio.is_valid()
        self.assertIn("ferias_quitadas_ate", meio.errors)  # não é o fim de um período (01/03 a 28/02)
        certo = FuncionarioForm({**dados, "ferias_quitadas_ate": "2026-02-28"}, instance=f, empresa=f.empresa)
        certo.is_valid()
        self.assertNotIn("ferias_quitadas_ate", certo.errors)

    def test_cliente_nao_ve_o_campo(self):
        from pessoal.forms import FuncionarioForm

        self.assertNotIn("ferias_quitadas_ate", FuncionarioForm(escritorio=False).fields)


class JornadaEc141FormTest(TestCase):
    def test_tipo_antigo_recusado_na_admissao_nova(self):
        from pessoal.forms import FuncionarioForm
        from pessoal.models import Funcionario

        f = fabrica.funcionario(fabrica.empresa())
        dados = {campo: v for campo, v in FuncionarioForm(instance=f).initial.items() if v is not None}
        dados.pop("ferias_quitadas_ate", None)
        form = FuncionarioForm({**dados, "tipo_jornada": 3, "descricao_jornada": "Seg a sex 8h-17h", "alteracao_em": "2026-12-20"}, instance=Funcionario.objects.get(pk=f.pk), empresa=f.empresa)
        form.is_valid()
        self.assertIn("tipo_jornada", form.errors)
        ok = FuncionarioForm({**dados, "tipo_jornada": 16, "descricao_jornada": "Seg a sex 8h-17h", "alteracao_em": "2026-12-20"}, instance=Funcionario.objects.get(pk=f.pk), empresa=f.empresa)
        ok.is_valid()
        self.assertNotIn("tipo_jornada", ok.errors)
        so_nome = FuncionarioForm({**dados, "nome": "Maria Souza", "alteracao_em": "2026-12-20"}, instance=Funcionario.objects.get(pk=f.pk), empresa=f.empresa)
        so_nome.is_valid()
        self.assertNotIn("tipo_jornada", so_nome.errors)  # sem mudança de contrato, não trava

    def test_lista_igual_a_tabela_oficial(self):
        from pessoal.models import Funcionario

        rotulos = dict(Funcionario.TIPO_JORNADA)
        self.assertEqual(sorted(rotulos), [2, 3, 4, 5, 6, 7, 9, 13, 14, 15, 16, 17, 18, 19])
        self.assertIn("folga variável", rotulos[3])
        self.assertIn("Turno ininterrupto", rotulos[7])
