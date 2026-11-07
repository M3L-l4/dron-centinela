/* Reportes: gráfico de barras apiladas del historial de anomalías (Chart.js local).
   Los datos vienen de datos_demo.py a través de json_script; los colores, de centinela.css. */
(function () {
  var lienzo = document.getElementById("grafico-historial");
  var fuente = document.getElementById("datos-historial");
  if (!lienzo || !fuente || typeof Chart === "undefined") return;

  var datos = JSON.parse(fuente.textContent);
  var estilos = getComputedStyle(document.documentElement);
  function token(nombre) { return estilos.getPropertyValue(nombre).trim(); }
  var familia = token("--font-sans");

  Chart.defaults.font.family = familia;
  Chart.defaults.font.size = 13;
  Chart.defaults.color = token("--ink-muted");

  function hileras(n) { return n + (n === 1 ? " hilera" : " hileras"); }
  function total(i) { return datos.observacion[i] + datos.accion[i]; }

  // Escribe el total de hileras con anomalías sobre cada barra.
  var totalSobreBarra = {
    id: "totalSobreBarra",
    afterDatasetsDraw: function (grafico) {
      var ctx = grafico.ctx;
      ctx.save();
      ctx.font = "600 14px " + familia;
      ctx.fillStyle = token("--ink");
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";
      datos.etiquetas.forEach(function (_, i) {
        var tope = null;
        grafico.data.datasets.forEach(function (_, d) {
          var meta = grafico.getDatasetMeta(d);
          if (meta.hidden || !grafico.isDatasetVisible(d)) return;
          var barra = meta.data[i];
          if (barra && (tope === null || barra.y < tope.y)) tope = barra;
        });
        if (tope) ctx.fillText(String(total(i)), tope.x, tope.y - 6);
      });
      ctx.restore();
    }
  };

  new Chart(lienzo, {
    type: "bar",
    data: {
      labels: datos.etiquetas,
      datasets: [
        {
          label: "Observación",
          data: datos.observacion,
          backgroundColor: token("--status-warn-fill"),
          borderColor: token("--status-warn"),
          borderWidth: 1.5,
          borderRadius: 4,
          borderSkipped: "start"
        },
        {
          label: "Acción inmediata",
          data: datos.accion,
          backgroundColor: token("--status-danger"),
          borderColor: token("--status-danger"),
          borderWidth: 0,
          borderRadius: 4,
          borderSkipped: "start"
        }
      ]
    },
    options: {
      maintainAspectRatio: false,
      animation: { duration: 400 },
      layout: { padding: { top: 8 } },
      datasets: { bar: { maxBarThickness: 48, categoryPercentage: 0.5, barPercentage: 1 } },
      interaction: { mode: "index", intersect: false },
      scales: {
        x: {
          stacked: true,
          grid: { display: false },
          border: { color: token("--border-strong") },
          ticks: { font: { weight: 500 } }
        },
        y: {
          stacked: true,
          beginAtZero: true,
          suggestedMax: 8,
          ticks: { stepSize: 2, precision: 0, font: { weight: 500 } },
          grid: { color: token("--border") },
          border: { display: false }
        }
      },
      plugins: {
        legend: {
          position: "top",
          align: "end",
          labels: {
            boxWidth: 16,
            boxHeight: 16,
            padding: 16,
            color: token("--ink-muted"),
            font: { size: 14, weight: 600 }
          }
        },
        tooltip: {
          backgroundColor: token("--sidebar"),
          titleColor: token("--on-sidebar"),
          bodyColor: token("--on-sidebar"),
          footerColor: token("--on-sidebar"),
          titleFont: { weight: 700 },
          footerFont: { weight: 600 },
          padding: 12,
          cornerRadius: 6,
          boxPadding: 4,
          callbacks: {
            title: function (items) { return "Vuelo del " + datos.fechas[items[0].dataIndex]; },
            label: function (item) { return item.dataset.label + ": " + hileras(item.parsed.y); },
            footer: function (items) { return "Total: " + hileras(total(items[0].dataIndex)); }
          }
        }
      }
    },
    plugins: [totalSobreBarra]
  });
})();
