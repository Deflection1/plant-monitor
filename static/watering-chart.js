// Volumes are logged pump doses, not measured tank levels.
(() => {
    let chart = null;
    const finite = value => typeof value === "number" && Number.isFinite(value);
    const fmt = value => value.toLocaleString("de-CH", {maximumFractionDigits: 1});
    function render(detail) {
        const canvas = document.getElementById("wateringHistoryChart");
        const note = document.getElementById("wateringHistoryChartNote");
        if (!canvas || !note) return;
        if (!detail.watering || !Array.isArray(detail.watering.points)) {
            note.textContent = "Bewässerungsverlauf nicht verfügbar.";
            if (chart) {
                chart.data.datasets.forEach(dataset => { dataset.data = []; });
                chart.update();
            }
            return;
        }
        const water = detail.watering;
        const points = water.points.filter(p => finite(p.timestamp) && finite(p.ml_1) && finite(p.ml_2));
        const palette = window.plantTheme.palette();
        if (!chart) {
            const options = chartOptions("ml");
            options.plugins.legend = {display: true,
                labels: {color: palette.tick, boxWidth: 10, boxHeight: 10, padding: 16}};
            options.plugins.tooltip.callbacks.label = context =>
                context.dataset.label + ": " + fmt(context.parsed.y) + " ml";
            options.plugins.tooltip.callbacks.title = items => items.length
                ? new Date(items[0].parsed.x).toLocaleString("de-CH") : "";
            options.scales.x.type = "linear";
            options.scales.x.ticks.callback = value => formatTime(value / 1000);
            options.scales.y.beginAtZero = true;
            options.scales.y.title = {display: true, text: "Wassermenge (ml)", color: palette.tick};
            chart = new Chart(canvas, {type: "bar", data: {labels: [], datasets: [1, 2].map((id, index) => ({
                label: "Topf " + id, data: [], backgroundColor: palette.water[index],
                borderRadius: palette.barRadius, maxBarThickness: 20
            }))}, options});
        }
        const stamps = [...(detail.points || []).map(p => p.timestamp), ...points.map(p => p.timestamp)]
            .filter(finite).sort((a, b) => a - b);
        let min = stamps.length ? stamps[0] : water.start;
        let max = stamps.length ? stamps[stamps.length - 1] : water.end;
        if (min === max) { min -= water.bucket_seconds; max += water.bucket_seconds; }
        chart.options.scales.x.min = min * 1000;
        chart.options.scales.x.max = max * 1000;
        chart.data.labels = stamps;
        chart.data.datasets.forEach((dataset, index) => {
            dataset.data = points.map(p => ({x: p.timestamp * 1000, y: p["ml_" + (index + 1)]}));
        });
        chart.update();
        note.textContent = points.length
            ? "Im Zeitraum: Topf 1 " + fmt(water.total_ml[0]) + " ml · Topf 2 " +
              fmt(water.total_ml[1]) + " ml · geschätzt aus Laufzeit und Kalibrierung."
            : "Keine protokollierten Wassergaben in diesem Zeitraum. Pumpentests zählen nicht mit.";
    }
    window.addEventListener("plant:history", event => render(event.detail));
    window.addEventListener("plant:history-loading", () => {
        const note = document.getElementById("wateringHistoryChartNote");
        if (note) note.textContent = "Bewässerungsverlauf wird geladen …";
        if (chart) {
            chart.data.datasets.forEach(dataset => { dataset.data = []; });
            chart.update("none");
        }
    });
    window.addEventListener("plant:history-error", () => {
        const note = document.getElementById("wateringHistoryChartNote");
        if (note) note.textContent = "Bewässerungsverlauf konnte nicht aktualisiert werden.";
    });
})();
