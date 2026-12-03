/* Cargas: elegir o arrastrar fotografías, indicar de qué parte de la casa sombra
   son (zona e hilera, o sector de malla), confirmar y subirlas mostrando el avance. */
(function () {
  var form = document.getElementById("form-carga");
  if (!form) return;
  var input = form.querySelector("input[type=file]");
  var drop = document.getElementById("zona-drop");
  var examinar = document.getElementById("btn-examinar");
  var bloqueLista = document.getElementById("lista-archivos");
  var lista = document.getElementById("archivos");
  var resumen = document.getElementById("resumen-archivos");
  var errores = document.getElementById("errores");
  var progreso = document.getElementById("progreso");
  var subir = document.getElementById("btn-subir");
  var fecha = form.elements.fecha_vuelo;
  var zona = form.elements.zona;
  var hilera = form.elements.hilera;
  var sector = form.elements.sector;
  var modalEl = document.getElementById("modal-confirmar");
  var modal = modalEl && window.bootstrap ? bootstrap.Modal.getOrCreateInstance(modalEl) : null;
  var hayZonas = form.dataset.hayZonas === "1";
  var resumenEnvio = document.getElementById("resumen-envio");
  var dropTitulo = document.getElementById("drop-titulo");
  var examinarTexto = document.getElementById("btn-examinar-texto");

  // El origen se detecta por los nombres, igual que en el servidor: si al menos un archivo tiene el
  // nombre que pone el dron, la carga es del dron (JPG o TIF); si no, son fotos de celular o cámara
  // común (JPG o PNG).
  var NOMBRE_DRON = /^DJI_\d{14}_\d{4}_(D|F|MS_G|MS_R|MS_RE|MS_NIR)\.(jpe?g|tiff?)$/i;
  var EXTENSIONES_DRON = ["jpg", "jpeg", "tif", "tiff"];
  var EXTENSIONES_COMUNES = ["jpg", "jpeg", "png"];
  var TAMANO_MAXIMO = 100 * 1024 * 1024;
  var archivos = []; // { file, motivo } — motivo vacío si el archivo se acepta
  var enviando = false;

  // Copia de todas las hileras; el selector solo muestra las de la zona elegida.
  var opcionesHilera = Array.prototype.slice.call(hilera.options, 1).map(function (o) {
    return { valor: o.value, texto: o.textContent, zona: o.dataset.zona };
  });
  var opcionVacia = hilera.options[0];

  function tipoActual() {
    var marcado = form.querySelector("input[name=tipo]:checked");
    return marcado ? marcado.value : "interior";
  }

  function tamano(bytes) {
    var opciones = { maximumFractionDigits: 1 };
    if (bytes < 1024 * 1024) return (bytes / 1024).toLocaleString("es-CL", opciones) + " KB";
    return (bytes / (1024 * 1024)).toLocaleString("es-CL", opciones) + " MB";
  }

  function esDron() {
    return archivos.some(function (a) { return NOMBRE_DRON.test(a.file.name); });
  }

  function formatos() {
    if (!archivos.length) return "JPG, TIF o PNG";
    return esDron() ? "JPG o TIF" : "JPG o PNG";
  }

  function motivoRechazo(file) {
    var extension = file.name.split(".").pop().toLowerCase();
    var permitidas = esDron() ? EXTENSIONES_DRON : EXTENSIONES_COMUNES;
    if (!esDron() && (extension === "tif" || extension === "tiff")) return "TIF solo con nombre del dron";
    if (file.name.indexOf(".") < 0 || permitidas.indexOf(extension) < 0) return "Solo " + formatos();
    if (file.size > TAMANO_MAXIMO) return "Supera 100 MB";
    return "";
  }

  function validos() {
    return archivos.filter(function (a) { return !a.motivo; });
  }

  function agregar(files) {
    Array.prototype.forEach.call(files, function (file) {
      var repetido = archivos.some(function (a) {
        return a.file.name === file.name && a.file.size === file.size && a.file.lastModified === file.lastModified;
      });
      if (!repetido) archivos.push({ file: file, motivo: motivoRechazo(file) });
    });
    mostrarErrores([]);
    actualizar();
  }

  function badge(nivel, texto) {
    var iconos = {
      ok: '<circle cx="12" cy="12" r="8.5"/><path d="m8 12.2 2.8 2.8 5.2-5.6"/>',
      danger: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V13"/><path d="M12 16v.01"/>'
    };
    var span = document.createElement("span");
    span.className = "ct-badge ct-badge--" + nivel;
    span.innerHTML = '<svg class="ct-icon" viewBox="0 0 24 24" aria-hidden="true">' + iconos[nivel] + "</svg>";
    span.appendChild(document.createTextNode(texto));
    return span;
  }

  // Ubicación: vuelo interior → zona e hilera; vuelo exterior → sector de malla.

  function mostrarBloques() {
    var tipo = tipoActual();
    form.querySelectorAll("[data-bloque]").forEach(function (bloque) {
      var visible = bloque.dataset.bloque === tipo;
      bloque.hidden = !visible;
      // Los selectores ocultos se deshabilitan para que no se envíen.
      bloque.querySelectorAll("select").forEach(function (s) { s.disabled = !visible; });
    });
    if (tipo === "interior") filtrarHileras();
  }

  function filtrarHileras() {
    var elegida = hilera.value;
    var deLaZona = opcionesHilera.filter(function (o) { return zona.value && o.zona === zona.value; });
    hilera.replaceChildren(opcionVacia);
    deLaZona.forEach(function (o) {
      var opcion = new Option(o.texto, o.valor);
      opcion.dataset.zona = o.zona;
      hilera.appendChild(opcion);
    });
    hilera.value = deLaZona.some(function (o) { return o.valor === elegida; }) ? elegida : "";
    hilera.disabled = !zona.value || tipoActual() !== "interior";
  }

  function faltanDatos() {
    if (!hayZonas || !fecha.value) return true;
    return tipoActual() === "interior" ? !zona.value || !hilera.value : !sector.value;
  }

  function actualizar() {
    // El origen depende de todos los archivos elegidos: se revisan de nuevo cada vez.
    archivos.forEach(function (a) { a.motivo = motivoRechazo(a.file); });
    // El campo de archivos solo lleva los aceptados.
    var transferencia = new DataTransfer();
    validos().forEach(function (a) { transferencia.items.add(a.file); });
    input.files = transferencia.files;

    lista.innerHTML = "";
    archivos.forEach(function (a, i) {
      var li = document.createElement("li");
      li.className = "ct-list-item ct-file" + (a.motivo ? " ct-file--rechazado" : "");
      var datos = document.createElement("div");
      var nombre = document.createElement("p");
      nombre.className = "ct-list-title";
      nombre.textContent = a.file.name;
      nombre.title = a.file.name;
      var detalle = document.createElement("span");
      detalle.className = "ct-list-sub";
      detalle.textContent = tamano(a.file.size);
      datos.append(nombre);
      var quitar = document.createElement("button");
      quitar.type = "button";
      quitar.className = "ct-file-quitar";
      quitar.setAttribute("aria-label", "Quitar " + a.file.name);
      quitar.innerHTML = '<svg class="ct-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12"/><path d="M18 6 6 18"/></svg>';
      quitar.addEventListener("click", function () {
        archivos.splice(i, 1);
        actualizar();
      });
      var estado = a.motivo ? badge("danger", a.motivo) : document.createElement("span");
      if (!a.motivo) {
        estado.className = "ct-file-ok";
        estado.title = "Lista para subir";
        estado.innerHTML = '<svg class="ct-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg><span class="visually-hidden">Lista</span>';
      }
      li.append(datos, detalle, estado, quitar);
      lista.appendChild(li);
    });

    var aceptados = validos();
    var total = aceptados.reduce(function (s, a) { return s + a.file.size; }, 0);
    var rechazados = archivos.length - aceptados.length;
    resumen.textContent =
      aceptados.length + (aceptados.length === 1 ? " imagen lista" : " imágenes listas") + " · " + tamano(total) +
      (rechazados ? " · " + rechazados + (rechazados === 1 ? " rechazada (no se subirá)" : " rechazadas (no se subirán)") : "") +
      (aceptados.length ? " · " + (esDron() ? "Fotos del dron" : "Fotos de celular o cámara común (sin índices)") : "");
    bloqueLista.hidden = archivos.length === 0;
    // Con fotos elegidas, la zona para soltar se achica y deja espacio a la lista.
    drop.classList.toggle("ct-drop--compacta", archivos.length > 0);
    dropTitulo.textContent = archivos.length ? "Arrastra más fotos aquí" : "Arrastra las fotografías del vuelo aquí";
    examinarTexto.textContent = archivos.length ? "Agregar más" : "Examinar archivos";
    resumenEnvio.textContent = textoEnvio(aceptados);
    subir.disabled = enviando || aceptados.length === 0 || faltanDatos();
  }

  // Frase junto al botón Subir: qué se va a subir o qué falta.
  function textoEnvio(aceptados) {
    if (!hayZonas) return "Faltan las zonas en la base de datos.";
    if (!aceptados.length) return "Elige las fotografías para continuar.";
    var faltan = [];
    if (!fecha.value) faltan.push("la fecha");
    if (tipoActual() === "interior") {
      if (!zona.value) faltan.push("la zona");
      if (!hilera.value) faltan.push("la hilera");
    } else if (!sector.value) {
      faltan.push("el sector de malla");
    }
    if (faltan.length) {
      var lista = faltan.length > 1 ? faltan.slice(0, -1).join(", ") + " y " + faltan[faltan.length - 1] : faltan[0];
      return "Falta elegir " + lista + ".";
    }
    var partes = fecha.value.split("-");
    var donde = tipoActual() === "interior"
      ? "zona " + textoOpcion(zona) + ", " + textoOpcion(hilera).toLowerCase()
      : "sector " + textoOpcion(sector);
    return "Se subirán " + aceptados.length + (aceptados.length === 1 ? " foto" : " fotos") +
      (esDron() ? " del dron" : " de celular o cámara") + " del " + partes[2] + "/" + partes[1] + "/" + partes[0] +
      " · " + donde + ".";
  }

  // Errores: los de cada campo van bajo el campo (estilo de Bootstrap); el resto, en la alerta.

  function marcarCampo(nombre, mensajes) {
    var aviso = form.querySelector('[data-error="' + nombre + '"]');
    var campo = form.elements[nombre];
    if (!aviso) return false;
    aviso.textContent = mensajes.join(" ");
    aviso.classList.toggle("d-block", mensajes.length > 0);
    if (campo && campo.classList) {
      campo.classList.toggle("is-invalid", mensajes.length > 0);
      if (mensajes.length) campo.setAttribute("aria-invalid", "true");
      else campo.removeAttribute("aria-invalid");
    }
    return true;
  }

  function mostrarErrores(porCampo) {
    var generales = [];
    form.querySelectorAll("[data-error]").forEach(function (aviso) { marcarCampo(aviso.dataset.error, []); });
    if (Array.isArray(porCampo)) porCampo = { __all__: porCampo };
    Object.keys(porCampo).forEach(function (nombre) {
      if (!marcarCampo(nombre, porCampo[nombre])) generales = generales.concat(porCampo[nombre]);
    });
    var ul = errores.querySelector("ul");
    ul.innerHTML = "";
    generales.forEach(function (m) {
      var li = document.createElement("li");
      li.textContent = m;
      ul.appendChild(li);
    });
    errores.hidden = generales.length === 0;
  }

  function limpiarError(e) {
    var nombre = e.target.name;
    if (nombre && form.querySelector('[data-error="' + nombre + '"]')) marcarCampo(nombre, []);
  }

  // Examinar
  input.addEventListener("change", function () {
    var elegidos = Array.prototype.slice.call(input.files);
    agregar(elegidos);
  });
  examinar.addEventListener("keydown", function (e) {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      input.click();
    }
  });

  // Arrastrar y soltar
  ["dragenter", "dragover"].forEach(function (tipo) {
    drop.addEventListener(tipo, function (e) {
      e.preventDefault();
      drop.classList.add("ct-drop--activa");
    });
  });
  ["dragleave", "drop"].forEach(function (tipo) {
    drop.addEventListener(tipo, function (e) {
      e.preventDefault();
      if (tipo === "dragleave" && drop.contains(e.relatedTarget)) return;
      drop.classList.remove("ct-drop--activa");
    });
  });
  drop.addEventListener("drop", function (e) {
    agregar(e.dataTransfer.files);
  });
  // Evita que soltar un archivo fuera de la zona abra la imagen en el navegador.
  window.addEventListener("dragover", function (e) { e.preventDefault(); });
  window.addEventListener("drop", function (e) { e.preventDefault(); });

  document.getElementById("btn-limpiar").addEventListener("click", function () {
    archivos = [];
    actualizar();
  });

  // Campos del vuelo
  form.querySelectorAll("input[name=tipo]").forEach(function (radio) {
    radio.addEventListener("change", function () {
      mostrarBloques();
      actualizar();
    });
  });
  zona.addEventListener("change", function () {
    filtrarHileras();
    marcarCampo("hilera", []);
    actualizar();
  });
  [fecha, hilera, sector].forEach(function (campo) {
    campo.addEventListener("change", actualizar);
    campo.addEventListener("input", actualizar);
  });
  form.addEventListener("change", limpiarError);

  // Subir: primero se confirma en el modal y luego se envía con avance.

  function textoOpcion(select) {
    return select.options[select.selectedIndex] ? select.options[select.selectedIndex].textContent : "";
  }

  function filaResumen(termino, valor) {
    var fila = document.createElement("div");
    fila.className = "ct-dl-row";
    var dt = document.createElement("dt");
    dt.textContent = termino;
    var dd = document.createElement("dd");
    dd.textContent = valor;
    fila.append(dt, dd);
    return fila;
  }

  function llenarResumen() {
    var dl = document.getElementById("resumen-carga");
    var tipo = form.querySelector("input[name=tipo]:checked");
    var aceptados = validos();
    var partes = fecha.value.split("-");
    dl.replaceChildren(
      filaResumen("Fecha del vuelo", partes.length === 3 ? partes[2] + "/" + partes[1] + "/" + partes[0] : fecha.value),
      filaResumen("Tipo de vuelo", tipo ? tipo.parentNode.textContent.trim() : ""),
      tipoActual() === "interior"
        ? filaResumen("Zona / Hilera", textoOpcion(zona) + " · " + textoOpcion(hilera))
        : filaResumen("Sector de malla", textoOpcion(sector)),
      filaResumen("Origen de las fotos", esDron() ? "Dron (detectado por el nombre de los archivos)" : "Celular o cámara común (sin dron)"),
      filaResumen("Imágenes", aceptados.length + " · " + tamano(aceptados.reduce(function (s, a) { return s + a.file.size; }, 0)))
    );
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!validos().length) {
      mostrarErrores({ imagenes: ["Elige al menos una imagen " + formatos() + "."] });
      return;
    }
    if (faltanDatos()) return;
    if (!modal) {
      enviar();
      return;
    }
    llenarResumen();
    modal.show();
  });

  document.getElementById("btn-confirmar").addEventListener("click", function () {
    modal.hide();
    enviar();
  });

  function enviar() {
    enviando = true;
    actualizar();
    mostrarErrores({});

    var xhr = new XMLHttpRequest();
    xhr.open("POST", form.action || window.location.pathname);
    xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
    xhr.upload.addEventListener("progress", function (ev) {
      if (ev.lengthComputable) progreso.textContent = "Subiendo… " + Math.round((ev.loaded / ev.total) * 100) + " %";
    });
    xhr.addEventListener("load", function () {
      var respuesta = {};
      try { respuesta = JSON.parse(xhr.responseText); } catch (err) { /* respuesta no JSON */ }
      if (xhr.status === 200 && respuesta.ok) {
        progreso.textContent = "Carga completa";
        window.location.href = respuesta.url;
        return;
      }
      terminar(respuesta.errores || { __all__: ["No se pudo subir la carga (error " + xhr.status + ")."] });
    });
    xhr.addEventListener("error", function () {
      terminar({ __all__: ["No se pudo conectar con el servidor."] });
    });
    xhr.send(new FormData(form));
  }

  function terminar(porCampo) {
    enviando = false;
    progreso.textContent = "";
    mostrarErrores(porCampo);
    actualizar();
  }

  mostrarBloques();
  actualizar();
})();

/* Cargas anteriores: mientras algún vuelo esté en proceso, se vuelve a pedir la página cada
   pocos segundos y se reemplaza solo la tabla (el formulario no se toca). */
(function () {
  var INTERVALO = 5000;
  function revisar() {
    var tabla = document.getElementById("tabla-cargas");
    if (!tabla || tabla.dataset.enProceso !== "1" || !window.fetch) return;
    setTimeout(function () {
      fetch(window.location.pathname, { headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.text() : Promise.reject(r.status); })
        .then(function (html) {
          var nueva = new DOMParser().parseFromString(html, "text/html").getElementById("tabla-cargas");
          if (nueva) tabla.replaceWith(nueva);
          revisar();
        })
        .catch(function () { revisar(); });
    }, INTERVALO);
  }
  revisar();
})();
