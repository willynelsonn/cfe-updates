from datetime import date, timedelta

from django import forms

from empresas.validators import cnpj_valido, normalizar_cnpj
from pessoal.models import Funcionario
from portal.anexos import tipo_do_arquivo

from . import calculo as c
from .feriados import feriados
from .conformidade import CRITICO, problemas_ferias
from .models import Competencia, Convencao, DescontoFixo, Ferias, Lancamento, PagamentoAutonomo, Rubrica

DATA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class RubricaForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.conf import settings

        if not settings.FOLHA_MEDIA_NOVA:  # desligada: marcar não teria efeito e enganaria
            self.fields.pop("entra_na_media", None)

    class Meta:
        model = Rubrica
        fields = ["codigo", "descricao", "tipo", "natureza", "inc_cp", "inc_irrf", "inc_fgts", "papel", "ativa",
                  "entra_na_media"]


class CompetenciaForm(forms.ModelForm):
    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa

    class Meta:
        model = Competencia
        fields = ["ano", "mes", "feriados", "data_pagamento", "data_adiantamento_13"]
        widgets = {"data_pagamento": DATA, "data_adiantamento_13": DATA}

    def clean_mes(self):
        mes = self.cleaned_data["mes"]
        if not 1 <= mes <= 12:
            raise forms.ValidationError("Mês deve estar entre 1 e 12.")
        return mes

    def clean(self):
        dados = super().clean()
        ano, mes = dados.get("ano"), dados.get("mes")
        if not ano or not mes:
            return dados
        qs = Competencia.objects.filter(empresa=self.empresa, tipo="mensal", ano=ano, mes=mes)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Esta competência já existe.")
        prox = date(ano + (mes == 12), mes % 12 + 1, 1)
        limite = c.quinto_dia_util(prox.year, prox.month, feriados(prox.year, self.empresa))
        pg = dados.get("data_pagamento")
        if pg and pg > limite:
            self.add_error("data_pagamento", f"O salário deve ser pago até o 5º dia útil: {limite:%d/%m/%Y} "
                                             "(CLT art. 459, §1º).")
        ad = dados.get("data_adiantamento_13")
        if ad:
            if (ad.year, ad.month) != (ano, mes):
                self.add_error("data_adiantamento_13", "A 1ª parcela deve ser paga dentro do mês desta competência.")
            elif ad > date(ano, 11, 30):
                self.add_error("data_adiantamento_13", "A 1ª parcela do 13º vence em 30/11 (Lei 4.749/1965, art. 2º).")
        return dados


class DescontoFixoForm(forms.ModelForm):
    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Só descontos de lançamento livre: os calculados (INSS, IRRF, VT...) não podem se repetir à mão.
        self.fields["rubrica"].queryset = Rubrica.objects.filter(empresa=empresa, ativa=True, tipo=2, papel="")
        self.fields["rubrica"].help_text = "Falta a rubrica? Cadastre em Rubricas, como desconto."
        if not self.is_bound:
            hoje = date.today()
            self.initial.setdefault("ano_inicio", hoje.year)
            self.initial.setdefault("mes_inicio", hoje.month)

    class Meta:
        model = DescontoFixo
        fields = ["rubrica", "valor", "ano_inicio", "mes_inicio", "parcelas", "observacao"]

    def clean(self):
        dados = super().clean()
        if dados.get("valor") is not None and dados["valor"] <= 0:
            self.add_error("valor", "Informe um valor maior que zero.")
        if dados.get("mes_inicio") and not 1 <= dados["mes_inicio"] <= 12:
            self.add_error("mes_inicio", "Mês de 1 a 12.")
        if dados.get("ano_inicio") and not 2000 <= dados["ano_inicio"] <= 2100:
            self.add_error("ano_inicio", "Ano inválido.")
        if dados.get("parcelas") == 0:
            self.add_error("parcelas", "Deixe vazio ou informe pelo menos 1 parcela.")
        return dados


class LancamentoForm(forms.ModelForm):
    def __init__(self, *args, competencia=None, **kwargs):
        from .servico import PAPEIS_AUTOMATICOS

        super().__init__(*args, **kwargs)
        empresa = competencia.empresa
        self.fields["funcionario"].queryset = Funcionario.objects.filter(empresa=empresa).order_by("nome")
        self.fields["rubrica"].queryset = Rubrica.objects.filter(empresa=empresa, ativa=True).exclude(
            papel__in=PAPEIS_AUTOMATICOS
        )

    class Meta:
        model = Lancamento
        fields = ["funcionario", "rubrica", "quantidade", "valor", "observacao"]

    def clean(self):
        dados = super().clean()
        rub = dados.get("rubrica")
        if rub and rub.papel in {"he50", "he100", "ad_noturno", "faltas", "dsr_faltas"}:
            if not dados.get("quantidade"):
                raise forms.ValidationError("Informe a quantidade (horas ou dias) para esta rubrica.")
        elif rub and dados.get("valor") is None:
            raise forms.ValidationError("Informe o valor em R$ para esta rubrica.")
        return dados


class FechamentoForm(forms.Form):
    transmitir_dctfweb = forms.BooleanField(
        label="Transmitir a DCTFWeb automaticamente depois do fechamento", required=False, initial=True,
        help_text="Recomendado. Sem isso, é preciso entrar no e-CAC e transmitir a DCTFWeb manualmente.",
    )


class FeriasForm(forms.ModelForm):
    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["funcionario"].queryset = Funcionario.objects.filter(
            empresa=empresa, data_desligamento__isnull=True
        ).exclude(categoria__in=("723", "901")).order_by("nome")
        for campo in ("data_pagamento", "data_aviso"):
            self.fields[campo].required = False
            self.fields[campo].help_text += " Deixe em branco para o sistema sugerir."

    class Meta:
        model = Ferias
        fields = ["funcionario", "aquisitivo_inicio", "aquisitivo_fim", "faltas_injustificadas", "inicio", "dias",
                  "dias_abono", "data_pagamento", "data_aviso"]
        widgets = {f: DATA for f in ("aquisitivo_inicio", "aquisitivo_fim", "inicio", "data_pagamento", "data_aviso")}

    def clean(self):
        dados = super().clean()
        inicio = dados.get("inicio")
        if not inicio or not dados.get("funcionario") or not dados.get("dias"):
            return dados
        if not dados.get("data_pagamento"):
            fun = dados["funcionario"]
            dados["data_pagamento"] = c.dia_util_anterior(inicio - timedelta(days=2), feriados(inicio.year, fun.empresa))
        if not dados.get("data_aviso"):
            dados["data_aviso"] = inicio - timedelta(days=30)
        tmp = Ferias(**{k: v for k, v in dados.items() if k in {f.name for f in Ferias._meta.fields}})
        tmp.pk = self.instance.pk
        criticos = [p for p in problemas_ferias(tmp) if p[0] == CRITICO]
        for _, titulo, detalhe, base in criticos:
            self.add_error(None, f"{titulo.capitalize()}: {detalhe} ({base})")
        return dados

    def save(self, commit=True):
        self.instance.data_pagamento = self.cleaned_data["data_pagamento"]
        self.instance.data_aviso = self.cleaned_data["data_aviso"]
        return super().save(commit)


class RescisaoForm(forms.ModelForm):
    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["funcionario"].queryset = Funcionario.objects.filter(
            empresa=empresa, data_desligamento__isnull=True
        ).exclude(categoria__in=("723", "901")).order_by("nome")
        self.fields["data_pagamento"].required = False
        self.fields["data_pagamento"].help_text += " Deixe em branco para usar o último dia do prazo."

    class Meta:
        from .models import Rescisao

        model = Rescisao
        fields = ["funcionario", "motivo", "tipo_aviso", "data_aviso", "data_desligamento", "data_pagamento",
                  "saldo_fgts", "faltas_periodo_ferias"]
        widgets = {f: DATA for f in ("data_aviso", "data_desligamento", "data_pagamento")}

    def clean(self):
        dados = super().clean()
        f, deslig = dados.get("funcionario"), dados.get("data_desligamento")
        if not f or not deslig:
            return dados
        if deslig < f.data_admissao:
            self.add_error("data_desligamento", "O desligamento não pode ser antes da admissão.")
        prazo = deslig + timedelta(days=10)
        if not dados.get("data_pagamento"):
            dados["data_pagamento"] = prazo
        elif dados["data_pagamento"] > prazo:
            self.add_error("data_pagamento", f"O prazo legal é {prazo:%d/%m/%Y} (CLT art. 477, §6º). "
                                             "Pagar depois gera multa de um salário (art. 477, §8º).")
        if dados.get("motivo") in {"07", "08"} and dados.get("tipo_aviso") == "indenizado":
            self.add_error("tipo_aviso", "No pedido de demissão o aviso é do empregado: escolha trabalhado, "
                                         "dispensado pela empresa ou não cumprido.")
        if dados.get("motivo") in {"01", "06", "10", "03", "04"} and dados.get("tipo_aviso") not in {"nenhum", None}:
            dados["tipo_aviso"] = "nenhum"
        return dados

    def save(self, commit=True):
        self.instance.data_pagamento = self.cleaned_data["data_pagamento"]
        self.instance.tipo_aviso = self.cleaned_data["tipo_aviso"]
        return super().save(commit)


class ConvencaoForm(forms.ModelForm):
    arquivo = forms.FileField(label="PDF da convenção", required=False, help_text="Só PDF, até 5 MB.",
                              widget=forms.FileInput(attrs={"accept": "application/pdf"}))
    piso = forms.DecimalField(label="Menor piso salarial (R$ por mês)", required=False, min_value=0, max_digits=12,
                              decimal_places=2, localize=True, widget=forms.TextInput(attrs={"inputmode": "decimal"}))

    class Meta:
        model = Convencao
        fields = ["sindicato", "cnpj_sindicato", "registro", "vigencia_inicio", "vigencia_fim", "data_base", "piso",
                  "conferir_piso", "observacoes", "arquivo"]
        widgets = {"vigencia_inicio": DATA, "vigencia_fim": DATA, "observacoes": forms.Textarea(attrs={"rows": 4})}

    def clean_cnpj_sindicato(self):
        cnpj = normalizar_cnpj(self.cleaned_data.get("cnpj_sindicato", ""))
        if cnpj and not cnpj_valido(cnpj):
            raise forms.ValidationError("CNPJ do sindicato inválido.")
        return cnpj

    def clean_arquivo(self):
        arquivo = self.cleaned_data.get("arquivo")
        if "arquivo" in self.files and tipo_do_arquivo(arquivo) != "application/pdf":
            raise forms.ValidationError("Envie o PDF da convenção.")
        return arquivo

    def clean(self):
        dados = super().clean()
        inicio, fim = dados.get("vigencia_inicio"), dados.get("vigencia_fim")
        if inicio and fim and fim < inicio:
            self.add_error("vigencia_fim", "O fim não pode ser antes do começo.")
        if dados.get("conferir_piso") and not dados.get("piso"):
            self.add_error("piso", "Informe o piso para ligar o aviso.")
        return dados



class PagamentoAutonomoForm(forms.ModelForm):
    class Meta:
        model = PagamentoAutonomo
        fields = ["nome", "cpf", "nit", "servico", "data", "valor"]
        widgets = {"data": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def clean_valor(self):
        v = self.cleaned_data["valor"]
        if v <= 0:
            raise forms.ValidationError("Informe um valor maior que zero.")
        return v
