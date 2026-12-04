// Display aggregation comes from the API; original measurements stay in SQLite.
(() => {
    const valid = value => typeof value === 'number' && Number.isFinite(value);
    const value = number => valid(number) ? number : null;
    const bandColor = color => /^#[0-9a-f]{6}$/i.test(color) ? color + '18' : color;
    function datasets({points, key, series, color, label, axis = 'y', trend = false, offset = 0}) {
        const minimum = points.map(point => value(point[key + '_min']));
        const maximum = points.map(point => value(point[key + '_max']));
        const mean = {label, historySeries: series, yAxisID: axis,
            data: points.map(point => value(point[key])),
            historyMinimum: minimum, historyMaximum: maximum, historyAggregate: trend,
            borderColor: color, backgroundColor: color, borderWidth: 1.6,
            borderCapStyle: 'round', borderJoinStyle: 'round',
            pointRadius: 0, pointHitRadius: 12, pointHoverRadius: 3,
            tension: 0, spanGaps: false, fill: false, order: 0};
        if (!trend || !minimum.some(valid)) return [mean];
        const band = {historyBand: true, historySeries: series, yAxisID: axis,
            borderWidth: 0, borderColor: 'transparent', backgroundColor: bandColor(color),
            pointRadius: 0, pointHitRadius: 0, pointHoverRadius: 0,
            tension: 0, spanGaps: false, order: 1};
        return [mean,
            {...band, label: 'Minimum', data: minimum, fill: false},
            {...band, label: 'Maximum', data: maximum, fill: {target: offset + 1}}];
    }
    function tooltip(context, unit) {
        const dataset = context.dataset;
        const digits = unit === 'mW/cm²' ? 4 : 2;
        const text = number => valid(number) ? number.toLocaleString('de-CH', {maximumFractionDigits: digits}) : '—';
        const lines = [(dataset.historyAggregate ? 'Mittel: ' : '') + text(context.parsed.y) + ' ' + unit];
        const min = dataset.historyMinimum?.[context.dataIndex];
        const max = dataset.historyMaximum?.[context.dataIndex];
        if (dataset.historyAggregate && valid(min) && valid(max)) {
            lines.push('Min: ' + text(min) + ' · Max: ' + text(max) + ' ' + unit);
        }
        return lines;
    }
    function description(resolution, seconds) {
        const size = seconds < 3600 ? seconds / 60 + '-Minuten' : seconds < 86400 ? seconds / 3600 + '-Stunden' : seconds / 86400 + '-Tages';
        return resolution === 'trend'
            ? size + '-Mittel · Band: Minimum–Maximum'
            : 'Details · ' + size + '-Werte';
    }
    window.plantHistory = {datasets, tooltip, description, bandColor};
})();
