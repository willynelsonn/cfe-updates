"""Como usar: os passo a passos que o guia.js aponta na tela.

Cada passo é (página, alvo, texto): a página é uma expressão sobre o endereço ("." = qualquer uma);
o alvo é o seletor CSS do que será destacado ("" = só o balão, para preencher ou conferir).
Mudou um botão ou um endereço? Ajuste aqui.
"""

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from empresas.acesso import eh_escritorio, empresas_do_usuario, usa_sistema

SALVAR = "main form.card button.primario"


def _menu(href, nome):
    return (".", f'nav a[href="{href}"]', f"Clique em {nome}.")


def _botao(pagina, href, nome):
    return (pagina, f'main a[href="{href}"]', f"Clique em {nome}.")


def _preencher(pagina, texto):
    return (pagina, "", texto + " Depois clique em Próximo aqui no balão.")


EMPRESAS = [_menu("/empresas/", "Empresas (fica em Mais)")]

ESCRITORIO = [
    ("empresa", "Cadastrar uma empresa", "O primeiro passo de um cliente novo.", EMPRESAS + [
        _botao(r"^/empresas/$", "/empresas/nova/", "Nova empresa"),
        _preencher(r"^/empresas/nova/$", "Digite a razão social, o CNPJ e o CNAE (7 números). O CNPJ do sindicato "
                   "é exigido para enviar admissão. O campo Ambiente eSocial já vem em testes. Quando "
                   "trocar para produção, o que foi feito em testes fica só como histórico: o cadastro da empresa e as "
                   "rubricas vão de novo, a admissão de cada pessoa sai de novo pelo botão "
                   "Reenviar admissão na página da pessoa (o Início avisa quem falta), alteração, férias e "
                   "desligamento pelo botão Gerar de novo na página do evento, e a folha fechada em testes volta "
                   "para Calculada para você fechar de novo."),
        (r"^/empresas/nova/$", SALVAR, "Clique em Salvar."),
    ]),
    ("certificado", "Enviar o certificado digital", "O arquivo A1, para falar com o eSocial.", EMPRESAS + [
        (r"^/empresas/$", 'main a[href$="/certificado/"]', "Clique em Certificado na linha da empresa."),
        _preencher(r"^/empresas/\d+/certificado/$", "Escolha o arquivo A1 (.pfx ou .p12) e digite a senha dele."),
        (r"^/empresas/\d+/certificado/$", SALVAR,
         "Clique em Salvar. Se a empresa se cadastrou sozinha, depois entre em Editar e marque Envio automático "
         "ao eSocial: o certificado não liga isso."),
    ]),
    ("convite", "Convidar o cliente", "Mandar o link para a dona criar a conta.", EMPRESAS + [
        (r"^/empresas/$", 'main form[action$="/convidar/"] button', "Clique em Convidar a dona na linha da empresa."),
        (r"^/empresas/\d+/convidar/$", "#link-convite",
         "Copie este link ou use Mandar pelo WhatsApp. Ele não aparece de novo, vale 7 dias e funciona uma vez."),
    ]),
    ("liberar", "Liberar o sistema para o cliente", "Para a própria empresa lançar a folha.", EMPRESAS + [
        (r"^/empresas/$", 'main a[href$="/editar/"]', "Clique em Editar na linha da empresa."),
        _preencher(r"^/empresas/\d+/editar/$", "Marque Cliente usa o sistema completo. Deixe Cliente pode enviar ao "
                   "eSocial desmarcado até o primeiro mês dar certo."),
        (r"^/empresas/\d+/editar/$", SALVAR, "Clique em Salvar."),
    ]),
    ("cargo", "Cadastrar um cargo", "Precisa existir antes de admitir.", [
        _menu("/funcionarios/cargos/", "Cargos (fica em Mais)"),
        _preencher(r"^/funcionarios/cargos/$", "Digite o nome do cargo e o CBO (6 números)."),
        (r"^/funcionarios/cargos/$", SALVAR, "Clique em Adicionar."),
    ]),
]

ADMITIR = ("admitir", "Admitir um funcionário", "Cadastro de quem está entrando.", [
    _menu("/funcionarios/", "Pessoas (no celular, Funcionários)"),
    _botao(r"^/funcionarios/$", "/funcionarios/novo/", "Admitir funcionário"),
    _preencher(r"^/funcionarios/novo/$", "Preencha os dados da pessoa e do contrato; * é obrigatório. Se não houver "
               "cargo na lista, cadastre o cargo antes."),
    (r"^/funcionarios/novo/$", SALVAR, "Clique em Salvar."),
])


def _folha(envia):
    passos = [
        _menu("/folha/", "Folha"),
        (r"^/folha/$", 'main a[href="/folha/nova/"]',
         "Mês novo: clique em Abrir folha do mês. Folha que já existe: clique em Abrir na linha dela."),
        _preencher(r"^/folha/nova/$", "Confira o ano, o mês, os feriados e a data de pagamento."),
        (r"^/folha/nova/$", SALVAR, "Clique em Salvar."),
        _preencher(r"^/folha/\d+/$", "Lance horas extras, faltas e outros valores do mês e clique em Adicionar "
                   "lançamento. Sem nada para lançar, siga em frente."),
        (r"^/folha/\d+/$", 'main form[action$="/calcular/"] button', "Clique em Calcular."),
        _preencher(r"^/folha/\d+/$", "Confira os valores de cada pessoa."),
    ]
    if envia:
        passos.append((r"^/folha/\d+/$", 'main form[action$="/fechar/"] button',
                       "Só depois de conferir: Fechar e enviar manda ao eSocial, e a folha não recalcula mais."))
    else:
        passos.append((r"^/folha/\d+/$", "", "Conferiu tudo? Avise o escritório para fechar e enviar."))
    return ("folha", "Fazer a folha do mês", "Abrir, lançar, calcular e conferir.", passos)


ROTINA = [
    ("ferias", "Programar férias", "Calcula o recibo e o aviso.", [
        _menu("/folha/ferias/", "Férias"),
        _botao(r"^/folha/ferias/$", "/folha/ferias/nova/", "Programar férias"),
        _preencher(r"^/folha/ferias/nova/$", "Escolha a pessoa, o início e quantos dias."),
        (r"^/folha/ferias/nova/$", SALVAR, "Clique em Calcular férias e enviar aviso ao eSocial."),
    ]),
    ("rescisao", "Fazer uma rescisão", "Quando alguém vai sair.", [
        _menu("/folha/rescisoes/", "Rescisões"),
        _botao(r"^/folha/rescisoes/$", "/folha/rescisoes/nova/", "Calcular rescisão"),
        _preencher(r"^/folha/rescisoes/nova/$", "Escolha a pessoa, o motivo, o aviso prévio e as datas."),
        (r"^/folha/rescisoes/nova/$", SALVAR,
         "Confira os dados antes: este botão calcula e já envia ao eSocial."),
    ]),
    ("jornada", "Ajustar a jornada (fim da 6x1)", "Muda o horário de várias pessoas.", [
        _menu("/funcionarios/", "Pessoas (no celular, Funcionários)"),
        _botao(r"^/funcionarios/$", "/funcionarios/jornada/", "Ajustar jornada"),
        _preencher(r"^/funcionarios/jornada/$", "As folhas até novembro/2026 precisam estar fechadas. Marque quem vai mudar, as horas por semana "
                   "e o novo horário."),
        (r"^/funcionarios/jornada/$", SALVAR, "Clique em Ver prévia."),
        (r"^/funcionarios/jornada/$", 'main button[name="confirmar"]', "Confira a lista e clique em Confirmar."),
    ]),
    ("convencao", "Guardar a convenção coletiva", "PDF, vigência e piso.", [
        _menu("/folha/convencoes/", "Convenções coletivas (fica em Mais)"),
        (r"^/folha/convencoes/$", 'main a[target="_blank"]',
         "A busca é no Mediador, do governo (abre em outra aba). Baixe o PDF e volte aqui."),
        _botao(r"^/folha/convencoes/$", "/folha/convencoes/nova/", "Nova convenção"),
        _preencher(r"^/folha/convencoes/nova/$", "Preencha o sindicato e a vigência e anexe o PDF."),
        (r"^/folha/convencoes/nova/$", SALVAR, "Clique em Salvar."),
    ]),
    ("pedidos", "Atender um pedido do cliente", "O que a empresa mandou para o escritório.", [
        _menu("/pedidos/", "Pedidos"),
        (r"^/pedidos/$", "", "Abra o pedido que quer atender."),
        (r"^/pedidos/\d+/$", 'main form[action$="/aprovar/"] button',
         "Confira o pedido. Este botão aprova; se abrir um cadastro, só vale depois de Salvar."),
    ]),
]

HOLERITE = ("holerite", "Imprimir os holerites", "Depois da folha calculada.", [
    _menu("/folha/", "Folha"),
    (r"^/folha/$", 'main a.btn[href^="/folha/"]:not([href="/folha/nova/"]):not([href="/folha/13-salario/"])',
     "Clique em Abrir na linha do mês."),
    (r"^/folha/\d+/$", 'main a[href$="/holerites/"]', "Clique em Imprimir holerites."),
])

PEDIDO = ("pedido", "Fazer um pedido ao escritório", "Contratação, saída, férias, documento ou dúvida.", [
    _menu("/cliente/pedidos/", "Pedidos (ou Escritório)"),
    _botao(r"^/cliente/pedidos/$", "/cliente/pedidos/novo/", "Fazer um pedido"),
    (r"^/cliente/pedidos/novo/$", "", "Toque no assunto do seu pedido."),
    _preencher(r"^/cliente/pedidos/novo/[^/]+/$", "Responda as perguntas e anexe foto ou PDF, se tiver."),
    (r"^/cliente/pedidos/novo/[^/]+/$", SALVAR, "Clique em Enviar ao escritório."),
])

HOLERITES_DA_DONA = ("holerites", "Ver os holerites", "Das folhas que o escritório já fechou.", [
    _menu("/cliente/holerites/", "Holerites"),
    (r"^/cliente/holerites/$", 'main a[href^="/cliente/holerites/"]', "Clique em Abrir na folha do mês."),
])


def _montar(request):
    user = request.user
    if eh_escritorio(user):
        return ESCRITORIO + [ADMITIR, _folha(True), HOLERITE] + ROTINA
    lista = []
    empresa = getattr(request, "empresa", None)
    if usa_sistema(empresa):
        lista = [ADMITIR, _folha(empresa.cliente_envia), HOLERITE]
    if empresas_do_usuario(user).filter(situacao="ativa").exists():
        lista = [PEDIDO, HOLERITES_DA_DONA] + lista
    return lista


def para(request):
    """Os guias de quem está logado, no formato que o guia.js lê."""
    return [
        {"id": ident, "titulo": titulo, "resumo": resumo,
         "passos": [{"pagina": p, "alvo": a, "texto": t} for p, a, t in passos]}
        for ident, titulo, resumo, passos in _montar(request)
    ]


def contexto(request):
    user = getattr(request, "user", None)
    # "tutoriais", e não "guias": esse nome já é das guias de imposto (folha e painel).
    return {"tutoriais": para(request)} if user and user.is_authenticated else {}


@login_required
def como_usar(request):
    sistema = eh_escritorio(request.user) or usa_sistema(getattr(request, "empresa", None))
    return render(request, "como_usar.html", {"molde": "base.html" if sistema else "portal/base.html"})
