from django.contrib import admin

from .models import Acesso, Empresa, SegundaEtapa


@admin.register(Empresa)
class EmpresaAdmin(admin.ModelAdmin):
    list_display = ["razao_social", "nr_insc", "class_trib", "ambiente_esocial", "ativa"]
    search_fields = ["razao_social", "nome_fantasia", "nr_insc"]
    exclude = ["certificado_senha_cifrada"]


@admin.register(Acesso)
class AcessoAdmin(admin.ModelAdmin):
    """Quem da cliente vê qual empresa no portal. Excluir a linha corta o acesso."""

    list_display = ["usuario", "empresa", "criado_em"]
    list_filter = ["empresa"]
    search_fields = ["usuario__username", "usuario__email", "empresa__razao_social"]
    readonly_fields = ["termos_versao", "termos_aceitos_em", "criado_em"]


@admin.register(SegundaEtapa)
class SegundaEtapaAdmin(admin.ModelAdmin):
    """Celular perdido: excluir a linha desliga o código da pessoa (ela cadastra de novo depois)."""

    list_display = ["usuario", "criado_em"]
    exclude = ["segredo_cifrado"]
