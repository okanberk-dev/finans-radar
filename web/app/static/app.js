/* Finans Radarı: tablo sıralama/filtre ve ECharts yardımcıları */
(function () {
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const trNum = (v, d = 2) => (v === null || v === undefined || isNaN(v)) ? '–'
    : Number(v).toLocaleString('tr-TR', { minimumFractionDigits: d, maximumFractionDigits: d });
  const trPct = (v, d = 1) => (v === null || v === undefined || isNaN(v)) ? '–' : '%' + trNum(v * 100, d);
  const palette = ['#0f766e', '#2563eb', '#d97706', '#dc2626', '#7c3aed', '#059669', '#db2777', '#4b5563', '#0891b2', '#65a30d', '#9333ea', '#ea580c'];
  const charts = {};

  function base(id) {
    const el = document.getElementById(id);
    if (!el || !window.echarts) return null;
    const dark = matchMedia('(prefers-color-scheme: dark)').matches;
    const c = echarts.init(el, dark ? 'dark' : null, { renderer: 'canvas' });
    charts[id] = c;
    window.addEventListener('resize', () => c.resize());
    return c;
  }
  const axisCommon = () => ({ axisLine: { lineStyle: { color: css('--line') } }, axisLabel: { color: css('--muted') }, splitLine: { lineStyle: { color: css('--line') } } });

  // ---------------------------------------------------------------- tablolar
  function sortTable(th) {
    const table = th.closest('table');
    const idx = [...th.parentNode.children].indexOf(th);
    const num = th.dataset.type === 'num';
    const dir = th.classList.contains('asc') ? -1 : 1;
    table.querySelectorAll('th').forEach((h) => h.classList.remove('asc', 'desc'));
    th.classList.add(dir === 1 ? 'asc' : 'desc');
    const body = table.tBodies[0];
    const rows = [...body.rows];
    const key = (r) => {
      const td = r.cells[idx];
      if (!td) return null;
      if (num) { const v = td.dataset.v; return v === undefined || v === '' || v === 'None' ? null : parseFloat(v); }
      return td.textContent.trim().toLocaleLowerCase('tr');
    };
    rows.sort((a, b) => {
      const x = key(a), y = key(b);
      if (x === null && y === null) return 0;
      if (x === null) return 1;
      if (y === null) return -1;
      return (x > y ? 1 : x < y ? -1 : 0) * dir;
    });
    rows.forEach((r) => body.appendChild(r));
  }

  function applyFilters(tableId) {
    const table = document.getElementById(tableId);
    if (!table) return;
    const q = (document.querySelector(`.filter[data-target="${tableId}"]`)?.value || '').toLocaleLowerCase('tr').trim();
    const liquid = document.querySelector(`.only-liquid[data-target="${tableId}"]`)?.checked;
    const xu = document.querySelector(`.only-xu100[data-target="${tableId}"]`)?.checked;
    [...table.tBodies[0].rows].forEach((r) => {
      let show = true;
      if (q) show = (r.dataset.search || r.textContent).toLocaleLowerCase('tr').includes(q);
      if (show && liquid && r.dataset.liquid === '0') show = false;
      if (show && xu && r.dataset.xu100 !== '1') show = false;
      r.style.display = show ? '' : 'none';
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('table.sortable th').forEach((th) => th.addEventListener('click', () => sortTable(th)));
    document.querySelectorAll('.filter, .only-liquid, .only-xu100').forEach((el) => {
      el.addEventListener('input', () => applyFilters(el.dataset.target));
      applyFilters(el.dataset.target);
    });
    document.querySelectorAll('[data-log][data-chart]').forEach((b) => b.addEventListener('click', () => toggleLog(b.dataset.chart, b)));
  });

  function toggleLog(id, btn) {
    const c = charts[id];
    if (!c) return;
    const log = !btn.classList.contains('on');
    btn.classList.toggle('on', log);
    c.setOption({ yAxis: { type: log ? 'log' : 'value', scale: true } });
  }

  // ---------------------------------------------------------------- grafikler
  function price(id, rows, market) {
    const c = base(id);
    if (!c || !rows.length) return;
    const dates = rows.map((r) => r.date);
    const series = {
      adj_close: rows.map((r) => r.adj_close),
      real_try: rows.map((r) => r.real_try),
      usd: rows.map((r) => (r.usdtry ? r.adj_close / r.usdtry : null)),
      try_px: rows.map((r) => r.try_px ?? null),
    };
    const labels = market === 'bist'
      ? { adj_close: 'Düzeltilmiş kapanış (TL)', real_try: 'Bugünün TL\'si ile', usd: 'USD karşılığı' }
      : { adj_close: 'Düzeltilmiş kapanış ($)', try_px: 'TL karşılığı' };
    let mode = 'adj_close', log = false;
    const draw = () => c.setOption({
      animation: false,
      grid: { left: 60, right: 20, top: 20, bottom: 70 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trNum(v, 2) },
      xAxis: { type: 'category', data: dates, ...axisCommon() },
      yAxis: { type: log ? 'log' : 'value', scale: true, ...axisCommon() },
      dataZoom: [{ type: 'inside', start: dates.length > 1500 ? 70 : 0 }, { type: 'slider', height: 22, bottom: 14 }],
      series: [{ name: labels[mode], type: 'line', data: series[mode], showSymbol: false, sampling: 'lttb', lineStyle: { width: 1.6, color: css('--accent') }, areaStyle: { opacity: 0.06, color: css('--accent') } }],
    }, { replaceMerge: ['series'] });
    draw();
    document.querySelectorAll('#pxmode button').forEach((b) => b.addEventListener('click', () => {
      if (b.dataset.log) { log = !log; b.classList.toggle('on', log); }
      else { mode = b.dataset.mode; document.querySelectorAll('#pxmode button[data-mode]').forEach((x) => x.classList.toggle('on', x === b)); }
      draw();
    }));
  }

  function fundamentals(id, rows, xKey, specs) {
    const c = base(id);
    if (!c || !rows.length) return;
    const x = rows.map((r) => String(r[xKey]).slice(0, 10));
    c.setOption({
      animation: false,
      color: palette,
      legend: { top: 0, textStyle: { color: css('--muted') } },
      grid: { left: 70, right: 20, top: 40, bottom: 30 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trNum(v / 1e6, 0) + ' mn' },
      xAxis: { type: 'category', data: x, ...axisCommon() },
      yAxis: { type: 'value', ...axisCommon(), axisLabel: { color: css('--muted'), formatter: (v) => trNum(v / 1e6, 0) } },
      series: specs.map(([key, name, type]) => ({ name, type, data: rows.map((r) => r[key] ?? null), showSymbol: type === 'line', connectNulls: true })),
    });
  }

  function multiline(id, rows, seriesKey, xKey, yKey, preferred) {
    const c = base(id);
    if (!c || !rows.length) return;
    const groups = {};
    rows.forEach((r) => { (groups[r[seriesKey]] ||= []).push([String(r[xKey]).slice(0, 10), r[yKey]]); });
    const names = Object.keys(groups);
    const selected = {};
    if (preferred) names.forEach((n) => { selected[n] = preferred.some((p) => n.includes(p)); });
    c.setOption({
      animation: false,
      color: palette,
      legend: { type: 'scroll', top: 0, textStyle: { color: css('--muted') }, selected: preferred ? selected : undefined },
      grid: { left: 60, right: 20, top: 40, bottom: 60 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trNum(v, 1) },
      xAxis: { type: 'time', ...axisCommon() },
      yAxis: { type: 'value', scale: true, ...axisCommon() },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 20, bottom: 10 }],
      series: names.map((n) => ({ name: n, type: 'line', data: groups[n], showSymbol: false, connectNulls: true })),
    });
  }

  function lines(id, rows, xKey, specs) {
    const c = base(id);
    if (!c || !rows.length) return;
    c.setOption({
      animation: false,
      color: palette,
      legend: { top: 0, textStyle: { color: css('--muted') } },
      grid: { left: 60, right: 60, top: 40, bottom: 30 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trNum(v, 1) },
      xAxis: { type: 'category', data: rows.map((r) => String(r[xKey]).slice(0, 7)), ...axisCommon() },
      yAxis: specs.map((_, i) => ({ type: 'value', scale: true, position: i ? 'right' : 'left', ...axisCommon() })),
      series: specs.map(([key, name], i) => ({ name, type: 'line', yAxisIndex: i, data: rows.map((r) => r[key]), showSymbol: false })),
    });
  }

  function bars(id, rows, catKey, specs) {
    const c = base(id);
    if (!c || !rows.length) return;
    c.setOption({
      animation: false,
      color: palette,
      legend: { top: 0, textStyle: { color: css('--muted') } },
      grid: { left: 50, right: 20, top: 40, bottom: 80 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trPct(v) },
      xAxis: { type: 'category', data: rows.map((r) => r[catKey]), ...axisCommon(), axisLabel: { color: css('--muted'), rotate: 25, interval: 0 } },
      yAxis: { type: 'value', ...axisCommon(), axisLabel: { color: css('--muted'), formatter: (v) => trPct(v, 0) } },
      series: specs.map(([key, name]) => ({ name, type: 'bar', data: rows.map((r) => r[key]) })),
    });
  }

  window.FR = { price, fundamentals, multiline, lines, bars };
})();
