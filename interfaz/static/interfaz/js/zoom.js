/* Zoom en las fotos de la malla y del cultivo ([data-zoom]): rueda del mouse, doble clic, pellizco (dos dedos) y los
   botones − / + / foto completa. Con la foto acercada se arrastra para moverla. Al acercar por primera vez se
   cambia la miniatura por la foto original (data-original), para ver el detalle de la rotura.
   Mientras se dibuja una rotura (.ct-visor--dibujo) arrastrar dibuja en vez de mover; el zoom sigue andando y
   el rectángulo queda bien ubicado porque malla.js mide la foto ya acercada. Sin JavaScript se ve la foto normal. */
(function () {
  var MAX = 8, PASO = 1.5, ALTA = 1.4;

  function iniciar(visor) {
    var lienzo = visor.querySelector(".ct-visor-lienzo");
    var img = lienzo.querySelector("img");
    var nivel = visor.querySelector(".ct-zoom-nivel");
    var completa = visor.querySelector('[data-zoom-accion="completa"]');
    var escala = 1, tx = 0, ty = 0, original = false;
    var anchoBase = 0; // ancho de la foto sin ampliar: etiquetas y bordes mantienen ese tamaño en pantalla
    var punteros = {}, arrastre = null, pellizco = null;

    function limitar() {
      var w = lienzo.offsetWidth, h = lienzo.offsetHeight;
      tx = Math.min(0, Math.max(w - w * escala, tx));
      ty = Math.min(0, Math.max(h - h * escala, ty));
    }

    function pintar() {
      limitar();
      lienzo.style.transform = "translate(" + tx + "px," + ty + "px) scale(" + escala + ")";
      if (!visor.classList.contains("ct-photo--expandida")) anchoBase = lienzo.offsetWidth;
      var ampliada = anchoBase && lienzo.offsetWidth ? lienzo.offsetWidth / anchoBase : 1;
      lienzo.style.setProperty("--zoom-inv", String(1 / (escala * ampliada)));
      visor.classList.toggle("ct-visor--acercado", escala > 1.001);
      nivel.textContent = Math.round(escala * 100) + " %";
      completa.hidden = escala <= 1.001;
      if (escala >= ALTA && !original && visor.dataset.original) cargarOriginal();
    }

    function cargarOriginal() {
      original = true;
      var alta = new Image();
      alta.onload = function () { img.src = alta.src; };
      alta.src = visor.dataset.original; // si no está disponible, se sigue con la miniatura
    }

    // Lleva la escala a `nueva` dejando fijo el punto (x, y) del visor (en px desde su esquina).
    function zoomEn(nueva, x, y) {
      nueva = Math.min(MAX, Math.max(1, nueva));
      var u = (x - tx) / escala, v = (y - ty) / escala;
      escala = nueva;
      tx = x - u * escala;
      ty = y - v * escala;
      pintar();
    }

    // Punto del evento respecto de la esquina del lienzo sin zoom (en la foto ampliada el lienzo va centrado).
    function local(evento) {
      var caja = visor.getBoundingClientRect();
      return { x: evento.clientX - caja.left - lienzo.offsetLeft, y: evento.clientY - caja.top - lienzo.offsetTop };
    }

    function centro() { return { x: lienzo.offsetWidth / 2, y: lienzo.offsetHeight / 2 }; }

    // Foto ampliada a pantalla completa (solo las fotos con botón "expandir"): se ve entera, sin recortes.
    var expandir = visor.querySelector('[data-zoom-accion="expandir"]');
    var cerrar = visor.querySelector('[data-zoom-accion="cerrar"]');
    function ampliar(si) {
      visor.classList.toggle("ct-photo--expandida", si);
      document.body.classList.toggle("ct-sin-scroll", si);
      if (si) { visor.setAttribute("role", "dialog"); visor.setAttribute("aria-modal", "true"); visor.setAttribute("aria-label", "Foto ampliada"); }
      else { visor.removeAttribute("role"); visor.removeAttribute("aria-modal"); visor.removeAttribute("aria-label"); }
      expandir.hidden = si;
      cerrar.hidden = !si;
      escala = 1; tx = ty = 0;
      pintar();
      if (si) { if (visor.dataset.original && !original) cargarOriginal(); cerrar.focus(); } else expandir.focus();
    }
    if (expandir && cerrar) {
      document.addEventListener("keydown", function (evento) {
        if (evento.key === "Escape" && visor.classList.contains("ct-photo--expandida")) ampliar(false);
      });
      // Un clic en el fondo oscuro (fuera de la foto) también la cierra. Solo si el clic empezó en el fondo y
      // no se arrastró: al mover la foto acercada se captura el puntero en el visor, y el clic que llega al
      // soltar tiene como destino el visor aunque haya empezado sobre la foto.
      var fondo = null;
      visor.addEventListener("pointerdown", function (evento) {
        fondo = evento.target === visor ? { x: evento.clientX, y: evento.clientY } : null;
      }, true);
      visor.addEventListener("click", function (evento) {
        var quieto = fondo && Math.hypot(evento.clientX - fondo.x, evento.clientY - fondo.y) < 6;
        if (quieto && evento.target === visor && visor.classList.contains("ct-photo--expandida")) ampliar(false);
        fondo = null;
      });
    }

    visor.addEventListener("click", function (evento) {
      var boton = evento.target.closest("[data-zoom-accion]");
      if (!boton || !visor.contains(boton)) return;
      var c = centro(), accion = boton.dataset.zoomAccion;
      if (accion === "mas") zoomEn(escala * PASO, c.x, c.y);
      else if (accion === "menos") zoomEn(escala / PASO, c.x, c.y);
      else if (accion === "expandir") ampliar(true);
      else if (accion === "cerrar") ampliar(false);
      else { escala = 1; tx = ty = 0; pintar(); }
    });

    visor.addEventListener("wheel", function (evento) {
      if (evento.target.closest(".ct-zoom, .ct-photo-cerrar")) return;
      evento.preventDefault();
      var p = local(evento);
      zoomEn(escala * Math.pow(1.0015, -evento.deltaY), p.x, p.y);
    }, { passive: false });

    visor.addEventListener("dblclick", function (evento) {
      if (visor.classList.contains("ct-visor--dibujo") || evento.target.closest(".ct-zoom, .ct-photo-cerrar")) return;
      var p = local(evento);
      if (escala > 1.001) { escala = 1; tx = ty = 0; pintar(); } else zoomEn(2.5, p.x, p.y);
    });

    visor.addEventListener("pointerdown", function (evento) {
      if (evento.target.closest(".ct-zoom, .ct-photo-cerrar")) return;
      punteros[evento.pointerId] = local(evento);
      var ids = Object.keys(punteros);
      if (ids.length === 2) {
        var a = punteros[ids[0]], b = punteros[ids[1]];
        pellizco = { distancia: Math.hypot(a.x - b.x, a.y - b.y), escala: escala };
        arrastre = null;
        return;
      }
      if (visor.classList.contains("ct-visor--dibujo") || escala <= 1.001) return;
      evento.preventDefault();
      arrastre = { x: evento.clientX - tx, y: evento.clientY - ty };
      visor.classList.add("ct-visor--moviendo");
      try { visor.setPointerCapture(evento.pointerId); } catch (e) { /* sin captura igual se mueve dentro de la foto */ }
    });

    visor.addEventListener("pointermove", function (evento) {
      if (!(evento.pointerId in punteros)) return;
      punteros[evento.pointerId] = local(evento);
      var ids = Object.keys(punteros);
      if (pellizco && ids.length === 2) {
        var a = punteros[ids[0]], b = punteros[ids[1]];
        zoomEn(pellizco.escala * Math.hypot(a.x - b.x, a.y - b.y) / pellizco.distancia, (a.x + b.x) / 2, (a.y + b.y) / 2);
      } else if (arrastre) {
        tx = evento.clientX - arrastre.x;
        ty = evento.clientY - arrastre.y;
        pintar();
      }
    });

    function soltar(evento) {
      delete punteros[evento.pointerId];
      if (Object.keys(punteros).length < 2) pellizco = null;
      if (!Object.keys(punteros).length) { arrastre = null; visor.classList.remove("ct-visor--moviendo"); }
    }
    visor.addEventListener("pointerup", soltar);
    visor.addEventListener("pointercancel", soltar);
    window.addEventListener("resize", function () { if (document.body.contains(visor)) pintar(); });
    visor.dataset.zoomListo = "1";
    pintar();
  }

  // Para las fotos que llegan después (el panel de Zonas se reemplaza al elegir una zona o una hilera).
  window.centinelaZoom = function (raiz) {
    (raiz || document).querySelectorAll("[data-zoom]:not([data-zoom-listo])").forEach(iniciar);
  };
  window.centinelaZoom(document);
})();
