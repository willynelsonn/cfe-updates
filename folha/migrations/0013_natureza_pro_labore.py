from django.db import migrations


def corrigir(apps, schema_editor):
    """Pró-labore de sócio é natureza 3508 (Tabela 03), não 1000. O S-1010 ainda não aceito é refeito
    por sincronizar_tabelas; o já aceito recebe lá um evento de alteração."""
    Rubrica = apps.get_model("folha", "Rubrica")
    Evento = apps.get_model("esocial", "Evento")
    rubricas = Rubrica.objects.filter(papel="pro_labore", natureza="1000")
    for empresa_id, codigo in list(rubricas.values_list("empresa_id", "codigo")):
        Evento.objects.filter(empresa_id=empresa_id, chave=f"S-1010:{codigo}",
                              status__in=["pendente", "erro", "rejeitado"]).delete()
    rubricas.update(natureza="3508")


class Migration(migrations.Migration):

    dependencies = [
        ("folha", "0012_alter_rubrica_papel_pagamentoautonomo"),
        ("esocial", "0004_evento_ambiente_obrigatorio"),
    ]

    operations = [migrations.RunPython(corrigir, migrations.RunPython.noop)]
