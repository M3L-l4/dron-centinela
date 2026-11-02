/* Ajusta el marco de 1440x1024 al ancho de la ventana (igual que el prototipo). */
(function () {
  function ajustar() {
    var escala = Math.min(1, window.innerWidth / 1440);
    document.getElementById("stage").style.transform = "scale(" + escala + ")";
    document.body.style.height = (1024 * escala) + "px";
  }
  window.addEventListener("resize", ajustar);
  ajustar();
})();
