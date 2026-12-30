import hashlib
import secrets
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from .cripto import cifrar, cifrar_bytes, decifrar, decifrar_bytes
from .validators import cnpj_valido, formatar_cnpj, normalizar_cnpj, so_digitos


def _storage_privado():
    if settings.FOLHA_ARQUIVOS_NO_BANCO:
        from .armazenamento import BancoStorage

        return BancoStorage()
    return FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT)


class ArquivoPrivado(models.Model):
    """Arquivo guardado no banco (certificados), para hospedagens sem disco permanente."""

    nome = models.CharField(max_length=255, unique=True)
    conteudo = models.BinaryField()
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "arquivo privado"
        verbose_name_plural = "arquivos privados"

    def __str__(self):
        return self.nome


def _caminho_certificado(instance, filename):
    return f"certificados/empresa_{instance.pk or 'nova'}_{Path(filename).name}"


class Empresa(models.Model):
    """Empregador. Um escritório pode ter várias empresas clientes."""

    TP_INSC = [(1, "CNPJ"), (2, "CPF")]
    CLASS_TRIB = [
        ("01", "01 - Simples Nacional (tributação previdenciária substituída)"),
        ("02", "02 - Simples Nacional (tributação previdenciária não substituída)"),
        ("03", "03 - Simples Nacional (substituída e não substituída concomitantemente)"),
        ("04", "04 - MEI"),
        ("99", "99 - Demais pessoas jurídicas (Lucro Real/Presumido)"),
    ]
    GRUPO_ESOCIAL = [
        (1, "1º grupo (faturou mais de R$ 78 milhões em 2016)"),
        (2, "2º grupo (até R$ 78 milhões em 2016 e fora do Simples em 01/07/2018)"),
        (3, "3º grupo (no Simples em 01/07/2018, ou desde a abertura se abriu depois; sem fins lucrativos; pessoa física)"),
    ]
    # Início dos eventos não periódicos (Portaria Conjunta SEPRT/RFB/ME 71/2021, art. 4º).
    INICIO_NAO_PERIODICOS = {1: date(2018, 3, 1), 2: date(2018, 10, 10), 3: date(2019, 4, 10)}
    AMBIENTE = [(2, "Produção restrita (testes)"), (1, "Produção (valendo)")]

    razao_social = models.CharField("razão social", max_length=115)
    nome_fantasia = models.CharField("nome fantasia", max_length=115, blank=True)
    tp_insc = models.PositiveSmallIntegerField("tipo de inscrição", choices=TP_INSC, default=1)
    nr_insc = models.CharField("CNPJ/CPF", max_length=18, unique=True)
    class_trib = models.CharField("classificação tributária", max_length=2, choices=CLASS_TRIB, default="99")
    simples_anexo_iv = models.BooleanField(
        "Simples Nacional - Anexo IV",
        default=False,
        help_text="Empresas do Anexo IV recolhem a contribuição patronal (CPP) fora do DAS.",
    )
    cnae = models.CharField("CNAE preponderante", max_length=9, help_text="7 dígitos (ex.: 4711-3/02)")
    fpas = models.CharField("FPAS", max_length=3, default="515")
    cod_terceiros = models.CharField("código de terceiros", max_length=4, default="0115")
    aliq_terceiros = models.DecimalField(
        "alíquota de terceiros (%)", max_digits=5, decimal_places=2, default=Decimal("5.80")
    )
    aliq_rat = models.PositiveSmallIntegerField(
        "alíquota RAT (%)", choices=[(1, "1%"), (2, "2%"), (3, "3%")], default=1
    )
    fap = models.DecimalField(
        "FAP",
        max_digits=6,
        decimal_places=4,
        default=Decimal("1.0000"),
        validators=[MinValueValidator(Decimal("0.5")), MaxValueValidator(Decimal("2"))],
    )
    cnpj_sindicato = models.CharField(
        "CNPJ do sindicato da categoria", max_length=18, blank=True,
        help_text="Obrigatório no S-2200 (admissão).",
    )
    inicio_esocial = models.CharField(
        "início de validade no eSocial (AAAA-MM)", max_length=7, default="2026-01"
    )
    grupo_esocial = models.PositiveSmallIntegerField(
        "grupo do eSocial", choices=GRUPO_ESOCIAL, null=True, blank=True,
        help_text="Só é preciso se algum sócio começou entre 01/03/2018 e 09/04/2019.",
    )
    logradouro = models.CharField("endereço (rua, avenida)", max_length=100, blank=True)
    numero = models.CharField("número", max_length=10, blank=True)
    complemento = models.CharField(max_length=30, blank=True)
    bairro = models.CharField(max_length=90, blank=True)
    cep = models.CharField("CEP", max_length=9, blank=True)
    municipio = models.CharField(max_length=60, blank=True)
    feriados_locais = models.TextField(
        "feriados da cidade e do estado", blank=True,
        help_text='Uma data por linha. "dd/mm" vale todo ano (ex.: 08/04 - aniversário de Cuiabá); '
                  '"dd/mm/aaaa" só naquele ano (ex.: Sexta-feira da Paixão). Os nacionais já estão no sistema.',
    )
    uf = models.CharField("UF", max_length=2, blank=True)
    dia_pagamento = models.PositiveSmallIntegerField(
        "dia do pagamento do salário", default=5,
        help_text="Dia do mês seguinte em que o salário é pago (até o 5º dia útil).",
    )

    ambiente_esocial = models.PositiveSmallIntegerField("ambiente eSocial", choices=AMBIENTE, default=2)
    certificado = models.FileField(
        "certificado digital A1 (.pfx)", storage=_storage_privado, upload_to=_caminho_certificado, blank=True
    )
    certificado_senha_cifrada = models.TextField(blank=True, editable=False)
    transmissor_cnpj = models.CharField(
        "CNPJ/CPF do transmissor", max_length=18, blank=True,
        help_text="Quem assina e envia (o escritório contábil ou a própria empresa). Em branco = a própria empresa.",
    )

    envio_automatico = models.BooleanField(
        "envio automático ao eSocial", default=True,
        help_text="Gera e transmite sozinho os eventos ao salvar admissões, férias, desligamentos e ao apurar a folha.",
    )
    cliente_completo = models.BooleanField(
        "cliente usa o sistema completo", default=False,
        help_text="Quem foi convidado passa a lançar funcionários, folha, férias e rescisão desta empresa.",
    )
    cliente_envia = models.BooleanField(
        "cliente pode enviar ao eSocial", default=False,
        help_text="Ligue depois de enviar o primeiro mês. Com o sistema completo ligado e esta opção desligada, "
                  "nada é enviado sozinho: o escritório confere e envia pela tela do eSocial.",
    )
    envio_em_andamento = models.DateTimeField(null=True, blank=True, editable=False)
    esocial_ja_iniciado = models.BooleanField(
        "empresa já cadastrada no eSocial por outro sistema", default=False,
        help_text="Marque se o S-1000/S-1005/S-1020 já foram enviados (ex.: pelo Domínio). "
                  "O FolhaWeb então só envia as rubricas próprias (S-1010).",
    )

    ativa = models.BooleanField(default=True)
    criada_em = models.DateTimeField(auto_now_add=True)

    # Cadastro aberto: a dona cadastra, o escritório confere e libera.
    SITUACAO = [("em_analise", "Em análise"), ("ativa", "Ativa"), ("recusada", "Recusada")]
    situacao = models.CharField("situação", max_length=10, choices=SITUACAO, default="ativa")
    motivo_recusa = models.TextField("motivo da recusa", blank=True)
    funcionarios_informados = models.PositiveIntegerField("funcionários informados no cadastro", null=True, blank=True)
    validada_em = models.DateTimeField(null=True, blank=True, editable=False)
    validada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+"
    )

    class Meta:
        ordering = ["razao_social"]
        verbose_name = "empresa"

    def __str__(self):
        return self.nome_fantasia or self.razao_social

    @property
    def envia_sozinho(self) -> bool:
        return self.envio_automatico and not (self.cliente_completo and not self.cliente_envia)

    # --- dados derivados -------------------------------------------------
    def save(self, *args, **kwargs):
        self.nr_insc = normalizar_cnpj(self.nr_insc) if self.tp_insc == 1 else so_digitos(self.nr_insc)
        self.cnpj_sindicato = normalizar_cnpj(self.cnpj_sindicato)
        self.transmissor_cnpj = normalizar_cnpj(self.transmissor_cnpj)
        self.cep = so_digitos(self.cep)
        self.cnae = so_digitos(self.cnae)
        super().save(*args, **kwargs)

    @property
    def endereco(self) -> str:
        """Endereço em uma linha para os documentos; vazio quando a rua não foi preenchida."""
        if not self.logradouro:
            return ""
        partes = [f"{self.logradouro}, {self.numero or 's/n'}" + (f" {self.complemento}" if self.complemento else "")]
        if self.bairro:
            partes.append(self.bairro)
        cidade = "/".join(p for p in (self.municipio, self.uf) if p)
        if cidade:
            partes.append(cidade)
        if self.cep:
            partes.append(f"CEP {self.cep[:5]}-{self.cep[5:]}" if len(self.cep) == 8 else f"CEP {self.cep}")
        return ", ".join(partes)

    @property
    def nr_insc_formatado(self):
        return formatar_cnpj(self.nr_insc) if self.tp_insc == 1 else self.nr_insc

    @property
    def nr_insc_esocial(self):
        """No eSocial, para CNPJ informa-se apenas a raiz (8 posições)."""
        return self.nr_insc[:8] if self.tp_insc == 1 else self.nr_insc

    def cadastramento_inicial(self, inicio: date) -> bool | None:
        """cadIni: começou antes da obrigação dos eventos não periódicos? None: depende do grupo, não informado."""
        datas = self.INICIO_NAO_PERIODICOS
        if inicio < min(datas.values()):
            return True
        if inicio >= max(datas.values()):
            return False
        return inicio < datas[self.grupo_esocial] if self.grupo_esocial else None

    @property
    def optante_simples(self):
        return self.class_trib in {"01", "02", "03", "04"}

    @property
    def recolhe_cpp_patronal(self):
        """Simples Nacional (exceto Anexo IV) não recolhe a cota patronal de 20% fora do DAS."""
        return not self.optante_simples or self.simples_anexo_iv

    @property
    def transmissor(self):
        doc = self.transmissor_cnpj or self.nr_insc
        tp = 1 if len(doc) == 14 else 2
        return tp, doc

    # --- certificado -----------------------------------------------------
    def definir_senha_certificado(self, senha: str):
        self.certificado_senha_cifrada = cifrar(senha)

    @property
    def senha_certificado(self) -> str:
        return decifrar(self.certificado_senha_cifrada)

    def guardar_certificado(self, nome: str, conteudo: bytes):
        from django.core.files.base import ContentFile

        self.certificado.save(nome, ContentFile(cifrar_bytes(conteudo)), save=False)

    def bytes_do_certificado(self) -> bytes:
        """O .pfx decifrado, só na memória. O guardado antes da cifra é cifrado aqui, no primeiro uso."""
        with self.certificado.open("rb") as fh:
            guardado = fh.read()
        conteudo = decifrar_bytes(guardado)
        if conteudo is guardado:
            antigo = self.certificado.name
            self.guardar_certificado(Path(antigo).name, conteudo)
            self.save(update_fields=["certificado"])
            self.certificado.storage.delete(antigo)  # só depois de o cifrado estar gravado
        return conteudo

    @property
    def tem_certificado(self):
        return bool(self.certificado) and bool(self.certificado_senha_cifrada)

    def clean(self):
        from django.core.exceptions import ValidationError

        erros = {}
        if self.tp_insc == 1 and not cnpj_valido(self.nr_insc):
            erros["nr_insc"] = "CNPJ inválido."
        if self.cnpj_sindicato and not cnpj_valido(self.cnpj_sindicato):
            erros["cnpj_sindicato"] = "CNPJ do sindicato inválido."
        if self.transmissor_cnpj and len(normalizar_cnpj(self.transmissor_cnpj)) == 14 and not cnpj_valido(
            self.transmissor_cnpj
        ):
            erros["transmissor_cnpj"] = "CNPJ do transmissor inválido."
        if len(so_digitos(self.cnae)) != 7:
            erros["cnae"] = "Informe o CNAE com 7 dígitos."
        if erros:
            raise ValidationError(erros)

    # --- aliquotas patronais --------------------------------------------
    @property
    def aliq_rat_ajustada(self) -> Decimal:
        return (Decimal(self.aliq_rat) * self.fap).quantize(Decimal("0.0001"))

    @property
    def cod_lotacao_padrao(self):
        return "LOT01"


class Acesso(models.Model):
    """Vínculo da dona (usuário que não é do escritório) com a empresa que ela pode ver no portal."""

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="acessos")
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="acessos")
    cpf = models.CharField("CPF", max_length=11, blank=True)
    celular = models.CharField(max_length=20, blank=True)
    termos_versao = models.CharField("versão dos termos aceitos", max_length=20)
    termos_aceitos_em = models.DateTimeField(default=timezone.now)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("usuario", "empresa")]

    def __str__(self):
        return f"{self.usuario} → {self.empresa}"


class Convite(models.Model):
    """Link de uso único (7 dias) para a dona de uma empresa já cadastrada criar a conta."""

    VALIDADE = timedelta(days=7)

    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="convites")
    codigo_hash = models.CharField(max_length=64, unique=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    criado_em = models.DateTimeField(default=timezone.now)
    usado_em = models.DateTimeField(null=True, blank=True)
    usado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    @staticmethod
    def _hash(codigo: str) -> str:
        return hashlib.sha256(codigo.encode()).hexdigest()

    @classmethod
    def criar(cls, empresa, por):
        """Devolve (convite, código em claro). O código só existe nesta resposta; o banco guarda o hash."""
        codigo = secrets.token_urlsafe(32)
        return cls.objects.create(empresa=empresa, criado_por=por, codigo_hash=cls._hash(codigo)), codigo

    @classmethod
    def pelo_codigo(cls, codigo: str):
        return cls.objects.filter(
            codigo_hash=cls._hash(codigo or ""), usado_em__isnull=True, criado_em__gt=timezone.now() - cls.VALIDADE
        ).select_related("empresa").first()


class Preferencia(models.Model):
    """Cor e aparência escolhidas pela pessoa; valem em qualquer navegador, mesmo depois de sair."""

    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="preferencia")
    cor = models.CharField(max_length=20, blank=True)
    tema = models.CharField(max_length=10, blank=True, help_text="light, dark ou vazio (automático)")

    def __str__(self):
        return f"Preferências de {self.usuario}"


class SegundaEtapa(models.Model):
    """Código do aplicativo autenticador (TOTP) para quem é do escritório. Excluir a linha desliga para a pessoa."""

    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="segunda_etapa")
    segredo_cifrado = models.TextField()
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "código do celular"
        verbose_name_plural = "códigos do celular"

    @property
    def segredo(self) -> str:
        return decifrar(self.segredo_cifrado)

    def __str__(self):
        return f"Código do celular de {self.usuario}"
