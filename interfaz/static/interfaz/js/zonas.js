/* Zonas: al elegir una zona o una hilera (en el mapa o en el panel), trae su panel desde el servidor sin
   recargar la página. */
(function () {
  var mapa = document.getElementById("mapa-zonas");
  var panel = document.getElementById("panel-zona");
  if (!mapa || !panel) return;

  function marcar(codigo, hilera) {
    mapa.querySelectorAll(".zone").forEach(function (zona) {
      var elegida = zona.dataset.zona === codigo;
      if (elegida) zona.setAttribute("aria-current", "true");
      else zona.removeAttribute("aria-current");
      zona.querySelector(".zone-label").classList.toggle("zone-label--sel", elegida);
      zona.querySelectorAll(".ct-hilera").forEach(function (barra) {
        if (elegida && hilera && barra.dataset.hilera === String(hilera)) barra.setAttribute("aria-current", "true");
        else barra.removeAttribute("aria-current");
      });
    });
  }

  // Fecha del vuelo elegido en el selector (vacía = último vuelo); se conserva al cambiar de zona.
  var fecha = mapa.dataset.fecha;
  var menuVuelo = document.getElementById("selector-vuelo-menu");

  function elegir(codigo, hilera) {
    var url = "?zona=" + encodeURIComponent(codigo) + (hilera ? "&hilera=" + encodeURIComponent(hilera) : "") +
      (fecha ? "&fecha=" + encodeURIComponent(fecha) : "");
    // Las opciones del selector de vuelo conservan la zona y la hilera elegidas.
    if (menuVuelo) menuVuelo.querySelectorAll("a[href]").forEach(function (a) {
      var destino = new URL(a.href);
      destino.searchParams.set("zona", codigo);
      if (hilera) destino.searchParams.set("hilera", hilera);
      else destino.searchParams.delete("hilera");
      a.href = destino.pathname + destino.search;
    });
    marcar(codigo, hilera);
    fetch(url + "&parcial=1", { headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.text();
      })
      .then(function (html) {
        panel.innerHTML = html;
        history.replaceState(null, "", url);
      })
      .catch(function () {
        window.location.href = url; // Si falla, carga la página completa.
      });
  }

  mapa.addEventListener("click", function (evento) {
    var zona = evento.target.closest(".zone");
    if (!zona) return;
    evento.preventDefault();
    var barra = evento.target.closest(".ct-hilera");
    elegir(zona.dataset.zona, barra ? barra.dataset.hilera : null);
  });

  // Dentro del panel: una hilera, o volver a toda la zona.
  panel.addEventListener("click", function (evento) {
    var enlace = evento.target.closest("a[data-hilera], a[data-zona-volver]");
    if (!enlace || evento.ctrlKey || evento.metaKey || evento.shiftKey) return;
    evento.preventDefault();
    elegir(enlace.dataset.zonaVolver || enlace.dataset.zona, enlace.dataset.hilera || null);
  });
})();
