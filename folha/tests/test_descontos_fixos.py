"""Descontos fixos: cadastro no funcionário e lançamento na folha do mês pelo botão."""

from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from folha.forms import DescontoFixoForm
from folha.models import DescontoFixo, Holerite, Lancamento, Rubrica
from folha.servico import calcular_competencia

from .fabrica import competencia, empresa, funcionario


class DescontosFixosTests(TestCase):
    def setUp(self):
        self.e = empresa()
        self.f = funcionario(self.e)
        self.rub = Rubrica.objects.create(empresa=self.e, codigo="9800", descricao="Empréstimo consignado", tipo=2,
                                          natureza="9253", inc_cp="00", inc_irrf="9", inc_fgts="00")
        self.comp = competencia(self.e, ano=2026, mes=10)
        User.objects.create_superuser("adm", "adm@example.com", "x")
        self.client.login(username="adm", password="x")
        self.client.post(reverse("empresas:selecionar", args=[self.e.pk]))

    def test_parcela_em(self):
        d = DescontoFixo(funcionario=self.f, rubrica=self.rub, valor=1, ano_inicio=2026, mes_inicio=11, parcelas=3)
        self.assertEqual([d.parcela_em(2026, m) for m in (10, 11, 12)], [None, 1, 2])
        self.assertEqual((d.parcela_em(2027, 1), d.parcela_em(2027, 2)), (3, None))
        d.parcelas = None
        self.assertEqual(d.parcela_em(2030, 5), 43)

    def test_cadastra_lanca_sem_duplicar_e_desconta_do_liquido(self):
        r = self.client.post(reverse("folha:desconto_novo", args=[self.f.pk]), {
            "rubrica": self.rub.pk, "valor": "250.00", "ano_inicio": 2026, "mes_inicio": 9, "parcelas": 10})
        self.assertEqual(r.status_code, 302)
        DescontoFixo.objects.create(funcionario=self.f, rubrica=self.rub, valor=99, ano_inicio=2026, mes_inicio=1,
                                    parcelas=3)  # já terminou em março
        calcular_competencia(self.comp)
        antes = Holerite.objects.get(competencia=self.comp, funcionario=self.f).liquido

        url = reverse("folha:descontos_lancar", args=[self.comp.pk])
        self.client.post(url)
        self.client.post(url)
        lancs = Lancamento.objects.filter(competencia=self.comp)
        self.assertEqual(lancs.count(), 1)
        self.assertEqual(lancs.get().valor, Decimal("250.00"))
        self.assertIn("parcela 2 de 10", lancs.get().observacao)

        calcular_competencia(self.comp)
        depois = Holerite.objects.get(competencia=self.comp, funcionario=self.f).liquido
        self.assertEqual(antes - depois, Decimal("250.00"))

    def test_so_rubricas_de_desconto_livre(self):
        qs = DescontoFixoForm(empresa=self.e).fields["rubrica"].queryset
        self.assertIn(self.rub, qs)
        self.assertFalse(qs.filter(papel__in=["inss", "irrf", "vale_transporte"]).exists())
        self.assertFalse(qs.filter(tipo=1).exists())

    def test_funcionario_de_outra_empresa_da_404(self):
        outra = empresa(razao_social="Outra", nr_insc="42.127.447/0001-76")
        estranho = funcionario(outra, cpf="390.533.447-05", matricula="0009")
        r = self.client.post(reverse("folha:desconto_novo", args=[estranho.pk]), {
            "rubrica": self.rub.pk, "valor": "10", "ano_inicio": 2026, "mes_inicio": 1})
        self.assertEqual(r.status_code, 404)
        self.assertFalse(DescontoFixo.objects.exists())

    def test_ficha_e_folha_mostram(self):
        DescontoFixo.objects.create(funcionario=self.f, rubrica=self.rub, valor=50, ano_inicio=2026, mes_inicio=10)
        self.assertContains(self.client.get(reverse("pessoal:detalhe", args=[self.f.pk])), "Empréstimo consignado")
        self.assertContains(self.client.get(reverse("folha:competencia", args=[self.comp.pk])),
                            "Lançar descontos fixos (1)")

    def test_excluir_tira_da_folha_aberta_e_mantem_na_fechada(self):
        fechada = competencia(self.e, ano=2026, mes=9)
        d = DescontoFixo.objects.create(funcionario=self.f, rubrica=self.rub, valor=80, ano_inicio=2026, mes_inicio=9)
        for comp in (fechada, self.comp):
            Lancamento.objects.create(competencia=comp, funcionario=self.f, rubrica=self.rub, valor=80, origem=d)
        fechada.status = "fechada"
        fechada.save(update_fields=["status"])
        self.client.post(reverse("folha:desconto_excluir", args=[d.pk]))
        self.assertFalse(Lancamento.objects.filter(competencia=self.comp).exists())
        self.assertTrue(Lancamento.objects.filter(competencia=fechada).exists())

    def test_copia_de_seguranca_leva_os_descontos_fixos(self):
        import io
        import zipfile

        DescontoFixo.objects.create(funcionario=self.f, rubrica=self.rub, valor=50, ano_inicio=2026, mes_inicio=10,
                                    observacao="Banco X")
        r = self.client.post(f"/empresas/{self.e.pk}/copia/")
        z = zipfile.ZipFile(io.BytesIO(r.content))
        self.assertIn("Banco X", z.read("descontos_fixos.csv").decode("utf-8-sig"))
