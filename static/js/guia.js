// Passo a passo que aponta na própria tela. Só mostra: quem clica e salva é a pessoa.
(function () {
  var fonte = document.getElementById("guias");
  if (!fonte) return;
  var guias = JSON.parse(fonte.textContent);
  var CHAVE = "guia";

  function ler() { try { return JSON.parse(sessionStorage.getItem(CHAVE)); } catch (e) { return null; } }
  function gravar(v) { try { v ? sessionStorage.setItem(CHAVE, JSON.stringify(v)) : sessionStorage.removeItem(CHAVE); } catch (e) {} }
  function visto() { try { localStorage.setItem("guia-oferecido", "1"); } catch (e) {} }

  function naPagina(passo) { return new RegExp(passo.pagina).test(location.pathname); }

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
      var caixa = achados[i].closest("#menu-mais, #folha-movel");
      var botao = caixa && document.querySelector('[aria-controls="' + caixa.id + '"]');
      if (botao && visivel(botao)) return { el: botao, menu: true };
    }
    return null;
  }

  var foco, balao, relogio, marcado, aoClicar;

  function limpar() {
    clearInterval(relogio);
    if (marcado) marcado.removeEventListener("click", aoClicar);
    marcado = null;
    if (foco) foco.remove();
    if (balao) balao.remove();
    foco = balao = null;
  }
  function sair() { gravar(null); limpar(); }

  function botao(texto, classe, acao) {
    var b = document.createElement("button");
    b.type = "button"; b.className = "btn pequeno " + classe; b.textContent = texto;
    b.addEventListener("click", function (ev) { ev.stopPropagation(); acao(); });
    return b;
  }

  function mostrar(carregando) {
    limpar();
    var estado = ler();
    var guia = estado && guias.filter(function (g) { return g.id === estado.id; })[0];
    if (!guia) return;
    var i = estado.passo;
    // Abriu outra tela: vai para o passo dela (adiante) ou, se o formulário voltou com erro, para o anterior.
    if (carregando && guia.passos[i] && (guia.passos[i].pagina === "." || !naPagina(guia.passos[i]))) {
      var j = i + 1;
      while (j < guia.passos.length && !(guia.passos[j].pagina !== "." && naPagina(guia.passos[j]))) j += 1;
      if (j < guia.passos.length) i = j; else if (i > 0 && naPagina(guia.passos[i - 1])) i -= 1;
      gravar({ id: guia.id, passo: i });
    }
    var passo = guia.passos[i];
    if (!passo) return sair();
    var aqui = naPagina(passo);

    foco = document.createElement("div"); foco.className = "guia-foco";
    balao = document.createElement("div"); balao.className = "guia-balao";
    balao.setAttribute("role", "dialog"); balao.setAttribute("aria-label", guia.titulo); balao.setAttribute("aria-live", "polite");
    var topo = document.createElement("small"); topo.textContent = guia.titulo + " · passo " + (i + 1) + " de " + guia.passos.length;
    var texto = document.createElement("p"); texto.textContent = passo.texto;
    var linha = document.createElement("div"); linha.className = "guia-botoes";
    balao.append(topo, texto, linha);

    function ir(n) { gravar({ id: guia.id, passo: n }); mostrar(); }
    if (i > 0) linha.append(botao("Voltar", "fantasma", function () { ir(i - 1); }));
    if (i + 1 < guia.passos.length) {
      linha.append(botao("Próximo", "primario", function () { ir(i + 1); }));
    }
    linha.append(botao(i + 1 === guia.passos.length ? "Concluir" : "Sair", "fantasma", sair));
    if (!aqui) {
      var dica = document.createElement("p"); dica.className = "dica"; dica.textContent = "Abra a tela indicada para continuar.";
      balao.insertBefore(dica, linha);
    }
    document.body.append(foco, balao);

    var ultimoEl = null;
    function posicionar() {
      var a = aqui ? alvo(passo.alvo) : null;
      if (!a) { foco.style.display = "none"; balao.classList.add("solto"); balao.style.top = balao.style.left = ""; return; }
      if (a.el !== ultimoEl) {
        ultimoEl = a.el;
        a.el.scrollIntoView({ block: "center" });
        if (marcado) marcado.removeEventListener("click", aoClicar);
        marcado = a.el;
        // Clicou onde o guia apontou: avança (menu aberto não conta como passo).
        aoClicar = a.menu ? function () {} : function () {
          if (i + 1 < guia.passos.length) gravar({ id: guia.id, passo: i + 1 }); else gravar(null);
          setTimeout(mostrar, 60);
        };
        marcado.addEventListener("click", aoClicar);
        texto.textContent = a.menu ? "Abra este menu." : passo.texto;
      }
      var r = a.el.getBoundingClientRect();
      foco.style.display = "block";
      foco.style.top = (r.top - 6) + "px"; foco.style.left = (r.left - 6) + "px";
      foco.style.width = (r.width + 12) + "px"; foco.style.height = (r.height + 12) + "px";
      balao.classList.remove("solto");
      var largura = balao.offsetWidth, altura = balao.offsetHeight;
      var topoBalao = r.bottom + 16 + altura < innerHeight ? r.bottom + 16 : Math.max(8, r.top - altura - 16);
      balao.style.top = topoBalao + "px";
      balao.style.left = Math.min(Math.max(8, r.left), innerWidth - largura - 8) + "px";
    }
    posicionar();
    relogio = setInterval(posicionar, 250); // acompanha rolagem, animações e menus que abrem
  }

  function comecar(id) {
    var guia = guias.filter(function (g) { return g.id === id; })[0];
    if (!guia) return;
    visto();
    gravar({ id: id, passo: 0 });
    mostrar(); // o 1º passo é sempre o menu, que está em toda tela
  }

  document.querySelectorAll("[data-guia-comecar]").forEach(function (b) {
    b.addEventListener("click", function () { comecar(b.dataset.guiaComecar); });
  });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape" && balao) sair(); });

  // Primeiro acesso: oferece uma vez.
  var oferta = document.querySelector("[data-guia-oferta]");
  if (oferta) {
    var ja; try { ja = localStorage.getItem("guia-oferecido"); } catch (e) { ja = "1"; }
    if (!ja && !ler()) oferta.hidden = false;
    oferta.querySelector("[data-guia-dispensar]").addEventListener("click", function () { visto(); oferta.hidden = true; });
    oferta.querySelector("a").addEventListener("click", visto);
  }

  mostrar(true);
})();
