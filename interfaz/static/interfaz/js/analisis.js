/* Análisis: en el seguimiento, con varias hileras se ve una a la vez y se cambia con las pestañas (con las flechas
   del teclado también). Sin JavaScript las pestañas quedan ocultas y se ven todas las hileras, una debajo de otra. */
(function () {
  document.querySelectorAll("[data-pestanas]").forEach(function (lista) {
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
})();
