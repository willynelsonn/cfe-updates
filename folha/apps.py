from django.apps import AppConfig


class FolhaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "folha"

    def ready(self):
        from .dinheiro import ligar

        ligar()
