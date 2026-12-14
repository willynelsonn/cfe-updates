import logging
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, ListView, UpdateView

from config.seguranca import destino_seguro, email_ligado
from folha.models import criar_rubricas_padrao

from .acesso import eh_escritorio, empresas_completas
from .consulta_cnpj import consultar_cnpj
from .forms import CertificadoForm, EmpresaForm, ValidarEmpresaForm
from .models import Convite, Empresa
from .validators import cnpj_valido, normalizar_cnpj

logger = logging.getLogger(__name__)


class SoEscritorioMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return eh_escritorio(self.request.user)


class EmpresaListView(SoEscritorioMixin, ListView):
    model = Empresa
    template_name = "empresas/lista.html"


class EmpresaCreateView(SoEscritorioMixin, CreateView):
    model = Empresa
    form_class = EmpresaForm
    template_name = "form.html"
    extra_context = {"titulo": "Nova empresa", "busca_cnpj": True}
    success_url = reverse_lazy("empresas:lista")

    def get_initial(self):
        """Com ?cnpj=, preenche o formulário com os dados abertos da Receita (BrasilAPI)."""
        cnpj = self.request.GET.get("cnpj", "").strip()
        if not cnpj or self.request.method != "GET":
            return super().get_initial()
        cnpj = normalizar_cnpj(cnpj)
        if not cnpj_valido(cnpj):
            messages.error(self.request, "CNPJ inválido. Confira os números.")
            return super().get_initial()
        dados = consultar_cnpj(cnpj)
        if not dados:
            messages.warning(self.request, "Não achamos o CNPJ na Receita agora. Preencha à mão.")
            return {"nr_insc": cnpj}
        messages.success(self.request, "Dados da Receita preenchidos. Confira e complete o resto.")
        return {"nr_insc": cnpj, **dados}

    def form_valid(self, form):
        resp = super().form_valid(form)
        criar_rubricas_padrao(self.object)
        self.request.session["empresa_id"] = self.object.pk
        self.request.session["empresa_escolhida"] = True
        messages.success(self.request, "Empresa cadastrada. Agora envie o certificado digital e os eventos iniciais.")
        return resp


class EmpresaUpdateView(SoEscritorioMixin, UpdateView):
    model = Empresa
    form_class = EmpresaForm
    template_name = "form.html"
    extra_context = {"titulo": "Editar empresa"}
    success_url = reverse_lazy("empresas:lista")

    def form_valid(self, form):
        from esocial.servico import trocar_ambiente

        antigo = form.initial.get("ambiente_esocial")
        resp = super().form_valid(form)
        if "ambiente_esocial" in form.changed_data and (reabertas := trocar_ambiente(self.object, antigo)):
            messages.info(self.request, f"{len(reabertas)} folha(s) fechada(s) em testes voltaram para Calculada: "
                                        "confira e feche de novo para enviar em produção.")
        return resp


@login_required
@require_POST
def selecionar(request, pk):
    permitidas = Empresa.objects.filter(ativa=True) if eh_escritorio(request.user) else empresas_completas(request.user)
    empresa = get_object_or_404(permitidas, pk=pk)
    request.session["empresa_id"] = empresa.pk
    request.session["empresa_escolhida"] = True
    return redirect(destino_seguro(request, "dashboard"))


@login_required
@user_passes_test(eh_escritorio)
@require_POST
def copia(request, pk):
    from django.http import HttpResponse

    from .copia import gerar_zip

    empresa = get_object_or_404(Empresa, pk=pk)
    logger.info("Cópia dos dados da empresa %s baixada por %s", empresa.pk, request.user.pk)
    resposta = HttpResponse(gerar_zip(empresa), content_type="application/zip")
    resposta["Content-Disposition"] = f'attachment; filename="copia-empresa-{empresa.pk}-{timezone.localdate():%Y-%m-%d}.zip"'
    return resposta


@login_required
@user_passes_test(eh_escritorio)
def certificado(request, pk):
    empresa = get_object_or_404(Empresa, pk=pk)
    form = CertificadoForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        cert = form.cleaned_data["certificado"]
        if empresa.certificado:
            empresa.certificado.delete(save=False)
        empresa.certificado.save(form.cleaned_data["arquivo"].name, ContentFile(form.cleaned_data["arquivo"].read()),
                                 save=False)
        empresa.definir_senha_certificado(form.cleaned_data["senha"])
        empresa.save()
        messages.success(request, f"Certificado de {cert.titular} salvo (válido até {cert.validade:%d/%m/%Y}).")
        return redirect("empresas:lista")
    return render(request, "form.html", {"form": form, "titulo": f"Certificado digital - {empresa}", "multipart": True})


@login_required
@user_passes_test(eh_escritorio)
def validar(request, pk):
    """O escritório confere a empresa que a dona cadastrou: completa os dados técnicos e libera, ou recusa."""
    # Empresa já ativa não passa por aqui: liberar de novo desligaria o envio automático dela.
    empresa = get_object_or_404(Empresa, pk=pk, situacao__in=["em_analise", "recusada"])
    acao = request.POST.get("acao") if request.method == "POST" else None
    form = ValidarEmpresaForm(request.POST if acao == "liberar" else None, instance=empresa)
    erro_motivo = ""
    if acao == "recusar":
        motivo = request.POST.get("motivo", "").strip()
        if motivo:
            Empresa.objects.filter(pk=pk).update(situacao="recusada", ativa=False, motivo_recusa=motivo,
                                                 validada_em=timezone.now(), validada_por=request.user)
            messages.success(request, f"{empresa.razao_social} recusada. A dona vê o motivo ao entrar.")
            return redirect("empresas:lista")
        erro_motivo = "Escreva o motivo: a dona vai ler."
    elif acao == "liberar" and form.is_valid():
        with transaction.atomic():
            e = form.save(commit=False)
            e.situacao, e.ativa, e.envio_automatico, e.motivo_recusa = "ativa", True, False, ""
            e.transmissor_cnpj = e.transmissor_cnpj or settings.FOLHA_ESCRITORIO_CNPJ
            e.validada_em, e.validada_por = timezone.now(), request.user
            e.save()
            criar_rubricas_padrao(e)
        messages.success(request, f"{e.razao_social} liberada. Envie o certificado para ligar o envio ao eSocial.")
        return redirect("empresas:lista")
    return render(request, "empresas/validar.html", {
        "empresa": empresa, "form": form, "erro_motivo": erro_motivo,
        "acessos": empresa.acessos.select_related("usuario"),
    })


@login_required
@user_passes_test(eh_escritorio)
@require_POST
def convidar(request, pk):
    """Gera o link de uso único para a dona criar a conta. O link aparece só nesta resposta."""
    empresa = get_object_or_404(Empresa, pk=pk)
    _, codigo = Convite.criar(empresa, request.user)
    link = request.build_absolute_uri(reverse("portal:convite", args=[codigo]))
    texto = f"Olá! Este é o seu link para entrar no portal da {empresa.razao_social} (vale por 7 dias): {link}"
    return render(request, "empresas/convite_link.html", {
        "empresa": empresa, "link": link, "whatsapp": "https://wa.me/?text=" + quote(texto), "codigo": codigo,
        "email_ligado": email_ligado(),
    })


@login_required
@user_passes_test(eh_escritorio)
@require_POST
def convite_email(request, pk):
    """Manda por e-mail o link gerado em `convidar`; o código volta no POST e precisa ser desta empresa e estar valendo."""
    empresa = get_object_or_404(Empresa, pk=pk)
    codigo = request.POST.get("codigo", "")
    convite = Convite.pelo_codigo(codigo)
    if convite is None or convite.empresa_id != empresa.pk:
        raise Http404
    if not email_ligado():
        messages.error(request, "O envio de e-mail não está configurado: nada foi mandado. Gere outro convite e mande pelo WhatsApp.")
        return redirect("empresas:lista")
    email = request.POST.get("email", "").strip()
    try:
        validate_email(email)
    except ValidationError:
        return HttpResponseBadRequest("E-mail inválido.")
    link = request.build_absolute_uri(reverse("portal:convite", args=[codigo]))
    try:
        send_mail(f"Convite para o portal da {empresa.razao_social}",
                  f"Olá!\n\nEste é o seu link para entrar no portal da {empresa.razao_social}. "
                  f"Ele vale por 7 dias e funciona uma vez só:\n\n{link}\n", None, [email])
    except Exception:
        logger.exception("Convite por e-mail não saiu (empresa %s)", empresa.pk)
        messages.error(request, "Não deu para mandar o e-mail agora. Gere outro convite e mande pelo WhatsApp.")
        return redirect("empresas:lista")
    messages.success(request, f"Convite mandado para {email}.")
    return redirect("empresas:lista")
