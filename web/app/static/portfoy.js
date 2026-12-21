/* Portföy sayfası: portföyün bir yıllık değer eğrisi ve hisse kartlarındaki fiyat grafikleri (ECharts) */
(function () {
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const ok = (v) => v !== null && v !== undefined && Number.isFinite(v);
  const num = (v, d) => Number(v).toLocaleString('tr-TR', { minimumFractionDigits: d, maximumFractionDigits: d });
  const font = 'Satoshi, Inter, system-ui, sans-serif';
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
        backgroundColor: css('--surface-3'), borderColor: css('--rule'), padding: [8, 12],
        textStyle: { color: css('--ink'), fontFamily: font, fontSize: 12 },
        extraCssText: 'box-shadow:0 16px 32px -12px rgba(0,0,0,.6);border-radius:10px;',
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
        splitLine: { lineStyle: { color: css('--rule-soft'), type: [4, 4] } },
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

  const tip = () => ({
    trigger: 'axis',
    backgroundColor: css('--surface-2'), borderColor: css('--rule'), padding: [8, 12],
    textStyle: { color: css('--ink'), fontFamily: font, fontSize: 12 },
    extraCssText: 'box-shadow:0 16px 32px -12px rgba(0,0,0,.6);border-radius:10px;',
    axisPointer: { type: 'line', lineStyle: { color: css('--muted'), width: 1 } },
  });
  const day = (v) => new Date(v).toLocaleDateString('tr-TR', { day: '2-digit', month: 'long', year: 'numeric' });
  const chg = (v) => {
    const x = v - 100;
    return `${x > 0 ? '+' : x < 0 ? '−' : ''}%${num(Math.abs(x), 1)}`;
  };

  /* Portföy ve piyasa, ikisi de başlangıç = 100 (tek eksen, aynı ölçek) */
  function drawHistory(el) {
    let s;
    try { s = JSON.parse(el.dataset.history); } catch (e) { return; }
    const lime = css('--nom');
    const blue = css('--market');
    const muted = css('--muted');
    const grad = (c, a) => new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: c + a }, { offset: 1, color: c + '00' }]);
    // Portfolio vs Market: portföy vurgu renginde, piyasa mavi; ikisi de alttan sönen alanlı
    const series = [{
      name: 'Portföy', type: 'line', data: s.d.map((t, i) => [t, s.p[i]]), showSymbol: false,
      symbolSize: 8, z: 3, lineStyle: { width: 2, color: lime }, itemStyle: { color: lime, borderColor: css('--surface') },
      areaStyle: { color: grad(lime, '30'), origin: 'start' },
      markLine: {
        silent: true, symbol: 'none', label: { show: false },
        lineStyle: { color: css('--rule'), width: 1, type: 'solid' }, data: [{ yAxis: 100 }],
      },
    }];
    if (s.b) {
      series.push({
        name: 'Piyasa', type: 'line', data: s.d.map((t, i) => [t, s.b[i]]), showSymbol: false,
        symbolSize: 8, z: 2, lineStyle: { width: 2, color: blue }, itemStyle: { color: blue, borderColor: css('--surface') },
        areaStyle: { color: grad(blue, '24'), origin: 'start' },
      });
    }
    const c = echarts.init(el, null, { renderer: 'canvas' });
    new ResizeObserver(() => c.resize()).observe(el);
    c.setOption({
      animation: false,
      textStyle: { fontFamily: font },
      grid: { left: 22, right: 44, top: 16, bottom: 26 },
      tooltip: {
        ...tip(),
        formatter: (ps) => [day(ps[0].value[0]), ...ps.filter((p) => ok(p.value[1]))
          .map((p) => `${p.marker}${p.seriesName}: <b>${num(p.value[1], 1)}</b> <span style="color:${muted}">${chg(p.value[1])}</span>`)]
          .join('<br>'),
      },
      xAxis: {
        type: 'time', boundaryGap: false, splitNumber: 5,
        axisLine: { lineStyle: { color: css('--rule') } }, axisTick: { show: false },
        axisLabel: {
          color: muted, fontSize: 11.5, hideOverlap: true, showMinLabel: false, showMaxLabel: false,
          formatter: (v) => new Date(v).toLocaleDateString('tr-TR', { month: 'short', year: '2-digit' }),
        },
        splitLine: { show: false },
      },
      yAxis: {
        type: 'value', scale: true, position: 'right', splitNumber: 4,
        axisLine: { show: false }, axisTick: { show: false },
        axisLabel: { color: muted, fontSize: 11.5, formatter: (v) => num(v, 0) },
        splitLine: { lineStyle: { color: css('--rule-soft'), type: [4, 4] } },
      },
      series,
    });
  }

  /* Pozisyon sekmeleri (Tümü / BIST / ABD): satırları piyasaya göre süzer */
  document.querySelectorAll('[data-hold-tabs]').forEach((tabs) => {
    tabs.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      tabs.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
      const m = b.dataset.m;
      document.querySelectorAll('details.hold').forEach((d) => { d.hidden = !!m && d.dataset.market !== m; });
    });
  });

  function charts() {
    if (!window.echarts) return;
    document.querySelectorAll('.pf-chart[data-series]').forEach(drawChart);
    document.querySelectorAll('.pf-chart[data-history]').forEach(drawHistory);
  }
  if (document.readyState === 'complete') charts(); else window.addEventListener('load', charts);
})();
