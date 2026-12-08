from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import F
from django.utils import timezone

from empresas.models import Empresa, _storage_privado
from folha.models import Ferias, Rescisao
from pessoal.models import Funcionario


class Pedido(models.Model):
    """O que a dona pede ao escritório. As respostas ficam aqui até o escritório aprovar (nada vai antes ao eSocial)."""

    TIPOS = [
        ("contratei", "Contratei alguém"),
        ("sair", "Alguém vai sair"),
        ("ferias", "Férias"),
        ("alterar", "Alterar dados de alguém"),
        ("documento", "Mandar documento"),
        ("duvida", "Dúvida"),
    ]
    SITUACOES = [
        ("enviado", "Enviado"),
        ("em_analise", "Em análise"),
        ("devolvido", "Devolvido para corrigir"),
        ("aprovado", "Aprovado"),
        ("concluido", "Concluído"),
        ("cancelado", "Cancelado"),
    ]
    ABERTOS = ("enviado", "em_analise", "devolvido")

    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="pedidos")
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    tipo = models.CharField(max_length=10, choices=TIPOS)
    situacao = models.CharField("situação", max_length=10, choices=SITUACOES, default="enviado")
    respostas = models.JSONField(default=dict, blank=True)
    funcionario = models.ForeignKey(Funcionario, on_delete=models.SET_NULL, null=True, blank=True, related_name="pedidos")
    ferias = models.ForeignKey(Ferias, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    rescisao = models.ForeignKey(Rescisao, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    eventos_esocial = models.JSONField(default=list, blank=True,
                                       help_text="Chaves dos eventos do eSocial que concluem o pedido (alterar dados).")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-criado_em"]

    def __str__(self):
        return f"Pedido {self.pk}: {self.get_tipo_display()}"

    @property
    def aberto(self):
        return self.situacao in self.ABERTOS

    PASSOS = [("enviado", "Enviado"), ("em_analise", "Em análise"), ("aprovado", "Aprovado"), ("concluido", "Concluído")]

    def linha_do_tempo(self) -> list[tuple[str, str]]:
        """Passos para a dona: (rótulo, "feito" | "atual" | ""). Devolvido fica no passo "Em análise"."""
        if self.situacao == "cancelado":
            return []
        chaves = [c for c, _ in self.PASSOS]
        atual = chaves.index("em_analise" if self.situacao == "devolvido" else self.situacao)
        return [(rotulo, "feito" if i < atual else "atual" if i == atual else "") for i, (_, rotulo) in enumerate(self.PASSOS)]

    def mudar(self, situacao: str, por, texto: str = "") -> None:
        self.situacao = situacao
        self.save(update_fields=["situacao", "atualizado_em"])
        if texto:
            Mensagem.objects.create(pedido=self, autor=por, texto=texto)

    def evento_aceito(self) -> bool:
        from esocial.models import Evento

        if self.tipo == "alterar":  # vale o último evento de cada chave (retificação ou "gerar de novo")
            ultimo = dict(Evento.objects.filter(empresa_id=self.empresa_id, chave__in=self.eventos_esocial,
                                                ambiente=self.empresa.ambiente_esocial)
                          .order_by("criado_em", "pk").values_list("chave", "status"))
            return bool(self.eventos_esocial) and all(ultimo.get(c) == "aceito" for c in self.eventos_esocial)
        filtro = {
            "contratei": ("S-2200", "funcionario", self.funcionario_id),
            "sair": ("S-2299", "funcionario", self.funcionario_id),
            "ferias": ("S-2230", "ferias", self.ferias_id),
        }.get(self.tipo)
        if not filtro or filtro[2] is None:
            return False
        tipo, campo, valor = filtro
        return Evento.objects.filter(tipo=tipo, status="aceito", ambiente=self.empresa.ambiente_esocial,
                                     **{campo: valor}).exists()


def concluir_os_aceitos(pedidos) -> None:
    for p in pedidos.filter(situacao="aprovado"):
        if p.evento_aceito():
            p.mudar("concluido", None, "O eSocial recebeu e aceitou. Pedido concluído.")


class Mensagem(models.Model):
    """Conversa do pedido. Autor vazio = aviso do sistema (mudança de situação)."""

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="mensagens")
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    texto = models.TextField()
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["criado_em", "pk"]


def _caminho_anexo(instance, filename):
    return f"anexos/pedido_{instance.pedido_id}/{uuid4().hex}{Path(filename).suffix}"


class Anexo(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="anexos")
    arquivo = models.FileField(storage=_storage_privado, upload_to=_caminho_anexo)
    nome = models.CharField(max_length=100)
    tipo_conteudo = models.CharField(max_length=40)
    tamanho = models.PositiveIntegerField()
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["criado_em", "pk"]


class Contador(models.Model):
    """Visitas e cliques por dia na página aberta "Quanto custa um funcionário?"."""

    EVENTOS = [("visita", "Visita à página"), ("whatsapp", "Clique no WhatsApp"), ("cadastro", "Clique no cadastro")]

    dia = models.DateField()
    evento = models.CharField(max_length=10, choices=EVENTOS)
    total = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["dia", "evento"], name="contador_dia_evento")]
        ordering = ["-dia", "evento"]
        verbose_name = "contador da calculadora"
        verbose_name_plural = "contadores da calculadora"

    def __str__(self):
        return f"{self.dia:%d/%m/%Y} · {self.get_evento_display()}: {self.total}"

    @classmethod
    def somar(cls, evento: str):
        linha, _ = cls.objects.get_or_create(dia=timezone.localdate(), evento=evento)
        cls.objects.filter(pk=linha.pk).update(total=F("total") + 1)
