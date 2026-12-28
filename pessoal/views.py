import base64
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import UserPassesTestMixin
from django.db import IntegrityError, transaction
from django.forms.models import model_to_dict
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.text import slugify
from django.views import View
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from empresas.acesso import eh_escritorio
from empresas.mixins import EmpresaRequiredMixin
from esocial.servico import (
    ErroESocial,
    excluir_afastamento,
    gerar_admissao,
    gerar_afastamento,
    gerar_alteracoes,
    gerar_desligamento,
    tentar_processar,
)
from folha.calculo import INICIO_42H, jornada_maxima
from portal.aprovacao import PedidoMixin

from . import planilha
from .forms import AfastamentoForm, AfastamentoVoltaForm, CargoForm, DependenteForm, DesligamentoForm, FuncionarioForm, JornadaForm
from .models import Afastamento, Cargo, Dependente, Funcionario

logger = logging.getLogger(__name__)


class CargoListView(EmpresaRequiredMixin, CreateView):
    """Lista os cargos e permite cadastrar um novo na mesma tela."""

    model = Cargo
    form_class = CargoForm
    template_name = "pessoal/cargos.html"
    success_url = reverse_lazy("pessoal:cargos")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["cargos"] = Cargo.objects.filter(empresa=self.empresa)
        return ctx

    def form_valid(self, form):
        form.instance.empresa = self.empresa
        messages.success(self.request, "Cargo cadastrado.")
        return super().form_valid(form)


class CargoUpdateView(EmpresaRequiredMixin, UpdateView):
    model = Cargo
    form_class = CargoForm
    template_name = "form.html"
    extra_context = {"titulo": "Editar cargo"}
    success_url = reverse_lazy("pessoal:cargos")


class FuncionarioListView(EmpresaRequiredMixin, ListView):
    model = Funcionario
    template_name = "pessoal/lista.html"

    def get_queryset(self):
        qs = super().get_queryset().select_related("cargo")
        situacao = self.request.GET.get("situacao", "ativos")
        if situacao == "ativos":
            qs = qs.filter(data_desligamento__isnull=True)
        elif situacao == "desligados":
            qs = qs.filter(data_desligamento__isnull=False)
        if busca := self.request.GET.get("q"):
            qs = qs.filter(nome__icontains=busca) | qs.filter(cpf__contains=busca) | qs.filter(matricula=busca)
        return qs


class FuncionarioFormMixin:
    model = Funcionario
    form_class = FuncionarioForm
    template_name = "form.html"

    def get_form_kwargs(self):
        kw = super().get_form_kwargs()
        kw["empresa"] = self.empresa
        kw["escritorio"] = eh_escritorio(self.request.user)
        return kw

    def get_success_url(self):
        return reverse("pessoal:detalhe", args=[self.object.pk])


class FuncionarioCreateView(EmpresaRequiredMixin, PedidoMixin, FuncionarioFormMixin, CreateView):
    extra_context = {"titulo": "Novo funcionário"}
    tipo_pedido = "contratei"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.empresa and not request.empresa.cargos.exists():
            messages.info(request, "Cadastre ao menos um cargo antes do funcionário.")
            return redirect("pessoal:cargos")
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.empresa = self.empresa
        resp = super().form_valid(form)
        self.aprovar_pedido()
        func = self.object
        if self.empresa.envio_automatico and not func.esocial_ja_cadastrado:
            try:
                ev = gerar_admissao(func)
            except ErroESocial as exc:
                messages.warning(self.request, f"Funcionário salvo, mas a admissão não foi para o eSocial: {exc}")
                return resp
            messages.success(self.request, f"Funcionário cadastrado. {ev.descricao} ({ev.tipo}) está na fila do eSocial.")
            if problema := tentar_processar(self.empresa):
                messages.warning(self.request, problema)
        else:
            messages.success(self.request, "Funcionário cadastrado.")
        return resp


class FuncionarioUpdateView(EmpresaRequiredMixin, PedidoMixin, FuncionarioFormMixin, UpdateView):
    extra_context = {"titulo": "Editar funcionário"}
    tipo_pedido = "alterar"

    def form_valid(self, form):
        antes = model_to_dict(Funcionario.objects.get(pk=self.object.pk))
        resp = super().form_valid(form)
        mudou = {campo for campo, valor in model_to_dict(self.object).items() if antes.get(campo) != valor}
        eventos = []
        if self.empresa.envio_automatico and mudou:
            data = form.cleaned_data.get("alteracao_em") or timezone.localdate()
            try:
                eventos = gerar_alteracoes(self.object, mudou, data)
            except ErroESocial as exc:
                messages.warning(self.request, f"Alterações salvas, mas não foram ao eSocial: {exc}")
            for ev in eventos:
                if ev.status == "erro":
                    messages.warning(self.request, f"{ev.tipo} ficou com problema: {ev.mensagens[0]}")
                else:
                    messages.success(self.request, f"{ev.descricao}: {ev.tipo} na fila do eSocial.")
            if eventos and (problema := tentar_processar(self.empresa)):
                messages.warning(self.request, problema)
        self.aprovar_pedido(eventos)
        return resp


class FuncionarioDetailView(EmpresaRequiredMixin, DetailView):
    model = Funcionario
    template_name = "pessoal/detalhe.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["form_dependente"] = DependenteForm()
        ctx["eventos"] = self.object.evento_set.all()[:20]
        ctx["holerites"] = self.object.holerites.select_related("competencia")[:12]
        ctx["ferias"] = self.object.ferias.exclude(status="cancelada")[:6]
        ctx["rescisoes"] = self.object.rescisoes.exclude(status="cancelada")
        from django.utils import timezone

        from folha.custo import custo_funcionario

        ctx["custo"] = custo_funcionario(self.object)
        from folha.forms import DescontoFixoForm

        ctx["descontos_fixos"] = self.object.descontos_fixos.select_related("rubrica")
        from django.conf import settings

        if settings.FOLHA_AFASTAMENTOS:
            ctx["afastamentos"] = self.object.afastamentos.all()
            ctx["form_afastamento"] = AfastamentoForm()
        ctx["form_desconto"] = DescontoFixoForm(empresa=self.object.empresa)
        from empresas.acesso import eh_escritorio

        if eh_escritorio(self.request.user):
            from empresas.models import Empresa

            from .mudanca import motivo_para_nao_mudar

            ctx["mudar_motivo"] = motivo_para_nao_mudar(self.object)
            ctx["outras_empresas"] = Empresa.objects.filter(ativa=True, situacao="ativa").exclude(
                pk=self.object.empresa_id).order_by("razao_social")
        hoje = timezone.localdate()
        fim = self.object.data_desligamento or hoje
        dias = (fim - self.object.data_admissao).days
        ctx["tempo_casa"] = (dias // 365, (dias % 365) // 30)
        return ctx


class DesligamentoView(EmpresaRequiredMixin, UpdateView):
    model = Funcionario
    form_class = DesligamentoForm
    template_name = "form.html"
    extra_context = {
        "titulo": "Desligar funcionário",
        "aviso": "Ao salvar, o desligamento (S-2299) vai automaticamente para o eSocial. Atenção: o cálculo das "
                 "verbas rescisórias (TRCT) ainda não é feito por esta versão — calcule com o contador.",
    }

    def form_valid(self, form):
        resp = super().form_valid(form)
        if self.empresa.envio_automatico:
            try:
                ev = gerar_desligamento(self.object)
            except ErroESocial as exc:
                messages.warning(self.request, str(exc))
                return resp
            messages.success(self.request, f"{ev.descricao} ({ev.tipo}) está na fila do eSocial.")
            if problema := tentar_processar(self.empresa):
                messages.warning(self.request, problema)
        return resp

    def get_success_url(self):
        return reverse("pessoal:detalhe", args=[self.object.pk])


class DependenteCreateView(EmpresaRequiredMixin, CreateView):
    model = Dependente
    form_class = DependenteForm
    template_name = "form.html"
    extra_context = {"titulo": "Novo dependente"}

    def get_queryset(self):
        return Dependente.objects.filter(funcionario__empresa=self.empresa)

    def form_valid(self, form):
        form.instance.funcionario = get_object_or_404(Funcionario, pk=self.kwargs["pk"], empresa=self.empresa)
        messages.success(self.request, "Dependente incluído.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("pessoal:detalhe", args=[self.kwargs["pk"]])


@login_required
def buscar_cbo(request):
    from .cbo import buscar

    return JsonResponse({"resultados": buscar(request.GET.get("q", "")[:60])})


@login_required
@require_POST
def mudar_empresa(request, pk):
    """Só o escritório: leva o cadastro para outra empresa enquanto nada foi ao eSocial."""
    from empresas.acesso import eh_escritorio
    from empresas.models import Empresa

    from .mudanca import motivo_para_nao_mudar, mudar_de_empresa

    if not eh_escritorio(request.user):
        raise Http404
    f = get_object_or_404(Funcionario, pk=pk, empresa=request.empresa)
    escolhida = request.POST.get("empresa", "")
    if not escolhida.isdigit():
        raise Http404
    # Só empresa liberada: as em análise vêm de cadastro aberto na internet.
    destino = get_object_or_404(Empresa.objects.filter(ativa=True, situacao="ativa").exclude(pk=f.empresa_id), pk=escolhida)
    motivo = motivo_para_nao_mudar(f)
    if motivo:
        messages.error(request, motivo)
        return redirect("pessoal:detalhe", pk=f.pk)
    origem = f.empresa_id
    apagados = mudar_de_empresa(f, destino)
    logger.info("Funcionário %s mudado da empresa %s para %s por %s", f.pk, origem, destino.pk, request.user.pk)
    request.session["empresa_id"] = destino.pk
    request.session["empresa_escolhida"] = True
    aviso = f" Apagado da empresa anterior: {', '.join(apagados)}; calcule a folha de novo aqui." if apagados else ""
    messages.success(request, f"{f.nome} agora está em {destino}.{aviso}")
    return redirect("pessoal:detalhe", pk=f.pk)


@login_required
@require_POST
def excluir_dependente(request, pk):
    dep = get_object_or_404(Dependente, pk=pk, funcionario__empresa=request.empresa)
    func_pk = dep.funcionario_id
    dep.delete()
    messages.success(request, "Dependente excluído.")
    return redirect("pessoal:detalhe", pk=func_pk)


@login_required
@require_POST
def afastamento_novo(request, pk):
    from django.conf import settings

    if not settings.FOLHA_AFASTAMENTOS or request.empresa is None:
        raise Http404
    func = get_object_or_404(Funcionario, pk=pk, empresa=request.empresa)
    form = AfastamentoForm(request.POST)
    if form.is_valid():
        from datetime import timedelta

        form.instance.funcionario = func
        novo = form.save()
        if novo.motivo in ("01", "03") and any(
                a.motivo in ("01", "03") and a.ultimo_dia and novo.inicio - timedelta(days=60) <= a.ultimo_dia
                < novo.inicio for a in func.afastamentos.exclude(pk=novo.pk)):
            messages.warning(request, "Houve outro afastamento que terminou há menos de 60 dias. Se for a mesma "
                                      "doença, a empresa não paga de novo os 15 primeiros dias: confira e ajuste.")
        messages.success(request, "Afastamento registrado. Calcule de novo a folha dos meses que ele toca.")
        _afastamento_ao_esocial(request, novo)
    else:
        for campo, erros in form.errors.items():
            rotulo = f"{form.fields[campo].label}: " if campo in form.fields else ""
            messages.error(request, rotulo + " ".join(erros))
    return redirect("pessoal:detalhe", pk=func.pk)


def _afastamento_ao_esocial(request, afast):
    from django.conf import settings

    if not (settings.FOLHA_S2230 and request.empresa.envio_automatico):
        return
    try:
        ev = gerar_afastamento(afast)
    except ErroESocial as exc:
        messages.warning(request, f"O afastamento não foi ao eSocial: {exc}")
        return
    if ev.status == "erro":
        messages.warning(request, f"{ev.tipo} ficou com problema: {ev.mensagens[0]}")
    else:
        messages.success(request, f"{ev.descricao}: {ev.tipo} na fila do eSocial.")
        if problema := tentar_processar(request.empresa):
            messages.warning(request, problema)


@login_required
@require_POST
def afastamento_volta(request, pk):
    from django.conf import settings

    if not settings.FOLHA_AFASTAMENTOS or request.empresa is None:
        raise Http404
    afast = get_object_or_404(Afastamento, pk=pk, funcionario__empresa=request.empresa)
    form = AfastamentoVoltaForm(request.POST, instance=afast)
    if form.is_valid():
        form.save()
        messages.success(request, "Volta registrada. Calcule de novo a folha dos meses que o afastamento toca.")
        _afastamento_ao_esocial(request, afast)
    else:
        messages.error(request, " ".join(e for erros in form.errors.values() for e in erros))
    return redirect("pessoal:detalhe", pk=afast.funcionario_id)


@login_required
@require_POST
def afastamento_excluir(request, pk):
    afast = get_object_or_404(Afastamento, pk=pk, funcionario__empresa=request.empresa)
    func_pk = afast.funcionario_id
    try:
        excluir_afastamento(afast)
    except ErroESocial as exc:
        messages.error(request, str(exc))
        return redirect("pessoal:detalhe", pk=func_pk)
    messages.success(request, "Afastamento excluído. Calcule de novo a folha dos meses que ele tocava.")
    return redirect("pessoal:detalhe", pk=func_pk)


class EscritorioMixin(EmpresaRequiredMixin, UserPassesTestMixin):
    """Só a equipe do escritório (is_staff), sempre na empresa ativa."""

    def test_func(self):
        return self.request.user.is_staff


class ExportarView(EscritorioMixin, View):
    TIPOS = {
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "csv": "text/csv; charset=utf-8",
    }

    def get(self, request):
        formato = "csv" if request.GET.get("formato") == "csv" else "xlsx"
        resp = HttpResponse(planilha.exportar(self.empresa, formato), content_type=self.TIPOS[formato])
        nome = f"funcionarios-{slugify(self.empresa.razao_social)}.{formato}"
        resp["Content-Disposition"] = f'attachment; filename="{nome}"'
        return resp


class ImportarView(EscritorioMixin, View):
    """Envia a planilha, mostra a prévia (nada gravado) e só grava quando a pessoa confirma."""

    template_name = "pessoal/importar.html"
    SESSAO = "importacao_funcionarios"
    LIMITE = 2 * 1024 * 1024

    def get(self, request):
        return render(request, self.template_name)

    def post(self, request):
        confirmar = "confirmar" in request.POST
        if confirmar:
            guardado = request.session.get(self.SESSAO)
            if not guardado or guardado["empresa"] != self.empresa.pk:
                messages.error(request, "A importação expirou ou a empresa ativa mudou. Envie o arquivo de novo.")
                return redirect("pessoal:importar")
            conteudo, nome, ja_no_esocial = base64.b64decode(guardado["conteudo"]), guardado["nome"], guardado["ja_no_esocial"]
        else:
            arquivo = request.FILES.get("arquivo")
            if arquivo is None or arquivo.size > self.LIMITE:
                messages.error(request, "Escolha uma planilha .xlsx ou .csv de até 2 MB.")
                return redirect("pessoal:importar")
            conteudo, nome, ja_no_esocial = arquivo.read(), arquivo.name, "ja_no_esocial" in request.POST
        try:
            linhas, ignoradas = planilha.analisar(conteudo, nome, self.empresa, ja_no_esocial)
        except planilha.ErroPlanilha as exc:
            messages.error(request, str(exc))
            return redirect("pessoal:importar")
        tem_erro = any(l.erros for l in linhas)
        if confirmar and not tem_erro:
            try:
                criados, atualizados = planilha.gravar(linhas)
            except IntegrityError:
                messages.error(request, "Nada foi gravado: duas pessoas ficariam com a mesma matrícula. Confira a planilha.")
                return redirect("pessoal:importar")
            del request.session[self.SESSAO]
            messages.success(request, f"Importação concluída: {criados} cadastrado(s) e {atualizados} atualizado(s). "
                                      "Nada foi enviado ao eSocial.")
            return redirect("pessoal:lista")
        request.session[self.SESSAO] = {
            "empresa": self.empresa.pk, "nome": nome, "ja_no_esocial": ja_no_esocial,
            "conteudo": base64.b64encode(conteudo).decode(),
        }
        return render(request, self.template_name, {
            "linhas": linhas, "ignoradas": ignoradas, "tem_erro": tem_erro, "nome_arquivo": nome,
            "resumo": {a: sum(l.acao == a and not l.erros for l in linhas) for a in ("criar", "atualizar", "igual")},
            "com_erro": sum(bool(l.erros) for l in linhas),
        })


@login_required
def buscar_cep(request, cep):
    """Endereço pelo CEP (ViaCEP, serviço público). Só o CEP sai do site. Vazio quando não acha."""
    import requests

    cep = "".join(c for c in cep if c.isdigit())
    if len(cep) != 8:
        return JsonResponse({}, status=400)
    try:
        r = requests.get(f"https://viacep.com.br/ws/{cep}/json/", timeout=5)
        d = r.json() if r.status_code == 200 else {}
    except Exception:  # fora do ar ou resposta estranha: a pessoa digita
        d = {}
    if not d or d.get("erro"):
        return JsonResponse({})
    return JsonResponse({
        "logradouro": d.get("logradouro", ""), "bairro": d.get("bairro", ""), "cod_municipio": d.get("ibge", ""),
        "municipio": d.get("localidade", ""), "uf": d.get("uf", ""),
    })


DOCUMENTOS = {
    "contrato-experiencia": ("Contrato de experiência", "pessoal/doc_contrato.html"),
    "contrato-trabalho": ("Contrato de trabalho", "pessoal/doc_contrato.html"),
    "declaracao-dependentes": ("Declaração de dependentes", "pessoal/doc_dependentes.html"),
    "termo-vale-transporte": ("Termo de opção do vale-transporte", "pessoal/doc_vale_transporte.html"),
    "aviso-previo": ("Aviso prévio", "pessoal/doc_aviso_previo.html"),
    "carta-dispensa": ("Comunicação de desligamento", "pessoal/doc_carta_dispensa.html"),
}


@login_required
def documento(request, pk, doc):
    """Modelos de documento já preenchidos com os dados do funcionário, para imprimir. Só o escritório."""
    if not eh_escritorio(request.user):
        raise PermissionDenied
    if doc not in DOCUMENTOS or request.empresa is None:
        raise Http404
    f = get_object_or_404(Funcionario.objects.select_related("cargo", "empresa"), pk=pk, empresa=request.empresa)
    titulo, modelo = DOCUMENTOS[doc]
    # O prazo só sai preenchido quando o cadastro já é de prazo determinado com término (conta o 1º dia).
    dias = (f.data_termino - f.data_admissao).days + 1 if f.tipo_contrato == 2 and f.data_termino else None
    return render(request, modelo, {
        "experiencia": doc == "contrato-experiencia", "dias_experiencia": dias,
        "f": f, "empresa": f.empresa, "titulo": titulo, "hoje": timezone.localdate(),
        "dependentes": f.dependentes.order_by("nome"),
        "r": f.rescisoes.exclude(status="cancelada").order_by("-criada_em").first(),
    })


class JornadaView(EscritorioMixin, View):
    """Marca quem ajustar, mostra a prévia (nada gravado) e só grava quando a pessoa confirma."""

    template_name = "pessoal/jornada.html"

    def _contexto(self):
        maximo = jornada_maxima(INICIO_42H)
        pessoas = Funcionario.objects.filter(
            empresa=self.empresa, data_desligamento__isnull=True, horas_semanais__gt=maximo).order_by("nome")
        # O cadastro guarda uma jornada só: mudar antes de fechar um mês anterior recalcularia aquele mês errado.
        abertas = [str(c) for c in self.empresa.competencias.filter(tipo="mensal").exclude(status="fechada")
                   if c.fim < INICIO_42H]
        return {"pessoas": pessoas, "maximo": maximo, "abertas": abertas, "vale_em": INICIO_42H}

    def get(self, request):
        ctx = self._contexto()
        ctx["form"] = JornadaForm(pessoas=ctx["pessoas"], maximo=ctx["maximo"])
        return render(request, self.template_name, ctx)

    def post(self, request):
        ctx = self._contexto()
        form = ctx["form"] = JornadaForm(request.POST, pessoas=ctx["pessoas"], maximo=ctx["maximo"])
        if ctx["abertas"] or not form.is_valid() or "voltar" in request.POST:
            return render(request, self.template_name, ctx)
        if "confirmar" not in request.POST:
            ctx["previa"] = form.cleaned_data
            return render(request, self.template_name, ctx)
        self._aplicar(form.cleaned_data)
        return redirect("pessoal:lista")

    def _aplicar(self, dados):
        pessoas = list(dados["funcionarios"])
        with transaction.atomic():
            for f in pessoas:
                f.horas_semanais, f.descricao_jornada = dados["horas_semanais"], dados["descricao_jornada"]
                f.save(update_fields=["horas_semanais", "descricao_jornada", "atualizado_em"])
        messages.success(self.request, f"Jornada ajustada para {len(pessoas)} pessoa(s). O salário não mudou.")
        if not self.empresa.envio_automatico:
            messages.warning(self.request, "O envio automático está desligado: nada foi gerado para o eSocial.")
            return
        gerados, sem_evento = 0, []
        for f in pessoas:
            try:
                eventos = gerar_alteracoes(f, {"horas_semanais", "descricao_jornada"}, max(INICIO_42H, f.data_admissao))
            except ErroESocial as exc:
                messages.warning(self.request, f"{f.nome}: {exc}")
                continue
            gerados += sum(e.status != "erro" for e in eventos)
            sem_evento += [f.nome] if not eventos else []
            for e in eventos:
                if e.status == "erro":
                    messages.warning(self.request, f"{f.nome}: {e.tipo} ficou com problema: {e.mensagens[0]}")
        if gerados:
            messages.success(self.request, f"{gerados} evento(s) na fila do eSocial.")
            if problema := tentar_processar(self.empresa):
                messages.warning(self.request, problema)
        if sem_evento:
            messages.warning(self.request, "Sem evento (a admissão não está no sistema nem marcada como já enviada): "
                             + ", ".join(sem_evento) + ".")
