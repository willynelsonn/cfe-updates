"""Leva o cadastro de um funcionário para outra empresa (ex.: cadastrado por engano na empresa errada).

Só enquanto nada dele foi ao eSocial e nenhuma folha dele foi fechada: depois disso o caminho
certo é desligar numa empresa e admitir na outra.
"""

from django.db import transaction

from esocial.models import Evento
from folha.models import Holerite, Lancamento

from .models import Cargo, Funcionario

def motivo_para_nao_mudar(f: Funcionario) -> str:
    # "erro" de comunicação pode ter chegado lá: só pendente e rejeitado liberam
    if Evento.objects.filter(funcionario=f).exclude(status__in=("pendente", "rejeitado")).exists():
        return "Já há evento dele enviado ao eSocial: desligue nesta empresa e admita na outra."
    if f.holerites.filter(competencia__status="fechada").exists():
        return "Já há folha fechada com ele nesta empresa."
    if f.ferias.exists() or f.rescisoes.exists():
        return "Ele já tem férias ou rescisão lançadas nesta empresa."
    if f.descontos_fixos.exists():
        return "Tire os descontos fixos dele antes (as rubricas são de cada empresa)."
    return ""


@transaction.atomic
def mudar_de_empresa(f: Funcionario, destino) -> list[str]:
    """Muda e devolve o que foi apagado da empresa de origem, para avisar quem clicou."""
    apagados = []
    n = Holerite.objects.filter(funcionario=f).delete()[0]
    if n:
        apagados.append("cálculos da folha em aberto")
    Lancamento.objects.filter(funcionario=f).delete()
    Evento.objects.filter(funcionario=f).delete()  # só pendentes e rejeitados chegam aqui
    f.cargo, _ = Cargo.objects.get_or_create(empresa=destino, nome=f.cargo.nome, defaults={"cbo": f.cargo.cbo})
    if Funcionario.objects.filter(empresa=destino, matricula=f.matricula).exists():
        numero = Funcionario.objects.filter(empresa=destino).count() + 1
        while Funcionario.objects.filter(empresa=destino, matricula=f"{numero:04d}").exists():
            numero += 1
        f.matricula = f"{numero:04d}"
    f.empresa = destino
    f.save()
    f.pedidos.update(empresa=destino)
    return apagados
