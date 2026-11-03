/* Cargas: elegir o arrastrar fotografías, revisarlas y subirlas mostrando el avance. */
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

  var EXTENSIONES = ["jpg", "jpeg", "tif", "tiff"];
  var TAMANO_MAXIMO = 100 * 1024 * 1024;
  var archivos = []; // { file, motivo } — motivo vacío si el archivo se acepta
  var enviando = false;

  function tamano(bytes) {
    var opciones = { maximumFractionDigits: 1 };
    if (bytes < 1024 * 1024) return (bytes / 1024).toLocaleString("es-CL", opciones) + " KB";
    return (bytes / (1024 * 1024)).toLocaleString("es-CL", opciones) + " MB";
  }

  function motivoRechazo(file) {
    var extension = file.name.split(".").pop().toLowerCase();
    if (file.name.indexOf(".") < 0 || EXTENSIONES.indexOf(extension) < 0) return "Solo JPG o TIF";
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

  function actualizar() {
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
      var detalle = document.createElement("p");
      detalle.className = "ct-list-sub";
      detalle.textContent = tamano(a.file.size);
      datos.append(nombre, detalle);
      var quitar = document.createElement("button");
      quitar.type = "button";
      quitar.className = "ct-btn ct-btn--icon";
      quitar.setAttribute("aria-label", "Quitar " + a.file.name);
      quitar.innerHTML = '<svg class="ct-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12"/><path d="M18 6 6 18"/></svg>';
      quitar.addEventListener("click", function () {
        archivos.splice(i, 1);
        actualizar();
      });
      li.append(datos, a.motivo ? badge("danger", a.motivo) : badge("ok", "Lista"), quitar);
      lista.appendChild(li);
    });

    var aceptados = validos();
    var total = aceptados.reduce(function (s, a) { return s + a.file.size; }, 0);
    var rechazados = archivos.length - aceptados.length;
    resumen.textContent =
      aceptados.length + (aceptados.length === 1 ? " imagen lista" : " imágenes listas") + " · " + tamano(total) +
      (rechazados ? " · " + rechazados + (rechazados === 1 ? " rechazada (no se subirá)" : " rechazadas (no se subirán)") : "");
    bloqueLista.hidden = archivos.length === 0;
    subir.disabled = enviando || aceptados.length === 0;
  }

  function mostrarErrores(mensajes) {
    errores.innerHTML = "";
    mensajes.forEach(function (m) {
      var li = document.createElement("li");
      li.textContent = m;
      errores.appendChild(li);
    });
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

  // Subir
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!validos().length) {
      mostrarErrores(["Elige al menos una imagen JPG o TIF."]);
      return;
    }
    enviando = true;
    actualizar();
    mostrarErrores([]);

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
      terminar(respuesta.errores || ["No se pudo subir la carga (error " + xhr.status + ")."]);
    });
    xhr.addEventListener("error", function () {
      terminar(["No se pudo conectar con el servidor."]);
    });
    xhr.send(new FormData(form));
  });

  function terminar(mensajes) {
    enviando = false;
    progreso.textContent = "";
    mostrarErrores(mensajes);
    actualizar();
  }

  actualizar();
})();
