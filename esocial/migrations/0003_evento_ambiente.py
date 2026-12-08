import re

from django.db import migrations, models


def preencher(apps, schema_editor):
    """O ambiente de cada evento já gerado é o tpAmb gravado no próprio XML."""
    Evento = apps.get_model("esocial", "Evento")
    for ev in Evento.objects.select_related("empresa").iterator():
        achou = re.search(r"<tpAmb>(\d)</tpAmb>", ev.xml or "")
        ev.ambiente = int(achou.group(1)) if achou else ev.empresa.ambiente_esocial
        ev.save(update_fields=["ambiente"])


class Migration(migrations.Migration):

    dependencies = [
        ("esocial", "0002_evento_chave_evento_depende_evento_ferias_and_more"),
        ("empresas", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="evento", name="ambiente", field=models.PositiveSmallIntegerField(null=True),
        ),
        migrations.RunPython(preencher, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="evento",
            name="ambiente",
            field=models.PositiveSmallIntegerField(
                help_text="Ambiente do eSocial em que o evento foi gerado (1 produção, 2 testes). Só conta no mesmo ambiente.",
            ),
        ),
    ]
