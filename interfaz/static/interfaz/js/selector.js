/* Menú desplegable con el estilo de Centinela sobre los <select class="form-select"> de la página.
   El <select> nativo se conserva (oculto): es el que se envía con el formulario y el que leen los demás
   scripts. El menú solo lo muestra; al elegir una opción cambia su valor y dispara "change". Un
   MutationObserver mantiene el botón al día cuando otro script cambia las opciones, lo deshabilita o lo
   marca como inválido. Sin Bootstrap (o sin JavaScript) queda el select nativo. */
(function () {
  if (!window.bootstrap) return;

  var FLECHA = '<svg class="ct-icon ct-fechas-flecha" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
  var CHECK = '<svg class="ct-icon ct-menu-check" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>';

  function mejorar(select) {
    var envoltura = document.createElement("div");
    envoltura.className = "dropdown ct-select";
    // Las clases de ancho (ct-select-zona, ct-select-hilera…) pasan a la envoltura.
    select.classList.forEach(function (clase) {
      if (clase.indexOf("ct-select-") === 0) envoltura.classList.add(clase);
    });

    var boton = document.createElement("button");
    boton.type = "button";
    boton.className = "ct-input ct-select-btn";
    boton.id = select.id + "-menu";
    boton.setAttribute("data-bs-toggle", "dropdown");
    boton.setAttribute("data-bs-offset", "0,6");
    boton.setAttribute("aria-expanded", "false");
    boton.innerHTML = '<span class="ct-select-texto"></span>' + FLECHA;
    var texto = boton.firstChild;

    var menu = document.createElement("ul");
    menu.className = "dropdown-menu ct-menu ct-select-menu";
    menu.setAttribute("aria-labelledby", boton.id);

    select.parentNode.insertBefore(envoltura, select);
    envoltura.append(select, boton, menu);
    select.classList.add("ct-select-nativo");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");
    // El menú se abre siempre hacia abajo, aunque quede poco espacio (sin voltearse hacia arriba).
    bootstrap.Dropdown.getOrCreateInstance(boton, {
      popperConfig: function (config) {
        return Object.assign({}, config, {
          placement: "bottom-start",
          modifiers: (config.modifiers || []).concat([{ name: "flip", enabled: false }])
        });
      }
    });
    var etiqueta = document.querySelector('label[for="' + select.id + '"]');
    if (etiqueta) etiqueta.htmlFor = boton.id;

    function pintar() {
      var opcion = select.options[select.selectedIndex];
      texto.textContent = opcion ? opcion.textContent : "";
      boton.classList.toggle("ct-select-btn--vacio", !select.value);
      boton.disabled = select.disabled;
      boton.classList.toggle("is-invalid", select.classList.contains("is-invalid"));
      if (select.getAttribute("aria-invalid") === "true") boton.setAttribute("aria-invalid", "true");
      else boton.removeAttribute("aria-invalid");
    }

    function armarMenu() {
      menu.replaceChildren();
      Array.prototype.forEach.call(select.options, function (opcion) {
        if (!opcion.value) return; // la opción vacía es el texto de ayuda del botón
        var item = document.createElement("button");
        item.type = "button";
        item.className = "dropdown-item ct-menu-item" + (opcion.selected ? " active" : "");
        if (opcion.selected) item.setAttribute("aria-current", "true");
        item.innerHTML = '<span class="ct-menu-fecha"></span><span></span>' + CHECK;
        item.firstChild.textContent = opcion.textContent;
        item.addEventListener("click", function () {
          select.value = opcion.value;
          select.dispatchEvent(new Event("change", { bubbles: true }));
          pintar();
          boton.focus();
        });
        var li = document.createElement("li");
        li.appendChild(item);
        menu.appendChild(li);
      });
      if (!menu.children.length) {
        var vacio = document.createElement("li");
        vacio.className = "ct-menu-head";
        vacio.textContent = "No hay opciones disponibles";
        menu.appendChild(vacio);
      }
    }

    envoltura.addEventListener("show.bs.dropdown", armarMenu);
    select.addEventListener("change", pintar);
    new MutationObserver(pintar).observe(select, {
      attributes: true, attributeFilter: ["disabled", "class", "aria-invalid"], childList: true
    });
    pintar();
  }

  document.querySelectorAll("select.form-select").forEach(mejorar);
})();
