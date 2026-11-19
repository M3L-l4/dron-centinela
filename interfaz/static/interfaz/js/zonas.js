/* Zonas: al elegir una zona del mapa, trae su panel desde el servidor sin recargar la página. */
(function () {
  var mapa = document.getElementById("mapa-zonas");
  var panel = document.getElementById("panel-zona");
  if (!mapa || !panel) return;

  function marcar(codigo) {
    mapa.querySelectorAll(".zone").forEach(function (zona) {
      var elegida = zona.dataset.zona === codigo;
      if (elegida) zona.setAttribute("aria-current", "true");
      else zona.removeAttribute("aria-current");
      zona.querySelector(".zone-label").classList.toggle("zone-label--sel", elegida);
    });
  }

  // Fecha del vuelo elegido en el selector (vacía = último vuelo); se conserva al cambiar de zona.
  var fecha = mapa.dataset.fecha;
  var menuVuelo = document.getElementById("selector-vuelo-menu");

  function elegir(codigo) {
    var url = "?zona=" + encodeURIComponent(codigo) + (fecha ? "&fecha=" + encodeURIComponent(fecha) : "");
    // Las opciones del selector de vuelo conservan la zona elegida.
    if (menuVuelo) menuVuelo.querySelectorAll("a[href]").forEach(function (a) {
      var destino = new URL(a.href);
      destino.searchParams.set("zona", codigo);
      a.href = destino.pathname + destino.search;
    });
    marcar(codigo);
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
    elegir(zona.dataset.zona);
  });
})();
