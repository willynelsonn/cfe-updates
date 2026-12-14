"""Campos em reais sempre como 1.800,00: texto com vírgula, em todo formulário feito a partir do cadastro."""

from decimal import Decimal, InvalidOperation

from django import forms
from django.db import models
from django.utils import formats

NAO_SAO_REAIS = {"referencia", "quantidade"}  # horas, dias e quantidades também têm 2 casas


class DinheiroInput(forms.TextInput):
    def __init__(self, attrs=None):
        super().__init__({"inputmode": "decimal", "class": "dinheiro", "autocomplete": "off", **(attrs or {})})

    def format_value(self, value):
        if value in (None, ""):
            return None
        try:
            valor = Decimal(str(value)).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            return value  # o que a pessoa digitou (ex.: "1.800,00" voltando com outro erro)
        return formats.number_format(valor, 2, use_l10n=True, force_grouping=True)


def e_reais(campo: models.DecimalField) -> bool:
    return campo.decimal_places == 2 and (campo.max_digits or 0) >= 10 and campo.name not in NAO_SAO_REAIS


def ligar():
    """Troca o campo numérico padrão (230.00, com setinhas) pelo de reais nos formulários do cadastro."""
    original = models.DecimalField.formfield

    def formfield(self, **kwargs):
        if e_reais(self) and "widget" not in kwargs:
            kwargs.update(localize=True, widget=DinheiroInput)
        return original(self, **kwargs)

    models.DecimalField.formfield = formfield
