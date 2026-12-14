// Passo a passo ao vivo: escurece a tela, acende o botão certo e uma mãozinha mostra o clique.
// Só mostra: quem clica, preenche e salva é a pessoa.
(function () {
  var fonte = document.getElementById("guias");
  if (!fonte) return;
  var guias = JSON.parse(fonte.textContent);
  var CHAVE = "guia";

  function ler() { try { return JSON.parse(sessionStorage.getItem(CHAVE)); } catch (e) { return null; } }
  function gravar(v) { try { v ? sessionStorage.setItem(CHAVE, JSON.stringify(v)) : sessionStorage.removeItem(CHAVE); } catch (e) {} }
  function visto() { try { localStorage.setItem("guia-oferecido", "1"); } catch (e) {} }
  function achar(id) { return guias.filter(function (g) { return g.id === id; })[0]; }

  function naPagina(passo) { return new RegExp(passo.pagina).test(location.pathname); }
  function destaTela(passo) { return passo.pagina !== "." && naPagina(passo); }

  function visivel(el) {
    var r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && r.right > 0 && r.left < innerWidth;
  }
  // Item guardado num menu fechado: aponta primeiro o botão que abre o menu.
  function alvo(seletor) {
    var achados = seletor ? Array.prototype.slice.call(document.querySelectorAll(seletor)) : [];
    var el = achados.filter(visivel)[0];
    if (el) return { el: el, menu: false };
    for (var i = 0; i < achados.length; i++) {
      var caixa = achados[i].closest("#menu-mais, #folha-movel, #pop-conta");
      var botao = caixa && document.querySelector('[aria-controls="' + caixa.id + '"]');
      if (botao && visivel(botao)) return { el: botao, menu: true };
    }
    return null;
  }

  function criar(tag, classe, texto) {
    var el = document.createElement(tag);
    if (classe) el.className = classe;
    if (texto) el.textContent = texto;
    return el;
  }
  function botao(texto, classe, acao) {
    var b = criar("button", "btn pequeno " + classe, texto);
    b.type = "button";
    b.addEventListener("click", function (ev) { ev.stopPropagation(); acao(); });
    return b;
  }

  // Holofote e mãozinha ficam na tela entre um passo e outro, para deslizarem até o botão seguinte.
  var foco = criar("div", "guia-foco"), mao = criar("div", "guia-mao");
  mao.innerHTML = '<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M11 3.5a2.5 2.5 0 0 1 5 0V13l1-.2a2.5 2.5 0 0 1 3 1.4l.3.7 1-.2a2.5 2.5 0 0 1 3 1.6l.2.5.6-.1a2.5 2.5 0 0 1 2.9 2.2l.5 4.6c.3 2.8-.6 5.5-2.6 7.4l-.6.6H12.8l-5.6-7.3a2.7 2.7 0 0 1 3.8-3.7V3.5z"/></svg><span class="guia-onda"></span>';
  foco.hidden = mao.hidden = true;
  document.body.append(foco, mao);

  var balao, relogio, marcado, aoClicar;

  function limpar() {
    clearInterval(relogio);
    if (marcado) marcado.removeEventListener("click", aoClicar);
    marcado = null;
    if (balao) balao.remove();
    balao = null;
    document.body.classList.remove("guia-ativo");
  }
  function sair() { gravar(null); limpar(); foco.hidden = mao.hidden = true; }
  function pronto(titulo) {
    sair();
    var aviso = criar("div", "guia-pronto", "Pronto! Você terminou: " + titulo + ".");
    aviso.setAttribute("role", "status");
    document.body.append(aviso);
    setTimeout(function () { aviso.remove(); }, 2800);
  }

  function mostrar(carregando) {
    limpar();
    var estado = ler();
    var guia = estado && achar(estado.id);
    if (!guia) { foco.hidden = mao.hidden = true; return; }
    var i = estado.passo, total = guia.passos.length;
    // Abriu outra tela: vai para o passo dela (adiante) ou, se o formulário voltou com erro, para o anterior.
    if (carregando && guia.passos[i] && (guia.passos[i].pagina === "." || !naPagina(guia.passos[i]))) {
      var j = i + 1;
      while (j < total && !destaTela(guia.passos[j])) j += 1;
      if (j < total) i = j;
      else if (!naPagina(guia.passos[i]) && i > 0 && naPagina(guia.passos[i - 1])) i -= 1;
      gravar({ id: guia.id, passo: i });
    }
    var passo = guia.passos[i];
    if (!passo) return sair();
    var aqui = naPagina(passo), ultimo = i + 1 === total;
    document.body.classList.add("guia-ativo");

    balao = criar("div", "guia-balao");
    balao.setAttribute("role", "dialog"); balao.setAttribute("aria-label", guia.titulo); balao.setAttribute("aria-live", "polite");
    var topo = criar("div", "guia-topo");
    var fechar = botao("×", "fantasma guia-fechar", sair);
    fechar.setAttribute("aria-label", "Fechar o passo a passo");
    topo.append(criar("span", "guia-contagem", "Passo " + (i + 1) + " de " + total), fechar);
    var barra = criar("div", "guia-barra"), cheio = criar("span");
    cheio.style.width = Math.round(((i + 1) / total) * 100) + "%";
    barra.append(cheio);
    var texto = criar("p", "", passo.texto);
    var linha = criar("div", "guia-botoes");
    balao.append(topo, criar("strong", "guia-titulo", guia.titulo), texto, barra, linha);

    function ir(n) { gravar({ id: guia.id, passo: n }); mostrar(); }
    if (i > 0) linha.append(botao("Voltar", "fantasma", function () { ir(i - 1); }));
    linha.append(ultimo ? botao("Concluir", "primario", function () { pronto(guia.titulo); })
                        : botao("Próximo", "primario", function () { ir(i + 1); }));
    if (!aqui) balao.insertBefore(criar("p", "dica", "Abra a tela indicada para continuar."), barra);
    document.body.append(balao);

    var ultimoEl = null;
    function posicionar() {
      var a = aqui ? alvo(passo.alvo) : null;
      if (!a) {
        foco.hidden = mao.hidden = true;
        balao.classList.add("solto"); balao.classList.remove("em-cima", "embaixo");
        balao.style.top = balao.style.left = "";
        return;
      }
      if (a.el !== ultimoEl) {
        ultimoEl = a.el;
        a.el.scrollIntoView({ block: "center", behavior: "smooth" });
        if (marcado) marcado.removeEventListener("click", aoClicar);
        marcado = a.el;
        // Clicou onde o guia apontou: avança (menu aberto não conta como passo).
        aoClicar = a.menu ? function () {} : function () {
          if (!ultimo) gravar({ id: guia.id, passo: i + 1 }); else gravar(null);
          setTimeout(mostrar, 60);
        };
        marcado.addEventListener("click", aoClicar);
        texto.textContent = a.menu ? "Toque aqui para abrir o menu." : passo.texto;
      }
      var r = a.el.getBoundingClientRect();
      foco.hidden = mao.hidden = false;
      foco.style.top = (r.top - 6) + "px"; foco.style.left = (r.left - 6) + "px";
      foco.style.width = (r.width + 12) + "px"; foco.style.height = (r.height + 12) + "px";
      mao.style.top = (r.top + r.height / 2) + "px"; mao.style.left = (r.left + Math.min(r.width / 2, 40)) + "px";
      balao.classList.remove("solto");
      var largura = balao.offsetWidth, altura = balao.offsetHeight;
      var embaixo = r.bottom + 22 + altura < innerHeight;
      balao.classList.toggle("embaixo", embaixo); balao.classList.toggle("em-cima", !embaixo);
      balao.style.top = (embaixo ? r.bottom + 18 : Math.max(8, r.top - altura - 18)) + "px";
      var esquerda = Math.min(Math.max(8, r.left + r.width / 2 - largura / 2), innerWidth - largura - 8);
      balao.style.left = esquerda + "px";
      balao.style.setProperty("--seta-x", Math.min(Math.max(16, r.left + r.width / 2 - esquerda), largura - 16) + "px");
    }
    posicionar();
    relogio = setInterval(posicionar, 200); // acompanha rolagem, animações e menus que abrem
  }

  // Botão de ajuda fixo: os passo a passos desta tela primeiro.
  var ajuda = document.querySelector("[data-guia-ajuda]"), painel = document.getElementById("guia-painel");
  function fecharPainel() { if (painel && ajuda) { painel.hidden = true; ajuda.setAttribute("aria-expanded", "false"); } }

  function comecar(id) {
    var guia = achar(id);
    if (!guia) return;
    visto();
    fecharPainel();
    // Já está na tela de algum passo: começa por ele, sem voltar ao menu.
    var inicio = 0;
    for (var k = 0; k < guia.passos.length; k++) { if (destaTela(guia.passos[k])) { inicio = k; break; } }
    gravar({ id: id, passo: inicio });
    mostrar();
  }

  if (ajuda && painel) {
    var lista = painel.querySelector("[data-guia-lista]");
    var item = function (g) {
      var b = criar("button", "guia-item");
      b.type = "button";
      b.append(criar("strong", "", g.titulo), criar("span", "dica", g.resumo));
      b.addEventListener("click", function () { comecar(g.id); });
      return b;
    };
    var daqui = guias.filter(function (g) { return g.passos.some(destaTela); });
    var outros = guias.filter(function (g) { return daqui.indexOf(g) < 0; });
    if (daqui.length) { lista.append(criar("small", "guia-grupo", "Nesta tela")); daqui.forEach(function (g) { lista.append(item(g)); }); }
    if (outros.length) { lista.append(criar("small", "guia-grupo", daqui.length ? "Outras tarefas" : "Tarefas")); outros.forEach(function (g) { lista.append(item(g)); }); }
    ajuda.hidden = !guias.length;
    ajuda.addEventListener("click", function () {
      var abrir = painel.hidden;
      painel.hidden = !abrir;
      ajuda.setAttribute("aria-expanded", String(abrir));
    });
    document.addEventListener("click", function (ev) {
      if (!painel.hidden && !painel.contains(ev.target) && !ajuda.contains(ev.target)) fecharPainel();
    });
  }

  document.querySelectorAll("[data-guia-comecar]").forEach(function (b) {
    // Tarefa que esta pessoa ainda não tem (empresa em análise): some o convite, em vez de um botão mudo.
    if (!achar(b.dataset.guiaComecar)) { (b.closest(".ajuda-destaque") || b).hidden = true; return; }
    b.addEventListener("click", function () { comecar(b.dataset.guiaComecar); });
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    if (balao) sair(); else fecharPainel();
  });

  // Central de ajuda: busca pelo nome da tarefa.
  var busca = document.querySelector("[data-guia-busca]");
  if (busca) {
    busca.addEventListener("input", function () {
      var termo = busca.value.trim().toLowerCase();
      var achados = 0;
      document.querySelectorAll("[data-guia-cartao]").forEach(function (c) {
        var bate = !termo || c.textContent.toLowerCase().indexOf(termo) >= 0;
        c.hidden = !bate;
        if (bate) achados += 1;
      });
      document.querySelectorAll("[data-guia-secao]").forEach(function (s) {
        s.hidden = !s.querySelector("[data-guia-cartao]:not([hidden])");
      });
      var nada = document.querySelector("[data-guia-nada]");
      if (nada) nada.hidden = achados > 0;
    });
  }

  // Primeiro acesso: oferece o passeio uma vez.
  var oferta = document.querySelector("[data-guia-oferta]");
  if (oferta) {
    var ja; try { ja = localStorage.getItem("guia-oferecido"); } catch (e) { ja = "1"; }
    if (!ja && !ler() && achar("passeio")) oferta.hidden = false;
    oferta.querySelector("[data-guia-dispensar]").addEventListener("click", function () { visto(); oferta.hidden = true; });
    oferta.querySelectorAll("a, [data-guia-comecar]").forEach(function (el) {
      el.addEventListener("click", function () { visto(); oferta.hidden = true; });
    });
  }

  mostrar(true);
})();
