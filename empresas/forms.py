from django import forms

from esocial.assinatura import ErroCertificado, carregar_pfx

from .models import Empresa


class EmpresaForm(forms.ModelForm):
    class Meta:
        model = Empresa
        fields = [
            "razao_social", "nome_fantasia", "tp_insc", "nr_insc", "class_trib", "simples_anexo_iv", "cnae",
            "fpas", "cod_terceiros", "aliq_terceiros", "aliq_rat", "fap", "cnpj_sindicato", "inicio_esocial", "grupo_esocial",
            "logradouro", "numero", "complemento", "bairro", "cep",
            "municipio", "uf", "feriados_locais", "dia_pagamento", "ambiente_esocial", "transmissor_cnpj", "envio_automatico",
            "esocial_ja_iniciado", "cliente_completo", "cliente_envia",
        ]

    def clean_feriados_locais(self):
        from datetime import date

        from folha.feriados import locais

        texto = self.cleaned_data.get("feriados_locais", "")
        erros = locais(texto, date.today().year)[1]
        if erros:
            raise forms.ValidationError(f"Não entendi: {', '.join(erros)}. Use dd/mm ou dd/mm/aaaa, uma por linha.")
        return texto

    def clean(self):
        dados = super().clean()
        if dados.get("cliente_envia") and not dados.get("cliente_completo"):
            self.add_error("cliente_envia", "Ligue antes o sistema completo.")
        return dados



class ValidarEmpresaForm(EmpresaForm):
    """Conferência da empresa cadastrada pela dona: o envio automático fica desligado até haver certificado."""

    class Meta(EmpresaForm.Meta):
        fields = [f for f in EmpresaForm.Meta.fields if f not in ("envio_automatico", "cliente_completo", "cliente_envia")]

class CertificadoForm(forms.Form):
    arquivo = forms.FileField(label="Arquivo do certificado A1 (.pfx ou .p12)")
    senha = forms.CharField(label="Senha do certificado", widget=forms.PasswordInput)

    def clean(self):
        dados = super().clean()
        arquivo, senha = dados.get("arquivo"), dados.get("senha")
        if arquivo and senha is not None:
            conteudo = arquivo.read()
            arquivo.seek(0)
            try:
                cert = carregar_pfx(conteudo, senha)
            except ErroCertificado as exc:
                raise forms.ValidationError(str(exc)) from exc
            if cert.vencido:
                raise forms.ValidationError(f"Certificado vencido em {cert.validade:%d/%m/%Y}.")
            dados["certificado"] = cert
        return dados
