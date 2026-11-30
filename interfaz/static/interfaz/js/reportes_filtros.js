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
