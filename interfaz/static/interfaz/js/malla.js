/* Malla: marcar una rotura dibujando un rectángulo sobre la foto.
   Sin librerías. El servidor vuelve a validar todo lo que se envía. */
(function () {
  // Al elegir un sector o una foto (o al confirmar, descartar o validar) la página se recarga: se guarda la
  // posición para volver al mismo lugar y que el detalle siga a la vista bajo el esquema.
  var CLAVE_SCROLL = "centinela-malla-scroll";
  var MAX_REINTENTOS = 60;   // cuadros de animación (~1 s) esperando a que una foto lenta termine de cargar
  var destino = null;
  try {
    var guardado = sessionStorage.getItem(CLAVE_SCROLL);
    if (guardado !== null) {
      sessionStorage.removeItem(CLAVE_SCROLL);
      destino = parseInt(guardado, 10) || 0;
    }
  } catch (e) { /* sin sessionStorage la página simplemente parte arriba */ }
  if (destino !== null) {
    // Lo maneja esta página: que el navegador no ponga su propia posición encima.
    if ("scrollRestoration" in history) history.scrollRestoration = "manual";
    // Se espera al evento load (incluye las fotos): antes la página aún no tiene su alto final y el
    // scroll quedaba corto. Si aun así no alcanza, se reintenta unos cuadros más.
    var cancelado = false;
    var cancelar = function () { cancelado = true; };   // si la persona ya empezó a moverse, no se le salta
    ["wheel", "touchstart", "keydown", "mousedown"].forEach(function (tipo) {
      window.addEventListener(tipo, cancelar, { once: true, passive: true });
    });
    var restaurar = function (intento) {
      if (cancelado) return;
      var maximo = document.documentElement.scrollHeight - window.innerHeight;
      // "instant": Bootstrap activa scroll-behavior:smooth, y con eso la página se veía arriba y bajaba
      // deslizándose hasta el lugar.
      window.scrollTo({ top: Math.min(destino, maximo), left: 0, behavior: "instant" });
      if (maximo < destino && intento < MAX_REINTENTOS) {
        requestAnimationFrame(function () { restaurar(intento + 1); });
      }
    };
    restaurar(MAX_REINTENTOS);   // ya, con lo que haya cargado (el script va al final de la página)
    if (document.readyState === "complete") restaurar(0);
    else window.addEventListener("load", function () { restaurar(0); }, { once: true });
  }
  function guardarScroll() {
    try { sessionStorage.setItem(CLAVE_SCROLL, String(window.scrollY)); } catch (e) { /* sin almacenamiento */ }
  }
  document.addEventListener("click", function (evento) {
    var enlace = evento.target.closest("a[data-conservar-scroll]");
    if (enlace && !evento.ctrlKey && !evento.metaKey && !evento.shiftKey && evento.button === 0) guardarScroll();
  });
  document.addEventListener("submit", function (evento) {
    if (evento.defaultPrevented) return; // el formulario no se envió (falta un dato)
    if (evento.target.closest("[data-conservar-scroll]") || evento.target.id === "form-rotura") guardarScroll();
  });

  // Los avisos de "Guardado" se cierran solos; los de error quedan hasta que se cierran.
  document.querySelectorAll(".ct-avisos [data-autocerrar]").forEach(function (aviso) {
    setTimeout(function () {
      if (window.bootstrap) bootstrap.Alert.getOrCreateInstance(aviso).close();
      else aviso.remove();
    }, 6000);
  });

  var visor = document.getElementById("visor-malla");
  var boton = document.getElementById("btn-marcar");
  var form = document.getElementById("form-rotura");
  if (!visor || !boton || !form) {
    if (boton) boton.disabled = true;
    return;
  }
  var svg = visor.querySelector("svg");
  var rect = document.getElementById("rect-nuevo");
  var ayuda = document.getElementById("ayuda-dibujo");
  var error = document.getElementById("rotura-error");
  var acciones = document.getElementById("acciones-sector");
  var MINIMO = 0.005;
  var dibujando = false, inicio = null, region = null;

  function punto(evento) {
    var caja = svg.getBoundingClientRect();
    return {
      x: Math.min(Math.max((evento.clientX - caja.left) / caja.width, 0), 1),
      y: Math.min(Math.max((evento.clientY - caja.top) / caja.height, 0), 1)
    };
  }

  function pintar(r) {
    rect.setAttribute("x", r.x); rect.setAttribute("y", r.y);
    rect.setAttribute("width", r.w); rect.setAttribute("height", r.h);
    rect.setAttribute("visibility", "visible");
  }

  function mostrarError(texto) {
    error.textContent = texto;
    error.hidden = !texto;
  }

  function activar() {
    dibujando = true;
    visor.classList.add("ct-visor--dibujo");
    boton.setAttribute("aria-pressed", "true");
    acciones.hidden = true;
    ayuda.hidden = false;
    form.hidden = true;
  }

  function cancelar() {
    dibujando = false; inicio = null; region = null;
    visor.classList.remove("ct-visor--dibujo");
    boton.setAttribute("aria-pressed", "false");
    acciones.hidden = false;
    ayuda.hidden = true;
    form.hidden = true;
    form.reset();
    mostrarError("");
    rect.setAttribute("visibility", "hidden");
    boton.focus();
  }

  boton.addEventListener("click", activar);
  document.getElementById("cancelar-rotura").addEventListener("click", cancelar);
  document.addEventListener("keydown", function (evento) {
    if (evento.key === "Escape" && (dibujando || !form.hidden)) cancelar();
  });

  svg.addEventListener("pointerdown", function (evento) {
    if (!dibujando) return;
    evento.preventDefault();
    try { svg.setPointerCapture(evento.pointerId); } catch (e) { /* sin captura, el arrastre igual funciona dentro de la foto */ }
    inicio = punto(evento);
    region = null;
    pintar({ x: inicio.x, y: inicio.y, w: 0, h: 0 });
  });

  svg.addEventListener("pointermove", function (evento) {
    if (!dibujando || !inicio) return;
    var p = punto(evento);
    region = {
      x: Math.min(inicio.x, p.x), y: Math.min(inicio.y, p.y),
      w: Math.abs(p.x - inicio.x), h: Math.abs(p.y - inicio.y)
    };
    pintar(region);
  });

  svg.addEventListener("pointerup", function () {
    if (!dibujando || !inicio) return;
    inicio = null;
    if (!region || region.w < MINIMO || region.h < MINIMO) {
      rect.setAttribute("visibility", "hidden");
      return; // Un clic sin arrastrar: se sigue dibujando.
    }
    dibujando = false;
    visor.classList.remove("ct-visor--dibujo");
    ayuda.hidden = true;
    ["x", "y", "w", "h"].forEach(function (k) {
      document.getElementById("rotura-" + k).value = region[k].toFixed(4);
    });
    form.hidden = false;
    document.getElementById("rotura-severidad").focus();
  });

  form.addEventListener("submit", function (evento) {
    if (!form.querySelector("input[name=severidad]:checked")) {
      evento.preventDefault();
      mostrarError("Elige la severidad: leve, moderada o grave.");
      return;
    }
    if (!document.getElementById("rotura-w").value) {
      evento.preventDefault();
      mostrarError("Dibuja un rectángulo sobre la foto.");
    }
  });
})();
