from django.db import migrations, models


class Migration(migrations.Migration):
    """Separada da 0003: no PostgreSQL, alterar a tabela na mesma transação do preenchimento pode falhar."""

    dependencies = [("esocial", "0003_evento_ambiente")]

    operations = [
        migrations.AlterField(
            model_name="evento",
            name="ambiente",
            field=models.PositiveSmallIntegerField(
                help_text="Ambiente do eSocial em que o evento foi gerado (1 produção, 2 testes). Só conta no mesmo ambiente.",
            ),
        ),
    ]
