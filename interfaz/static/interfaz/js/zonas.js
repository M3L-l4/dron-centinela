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

  function elegir(codigo) {
    var url = "?zona=" + encodeURIComponent(codigo);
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
