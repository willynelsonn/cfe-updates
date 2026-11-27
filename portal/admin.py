from django.contrib import admin

from .models import Contador


@admin.register(Contador)
class ContadorAdmin(admin.ModelAdmin):
    list_display = ["dia", "evento", "total"]
    list_filter = ["evento"]
    date_hierarchy = "dia"
