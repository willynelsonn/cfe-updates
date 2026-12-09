"""Holerites no portal da dona: só das folhas que o escritório já fechou, só da empresa dela."""

from django.shortcuts import get_object_or_404, render

from folha.models import Competencia
from folha.views import _dados_holerite

from .pedidos import da_dona


def _fechadas(empresa):
    return Competencia.objects.filter(empresa=empresa, status="fechada", holerites__isnull=False).distinct()


@da_dona
def lista(request):
    folhas = _fechadas(request.empresa).order_by("-ano", "-mes", "-tipo")
    return render(request, "portal/holerites.html", {"folhas": folhas})


@da_dona
def mes(request, pk):
    comp = get_object_or_404(_fechadas(request.empresa), pk=pk)
    holerites = comp.holerites.select_related("funcionario__cargo", "competencia__empresa")
    return render(request, "portal/holerites_mes.html", {
        "comp": comp, "lista": [_dados_holerite(h) for h in holerites]})
