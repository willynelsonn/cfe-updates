"""Quem é do escritório e o que a dona (cliente) pode ver."""

from .models import Empresa

# Únicos caminhos que quem não é do escritório pode abrir; todo o resto é bloqueado por padrão.
ROTAS_DA_CLIENTE = (
    "/cliente/", "/sair/", "/conta/", "/static/", "/cadastro/", "/convite/", "/termos/", "/privacidade/",
    "/quanto-custa-um-funcionario/", "/senha/", "/como-usar/",
)


def eh_escritorio(user) -> bool:
    return bool(user and user.is_authenticated and user.is_staff)


# Telas do sistema abertas ao cliente com "sistema completo". Tela nova fica bloqueada até entrar aqui.
ROTAS_DO_SISTEMA = {
    "dashboard", "empresas:selecionar",
    *(f"pessoal:{n}" for n in (
        "lista", "novo", "detalhe", "editar", "dependente_novo", "dependente_excluir", "afastamento_novo",
        "afastamento_excluir", "cargos", "cargo_editar", "cep", "cbo")),
    *(f"folha:{n}" for n in (
        "competencias", "competencia_nova", "competencia", "competencia_editar", "lancamento_novo",
        "lancamento_excluir", "adiantamento", "adiantamento_recibos",
        "descontos_lancar", "desconto_novo", "desconto_excluir", "autonomos", "autonomos_recibos", "autonomo_excluir", "calcular", "holerites_impressao", "holerite", "decimo_terceiro", "ferias",
        "ferias_nova", "ferias_detalhe", "ferias_documento", "rescisoes", "rescisao_nova", "rescisao_detalhe",
        "rescisao_trct", "custos", "simulador", "relatorios", "relatorio", "convencoes", "convencao_pdf")),
}
# Só depois que o escritório libera o envio ao eSocial.
ROTAS_DE_ENVIO = {
    "folha:fechar", "folha:apurar",
    *(f"esocial:{n}" for n in (
        "eventos", "lotes", "evento", "xml", "reenviar", "regerar", "admissao", "desligamento", "transmitir",
        "consultar", "processar_json", "situacao_json")),
}


def usa_sistema(empresa) -> bool:
    return bool(empresa and empresa.cliente_completo and empresa.ativa and empresa.situacao == "ativa")


def empresas_completas(user):
    return empresas_do_usuario(user).filter(cliente_completo=True, ativa=True, situacao="ativa")


def cliente_pode(request, rota: str) -> bool:
    if rota == "empresas:selecionar":  # a própria view confere se a empresa escolhida é dela
        return empresas_completas(request.user).exists()
    if not usa_sistema(request.empresa):
        return False
    return rota in ROTAS_DO_SISTEMA or (rota in ROTAS_DE_ENVIO and request.empresa.cliente_envia)


def empresas_do_usuario(user):
    """Empresas que a dona pode ver no portal (qualquer situação: em análise, ativa ou recusada)."""
    return Empresa.objects.filter(acessos__usuario=user)
