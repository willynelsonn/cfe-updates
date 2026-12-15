"""Cópia dos dados de uma empresa: um ZIP com uma planilha (CSV) de cada cadastro.

Serve de backup que funciona também no banco da nuvem. Nunca leva o certificado, a senha dele, PDFs de guia, XML de
evento nem arquivos anexados: só os dados que o sistema guarda em tabelas.
"""

import csv
import io
import json
import zipfile

from django.db import models

from .validators import sem_formula
from django.utils import timezone

SEM_FOLHA = {"certificado", "certificado_senha_cifrada", "pdf", "arquivo", "xml", "xml_assinado", "xml_envio",
             "xml_retorno_envio", "xml_retorno_consulta"}


def _tabelas(empresa):
    from esocial.models import Evento
    from folha.models import (
        Competencia, Convencao, DescontoFixo, Ferias, Guia, Holerite, ItemHolerite, Lancamento, PagamentoAutonomo,
        Rescisao, Rubrica,
    )
    from pessoal.models import Afastamento, Cargo, Dependente, Funcionario

    from .models import Empresa

    return [
        ("empresa", Empresa.objects.filter(pk=empresa.pk)),
        ("cargos", Cargo.objects.filter(empresa=empresa)),
        ("funcionarios", Funcionario.objects.filter(empresa=empresa)),
        ("dependentes", Dependente.objects.filter(funcionario__empresa=empresa)),
        ("afastamentos", Afastamento.objects.filter(funcionario__empresa=empresa)),
        ("rubricas", Rubrica.objects.filter(empresa=empresa)),
        ("competencias", Competencia.objects.filter(empresa=empresa)),
        ("descontos_fixos", DescontoFixo.objects.filter(funcionario__empresa=empresa)),
        ("lancamentos", Lancamento.objects.filter(competencia__empresa=empresa)),
        ("autonomos", PagamentoAutonomo.objects.filter(competencia__empresa=empresa)),
        ("holerites", Holerite.objects.filter(competencia__empresa=empresa)),
        ("itens_dos_holerites", ItemHolerite.objects.filter(holerite__competencia__empresa=empresa)),
        ("ferias", Ferias.objects.filter(funcionario__empresa=empresa)),
        ("rescisoes", Rescisao.objects.filter(funcionario__empresa=empresa)),
        ("guias", Guia.objects.filter(empresa=empresa)),
        ("convencoes", Convencao.objects.filter(empresa=empresa)),
        ("eventos_esocial", Evento.objects.filter(empresa=empresa)),
    ]


def _celula(valor):
    if valor is None:
        return ""
    if isinstance(valor, (dict, list)):
        return json.dumps(valor, ensure_ascii=False, default=str)
    if isinstance(valor, bool):
        return "sim" if valor else "não"
    return sem_formula(valor) if isinstance(valor, str) else str(valor)


def _csv(queryset) -> bytes:
    campos = [f for f in queryset.model._meta.concrete_fields
              if f.name not in SEM_FOLHA and not isinstance(f, (models.FileField, models.BinaryField))]
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";")
    escritor.writerow([f.name for f in campos])
    for obj in queryset.order_by("pk").iterator():
        escritor.writerow([_celula(f.value_from_object(obj)) for f in campos])
    return saida.getvalue().encode("utf-8-sig")  # o Excel abre com acento certo


def gerar_zip(empresa) -> bytes:
    agora = timezone.localtime()
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, qs in _tabelas(empresa):
            z.writestr(f"{nome}.csv", _csv(qs))
        z.writestr("LEIA-ME.txt", (
            f"Cópia dos dados de {empresa.razao_social}, gerada em {agora:%d/%m/%Y %H:%M}.\r\n\r\n"
            "Uma planilha por cadastro (abra no Excel; separador ponto e vírgula).\r\n"
            "Tem dados pessoais (CPF, endereço, salário): guarde em local seguro e não envie por e-mail.\r\n"
            "Não leva o certificado digital, a senha dele, PDFs das guias nem os XML do eSocial.\r\n"
            "Isto é uma cópia para consulta; restaurar o sistema a partir dela exige ajuda técnica.\r\n"))
    return memoria.getvalue()
