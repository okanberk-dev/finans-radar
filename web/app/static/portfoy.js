/* Portföy sayfası: hisse kartlarındaki bir yıllık fiyat grafikleri (ECharts) */
(function () {
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const ok = (v) => v !== null && v !== undefined && Number.isFinite(v);
  const num = (v, d) => Number(v).toLocaleString('tr-TR', { minimumFractionDigits: d, maximumFractionDigits: d });
  const font = 'Archivo, system-ui, sans-serif';
  const money = (v, market) => {
    if (!ok(v)) return '–';
    const d = Math.abs(v) >= 1000 ? 0 : 2;
    return market === 'bist' ? `${num(v, d)} TL` : `$${num(v, d)}`;
  };

  function drawChart(el) {
    let s;
    try { s = JSON.parse(el.dataset.series); } catch (e) { return; }
    const market = el.dataset.market;
    const color = css(`--s${el.dataset.slot}`) || css('--ink');
    const muted = css('--muted');
    const price = s.d.map((t, i) => [t, s.p[i]]);
    const ma = s.d.map((t, i) => [t, s.m[i]]);
    const c = echarts.init(el, null, { renderer: 'canvas' });
    new ResizeObserver(() => c.resize()).observe(el);
    c.setOption({
      animation: false,
      textStyle: { fontFamily: font },
      grid: { left: 22, right: 54, top: 12, bottom: 24 },
      tooltip: {
        trigger: 'axis',
        backgroundColor: css('--panel'), borderColor: css('--rule'),
        textStyle: { color: css('--ink'), fontFamily: font, fontSize: 13 },
        extraCssText: 'box-shadow:none;border-radius:8px;',
        axisPointer: { type: 'line', lineStyle: { color: muted, width: 1 } },
        formatter: (ps) => {
          const t = new Date(ps[0].value[0]).toLocaleDateString('tr-TR', { day: '2-digit', month: 'long', year: 'numeric' });
          const rows = ps.filter((p) => ok(p.value[1]))
            .map((p) => `${p.marker}${p.seriesName}: <b>${money(p.value[1], market)}</b>`);
          return [t, ...rows].join('<br>');
        },
      },
      xAxis: {
        type: 'time', boundaryGap: false, splitNumber: 4,
        axisLine: { lineStyle: { color: css('--rule') } }, axisTick: { show: false },
        axisLabel: {
          color: muted, fontSize: 11, hideOverlap: true, showMinLabel: false, showMaxLabel: false,
          formatter: (v) => new Date(v).toLocaleDateString('tr-TR', { month: 'short', year: '2-digit' }),
        },
        splitLine: { show: false },
      },
      yAxis: {
        type: 'value', scale: true, position: 'right', splitNumber: 3,
        axisLine: { show: false }, axisTick: { show: false },
        axisLabel: { color: muted, fontSize: 11, formatter: (v) => num(v, v >= 100 ? 0 : 2) },
        splitLine: { lineStyle: { color: css('--rule-soft') } },
      },
      series: [
        {
          name: 'Fiyat', type: 'line', data: price, showSymbol: false, symbolSize: 8, z: 3,
          lineStyle: { width: 2, color }, itemStyle: { color },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: color + '2e' }, { offset: 1, color: color + '00' }]),
          },
        },
        {
          name: '200 günlük ort.', type: 'line', data: ma, showSymbol: false, symbolSize: 8, z: 2,
          connectNulls: false, lineStyle: { width: 1.5, type: [5, 4], color: muted }, itemStyle: { color: muted },
        },
      ],
    });
  }

  function charts() {
    if (!window.echarts) return;
    document.querySelectorAll('.pf-chart[data-series]').forEach(drawChart);
  }
  if (document.readyState === 'complete') charts(); else window.addEventListener('load', charts);
})();
