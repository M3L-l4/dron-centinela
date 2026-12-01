/* Análisis.
   1) En el seguimiento, con varias hileras se ve una a la vez y se cambia con las pestañas (con las flechas del teclado
      también). Sin JavaScript las pestañas quedan ocultas y se ven todas las hileras, una debajo de otra.
   2) Los filtros de cada acordeón se aplican sin recargar la página: se pide la misma página con los filtros nuevos y
      se cambian solo los bloques marcados con data-recargable, sin mover la pantalla. Sin JavaScript (o si la petición
      falla) se recarga la página como siempre. */
(function () {
  function pestanas(raiz) {
    raiz.querySelectorAll("[data-pestanas]").forEach(function (lista) {
      var botones = Array.prototype.slice.call(lista.querySelectorAll("[role=tab]"));
      function mostrar(boton, enfocar) {
        botones.forEach(function (b) {
          var activo = b === boton;
          b.setAttribute("aria-selected", activo ? "true" : "false");
          b.tabIndex = activo ? 0 : -1;
          document.getElementById(b.getAttribute("aria-controls")).hidden = !activo;
        });
        if (enfocar) boton.focus();
      }
      botones.forEach(function (b, i) {
        b.addEventListener("click", function () { mostrar(b); });
        b.addEventListener("keydown", function (e) {
          var paso = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
          if (!paso) return;
          e.preventDefault();
          mostrar(botones[(i + paso + botones.length) % botones.length], true);
        });
      });
      lista.hidden = false;
      mostrar(botones[0]);
    });
  }
  pestanas(document);

  if (!window.fetch || !window.DOMParser || !window.history.replaceState) return;

  var enCurso = null;

  function atenuar(bloque) {
    var resultado = bloque.querySelector("[data-resultado]");
    if (resultado) { resultado.classList.add("ct-reporte--cargando"); resultado.setAttribute("aria-busy", "true"); }
  }

  /* El otro acordeón se deja como está (por si tiene cambios sin aplicar); solo se le actualizan los filtros de este
     que lleva ocultos y el enlace Restablecer, para que al usarlo después no se pierdan. */
  function actualizarArrastre(viejo, nuevo) {
    var formViejo = viejo.querySelector("form"), formNuevo = nuevo.querySelector("form");
    if (formViejo && formNuevo) {
      formViejo.querySelectorAll("input[type=hidden]").forEach(function (i) { i.remove(); });
      formNuevo.querySelectorAll("input[type=hidden]").forEach(function (i) { formViejo.prepend(i); });
    }
    var enlaceViejo = viejo.querySelector("[data-restablecer]"), enlaceNuevo = nuevo.querySelector("[data-restablecer]");
    if (enlaceViejo && enlaceNuevo) enlaceViejo.href = enlaceNuevo.href;
  }

  function cargar(url, propio) {
    if (enCurso) enCurso.abort();
    var control = window.AbortController ? new AbortController() : null;
    enCurso = control;
    atenuar(propio);
    fetch(url, { signal: control ? control.signal : undefined, credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html");
        // Se fija el acordeón en el mismo lugar de la pantalla, aunque cambie el alto del resumen de arriba.
        var id = propio.id, arriba = propio.getBoundingClientRect().top;
        var enfocado = document.activeElement && document.activeElement.id;
        document.querySelectorAll("[data-recargable][id]").forEach(function (viejo) {
          var nuevo = doc.getElementById(viejo.id);
          if (!nuevo) return;
          if (viejo.tagName === "DETAILS" && viejo !== propio) { actualizarArrastre(viejo, nuevo); return; }
          if (viejo.tagName === "DETAILS") nuevo.open = viejo.open;
          nuevo = document.importNode(nuevo, true);
          viejo.replaceWith(nuevo);
          if (window.ctFiltros) window.ctFiltros.iniciar(nuevo);
          pestanas(nuevo);
        });
        window.history.replaceState(null, "", url);
        var ahora = document.getElementById(id);
        if (ahora) window.scrollBy(0, ahora.getBoundingClientRect().top - arriba);
        var foco = enfocado && document.getElementById(enfocado);
        if (foco) foco.focus({ preventScroll: true });
        enCurso = null;
      })
      .catch(function (e) {
        if (e && e.name === "AbortError") return;
        window.location.href = url;
      });
  }

  document.addEventListener("submit", function (e) {
    var form = e.target;
    var propio = form.closest("details[data-recargable][id]");
    if (!propio || (form.method || "get").toLowerCase() !== "get") return;
    e.preventDefault();
    var url = new URL(form.action, window.location.href);
    url.search = new URLSearchParams(new FormData(form)).toString();
    cargar(url.href, propio);
  });

  document.addEventListener("click", function (e) {
    var enlace = e.target.closest("a[data-restablecer]");
    var propio = enlace && enlace.closest("details[data-recargable][id]");
    if (!propio || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    cargar(enlace.href, propio);
  });
})();
