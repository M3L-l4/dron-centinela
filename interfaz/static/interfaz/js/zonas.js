/* Zonas: al elegir una zona o una hilera (en el mapa o en las hileras de la zona, debajo del mapa) trae la página de
   esa selección y cambia solo el panel de inspección y las hileras de la zona, sin recargar ni mover la pantalla. */
(function () {
  var mapa = document.getElementById("mapa-zonas");
  var panel = document.getElementById("panel-zona");
  var hileras = document.getElementById("hileras-zona");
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
  var enCurso = null;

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
    if (enCurso && enCurso.abort) enCurso.abort();
    enCurso = window.AbortController ? new AbortController() : null;
    fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" }, signal: enCurso ? enCurso.signal : undefined })
      .then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.text();
      })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html");
        var nuevoPanel = doc.getElementById("panel-zona");
        var nuevasHileras = doc.getElementById("hileras-zona");
        if (!nuevoPanel) throw new Error("sin panel");
        panel.innerHTML = nuevoPanel.innerHTML;
        if (hileras && nuevasHileras) hileras.innerHTML = nuevasHileras.innerHTML;
        if (window.centinelaZoom) window.centinelaZoom(panel);
        history.replaceState(null, "", url);
      })
      .catch(function (e) {
        if (e && e.name === "AbortError") return;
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

  // Debajo del mapa: una hilera de la zona.
  if (hileras) hileras.addEventListener("click", function (evento) {
    var enlace = evento.target.closest("a[data-hilera]");
    if (!enlace || evento.ctrlKey || evento.metaKey || evento.shiftKey) return;
    evento.preventDefault();
    elegir(enlace.dataset.zona, enlace.dataset.hilera);
  });
})();
