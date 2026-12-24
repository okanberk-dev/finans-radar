/* Finans Radarı: grafikler (ECharts), tablo sıralama/filtre, küçük hesaplayıcılar */
(function () {
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const isNum = (v) => v !== null && v !== undefined && !Number.isNaN(v) && Number.isFinite(v);
  const trNum = (v, d = 2) => !isNum(v) ? '–'
    : Number(v).toLocaleString('tr-TR', { minimumFractionDigits: d, maximumFractionDigits: d });
  const axisPct = (v) => (v < 0 ? '−' : '') + '%' + trNum(Math.abs(v) * 100, 0);
  const trPct = (v, d = 1) => !isNum(v) ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + '%' + trNum(Math.abs(v) * 100, d);
  const trDate = (t) => new Date(t).toLocaleDateString('tr-TR', { day: '2-digit', month: '2-digit', year: 'numeric' });
  const DAY = 864e5;
  const narrow = () => window.innerWidth < 640;
  const charts = {};
  const font = 'Satoshi, Inter, system-ui, sans-serif';

  // Kategorik sıra sabit (renk körlüğü denetiminden geçti): mercekler önce, sonra ek tonlar
  function palette() {
    return [css('--nom'), css('--real'), css('--usd'), css('--s4'), css('--s5'), css('--s6'), css('--s7'), css('--s8'), css('--bench')];
  }
  // Investa çizgisi: rengin altında yukarıdan aşağı sönen alan
  const fade = (color, top = 0.22) => (/^#[0-9a-f]{6}$/i.test(color) && window.echarts
    ? new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: color + Math.round(top * 255).toString(16).padStart(2, '0') }, { offset: 1, color: color + '00' }])
    : color);

  let localeReady = false;
  function base(id) {
    const el = document.getElementById(id);
    if (!el || !window.echarts) return null;
    if (!localeReady) { // zaman eksenindeki ay adları Türkçe olsun
      echarts.registerLocale('TR', { time: {
        month: ['Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık'],
        monthAbbr: ['Oca', 'Şub', 'Mar', 'Nis', 'May', 'Haz', 'Tem', 'Ağu', 'Eyl', 'Eki', 'Kas', 'Ara'],
        dayOfWeek: ['Pazar', 'Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi'],
        dayOfWeekAbbr: ['Paz', 'Pzt', 'Sal', 'Çar', 'Per', 'Cum', 'Cmt'] } });
      localeReady = true;
    }
    const c = echarts.init(el, null, { renderer: 'canvas', locale: 'TR' });
    charts[id] = c;
    new ResizeObserver(() => c.resize()).observe(el);
    return c;
  }
  const axis = () => ({
    axisLine: { lineStyle: { color: css('--rule') } },
    axisTick: { show: false },
    axisLabel: { color: css('--muted'), fontFamily: font, fontSize: 11, hideOverlap: true },
    splitLine: { lineStyle: { color: css('--rule-soft'), type: [4, 4] } },
  });
  const tip = () => ({
    backgroundColor: css('--surface-2'), borderColor: css('--rule'), padding: [8, 12],
    textStyle: { color: css('--ink'), fontFamily: font, fontSize: 12 },
    extraCssText: 'box-shadow:0 16px 32px -12px rgba(0,0,0,.6);border-radius:10px;',
  });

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
    if (table.dataset.limit) applyFilters(table.id); // ilk N satır yeni sıraya göre
  }

  // Aramada iki taraf da düz küçük harfe iner, boşluk ve noktalama sayılmaz: "coca cola" Coca-Cola'yı,
  // "TURK HAVA" Türk Hava'yı bulur (sunucudaki search.py ile aynı kural)
  const fold = (s) => s.toLocaleLowerCase('tr').normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
    .replace(/ı/g, 'i').replace(/[^a-z0-9]+/g, '');

  // Süzgeçler: .filter (yazı), [data-only="xu100"] (satırda data-xu100="1"), [data-pick="sector"] (açılır liste)
  const moreStep = (box) => Math.max(60, Number(box.dataset.step ||= box.dataset.limit));
  function applyFilters(targetId) {
    const box = document.getElementById(targetId);
    if (!box) return;
    const at = (sel) => [...document.querySelectorAll(`${sel}[data-target="${targetId}"]`)];
    const q = fold(at('.filter')[0]?.value || '');
    // Adıyla aranan hisse az işlem görse de bulunmalı: arama sürerken bu süzgeç beklemeye geçer
    at('[data-only="liquid"]').forEach((el) => { el.disabled = !!q; });
    const only = at('[data-only]').filter((el) => el.checked && !el.disabled).map((el) => el.dataset.only);
    const pick = at('select[data-pick]').filter((el) => el.value).map((el) => [el.dataset.pick, el.value]);
    const items = box.tBodies ? [...box.tBodies[0].rows] : [...box.children];
    const limit = Number(box.dataset.limit) || Infinity; // uzun listede ilk N satır, devamı düğmeyle
    let shown = 0;
    items.forEach((r) => {
      const show = (!q || (r.foldedText ??= fold(r.dataset.search || r.textContent)).includes(q))
        && only.every((k) => r.dataset[k] === '1') && pick.every(([k, v]) => r.dataset[k] === v);
      r.style.display = show && shown < limit ? '' : 'none';
      if (show) shown += 1;
    });
    const more = document.querySelector(`[data-more-rows="${targetId}"]`);
    if (more) { more.hidden = shown <= limit; more.textContent = `${trNum(Math.min(moreStep(box), shown - limit), 0)} hisse daha göster`; }
    // Sayfada listenin başı varsa yazılan söz sunucuda bütün listede aranabilir
    const all = document.querySelector(`[data-search-all="${targetId}"]`);
    if (all) all.hidden = !q || q === fold(all.dataset.asked);
    box.classList.toggle('searching', !!q); // arama sırasında "devamını göster" sınırı kalkar
    at('[data-count]').forEach((el) => { el.textContent = `${trNum(shown, 0)} hisse`; });
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('table.sortable th').forEach((th) => th.addEventListener('click', () => sortTable(th)));
    const targets = new Set();
    document.querySelectorAll('.filter, [data-only], select[data-pick]').forEach((el) => {
      if (!el.dataset.target) return;
      el.addEventListener('input', () => applyFilters(el.dataset.target));
      targets.add(el.dataset.target);
    });
    targets.forEach(applyFilters);
    // Sade görünüm / bütün sayılar: seçim cihazda hatırlanır
    document.querySelectorAll('[data-mode-for]').forEach((seg) => {
      const table = document.getElementById(seg.dataset.modeFor);
      const set = (full) => {
        table.classList.toggle('simple', !full);
        seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String((b.dataset.mode === 'full') === full)));
        seg.querySelectorAll('button').forEach((b) => b.classList.toggle('on', (b.dataset.mode === 'full') === full));
      };
      let saved = null;
      try { saved = localStorage.getItem('fr-list'); } catch (e) { /* gizli sekme */ }
      set(saved === 'full');
      seg.addEventListener('click', (e) => {
        const b = e.target.closest('button');
        if (!b) return;
        set(b.dataset.mode === 'full');
        try { localStorage.setItem('fr-list', b.dataset.mode); } catch (err) { /* gizli sekme */ }
      });
    });
    // Sunucuda süzülen açılır liste: seçilince form gönderilir
    document.querySelectorAll('select[data-submit]').forEach((el) => el.addEventListener('change', () => el.form.submit()));
    // Rehberde arama: uymayan kavramlar ve boş kalan bölümler gizlenir
    const guide = document.querySelector('[data-guide-search]');
    guide?.addEventListener('input', () => {
      const q = fold(guide.value);
      let any = false;
      document.querySelectorAll('.guide article > section').forEach((sec) => {
        const items = [...sec.querySelectorAll('.term')];
        const hits = items.filter((el) => { el.hidden = !!q && !fold(el.textContent).includes(q); return !el.hidden; });
        sec.hidden = !!q && !hits.length;
        const box = sec.querySelector(':scope > details');
        if (box) box.open = q ? hits.length > 0 : box === document.querySelector('.guide details');
        any ||= hits.length > 0;
      });
      document.querySelector('[data-guide-none]').hidden = any;
    });
    document.querySelectorAll('[data-more-rows]').forEach((b) => b.addEventListener('click', () => {
      const table = document.getElementById(b.dataset.moreRows);
      table.dataset.limit = Number(table.dataset.limit) + moreStep(table);
      applyFilters(table.id);
    }));
    // Uzun akışların devamı
    document.querySelectorAll('[data-more-for]').forEach((b) => b.addEventListener('click', () => {
      document.getElementById(b.dataset.moreFor)?.classList.add('all');
      b.remove();
    }));
    openTarget();
    document.querySelectorAll('[data-log][data-chart]').forEach((b) => b.addEventListener('click', () => {
      const c = charts[b.dataset.chart];
      if (!c) return;
      const on = !b.classList.contains('on');
      b.classList.toggle('on', on);
      c.setOption({ yAxis: { type: on ? 'log' : 'value', scale: true } });
    }));
    realCalc();
  });

  // ---------------------------------------------------------------- hisse grafiği
  // P: {d: [tarih], n: [...], r: [...], u|t: [...], b?: [...]} ; opt.lenses: [[anahtar, etiket, renk, terim]]
  function stock(id, P, opt) {
    const c = base(id);
    if (!c || !P.d || !P.d.length) {
      const el = document.getElementById(id);
      if (el) el.innerHTML = '<p class="empty">Fiyat verisi yok.</p>';
      return;
    }
    const T = P.d.map((s) => Date.parse(s));
    const N = T.length;
    const colorOf = { nom: css('--nom'), real: css('--real'), usd: css('--usd') };
    const lensMeta = Object.fromEntries(opt.lenses.map(([k, label, color]) => [k, { label, color: colorOf[color] }]));
    const ctrl = document.getElementById(id + '-controls');
    const stats = document.getElementById(id + '-stats');
    const crises = (opt.crises || []).map((k) => ({ ...k, s: Date.parse(k.start), e: Date.parse(k.end) }));
    const state = { lens: opt.lenses[0][0], compare: false, log: !!opt.log, crises: true, pins: true, t0: T[0], t1: T[N - 1] };
    // Sert günler: {d, a (piyasadan arındırılmış), v (ham değişim), k: 'up'|'down'}
    const indexOfDay = new Map(T.map((t, i) => [t, i]));
    const pins = (opt.pins || []).map((q) => ({ ...q, i: indexOfDay.get(Date.parse(q.d)) })).filter((q) => q.i !== undefined);
    const pinAt = new Map(pins.map((q) => [T[q.i], q]));
    const pinText = (q) => `${q.k === 'up' ? 'Sert yükseliş' : 'Sert düşüş'}: <b>${trPct(q.v)}</b>`
      + (isNum(q.a) && Math.abs(q.a - q.v) > 0.002 ? ` (piyasadan farkı ${trPct(q.a)})` : '');

    const values = () => P[state.lens];
    const benchValues = () => {
      if (!P.b) return null;
      const v = values();
      return P.b.map((b, i) => (isNum(b) && isNum(v[i]) && P.n[i] ? b * v[i] / P.n[i] : null));
    };
    const indexAt = (t) => { // t'ye eşit ya da sonraki ilk indeks
      let lo = 0, hi = N - 1;
      while (lo < hi) { const m = (lo + hi) >> 1; if (T[m] < t) lo = m + 1; else hi = m; }
      return lo;
    };
    const firstValid = (arr, i) => { while (i < N && !isNum(arr[i])) i++; return i; };

    function drawdown(v) {
      let peak = null;
      return v.map((x, i) => {
        if (!isNum(x)) return [T[i], null];
        peak = peak === null || x > peak ? x : peak;
        return [T[i], x / peak - 1];
      });
    }

    // Birbirine yakın kriz etiketlerini alt alta diz (en çok 3 sıra)
    function labelRows() {
      const span = Math.max(state.t1 - state.t0, DAY);
      const lastInRow = [-Infinity, -Infinity, -Infinity];
      return crises.map((k) => {
        let row = lastInRow.findIndex((t) => (k.s - t) / span > 0.09);
        if (row < 0) row = 2;
        lastInRow[row] = k.s;
        return [k, row];
      });
    }

    function seriesData() {
      const v = values();
      const out = [];
      const lensColor = lensMeta[state.lens].color;
      const band = css('--band');
      const showLabels = (state.t1 - state.t0) / DAY < 365 * 14 && c.getWidth() >= 640;
      const markArea = state.crises ? {
        silent: true,
        itemStyle: { color: band },
        label: { show: showLabels, position: 'insideTop', color: css('--muted'), fontFamily: font, fontSize: 11,
          width: 110, overflow: 'truncate' },
        data: labelRows().map(([k, row]) => [{ name: k.name, xAxis: k.s, label: { offset: [0, row * 14] } }, { xAxis: k.e }]),
      } : { data: [] };
      const markPoint = (y) => (state.pins && pins.length ? {
        symbol: 'triangle', symbolSize: 9, label: { show: false }, silent: false,
        data: pins.filter((q) => isNum(y(q.i))).map((q) => ({ coord: [T[q.i], y(q.i)], pin: q,
          symbolRotate: q.k === 'up' ? 0 : 180, symbolOffset: [0, q.k === 'up' ? 9 : -9],
          itemStyle: { color: q.k === 'up' ? css('--gain') : css('--loss'), borderColor: css('--paper'), borderWidth: 1 } })),
      } : { data: [] });
      if (state.compare && P.b) {
        const i0 = indexAt(state.t0);
        const bv = benchValues();
        const s0 = v[firstValid(v, i0)], b0 = bv[firstValid(bv, i0)];
        // Piyasa mavi (Portfolio vs Market); dolar merceği zaten maviyse gri
        const benchColor = lensColor === css('--usd') ? css('--bench') : css('--market');
        out.push({ name: lensMeta[state.lens].label, type: 'line', showSymbol: false, sampling: 'lttb',
          lineStyle: { width: 2, color: lensColor }, itemStyle: { color: lensColor }, areaStyle: { color: fade(lensColor, 0.14) },
          data: v.map((x, i) => [T[i], isNum(x) && s0 ? 100 * x / s0 : null]), markArea,
          markPoint: markPoint((i) => (isNum(v[i]) && s0 ? 100 * v[i] / s0 : null)) });
        out.push({ name: opt.benchLabel || 'Piyasa', type: 'line', showSymbol: false, sampling: 'lttb',
          lineStyle: { width: 2, color: benchColor }, itemStyle: { color: benchColor }, areaStyle: { color: fade(benchColor, 0.12) },
          data: bv.map((x, i) => [T[i], isNum(x) && b0 ? 100 * x / b0 : null]) });
      } else {
        out.push({ name: lensMeta[state.lens].label, type: 'line', showSymbol: false, sampling: 'lttb',
          lineStyle: { width: 2, color: lensColor }, itemStyle: { color: lensColor },
          areaStyle: { color: fade(lensColor) },
          data: v.map((x, i) => [T[i], x]), markArea, markPoint: markPoint((i) => v[i]) });
      }
      out.push({ name: 'Zirveden uzaklık', type: 'line', xAxisIndex: 1, yAxisIndex: 1, showSymbol: false,
        sampling: 'lttb', lineStyle: { width: 1, color: css('--loss') }, itemStyle: { color: css('--loss') },
        areaStyle: { color: fade(css('--loss'), 0.3) }, data: drawdown(v) });
      return out;
    }

    function tooltipFormatter(params) {
      if (!Array.isArray(params)) {
        return params && params.data && params.data.pin ? `<b>${trDate(Date.parse(params.data.pin.d))}</b><br>${pinText(params.data.pin)}` : '';
      }
      if (!params.length) return '';
      const t = params[0].value[0];
      const k = crises.find((x) => t >= x.s && t <= x.e);
      let html = `<b>${trDate(t)}</b>`;
      params.forEach((p) => {
        const val = p.value[1];
        const txt = p.seriesName === 'Zirveden uzaklık' ? trPct(val) : (state.compare ? trNum(val, 1) : trNum(val, 2));
        html += `<br><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${p.color};margin:0 6px 1px 0"></span>${p.seriesName}: <b>${txt}</b>`;
      });
      if (k) html += `<br><span style="color:${css('--loss')}">${k.name}</span>`;
      const pin = state.pins && pinAt.get(t);
      if (pin) html += `<br>${pinText(pin)}`;
      return html;
    }

    function draw(full) {
      const option = {
        animation: false,
        textStyle: { fontFamily: font },
        grid: [{ left: narrow() ? 46 : 64, right: 12, top: 16, height: '62%' }, { left: narrow() ? 46 : 64, right: 12, top: '74%', height: '15%' }],
        tooltip: { trigger: 'axis', axisPointer: { type: 'line', link: [{ xAxisIndex: 'all' }], lineStyle: { color: css('--muted') } }, formatter: tooltipFormatter, ...tip() },
        xAxis: [
          { type: 'time', gridIndex: 0, ...axis(), axisLabel: { show: false }, splitLine: { show: false } },
          { type: 'time', gridIndex: 1, ...axis(), splitLine: { show: false } },
        ],
        yAxis: [
          { type: state.log ? 'log' : 'value', scale: true, gridIndex: 0, ...axis(),
            axisLabel: { ...axis().axisLabel, formatter: (v) => trNum(v, v >= 100 || v === 0 ? 0 : v >= 10 ? 1 : 2) } },
          { type: 'value', gridIndex: 1, max: 0, ...axis(), splitNumber: 2,
            axisLabel: { ...axis().axisLabel, formatter: axisPct } },
        ],
        dataZoom: [
          { type: 'inside', xAxisIndex: [0, 1], startValue: state.t0, endValue: state.t1,
            zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false, moveOnMouseMove: true },
          { type: 'slider', xAxisIndex: [0, 1], bottom: 6, height: 18, startValue: state.t0, endValue: state.t1,
            borderColor: css('--rule'), fillerColor: 'rgba(217,253,5,0.08)', handleSize: '90%',
            handleStyle: { color: css('--surface-3'), borderColor: css('--muted') }, moveHandleStyle: { color: css('--surface-3') },
            dataBackground: { lineStyle: { color: css('--rule') }, areaStyle: { color: css('--rule-soft') } },
            textStyle: { color: css('--muted'), fontFamily: font }, labelFormatter: (v) => trDate(v) },
        ],
        series: seriesData(),
      };
      c.setOption(option, full ? { notMerge: true } : { replaceMerge: ['series'] });
      updateStats();
    }

    function updateStats() {
      if (!stats) return;
      const v = values();
      const i0 = firstValid(v, indexAt(state.t0));
      let i1 = Math.min(indexAt(state.t1 + 1), N - 1);
      if (T[i1] > state.t1 && i1 > 0) i1--;
      while (i1 > i0 && !isNum(v[i1])) i1--;
      if (i0 >= N || i1 <= i0) { stats.innerHTML = ''; return; }
      const ret = v[i1] / v[i0] - 1;
      const yrs = (T[i1] - T[i0]) / DAY / 365.25;
      let peak = v[i0], mdd = 0;
      for (let i = i0; i <= i1; i++) { if (!isNum(v[i])) continue; peak = Math.max(peak, v[i]); mdd = Math.min(mdd, v[i] / peak - 1); }
      const cls = (x) => (x > 0 ? 'pos' : x < 0 ? 'neg' : '');
      let html = `<div><span>Seçili dönem</span><b>${trDate(T[i0])} – ${trDate(T[i1])}</b></div>`
        + `<div><span>Getiri: ${lensMeta[state.lens].label}</span><b class="${cls(ret)}">${trPct(ret)}</b></div>`;
      if (yrs >= 1) html += `<div><span>Yılda ortalama</span><b class="${cls(ret)}">${trPct(Math.pow(1 + ret, 1 / yrs) - 1)}</b></div>`;
      html += `<div><span>Dönemdeki en büyük düşüş</span><b class="neg">${trPct(mdd)}</b></div>`;
      const bv = benchValues();
      if (bv) {
        const b0 = firstValid(bv, i0), b1 = i1;
        if (isNum(bv[b0]) && isNum(bv[b1])) {
          const br = bv[b1] / bv[b0] - 1;
          html += `<div><span>Borsanın geneli</span><b class="${cls(br)}">${trPct(br)}</b></div>`;
          const rel = (1 + ret) / (1 + br) - 1;
          html += `<div><span>Borsaya göre fark</span><b class="${cls(rel)}">${trPct(rel)}</b></div>`;
        }
      }
      stats.innerHTML = html;
    }

    function setRange(code) {
      const last = T[N - 1];
      const days = { '1A': 30, '3A': 91, '6A': 182, '1Y': 365, '3Y': 1096, '5Y': 1826, '10Y': 3653 };
      let t0 = T[0];
      if (code === 'YB') t0 = Date.UTC(new Date(last).getUTCFullYear(), 0, 1);
      else if (days[code]) t0 = last - days[code] * DAY;
      state.t0 = Math.max(t0, T[0]); state.t1 = last;
      ctrl?.querySelectorAll('[data-range]').forEach((b) => b.classList.toggle('on', b.dataset.range === code));
      programmatic = true;
      c.dispatchAction({ type: 'dataZoom', startValue: state.t0, endValue: state.t1 });
    }

    let refresh = null, labelsOn = null;
    c.on('datazoom', () => {
      const ext = c.getModel().getComponent('xAxis', 0).axis.scale.getExtent();
      state.t0 = ext[0]; state.t1 = ext[1];
      updateStats();
      const wantLabels = (state.t1 - state.t0) / DAY < 365 * 14;
      if (state.compare || wantLabels !== labelsOn) {
        labelsOn = wantLabels;
        clearTimeout(refresh);
        refresh = setTimeout(() => c.setOption({ series: seriesData() }, { replaceMerge: ['series'] }), 140);
      }
    });
    // Kullanıcı sürükleyerek ya da Ctrl+tekerlekle yakınlaştırınca hazır aralık seçimi kalkar
    let programmatic = false;
    c.on('datazoom', () => {
      if (!programmatic) ctrl?.querySelectorAll('[data-range]').forEach((b) => b.classList.remove('on'));
      programmatic = false;
    });

    ctrl?.querySelectorAll('[data-lens]').forEach((b) => b.addEventListener('click', () => {
      state.lens = b.dataset.lens;
      ctrl.querySelectorAll('[data-lens]').forEach((x) => x.classList.toggle('on', x === b));
      draw(false);
    }));
    ctrl?.querySelector('[data-compare]')?.addEventListener('click', (e) => {
      state.compare = !state.compare; e.currentTarget.classList.toggle('on', state.compare); draw(false);
    });
    ctrl?.querySelector('[data-log]')?.addEventListener('click', (e) => {
      state.log = !state.log; e.currentTarget.classList.toggle('on', state.log); draw(true);
    });
    ctrl?.querySelector('[data-crises]')?.addEventListener('click', (e) => {
      state.crises = !state.crises; e.currentTarget.classList.toggle('on', state.crises); draw(false);
    });
    ctrl?.querySelector('[data-pins]')?.addEventListener('click', (e) => {
      state.pins = !state.pins; e.currentTarget.classList.toggle('on', state.pins); draw(false);
    });
    ctrl?.querySelectorAll('[data-range]').forEach((b) => b.addEventListener('click', () => setRange(b.dataset.range)));

    // Başlangıç aralığı
    const startCode = opt.defaultRange || '5Y';
    const days0 = { '1Y': 365, '3Y': 1096, '5Y': 1826, '10Y': 3653 }[startCode];
    if (days0) state.t0 = Math.max(T[0], T[N - 1] - days0 * DAY);
    draw(true);
  }

  // ---------------------------------------------------------------- değerleme (F/K, PD/DD)
  function valuation(id, rows, med) {
    const c = base(id);
    if (!c || !rows.length) return;
    const t = rows.map((r) => Date.parse(r.date));
    const line = (key, name, color, yi) => ({
      name, type: 'line', yAxisIndex: yi, showSymbol: true, symbolSize: 5, connectNulls: true,
      lineStyle: { width: 2, color }, itemStyle: { color },
      data: rows.map((r, i) => [t[i], r[key]]),
      markLine: isNum(med[key]) ? { silent: true, symbol: 'none', lineStyle: { type: 'dashed', color },
        label: { formatter: `${name} ortancası ${trNum(med[key], 1)}`, position: yi ? 'insideEndTop' : 'insideStartTop', color, fontFamily: font, fontSize: 11 }, data: [{ yAxis: med[key] }] } : undefined,
    });
    c.setOption({
      animation: false, textStyle: { fontFamily: font },
      legend: { top: 0, textStyle: { color: css('--muted'), fontFamily: font } },
      grid: { left: 50, right: 56, top: 36, bottom: 28 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trNum(v, 1), ...tip() },
      xAxis: { type: 'time', ...axis(), splitLine: { show: false } },
      yAxis: [{ type: 'value', name: 'F/K', ...axis(), nameTextStyle: { color: css('--muted') }, axisLabel: { ...axis().axisLabel, formatter: (v) => trNum(v, 0) } },
              { type: 'value', name: 'PD/DD', ...axis(), splitLine: { show: false }, nameTextStyle: { color: css('--muted') }, axisLabel: { ...axis().axisLabel, formatter: (v) => trNum(v, 1) } }],
      series: [line('pe', 'F/K', css('--nom'), 0), line('pb', 'PD/DD', css('--real'), 1)],
    });
  }

  // ---------------------------------------------------------------- genel grafikler
  function fundamentals(id, rows, xKey, specs) {
    const c = base(id);
    if (!c || !rows.length) return;
    const x = rows.map((r) => String(r[xKey]).slice(0, 10));
    const colors = [css('--nom'), css('--real'), css('--usd')];
    c.setOption({
      animation: false, textStyle: { fontFamily: font }, color: colors,
      legend: { top: 0, textStyle: { color: css('--muted'), fontFamily: font } },
      grid: { left: 70, right: 20, top: 40, bottom: 30 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trNum(v / 1e6, 0) + ' mn', ...tip() },
      xAxis: { type: 'category', data: x, ...axis() },
      yAxis: { type: 'value', ...axis(), axisLabel: { ...axis().axisLabel, formatter: (v) => trNum(v / 1e6, 0) } },
      series: specs.map(([key, name, type]) => ({ name, type, data: rows.map((r) => r[key] ?? null),
        showSymbol: type === 'line', connectNulls: true, barMaxWidth: 22 })),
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
      animation: false, textStyle: { fontFamily: font }, color: palette(),
      legend: { type: 'scroll', top: 0, textStyle: { color: css('--muted'), fontFamily: font }, selected: preferred ? selected : undefined },
      grid: { left: 60, right: 20, top: 40, bottom: 60 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trNum(v, 1), ...tip() },
      xAxis: { type: 'time', ...axis() },
      yAxis: { type: 'value', scale: true, ...axis() },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 10, borderColor: css('--rule') }],
      series: names.map((n) => ({ name: n, type: 'line', data: groups[n], showSymbol: false, connectNulls: true })),
    });
  }

  function lines(id, rows, xKey, specs) {
    const c = base(id);
    if (!c || !rows.length) return;
    c.setOption({
      animation: false, textStyle: { fontFamily: font }, color: palette(),
      legend: { top: 0, textStyle: { color: css('--muted'), fontFamily: font } },
      grid: { left: 60, right: 20, top: 40, bottom: 30 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trNum(v, 1), ...tip() },
      xAxis: { type: 'category', data: rows.map((r) => String(r[xKey]).slice(0, 7)), ...axis() },
      // Tek ölçek: iki eksen, farklı hızda artan iki çizgiyi aynıymış gibi gösterir
      yAxis: { type: 'value', scale: true, ...axis() },
      series: specs.map(([key, name]) => ({ name, type: 'line', data: rows.map((r) => r[key]), showSymbol: false })),
    });
  }

  function bars(id, rows, catKey, specs) {
    const c = base(id);
    if (!c || !rows.length) return;
    c.setOption({
      animation: false, textStyle: { fontFamily: font }, color: [css('--real'), css('--usd'), css('--nom')],
      legend: { top: 0, textStyle: { color: css('--muted'), fontFamily: font } },
      grid: { left: 50, right: 20, top: 40, bottom: 80 },
      tooltip: { trigger: 'axis', valueFormatter: (v) => trPct(v), ...tip() },
      xAxis: { type: 'category', data: rows.map((r) => r[catKey]), ...axis(), axisLabel: { ...axis().axisLabel, rotate: 25, interval: 0 } },
      yAxis: { type: 'value', ...axis(), axisLabel: { ...axis().axisLabel, formatter: axisPct } },
      series: specs.map(([key, name]) => ({ name, type: 'bar', data: rows.map((r) => r[key]), barMaxWidth: 18 })),
    });
  }

  // ---------------------------------------------------------------- senaryo / strateji: mercekli çok çizgi
  // P: {d, f (bugünün TL'sine çarpan), x (USD/TRY), paths: [{key, label, v, main}], shown: [key],
  //     inv, invr, invu (yatırılan tutarlar; isteğe bağlı), rebase (her mercekte ilk değer = 100)}
  function scenario(id, P, opt) {
    const c = base(id);
    if (!c || !P.d || !P.d.length) return;
    const T = P.d.map((s) => Date.parse(s));
    const ctrl = document.getElementById(id + '-controls');
    const state = { lens: 'n', log: !!(opt && opt.log) };
    if (opt && opt.log === 'auto') { // uzun dönemde değerler onlarca katına çıkıyorsa log ölçek okunaklıdır
      const all = P.paths.flatMap((p) => p.v).filter((v) => isNum(v) && v > 0);
      state.log = all.length > 1 && Math.max(...all) / Math.min(...all) > 30;
    }
    ctrl?.querySelector('[data-log]')?.classList.toggle('on', state.log);
    const lensColor = { n: css('--nom'), r: css('--real'), u: css('--usd') };
    const others = ['#6b8f3a', '#8a4f9e', '#c25b3a', '#3a8f8a', '#b08a2e', '#4f6fb0', '#a34f6f', '#5f7f5f', '#7a6a9a', '#9a7a4a', '#4a8ab0'];
    const selected = {};
    P.paths.forEach((p) => { selected[p.label] = p.main || (P.shown || []).includes(p.key); });
    const INV = 'Yatırılan tutar', KEEP = 'Enflasyon kadar artsaydı';
    selected[INV] = true; selected[KEEP] = true;

    const conv = (v, i) => {
      if (!isNum(v)) return null;
      if (state.lens === 'r') return isNum(P.f[i]) ? v * P.f[i] : null;
      if (state.lens === 'u') return isNum(P.x[i]) && P.x[i] ? v / P.x[i] : null;
      return v;
    };
    // rebase: bütün çizgiler ana çizginin (piyasa) ilk değerine göre ölçeklenir; böylece geç başlayan
    // bir çizgi 100'den değil, o gün ana çizginin bulunduğu yerden başlar
    const mainPath = P.paths.find((p) => p.main);
    const line = (arr) => {
      let out = arr.map((v, i) => conv(v, i));
      if (P.rebase) {
        const b = (mainPath && mainPath.v.map((v, i) => conv(v, i)).find(isNum)) || out.find(isNum);
        out = out.map((v) => (isNum(v) && b ? 100 * v / b : null));
      }
      return out.map((v, i) => [T[i], v]);
    };
    const unit = () => (P.rebase ? '' : state.lens === 'u' ? ' $' : ' TL');

    function series() {
      const out = [];
      let k = 0;
      P.paths.forEach((p) => {
        const color = p.main ? lensColor[state.lens] : others[k++ % others.length];
        out.push({ name: p.label, type: 'line', showSymbol: false, sampling: 'lttb', connectNulls: false,
          z: p.main ? 5 : 2, lineStyle: { width: p.main ? 2.6 : 1.3, color }, itemStyle: { color },
          areaStyle: p.main ? { color: fade(color, 0.16) } : undefined, data: line(p.v) });
      });
      if (P.inv) {
        const inv = state.lens === 'r' ? P.invr : state.lens === 'u' ? P.invu : P.inv;
        out.push({ name: INV, type: 'line', step: 'end', showSymbol: false, z: 3,
          lineStyle: { width: 1.4, type: [5, 4], color: css('--muted') }, itemStyle: { color: css('--muted') },
          data: inv.map((v, i) => [T[i], isNum(v) ? v : null]) });
        if (state.lens === 'n' && P.invr) {
          out.push({ name: KEEP, type: 'line', showSymbol: false, z: 3,
            lineStyle: { width: 1.4, type: [2, 3], color: css('--real') }, itemStyle: { color: css('--real') },
            data: P.invr.map((v, i) => [T[i], isNum(v) && isNum(P.f[i]) && P.f[i] ? v / P.f[i] : null]) });
        }
      }
      return out;
    }

    function draw(full) {
      c.setOption({
        animation: false, textStyle: { fontFamily: font },
        legend: { type: 'scroll', top: 0, left: 0, selected, textStyle: { color: css('--muted'), fontFamily: font },
          itemWidth: 16, itemHeight: 8, icon: 'roundRect' },
        grid: { left: 76, right: 18, top: 40, bottom: 56 },
        tooltip: { trigger: 'axis', ...tip(), axisPointer: { type: 'line', lineStyle: { color: css('--muted') } },
          formatter: (ps) => {
            if (!ps.length) return '';
            const rows = ps.filter((q) => isNum(q.value[1])).sort((a, b) => b.value[1] - a.value[1]);
            return `<b>${trDate(ps[0].value[0])}</b>` + rows.map((q) =>
              `<br><span style="display:inline-block;width:10px;height:3px;background:${q.color};margin:0 6px 3px 0"></span>${q.seriesName}: <b>${trNum(q.value[1], P.rebase ? 1 : 0)}${unit()}</b>`).join('');
          } },
        xAxis: { type: 'time', ...axis(), splitLine: { show: false } },
        yAxis: { type: state.log ? 'log' : 'value', scale: true, ...axis(),
          axisLabel: { ...axis().axisLabel, formatter: (v) => trNum(v, 0) } },
        dataZoom: [{ type: 'inside', zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false },
          { type: 'slider', height: 18, bottom: 8, borderColor: css('--rule'), fillerColor: 'rgba(217,253,5,0.08)',
            textStyle: { color: css('--muted'), fontFamily: font }, labelFormatter: (v) => trDate(v) }],
        series: series(),
      }, full ? { notMerge: true } : { replaceMerge: ['series'] });
    }
    c.on('legendselectchanged', (e) => Object.assign(selected, e.selected));
    ctrl?.querySelectorAll('[data-lens]').forEach((b) => b.addEventListener('click', () => {
      state.lens = b.dataset.lens;
      ctrl.querySelectorAll('[data-lens]').forEach((x) => x.classList.toggle('on', x === b));
      draw(true);
    }));
    ctrl?.querySelector('[data-log]')?.addEventListener('click', (e) => {
      state.log = !state.log; e.currentTarget.classList.toggle('on', state.log); draw(true);
    });
    draw(true);
  }

  // Kayan pencere: her başlangıç ayı için H yıl tutanın yıllık reel getirisi
  function rolling(id, seriesList, horizons) {
    const c = base(id);
    if (!c || !seriesList.length) return;
    const ctrl = document.getElementById(id + '-controls');
    const pick = () => {
      const on = ctrl?.querySelector('[data-h].on');
      const i = on ? horizons.indexOf(Number(on.dataset.h)) : seriesList.length - 1;
      return i < 0 ? seriesList.length - 1 : i;
    };
    function draw() {
      const i = pick();
      const h = horizons[i];
      const data = seriesList[i].map(([d, v]) => [Date.parse(d), v]);
      c.setOption({
        animation: false, textStyle: { fontFamily: font },
        grid: { left: 60, right: 18, top: 16, bottom: 30 },
        tooltip: { trigger: 'axis', ...tip(), axisPointer: { type: 'shadow' },
          formatter: (ps) => {
            const t = new Date(ps[0].value[0]);
            const when = t.toLocaleDateString('tr-TR', { month: 'long', year: 'numeric' });
            return `${when} başında alıp ${h} yıl tutan<br>enflasyon sonrası yıllık getiri: <b>${trPct(ps[0].value[1])}</b>`;
          } },
        xAxis: { type: 'time', ...axis(), splitLine: { show: false } },
        yAxis: { type: 'value', ...axis(), axisLabel: { ...axis().axisLabel, formatter: axisPct } },
        series: [{ type: 'bar', barCategoryGap: '8%', large: true, data,
          itemStyle: { color: (q) => (q.value[1] >= 0 ? css('--gain') : css('--loss')) },
          markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: css('--ink'), width: 1 }, data: [{ yAxis: 0 }] } }],
      }, { notMerge: true });
    }
    ctrl?.querySelectorAll('[data-h]').forEach((b) => b.addEventListener('click', () => {
      ctrl.querySelectorAll('[data-h]').forEach((x) => x.classList.toggle('on', x === b));
      draw();
    }));
    draw();
  }

  // ---------------------------------------------------------------- rehber: reel getiri hesaplayıcı
  function realCalc() {
    const box = document.getElementById('realcalc');
    if (!box) return;
    const nom = box.querySelector('[name=nom]'), inf = box.querySelector('[name=inf]');
    const out = box.querySelector('output'), verdict = box.querySelector('.verdict');
    const parse = (el) => parseFloat(String(el.value).replace(',', '.')) / 100;
    const run = () => {
      const n = parse(nom), i = parse(inf);
      if (!isNum(n) || !isNum(i) || i <= -1) { out.textContent = '–'; verdict.textContent = ''; return; }
      const r = (1 + n) / (1 + i) - 1;
      out.textContent = trPct(r);
      out.className = r > 0 ? 'pos' : r < 0 ? 'neg' : '';
      const k = 100 * (1 + n), p = 100 * (1 + i);
      verdict.textContent = r >= 0
        ? `Bugün 100 TL ile alınan sepet bir yıl sonra ${trNum(p, 0)} TL olur; paran ${trNum(k, 0)} TL'ye çıktığı için sepetin ${trNum(k / p, 2)} katını alabilirsin. Alım gücün arttı.`
        : `Paran ${trNum(k, 0)} TL'ye çıktı ama aynı sepet ${trNum(p, 0)} TL oldu. Sepetin yalnızca ${trNum(k / p, 2)} katını alabilirsin: TL artsa da alım gücün azaldı.`;
    };
    [nom, inf].forEach((el) => el.addEventListener('input', run));
    run();
  }

  // ---------------------------------------------------------------- TradingView (anlık/gecikmeli piyasa verisi)
  function tv(containerId, file, config) {
    const box = document.getElementById(containerId);
    if (!box) return;
    box.classList.add('tradingview-widget-container');
    box.innerHTML = '<div class="tradingview-widget-container__widget"></div>';
    const s = document.createElement('script');
    s.src = `https://s3.tradingview.com/external-embedding/${file}`;
    s.async = true;
    s.text = JSON.stringify({ locale: 'tr', colorTheme: 'dark', isTransparent: true, ...config });
    box.appendChild(s);
  }

  // Kapalı bir bölümün içindeki grafik, bölüm ilk açıldığında çizilir (gizliyken genişliği sıfırdır)
  const lazy = (fn) => function run(id, ...rest) {
    const box = document.getElementById(id)?.closest('details:not([open])');
    if (!box) return fn(id, ...rest);
    box.addEventListener('toggle', () => run(id, ...rest), { once: true });
    return undefined;
  };

  // Adres çubuğundaki #bölüm kapalı bir ayrıntının içindeyse açılır
  function openTarget() {
    const id = decodeURIComponent(location.hash.slice(1));
    const el = id && document.getElementById(id);
    if (!el) return;
    const inner = el.querySelector(':scope > details.fold');
    if (inner) inner.open = true;
    for (let d = el.closest('details'); d; d = d.parentElement?.closest('details')) d.open = true;
    el.scrollIntoView();
  }
  window.addEventListener('hashchange', openTarget);

  // ---------------------------------------------------------------- açıklama kutucuğu
  // [data-term]: sözlük terimi (/terimler.json); [data-tip]: kendi metni. Farede üzerine gelince,
  // dokunmatikte ve klavyede basınca açılır; telefonda ekranın altında bir panel olur.
  const HINT = '[data-term], [data-tip]';
  let terms = null, box = null, back = null, anchor = null, pinned = false, timer = null;
  const loadTerms = () => {
    terms ||= fetch(document.body.dataset.terms).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
      .catch(() => { terms = null; return null; });
    return terms;
  };
  function buildTip() {
    back = document.createElement('div');
    back.className = 'tip-back';
    back.hidden = true;
    box = document.createElement('div');
    box.className = 'tip';
    box.id = 'tip';
    box.hidden = true;
    box.setAttribute('role', 'dialog');
    box.innerHTML = '<button type="button" class="tip-x" aria-label="Kapat">×</button><h3 id="tip-t"></h3><p class="tip-s"></p>'
      + '<p class="tip-r"></p><details class="tip-l"><summary>Örnekle anlat</summary><p></p></details><a class="tip-g">Rehberde aç</a>';
    document.body.append(back, box);
    box.querySelector('.tip-x').addEventListener('click', () => closeTip(true));
    back.addEventListener('click', () => closeTip(true));
    box.addEventListener('pointerenter', () => clearTimeout(timer));
    box.addEventListener('pointerleave', (e) => { if (!pinned && e.pointerType === 'mouse') closeSoon(); });
  }
  const isSheet = () => window.matchMedia('(max-width: 640px)').matches;
  function place() {
    box.classList.toggle('sheet', isSheet());
    back.hidden = !(isSheet() && pinned);
    if (isSheet()) { box.style.left = box.style.top = ''; return; }
    const r = anchor.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight, pad = 12;
    const left = Math.min(Math.max(pad, r.left + r.width / 2 - w / 2), document.documentElement.clientWidth - w - pad);
    const below = r.bottom + 10 + h < window.innerHeight || r.top < h + 10;
    box.style.left = `${left + window.scrollX}px`;
    box.style.top = `${(below ? r.bottom + 10 : r.top - h - 10) + window.scrollY}px`;
  }
  async function openTip(el, pin) {
    if (!box) buildTip();
    clearTimeout(timer);
    anchor?.setAttribute('aria-expanded', 'false');
    anchor = el;
    pinned = pin;
    const key = el.dataset.term;
    const t = key ? (await loadTerms())?.[key] : { t: '', s: el.dataset.tip, r: '', l: '' };
    if (anchor !== el) return; // bu arada başka bir terime geçildi
    if (!t) { if (pin && el.href) location.href = el.href; return; } // sözlük gelmedi: rehbere git
    const set = (sel, text) => { const n = box.querySelector(sel); n.textContent = text; n.hidden = !text; };
    set('h3', t.t); set('.tip-s', t.s); set('.tip-r', t.r);
    const more = box.querySelector('.tip-l');
    more.open = false; more.hidden = !t.l; more.querySelector('p').textContent = t.l;
    const link = box.querySelector('.tip-g');
    link.hidden = !key; if (key) link.href = `/rehber#t-${key}`;
    box.setAttribute(t.t ? 'aria-labelledby' : 'aria-label', t.t ? 'tip-t' : 'Açıklama');
    box.hidden = false;
    el.setAttribute('aria-expanded', 'true');
    place();
    if (pin && isSheet()) box.querySelector('.tip-x').focus({ preventScroll: true });
  }
  function closeTip(restore) {
    clearTimeout(timer);
    if (!box || box.hidden) { anchor = null; return; }
    box.hidden = true; back.hidden = true;
    anchor?.setAttribute('aria-expanded', 'false');
    if (restore) anchor?.focus({ preventScroll: true });
    anchor = null; pinned = false;
  }
  const closeSoon = () => { clearTimeout(timer); timer = setTimeout(() => closeTip(false), 220); };

  // Yakalama aşamasında: sütun sıralama ve bölüm açma tıklamayı görmesin
  document.addEventListener('click', (e) => {
    const el = e.target.closest?.(HINT);
    if (!el) { if (box && !box.hidden && !box.contains(e.target)) closeTip(false); return; }
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;
    if (!el.matches('[data-term]') && e.target.closest('a, button')) return; // ipucu taşıyan hücredeki gerçek bağlantı
    e.preventDefault();
    e.stopPropagation();
    if (anchor === el && pinned) closeTip(false); else openTip(el, true);
  }, true);
  document.addEventListener('pointerover', (e) => {
    if (e.pointerType !== 'mouse' || pinned) return;
    const el = e.target.closest?.(HINT);
    if (!el || el === anchor) { if (el) clearTimeout(timer); return; }
    clearTimeout(timer);
    timer = setTimeout(() => openTip(el, false), 160);
  });
  document.addEventListener('pointerout', (e) => {
    if (e.pointerType !== 'mouse' || pinned) return;
    const el = e.target.closest?.(HINT);
    if (el && !el.contains(e.relatedTarget)) closeSoon();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeTip(true);
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches?.('[data-tip]')) { e.preventDefault(); openTip(e.target, true); }
  });
  window.addEventListener('resize', () => closeTip(false));
  // Kaydırılan bir kutunun içindeki terimin yeri değişir: açık kutucuk kapanır (açılmak üzere olan değil)
  document.addEventListener('scroll', (e) => {
    if (box && !box.hidden && e.target !== document && !box.contains(e.target)) closeTip(false);
  }, true);

  document.addEventListener('DOMContentLoaded', () => {
    // Tarayıcının title ipucu telefonda hiç görünmez: içerikteki açıklamalar da kutucukta açılır
    document.querySelectorAll('main :is(abbr, th, td, small, span, li, div)[title]').forEach((el) => {
      if (!el.title) return;
      el.dataset.tip = el.title;
      el.removeAttribute('title');
      el.tabIndex = 0;
    });
    document.querySelectorAll('[data-term]').forEach((el) => { el.setAttribute('role', 'button'); el.setAttribute('aria-haspopup', 'dialog'); });
    if (document.querySelector('[data-term]')) (window.requestIdleCallback || setTimeout)(loadTerms);
  });

  window.FR = Object.fromEntries(Object.entries({ stock, valuation, fundamentals, multiline, lines, bars, tv, scenario, rolling })
    .map(([name, fn]) => [name, lazy(fn)]));
})();
