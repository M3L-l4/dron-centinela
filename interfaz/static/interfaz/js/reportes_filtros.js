/* Filtros de reportes: la casilla "Todos" marca o desmarca las demás del grupo, y se marca sola cuando
   están todas. Sin JavaScript igual funciona: el servidor trata "Todos" o ninguna marcada como todas. */
(function () {
  document.querySelectorAll("[data-grupo-todos]").forEach(function (grupo) {
    var todos = grupo.querySelector('input[value="todos"]');
    var otros = Array.prototype.filter.call(grupo.querySelectorAll("input[type=checkbox]"), function (c) { return c !== todos; });
    if (!todos) return;
    function sincronizar() { todos.checked = otros.every(function (c) { return c.checked; }); }
    todos.addEventListener("change", function () { otros.forEach(function (c) { c.checked = todos.checked; }); });
    otros.forEach(function (c) { c.addEventListener("change", sincronizar); });
    if (todos.checked) otros.forEach(function (c) { c.checked = true; });
    sincronizar();
  });
})();

/* Campos que solo valen para una opción de un select (p. ej. "Desde"/"Hasta" con período personalizado). */
(function () {
  document.querySelectorAll("[data-mostrar-si]").forEach(function (campo) {
    var partes = campo.getAttribute("data-mostrar-si").split("=");
    var select = document.getElementById(partes[0]);
    if (!select) return;
    function actualizar() { campo.hidden = select.value !== partes[1]; }
    select.addEventListener("change", actualizar);
    actualizar();
  });
})();

/* Los filtros de "Qué revisar hoy" y "Qué reparar en la malla" se aplican solos al cambiarlos (sin el botón
   Aplicar, que queda para cuando no hay JavaScript). Espera un momento por si se marcan varias casillas
   seguidas, y atenúa el reporte mientras carga el nuevo. */
(function () {
  var form = document.querySelector("form[data-aplicar-solo]");
  if (!form) return;
  form.classList.add("ct-filtros--auto");
  var espera;
  form.addEventListener("change", function () {
    clearTimeout(espera);
    espera = setTimeout(function () {
      var reporte = document.querySelector(".ct-reporte");
      if (reporte) { reporte.classList.add("ct-reporte--cargando"); reporte.setAttribute("aria-busy", "true"); }
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    }, 400);
  });
})();
