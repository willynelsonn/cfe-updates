// Comportamentos globais do FolhaWeb (sem dependências).
(function () {
  // Confirmação antes de ações importantes: <form data-confirmar="Texto">
  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    var msg = form.getAttribute("data-confirmar");
    if (msg && !window.confirm(msg)) { ev.preventDefault(); return; }
    form.querySelectorAll("button[type=submit], button:not([type])").forEach(function (b) {
      b.classList.add("ocupado");
      if (b.dataset.ocupado) b.textContent = b.dataset.ocupado;
    });
  });

  // Menus e popovers: <button data-alternar="id">
  function fecharTodos(excecao) {
    document.querySelectorAll("[data-alternar]").forEach(function (b) {
      var alvo = document.getElementById(b.dataset.alternar);
      if (alvo && alvo !== excecao) { alvo.classList.remove("aberto"); b.setAttribute("aria-expanded", "false"); }
    });
  }
  document.querySelectorAll("[data-alternar]").forEach(function (b) {
    b.addEventListener("click", function (ev) {
      ev.stopPropagation();
      var alvo = document.getElementById(b.dataset.alternar);
      var abrir = !alvo.classList.contains("aberto");
      fecharTodos(alvo);
      alvo.classList.toggle("aberto", abrir);
      b.setAttribute("aria-expanded", String(abrir));
      if (abrir && window.FolhaMovimento) window.FolhaMovimento.surgir(alvo);
    });
  });
  document.addEventListener("click", function (ev) {
    if (!ev.target.closest(".popover, .menu-mais")) fecharTodos(null);
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") { fecharTodos(null); fecharFolha(); }
  });

  // Menu de celular (folha cheia)
  var folha = document.getElementById("folha-movel");
  var botaoMenu = document.querySelector("[data-abrir-menu]");
  function fecharFolha() {
    if (!folha) return;
    folha.classList.remove("aberta");
    if (botaoMenu) botaoMenu.setAttribute("aria-expanded", "false");
  }
  if (botaoMenu && folha) {
    botaoMenu.addEventListener("click", function (ev) {
      ev.stopPropagation();
      var abrir = !folha.classList.contains("aberta");
      folha.classList.toggle("aberta", abrir);
      botaoMenu.setAttribute("aria-expanded", String(abrir));
      if (abrir && window.FolhaMovimento) window.FolhaMovimento.listaEmCascata(folha.querySelectorAll("a, .sec"));
    });
  }

  // Guarda cor e aparência na conta da pessoa, para valerem depois de sair e em outro computador.
  function guardarNaConta() {
    var r = document.documentElement, url = r.dataset.urlPref;
    if (!url) return;
    var token = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || "";
    var dados = new URLSearchParams({ cor: r.dataset.cor || "", tema: r.dataset.theme || "" });
    fetch(url, { method: "POST", body: dados, headers: { "X-CSRFToken": token }, credentials: "same-origin" });
  }

  // Tema claro/escuro (respeita o sistema até o usuário escolher)
  document.querySelectorAll("[data-tema]").forEach(function (b) {
    b.addEventListener("click", function (ev) {
      ev.preventDefault();
      var raiz = document.documentElement;
      var escuroAgora = raiz.dataset.theme ? raiz.dataset.theme === "dark"
        : window.matchMedia("(prefers-color-scheme: dark)").matches;
      raiz.dataset.theme = escuroAgora ? "light" : "dark";
      try { localStorage.setItem("tema", raiz.dataset.theme); } catch (e) {}
      guardarNaConta();
      document.dispatchEvent(new Event("tema-alterado"));
    });
  });

  // Cor do sistema e aparência (claro/escuro/automático), salvas neste navegador
  var raizDoc = document.documentElement;
  function marcarPreferencias() {
    var cor = raizDoc.dataset.cor || "laranja", tema = raizDoc.dataset.theme || "auto";
    document.querySelectorAll("[data-cor]").forEach(function (b) {
      if (b.tagName === "BUTTON") b.setAttribute("aria-pressed", String(b.dataset.cor === cor));
    });
    document.querySelectorAll("[data-aparencia]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.aparencia === tema));
    });
  }
  function salvar(chave, valor) {
    try { valor ? localStorage.setItem(chave, valor) : localStorage.removeItem(chave); } catch (e) {}
    guardarNaConta();
  }
  document.querySelectorAll("button[data-cor]").forEach(function (b) {
    b.addEventListener("click", function (ev) {
      ev.stopPropagation();
      raizDoc.dataset.cor = b.dataset.cor;
      salvar("cor", b.dataset.cor);
      marcarPreferencias();
      document.dispatchEvent(new Event("tema-alterado"));
    });
  });
  document.querySelectorAll("[data-aparencia]").forEach(function (b) {
    b.addEventListener("click", function (ev) {
      ev.stopPropagation();
      var v = b.dataset.aparencia;
      if (v === "auto") delete raizDoc.dataset.theme; else raizDoc.dataset.theme = v;
      salvar("tema", v === "auto" ? null : v);
      marcarPreferencias();
      document.dispatchEvent(new Event("tema-alterado"));
    });
  });
  document.addEventListener("tema-alterado", marcarPreferencias);
  marcarPreferencias();

  // Fila do eSocial: processa automaticamente enquanto houver algo em andamento.
  var caixa = document.getElementById("status-esocial");
  if (!caixa) return;
  var ponto = document.querySelector("[data-ponto-esocial]");
  var urlProcessar = caixa.dataset.processar, urlSituacao = caixa.dataset.situacao;
  var csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || "";
  var recarregar = caixa.dataset.recarregar === "1";
  var ultimo = null;

  function linha(texto, negrito) {
    var d = document.createElement("div");
    if (negrito) { var b = document.createElement("b"); b.textContent = texto; d.appendChild(b); } else d.textContent = texto;
    return d;
  }
  function mostrar(s) {
    // Com o envio sozinho desligado, a fila fica parada de propósito: só acompanha o que já foi.
    var andamento = (s.pausado ? 0 : (s.pendentes || 0)) + (s.enviados || 0);
    if (ponto) {
      ponto.classList.toggle("trabalhando", andamento > 0 && !s.erro);
      ponto.classList.toggle("erro", !!s.erro || (s.problemas || 0) > 0);
    }
    var t = caixa.querySelector(".texto");
    t.textContent = "";
    t.appendChild(linha(s.erro ? "eSocial pausado" : andamento ? "Enviando ao eSocial…" : s.pausado && s.pendentes ? "Na fila, esperando envio" : "eSocial em dia", true));
    if (s.erro) t.appendChild(linha(s.erro));
    t.appendChild(linha("Na fila: " + (s.pendentes || 0) + " · Com o governo: " + (s.enviados || 0)));
    t.appendChild(linha("Aceitos: " + (s.aceitos || 0) + (s.problemas ? " · Com erro: " + s.problemas : "")));
    var chave = [s.pendentes, s.enviados, s.aceitos, s.problemas].join("/");
    if (recarregar && ultimo !== null && chave !== ultimo && !andamento) window.location.reload();
    ultimo = chave;
    return andamento > 0 && !s.erro;
  }
  function ciclo() {
    fetch(urlProcessar, { method: "POST", headers: { "X-CSRFToken": csrf }, credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (s) { if (mostrar(s)) setTimeout(ciclo, 15000); })
      .catch(function () { setTimeout(ciclo, 30000); });
  }
  fetch(urlSituacao, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (s) {
    if (mostrar(s)) setTimeout(ciclo, 3000);
  });
})();

// CEP preenche o endereço: rua, bairro, cidade (código IBGE) e UF. Número e complemento ficam com a pessoa.
(function () {
  document.querySelectorAll('input[name="cep"]').forEach(function (cep) {
    var form = cep.form;
    if (!form || !form.querySelector('[name="logradouro"]')) return;
    var aviso = document.createElement("div");
    aviso.className = "ajuda";
    aviso.setAttribute("aria-live", "polite");
    cep.insertAdjacentElement("afterend", aviso);
    cep.addEventListener("change", function () {
      var n = cep.value.replace(/\D/g, "");
      if (n.length !== 8) return;
      aviso.textContent = "Buscando o endereço…";
      fetch("/funcionarios/cep/" + n + "/", { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (!d.cod_municipio && !d.municipio) { aviso.textContent = "CEP não encontrado: preencha o endereço."; return; }
          ["logradouro", "bairro", "cod_municipio", "municipio", "uf"].forEach(function (k) {
            var campo = form.querySelector('[name="' + k + '"]');
            if (campo && d[k]) { campo.value = d[k]; campo.dispatchEvent(new Event("change")); }
          });
          aviso.textContent = "Endereço de " + d.municipio + "/" + d.uf + " preenchido. Confira o número.";
          var num = form.querySelector('[name="numero"]');
          if (num) num.focus();
        })
        .catch(function () { aviso.textContent = "Não deu para buscar o CEP agora: preencha o endereço."; });
    });
  });
})();

// Reais sempre como 1.800,00: arruma o que a pessoa digitou ao sair do campo.
(function () {
  document.addEventListener("focusout", function (e) {
    var c = e.target;
    if (!c.classList || !c.classList.contains("dinheiro") || !c.value.trim()) return;
    var t = c.value.trim().replace(/\s|R\$/g, "");
    // "1.800,00" ou "1800,5" (vírgula decimal) ou "1800.50" (ponto decimal, sem vírgula)
    var n = t.indexOf(",") >= 0 ? Number(t.replace(/\./g, "").replace(",", ".")) : Number(t);
    if (!isFinite(n)) return;
    c.value = n.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  });
})();

// Máscaras: CNPJ 00.000.000/0000-00 (aceita o CNPJ com letras), CPF 000.000.000-00, CEP 00000-000 e
// CNAE 0000-0/00. Na tela aparece formatado; ao salvar vai só o número, como o cadastro guarda.
(function () {
  function limpo(v) { return (v || "").toUpperCase().replace(/[^0-9A-Z]/g, ""); }
  function montar(v, modelo) {  // modelo: "#" é um caractere; o resto é pontuação
    var s = "", i = 0;
    for (var k = 0; k < modelo.length && i < v.length; k++) s += modelo[k] === "#" ? v[i++] : modelo[k];
    return s;
  }
  var MASCARAS = {
    cnpj: function (v) { return montar(limpo(v).slice(0, 14), "##.###.###/####-##"); },
    cpf: function (v) { return montar(limpo(v).replace(/\D/g, "").slice(0, 11), "###.###.###-##"); },
    cep: function (v) { return montar(limpo(v).replace(/\D/g, "").slice(0, 8), "#####-###"); },
    cnae: function (v) { return montar(limpo(v).replace(/\D/g, "").slice(0, 7), "####-#/##"); },
  };
  var CAMPOS = { cnpj: "cnpj", cnpj_sindicato: "cnpj", cpf: "cpf", cep: "cep", cnae: "cnae",
                 nr_insc: "doc", transmissor_cnpj: "doc" };
  function mascara(campo) {
    var tipo = CAMPOS[campo.name];
    if (tipo !== "doc") return MASCARAS[tipo];
    // CNPJ ou CPF: o cadastro da empresa diz qual pelo "tipo de inscrição"; sem ele, 11 dígitos é CPF.
    return function (v) {
      var tp = campo.form && campo.form.querySelector('[name="tp_insc"]');
      var n = limpo(v);
      var cpf = campo.name === "nr_insc" && tp ? tp.value === "2" : (n.length <= 11 && /^\d*$/.test(n) && n.length === 11);
      return cpf ? MASCARAS.cpf(n) : MASCARAS.cnpj(n);
    };
  }
  document.querySelectorAll("input").forEach(function (campo) {
    if (!CAMPOS[campo.name] || campo.type === "hidden") return;
    var f = mascara(campo);
    campo.removeAttribute("maxlength");
    campo.value = f(campo.value);
    campo.addEventListener("input", function () { campo.value = f(campo.value); });
    var tp = campo.name === "nr_insc" && campo.form && campo.form.querySelector('[name="tp_insc"]');
    if (tp) tp.addEventListener("change", function () { campo.value = f(campo.value); });
    if (campo.form) campo.form.addEventListener("submit", function () { campo.value = limpo(campo.value); });
  });
})();

// Cargo: digita a função e o site sugere o CBO da tabela oficial (CBO 2002).
(function () {
  document.querySelectorAll("form").forEach(function (form) {
    var nome = form.querySelector('input[name="nome"]'), cbo = form.querySelector('input[name="cbo"]');
    if (!nome || !cbo) return;
    var lista = document.createElement("ul");
    lista.className = "cbo-sugestoes";
    lista.hidden = true;
    nome.insertAdjacentElement("afterend", lista);
    var espera;
    nome.setAttribute("autocomplete", "off");
    nome.addEventListener("input", function () {
      clearTimeout(espera);
      var q = nome.value.trim();
      if (q.length < 3) { lista.hidden = true; return; }
      espera = setTimeout(function () {
        fetch("/funcionarios/cbo/?q=" + encodeURIComponent(q), { credentials: "same-origin" })
          .then(function (r) { return r.ok ? r.json() : { resultados: [] }; })
          .then(function (d) {
            lista.innerHTML = "";
            d.resultados.forEach(function (o) {
              var li = document.createElement("li"), b = document.createElement("button");
              b.type = "button";
              b.textContent = o.cbo + " · " + o.ocupacao;
              b.addEventListener("click", function () { cbo.value = o.cbo; lista.hidden = true; cbo.focus(); });
              li.appendChild(b);
              lista.appendChild(li);
            });
            if (!d.resultados.length) lista.innerHTML = "<li class=\"muted\">Nenhum CBO com esse nome. Tente outra palavra (ex.: vendedor, cozinheiro).</li>";
            lista.hidden = false;
          });
      }, 250);
    });
  });
})();

// Campos do estágio só aparecem quando a categoria é 901 (estagiário).
(function () {
  const cat = document.getElementById("id_categoria");
  if (!cat) return;
  const campos = [...document.querySelectorAll('[name^="estagio_"]')].map((e) => e.closest(".campo")).filter(Boolean);
  if (!campos.length) return;
  const ver = () => campos.forEach((c) => { c.hidden = cat.value !== "901"; });
  cat.addEventListener("change", ver);
  ver();
})();
