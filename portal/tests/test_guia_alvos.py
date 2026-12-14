"""Cada botão que o guia ao vivo aponta tem de existir na tela, senão o passo a passo se perde.

Abre as telas com os dados de demonstração e confere cada alvo dos roteiros com o seletor CSS do guia.js.
"""

import re
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from lxml import html

from folha.models import Competencia
from portal.models import Pedido
from pessoal.models import Funcionario

from .fabrica import dona

# Telas que só aparecem depois de um envio (link do convite, prévia da jornada): conferidas à mão no navegador.
SO_DEPOIS_DE_ENVIAR = {"#link-convite", 'main button[name="confirmar"]'}


def _xpath(seletor):
    """Converte o pouco de CSS que os roteiros usam (tag, #id, .classe, [a=v], [a^=v], [a$=v], :not([..]))."""
    partes = []
    for bloco in seletor.split():
        m = re.match(r"^([a-z]*)(.*)$", bloco)
        tag, resto = m.group(1) or "*", m.group(2)
        conds = []
        for nao, corpo in re.findall(r'(:not\()?(\[[^\]]+\]|#[\w-]+|\.[\w-]+)\)?', resto):
            if corpo.startswith("#"):
                cond = f"@id='{corpo[1:]}'"
            elif corpo.startswith("."):
                cond = f"contains(concat(' ',normalize-space(@class),' '),' {corpo[1:]} ')"
            else:
                attr = re.match(r'\[([\w-]+)(?:([\^$]?)="([^"]*)")?\]', corpo)
                nome, op, valor = attr.groups()
                if valor is None:
                    cond = f"@{nome}"
                elif op == "^":
                    cond = f"starts-with(@{nome},'{valor}')"
                elif op == "$":
                    cond = f"substring(@{nome},string-length(@{nome})-{len(valor) - 1})='{valor}'"
                else:
                    cond = f"@{nome}='{valor}'"
            conds.append(f"not({cond})" if nao else cond)
        partes.append(tag + "".join(f"[{c}]" for c in conds))
    return "//" + "//".join(partes)


class XpathTest(TestCase):
    def test_conversao(self):
        doc = html.fromstring('<main><form action="/x/aprovar/" class="card"><button class="btn primario">ok</button></form>'
                              '<a class="btn" href="/folha/3/">a</a><a class="btn" href="/folha/nova/">b</a></main>')
        self.assertEqual(len(doc.xpath(_xpath('main form[action$="/aprovar/"] button'))), 1)
        self.assertEqual(len(doc.xpath(_xpath("main form.card button.primario"))), 1)
        self.assertEqual(len(doc.xpath(_xpath('main a.btn[href^="/folha/"]:not([href="/folha/nova/"])'))), 1)
        self.assertEqual(len(doc.xpath(_xpath('main form[action$="/fechar/"] button'))), 0)


class AlvosDoGuiaTest(TestCase):
    def setUp(self):
        call_command("dados_demo", stdout=StringIO())
        self.comp = Competencia.objects.get(mes=10)
        self.empresa = self.comp.empresa

    def _telas(self, urls):
        telas = {}
        for url in urls:
            resposta = self.client.get(url)
            self.assertEqual(resposta.status_code, 200, url)
            telas[url.split("?")[0]] = html.fromstring(resposta.content)
        return telas

    def _conferir(self, telas):
        guias = self.client.get(reverse("portal:como_usar")).context["tutoriais"]
        self.assertTrue(guias)
        sem_tela = []
        for g in guias:
            for n, passo in enumerate(g["passos"], 1):
                if not passo["alvo"] or passo["alvo"] in SO_DEPOIS_DE_ENVIAR:
                    continue
                caminhos = [c for c in telas if re.search(passo["pagina"], c)] if passo["pagina"] != "." else list(telas)
                if not caminhos:
                    sem_tela.append(f'{g["id"]} passo {n}: {passo["pagina"]}')
                    continue
                with self.subTest(guia=g["id"], passo=n):
                    achou = [c for c in caminhos if telas[c].xpath(_xpath(passo["alvo"]))]
                    self.assertTrue(achou, f'{passo["alvo"]} não aparece em {caminhos}')
        self.assertEqual(sem_tela, [], "abra também estas telas no teste")

    def test_escritorio(self):
        self.client.force_login(User.objects.create_superuser("chefe", "chefe@exemplo.com", "Senha-do-chefe-2026"))
        pedido = Pedido.objects.create(empresa=self.empresa, criado_por=dona(self.empresa), tipo="duvida",
                                       respostas={"texto": "x"})
        telas = self._telas([
            reverse("dashboard"), reverse("empresas:lista"), reverse("empresas:nova"),
            reverse("empresas:certificado", args=[self.empresa.pk]), reverse("empresas:editar", args=[self.empresa.pk]),
            reverse("pessoal:lista"), reverse("pessoal:novo"), reverse("pessoal:cargos"),
            reverse("folha:competencias"), reverse("folha:competencia_nova"),
            reverse("folha:competencia", args=[self.comp.pk]),
            reverse("folha:ferias"), reverse("folha:ferias_nova"), reverse("folha:rescisoes"),
            reverse("folha:rescisao_nova"), reverse("folha:convencoes"), reverse("folha:convencao_nova"),
            reverse("portal:escritorio_pedidos"), reverse("portal:escritorio_pedido", args=[pedido.pk]),
            reverse("alterar_senha"),
        ])
        # A jornada só mostra o formulário com as folhas anteriores fechadas e alguém acima do novo limite.
        Competencia.objects.update(status="fechada")
        Funcionario.objects.filter(empresa=self.empresa).update(horas_semanais=44)
        telas.update(self._telas([reverse("pessoal:jornada")]))
        self._conferir(telas)

    def test_cliente_com_o_sistema(self):
        self.empresa.cliente_completo = True
        self.empresa.save()
        self.client.force_login(dona(self.empresa))
        self._conferir(self._telas([
            reverse("dashboard"), reverse("pessoal:lista"), reverse("pessoal:novo"), reverse("pessoal:cargos"),
            reverse("folha:competencias"), reverse("folha:competencia_nova"),
            reverse("folha:competencia", args=[self.comp.pk]),
            reverse("folha:ferias"), reverse("folha:ferias_nova"), reverse("folha:rescisoes"),
            reverse("folha:rescisao_nova"), reverse("alterar_senha"),
            reverse("portal:pedidos"), reverse("portal:pedido_novo"),
            reverse("portal:pedido_criar", args=["duvida"]), reverse("portal:holerites"),
        ]))

    def test_cliente_so_do_portal(self):
        self.comp.status = "fechada"
        self.comp.save()
        self.client.force_login(dona(self.empresa))
        self._conferir(self._telas([
            reverse("portal:inicio"), reverse("portal:pedidos"), reverse("portal:pedido_novo"),
            reverse("portal:pedido_criar", args=["duvida"]), reverse("portal:holerites"),
        ]))
