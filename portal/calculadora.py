"""Página aberta "Quanto custa um funcionário?": calcula no navegador e convida a empresa para o escritório."""

from urllib.parse import quote

from django.conf import settings
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from empresas.models import Empresa
from folha.custo import aliquota_encargos
from folha.tabelas import tabelas_do_ano

from .models import Contador

MENSAGEM_WHATSAPP = "Olá! Usei a calculadora de custo de funcionário e quero falar sobre a folha da minha empresa."
# Uma empresa de exemplo por tipo; as alíquotas saem da mesma conta do FolhaWeb (RAT 1%, FAP 1, terceiros 5,8%).
TIPOS = {"mei": "04", "simples": "03", "outros": "99"}


def _tabelas() -> dict:
    """Números que o JavaScript da página usa, tirados das tabelas legais do ano."""
    tab = tabelas_do_ano(timezone.localdate().year)
    red = tab.redutor_irrf
    return {
        "ano": tab.ano,
        "minimo": float(tab.salario_minimo),
        "fgts": float(tab.fgts_aliquota),
        "aliq": {t: float(aliquota_encargos(Empresa(class_trib=ct))[0]) for t, ct in TIPOS.items()},
        "inss": [[float(f.ate), float(f.aliquota)] for f in tab.inss],
        "irrf": [[None if f.ate is None else float(f.ate), float(f.aliquota), float(f.deducao)] for f in tab.irrf],
        "simplificado": float(tab.desconto_simplificado_irrf),
        "retencao_minima": float(tab.irrf_minimo_retencao),
        "redutor": red and {"isencao": float(red.limite_isencao), "maximo": float(red.reducao_maxima),
                            "parcial": float(red.limite_parcial), "constante": float(red.constante),
                            "fator": float(red.fator)},
    }


def pagina(request):
    # shortcut: conta toda abertura (inclusive robôs e recarregar a página); filtrar se os números ficarem estranhos.
    Contador.somar("visita")
    return render(request, "portal/quanto_custa.html", {"tabelas": _tabelas(), "tem_whatsapp": bool(settings.FOLHA_WHATSAPP)})


def ir(request, destino):
    """Conta o clique e leva ao WhatsApp do escritório ou ao cadastro."""
    if destino == "whatsapp" and settings.FOLHA_WHATSAPP:
        Contador.somar("whatsapp")
        return redirect(f"https://wa.me/{settings.FOLHA_WHATSAPP}?text={quote(MENSAGEM_WHATSAPP)}")
    if destino == "cadastro":
        Contador.somar("cadastro")
        return redirect("portal:cadastro")
    if destino == "whatsapp":
        return redirect(reverse("portal:quanto_custa"))
    raise Http404
