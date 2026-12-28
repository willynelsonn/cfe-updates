from datetime import timedelta

from django import forms
from django.utils import timezone

from .models import Afastamento, Cargo, Dependente, Funcionario

DATA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class CargoForm(forms.ModelForm):
    class Meta:
        model = Cargo
        fields = ["nome", "cbo"]
        help_texts = {"nome": "Digite a função (ex.: auxiliar administrativo) e escolha o CBO na lista que aparece."}

    def clean_cbo(self):
        from .cbo import ocupacao

        cbo = "".join(c for c in self.cleaned_data["cbo"] if c.isdigit())
        if not ocupacao(cbo):
            raise forms.ValidationError("Este CBO não existe na tabela oficial (CBO 2002). Escolha um da lista.")
        return cbo


class FuncionarioForm(forms.ModelForm):
    def __init__(self, *args, empresa=None, escritorio=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa
        if not escritorio:
            del self.fields["esocial_ja_cadastrado"]
            del self.fields["ferias_quitadas_ate"]
        if empresa is not None:
            self.fields["cargo"].queryset = Cargo.objects.filter(empresa=empresa)
        self.fields["cep"].help_text = "Digite o CEP: rua, bairro, cidade e UF se preenchem sozinhos."
        self.fields["cod_municipio"].label = "Cidade (código IBGE)"
        self.fields["cod_municipio"].help_text = "Preenchido pelo CEP. Só mexa se o CEP não for encontrado."
        from django.conf import settings

        estagiario = self.instance.categoria == "901"
        if not (estagiario or (settings.FOLHA_ESTAGIARIO and not self.instance.pk)):  # no cadastro novo, o JS esconde
            for campo in [c for c in self.fields if c.startswith("estagio_")]:
                del self.fields[campo]
        for cod, ligado in (("723", settings.FOLHA_PRO_LABORE), ("901", settings.FOLHA_ESTAGIARIO)):
            if not ligado and self.instance.categoria != cod:
                self.fields["categoria"].choices = [c for c in self.fields["categoria"].choices if c[0] != cod]
        if self.instance.pk:  # edição: a data vai no S-2205/S-2206
            self.fields["alteracao_em"] = forms.DateField(
                label="A mudança vale a partir de", required=False, widget=DATA, initial=timezone.localdate,
                help_text="Data que vai ao eSocial se mudar dado pessoal ou do contrato. Em branco: hoje.")

    class Meta:
        model = Funcionario
        exclude = ["empresa", "data_desligamento", "motivo_desligamento", "aviso_previo_indenizado"]
        widgets = {"data_nascimento": DATA, "data_admissao": DATA, "data_termino": DATA, "ferias_quitadas_ate": DATA,
                   "estagio_termino_previsto": DATA}

    def clean_ferias_quitadas_ate(self):
        data = self.cleaned_data.get("ferias_quitadas_ate")
        admissao = self.cleaned_data.get("data_admissao")
        if data and admissao:
            from folha.conformidade import periodos_aquisitivos

            fins = [fim for _, fim in periodos_aquisitivos(admissao, min(data, timezone.localdate()))]
            if data not in fins:
                sugestao = f" (o último completo terminou em {fins[-1]:%d/%m/%Y})" if fins else ""
                raise forms.ValidationError("Use o último dia de um período aquisitivo já completo" + sugestao + ".")
        return data

    def clean(self):
        dados = super().clean()
        from esocial.servico import CAMPOS_S2206
        from pessoal.models import problema_jornada

        # Nova admissão, ou mudança de contrato (o S-2206 leva a jornada junto).
        if self.instance.pk and not set(self.changed_data) & CAMPOS_S2206:
            return dados
        data = dados.get("data_admissao") if not self.instance.pk else dados.get("alteracao_em") or timezone.localdate()
        if data and dados.get("tipo_jornada") and (erro := problema_jornada(int(dados["tipo_jornada"]), data)):
            self.add_error("tipo_jornada", erro)
        return dados

    def clean_matricula(self):
        matricula = self.cleaned_data["matricula"].strip()
        qs = Funcionario.objects.filter(empresa=self.empresa, matricula=matricula)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Já existe um funcionário com esta matrícula.")
        return matricula

    def clean_alteracao_em(self):
        data = self.cleaned_data.get("alteracao_em")
        if data and data < self.instance.data_admissao:
            raise forms.ValidationError("A mudança não pode ser antes da admissão.")
        if data and data > timezone.localdate() + timedelta(days=180):
            raise forms.ValidationError("O eSocial só aceita mudanças até 180 dias à frente.")
        return data


class DesligamentoForm(forms.ModelForm):
    class Meta:
        model = Funcionario
        fields = ["data_desligamento", "motivo_desligamento", "aviso_previo_indenizado"]
        widgets = {"data_desligamento": DATA}

    def clean(self):
        dados = super().clean()
        if not dados.get("data_desligamento"):
            raise forms.ValidationError("Informe a data do desligamento.")
        if not dados.get("motivo_desligamento") and not self.instance.fora_da_clt:  # sócio e estágio: sem motivo
            raise forms.ValidationError("Informe a data e o motivo do desligamento.")
        if dados["data_desligamento"] < self.instance.data_admissao:
            raise forms.ValidationError("O desligamento não pode ser anterior à admissão.")
        return dados


class DependenteForm(forms.ModelForm):
    class Meta:
        model = Dependente
        exclude = ["funcionario"]
        widgets = {"data_nascimento": DATA}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.conf import settings

        if not settings.FOLHA_PENSAO:  # desligada: o campo nem aparece, para não mexer no IRRF de ninguém
            self.fields.pop("pensao_percentual", None)

    def clean(self):
        dados = super().clean()
        pct = dados.get("pensao_percentual") or 0
        if pct < 0 or pct > 100:
            self.add_error("pensao_percentual", "Informe um percentual entre 0 e 100.")
        if pct > 0:
            # A mesma pessoa não pode ser dependente no IRRF e receber pensão dedutível (dedução em dobro).
            if dados.get("dependente_irrf"):
                self.add_error("dependente_irrf", "Quem recebe pensão não entra como dependente no IRRF.")
            if not dados.get("cpf"):
                self.add_error("cpf", "Informe o CPF de quem recebe a pensão (o eSocial exige).")
        return dados


class JornadaForm(forms.Form):
    """Nova jornada para várias pessoas de uma vez (fim da escala 6x1, EC 141/2026)."""

    funcionarios = forms.ModelMultipleChoiceField(
        label="Quem ajustar", queryset=Funcionario.objects.none(), widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Marque pelo menos uma pessoa."})
    horas_semanais = forms.DecimalField(label="Horas por semana", min_value=1, max_digits=4, decimal_places=2,
                                        localize=True)
    descricao_jornada = forms.CharField(
        label="Novo horário", max_length=200,
        help_text="Dias, horários e intervalo, já com os 2 dias de descanso. Vai ao eSocial como está escrito.")

    def __init__(self, *args, pessoas, maximo, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["funcionarios"].queryset = pessoas
        self.fields["horas_semanais"].initial = maximo
        self.maximo = maximo

    def clean_horas_semanais(self):
        horas = self.cleaned_data["horas_semanais"]
        if horas > self.maximo:
            raise forms.ValidationError(f"O limite a partir de 16/12/2026 é de {self.maximo} horas.")
        return horas



class AfastamentoVoltaForm(forms.ModelForm):
    class Meta:
        model = Afastamento
        fields = ["retorno"]
        widgets = {"retorno": DATA}

    def clean_retorno(self):
        retorno = self.cleaned_data.get("retorno")
        if not retorno:
            raise forms.ValidationError("Informe o dia da volta ao trabalho.")
        if retorno <= self.instance.inicio:
            raise forms.ValidationError("A volta tem de ser depois do primeiro dia afastado.")
        return retorno


class AfastamentoForm(forms.ModelForm):
    class Meta:
        model = Afastamento
        fields = ["motivo", "inicio", "retorno", "observacao", "mesma_doenca"]
        widgets = {"inicio": DATA, "retorno": DATA}

    def clean(self):
        dados = super().clean()
        if dados.get("inicio") and dados.get("retorno") and dados["retorno"] <= dados["inicio"]:
            self.add_error("retorno", "A volta tem de ser depois do primeiro dia afastado.")
        return dados
