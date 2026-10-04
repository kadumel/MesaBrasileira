(function () {
  var standalone =
    window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;
  if (standalone) {
    document.documentElement.classList.add("is-standalone");
  }

  document.querySelectorAll("[data-rep-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.getAttribute("data-rep-confirm"))) {
        event.preventDefault();
      }
    });
  });

  var dadosEl = document.getElementById("repertorio-dados");
  if (!dadosEl) {
    return;
  }

  var musicas = [];
  try {
    musicas = JSON.parse(dadosEl.textContent);
  } catch (err) {
    return;
  }

  var porId = new Map(
    musicas.map(function (musica) {
      return [String(musica.id), musica];
    })
  );

  function semAcento(valor) {
    return (valor || "")
      .toLocaleLowerCase("pt")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
  }

  var linhas = Array.prototype.slice.call(
    document.querySelectorAll("#rep-lista [data-rep-id]")
  );
  var indice = linhas.map(function (botao) {
    var musica = porId.get(botao.getAttribute("data-rep-id")) || {};
    return {
      item: botao.closest("li") || botao,
      bloco: (botao.closest("li") || botao).getAttribute("data-bloco") || "",
      tom: (botao.closest("li") || botao).getAttribute("data-tom") || "",
      texto: semAcento(
        [
          musica.nome,
          musica.artista,
          musica.tom,
          musica.compositores,
          musica.inicio,
          musica.blocoLabel,
        ].join(" ")
      ),
    };
  });

  var campo = document.getElementById("rep-q");
  var vazio = document.getElementById("rep-vazio-filtro");
  var contagem = document.getElementById("rep-count");
  var formBusca = document.getElementById("rep-search-form");
  var chipAtivo = document.querySelector("[data-bloco-filtro].is-active");
  var blocoAtivo = chipAtivo ? chipAtivo.getAttribute("data-bloco-filtro") || "" : "";
  var tomChipAtivo = document.querySelector("[data-tom-filtro].is-active");
  var tomAtivo = tomChipAtivo ? tomChipAtivo.getAttribute("data-tom-filtro") || "" : "";
  var ordemTons = [
    "C", "Cm", "C#", "C#m", "Db", "D", "Dm", "D#", "Eb", "Ebm", "E", "Em",
    "F", "Fm", "F#", "F#m", "Gb", "G", "Gm", "Ab", "Am", "A", "A#", "Bb", "Bbm", "B", "Bm",
  ];

  function compararTom(a, b) {
    var ia = ordemTons.indexOf(a);
    var ib = ordemTons.indexOf(b);
    if (ia < 0) ia = ordemTons.length;
    if (ib < 0) ib = ordemTons.length;
    if (ia !== ib) return ia - ib;
    return a < b ? -1 : a > b ? 1 : 0;
  }

  function tonsDoBloco(bloco) {
    var vistos = {};
    indice.forEach(function (entrada) {
      if (!entrada.tom) return;
      if (bloco && entrada.bloco !== bloco) return;
      vistos[entrada.tom] = true;
    });
    return Object.keys(vistos).sort(compararTom);
  }

  function renderTons() {
    var nav = document.getElementById("rep-tons");
    if (!nav) return;
    var tons = tonsDoBloco(blocoAtivo);
    if (tomAtivo && tons.indexOf(tomAtivo) === -1) {
      tomAtivo = "";
    }
    var html = '<a class="rep-tom-chip' + (tomAtivo ? "" : " is-active") + '" href="#" data-tom-filtro="">Todos</a>';
    tons.forEach(function (tom) {
      html +=
        '<a class="rep-tom-chip' +
        (tom === tomAtivo ? " is-active" : "") +
        '" href="#" data-tom-filtro="' +
        tom.replace(/"/g, "&quot;") +
        '">' +
        tom.replace(/</g, "&lt;") +
        "</a>";
    });
    nav.innerHTML = html;
  }

  function textoContagem(total) {
    return total === 1 ? "1 música" : total + " músicas";
  }

  function filtrar() {
    var q = semAcento(campo ? campo.value : "");
    var visiveis = 0;
    indice.forEach(function (entrada) {
      var noBloco = !blocoAtivo || entrada.bloco === blocoAtivo;
      var noTom = !tomAtivo || entrada.tom === tomAtivo;
      var ok = noBloco && noTom && (!q || entrada.texto.indexOf(q) !== -1);
      entrada.item.hidden = !ok;
      if (ok) {
        visiveis += 1;
      }
    });
    document.querySelectorAll("[data-bloco-grupo]").forEach(function (grupo) {
      grupo.hidden = !grupo.querySelector("li:not([hidden])");
    });
    if (vazio) {
      vazio.hidden = visiveis !== 0;
    }
    if (contagem) {
      contagem.textContent = textoContagem(visiveis);
    }
  }

  document.querySelectorAll("[data-bloco-filtro]").forEach(function (chip) {
    chip.addEventListener("click", function (event) {
      event.preventDefault();
      blocoAtivo = chip.getAttribute("data-bloco-filtro") || "";
      document.querySelectorAll("[data-bloco-filtro]").forEach(function (outro) {
        outro.classList.toggle("is-active", outro === chip);
      });
      renderTons();
      filtrar();
    });
  });

  var navTons = document.getElementById("rep-tons");
  if (navTons) {
    navTons.addEventListener("click", function (event) {
      var chip = event.target.closest("[data-tom-filtro]");
      if (!chip) return;
      event.preventDefault();
      tomAtivo = chip.getAttribute("data-tom-filtro") || "";
      renderTons();
      filtrar();
    });
  }

  if (formBusca) {
    formBusca.addEventListener("submit", function (event) {
      event.preventDefault();
      filtrar();
    });
  }
  if (campo) {
    campo.addEventListener("input", filtrar);
  }

  var dialog = document.getElementById("rep-dialog");
  if (!dialog || typeof dialog.showModal !== "function") {
    return;
  }

  var titulo = document.getElementById("rep-dialog-titulo");
  var bloco = document.getElementById("rep-dialog-bloco");
  var artista = document.getElementById("rep-dialog-artista");
  var tom = document.getElementById("rep-dialog-tom");
  var compositores = document.getElementById("rep-dialog-compositores");
  var inicio = document.getElementById("rep-dialog-inicio");
  var editar = document.getElementById("rep-dialog-editar");
  var apagar = document.getElementById("rep-apagar-form");
  var origem = null;

  function abrir(id, botao) {
    var musica = porId.get(String(id));
    if (!musica) {
      return;
    }
    origem = botao || null;
    titulo.textContent = musica.nome;
    if (bloco) {
      bloco.textContent = musica.blocoLabel || "";
    }
    artista.textContent = musica.artista || "—";
    tom.textContent = musica.tom || "—";
    compositores.textContent = musica.compositores || "—";
    inicio.textContent = musica.inicio || "Ainda sem o começo da música.";
    inicio.classList.toggle("is-empty", !musica.inicio);
    if (editar) {
      editar.href = musica.editarUrl;
    }
    if (apagar) {
      apagar.action = musica.apagarUrl;
    }
    if (!dialog.open) {
      dialog.showModal();
    }
  }

  var lista = document.getElementById("rep-lista");
  if (lista) {
    lista.addEventListener("click", function (event) {
      var botao = event.target.closest("[data-rep-id]");
      if (!botao) {
        return;
      }
      abrir(botao.getAttribute("data-rep-id"), botao);
    });
  }

  dialog.querySelectorAll("[data-rep-close]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      dialog.close();
    });
  });

  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) {
      dialog.close();
    }
  });

  dialog.addEventListener("close", function () {
    if (origem) {
      origem.focus();
    }
  });

  if (apagar) {
    apagar.addEventListener("submit", function (event) {
      var nome = titulo ? titulo.textContent : "esta música";
      if (!window.confirm("Apagar «" + nome + "» do repertório?")) {
        event.preventDefault();
      }
    });
  }
})();
