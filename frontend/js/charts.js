let charts = {};
let heatmapChart = null;
let heatmapRO = null;            // 热力图 ResizeObserver（主题切换/重渲时清理，避免累积）
let heatmapResizeHandler = null; // 热力图 window resize 监听器（同上）
let heatmapMode = 'count';  // 'count' | 'rate'
let _heatmapRows = null;    // 缓存最后一次加载的原始数据
let refreshTimer = null;
const REFRESH_INTERVAL = (window.REFRESH_INTERVAL || 300) * 1000;
let msPark, msSupplier, msModule, msVersion;
let drilldownCache = {}, drilldownTimer = null;
let _loadAllInFlight = false;
let _loadTrendInFlight = false;
let _hasData = false;   // 首次所有接口至少有一个成功后置 true，区分首次加载与后台刷新
let _pendingThemeReload = null;  // 主题切换时若 loadAll 进行中，暂存待重建
window._hideTimer = null;

// ── 部件版本（主页）──
const INDEX_PV_PARTS = [
  { key: 'aurix', label: 'Aurix', elId: 'msPvAurix' },
  { key: 'mcu',   label: 'MCU',   elId: 'msPvMcu'   },
  { key: 'bcu',   label: 'BCU',   elId: 'msPvBcu'   },
  { key: 'vcu',   label: 'VCU',   elId: 'msPvVcu'   },
  { key: 'aeb',   label: 'AEB',   elId: 'msPvAeb'   },
  { key: 'ehb',   label: 'EHB',   elId: 'msPvEhb'   },
  { key: 'epb',   label: 'EPB',   elId: 'msPvEpb'   },
  { key: 'eps',   label: 'EPS',   elId: 'msPvEps'   },
];
let indexPvMs = {};

function initIndexPvWidget() {
  const btn   = document.getElementById('pvBtn');
  const panel = document.getElementById('pvPanel');
  if (!btn) return;
  INDEX_PV_PARTS.forEach(p => {
    const el = document.getElementById(p.elId);
    if (el) { MultiSelect.init(el, []); indexPvMs[p.key] = el; }
  });
  btn.addEventListener('click', e => {
    e.stopPropagation();
    const open = panel.classList.toggle('pv-open');
    if (open) {
      const r = btn.getBoundingClientRect();
      const vw = window.innerWidth;
      const W = 340;
      let left = r.left;
      if (left + W > vw - 8) left = vw - W - 8;
      if (left < 8) left = 8;
      panel.style.top  = (r.bottom + 4) + 'px';
      panel.style.left = left + 'px';
      // 页面滚动时自动关闭面板（capture: true 让嵌套滚动容器也触发；once: true 自动清理监听器）
      window.addEventListener('scroll', () => panel.classList.remove('pv-open'), { capture: true, once: true });
    }
  });
  document.addEventListener('click', e => {
    if (!panel.contains(e.target) && e.target !== btn) panel.classList.remove('pv-open');
  });
  // 勾选变化时更新按钮文字并清空下钻缓存（筛选条件已变，旧缓存无效）
  panel.addEventListener('change', () => { updateIndexPvBtn(); drilldownCache = {}; });
}

function updateIndexPvBtn() {
  const btn = document.getElementById('pvBtn');
  if (!btn) return;
  const active = INDEX_PV_PARTS.filter(p => {
    const v = indexPvMs[p.key] ? MultiSelect.getValues(indexPvMs[p.key]) : null;
    return v && v.length > 0;
  });
  if (active.length === 0) {
    btn.textContent = '全部版本';
    btn.classList.remove('pv-active');
  } else {
    btn.textContent = active.map(p => p.label).join(', ') + ' 已筛选';
    btn.classList.add('pv-active');
  }
}

function getIndexPvParams() {
  const params = {};
  INDEX_PV_PARTS.forEach(p => {
    const vals = indexPvMs[p.key] ? MultiSelect.getValues(indexPvMs[p.key]) : null;
    if (vals && vals.length > 0) params[`${p.key}_ver`] = vals.join(',');
  });
  return params;
}

function fmtDate(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}
function today() { return fmtDate(new Date()); }

function setDateRange(days, startId, endId) {
  startId = startId || 'startDate';
  endId = endId || 'endDate';
  const t = new Date();
  const s = new Date(t); s.setDate(t.getDate() - days);
  document.getElementById(startId).value = fmtDate(s);
  document.getElementById(endId).value = fmtDate(t);
}

const MAX_DAYS_SPAN = 180;

function fixTime(startId, endId, startTimeId, endTimeId) {
  const sd = document.getElementById(startId);
  const ed = document.getElementById(endId);
  const max = today();
  // 非法日期字符串回退到 today（防止用户构造 ?start=2026-13-45 等）
  if (sd.value && isNaN(new Date(sd.value).getTime())) sd.value = max;
  if (ed.value && isNaN(new Date(ed.value).getTime())) ed.value = max;
  if (ed.value > max) ed.value = max;
  if (sd.value > max) sd.value = max;
  if (sd.value && ed.value && sd.value > ed.value) {
    const tmp = sd.value; sd.value = ed.value; ed.value = tmp;
    if (startTimeId && endTimeId) {
      const st = document.getElementById(startTimeId);
      const et = document.getElementById(endTimeId);
      const tt = st.value; st.value = et.value; et.value = tt;
    }
  }
  // 强制最长 180 天跨度，避免超大范围查询
  if (sd.value && ed.value) {
    const diff = (new Date(ed.value) - new Date(sd.value)) / 86400000;
    if (diff > MAX_DAYS_SPAN) {
      const newStart = new Date(new Date(ed.value) - MAX_DAYS_SPAN * 86400000);
      sd.value = fmtDate(newStart);
    }
  }
}

function getDatetime(dateId, timeId, fallbackTime, secs = '00') {
  const d = document.getElementById(dateId).value;
  const t = document.getElementById(timeId) ? document.getElementById(timeId).value : fallbackTime;
  if (!d) return null;
  return `${d} ${t || fallbackTime}:${secs}`;
}

function getFilters() {
  fixTime('startDate', 'endDate', 'startTime', 'endTime');
  const parkArr = MultiSelect.getValues(msPark);
  const ftArr   = MultiSelect.getValues(msSupplier);
  const modArr  = MultiSelect.getValues(msModule);
  const verArr  = MultiSelect.getValues(msVersion);
  return {
    start:     getDatetime('startDate', 'startTime', '00:00', '00'),
    end:       getDatetime('endDate', 'endTime', '23:59', '59'),
    gran:      document.getElementById('granularity').value,
    park:      parkArr ? parkArr.join(',') : null,
    supplier: ftArr   ? ftArr.join(',')   : null,
    module:    modArr  ? modArr.join(',')   : null,
    version:   verArr  ? verArr.join(',')   : null,
    vin:       document.getElementById('filterVin').value.trim() || null,
    ...getIndexPvParams(),
  };
}


function getEchartsTheme() {
  return (document.body.getAttribute('data-theme') === 'light') ? '' : 'dark';
}

// 统一的 resize 全部图表函数：立即触发 + rAF 二次触发 + 150ms 延迟兜底
// 覆盖 CSS 布局切换（如 grid 两栏↔单栏）时"resize 早于布局稳定"的问题
function _resizeAllCharts() {
  const doResize = () => {
    Object.values(charts).forEach(c => { try { c && c.resize(); } catch(e) {} });
    if (heatmapChart) { try { heatmapChart.resize(); } catch(e) {} }
  };
  doResize();                                 // 立即触发一次
  requestAnimationFrame(doResize);            // 下一帧再触发（等 CSS 应用）
  setTimeout(doResize, 150);                  // 150ms 兜底（等布局完全稳定）
}

// 为单个图表挂载 ResizeObserver（容器尺寸变化时自动 resize）
// IO 回调与 _fire 共用：_fire 绕过 IO 重建实例时也能挂上 RO，避免漏监听容器尺寸变化（F-1）
// _fire 每次刷新都调，内部先 disconnect 旧 RO 再建新 RO，避免 RO 累积
function _attachRO(chartId) {
  const el = document.getElementById(chartId);
  if (!el || !charts[chartId]) return;
  if (typeof ResizeObserver === 'undefined') return;
  if (el._echartsRO) { try { el._echartsRO.disconnect(); } catch(e) {} }
  const ro = new ResizeObserver(() => {
    if (charts[chartId]) { try { charts[chartId].resize(); } catch(e) {} }
  });
  ro.observe(el);
  el._echartsRO = ro;
}

function initCharts() {
  const ids = ['chartTypes','chartTrend','chartVehicles','chartCodes','chartParks','chartRate','chartBreakdown'];
  // 第一阶段：对每个图表容器创建 IntersectionObserver，进入视口时才 init（懒加载）
  if (typeof IntersectionObserver !== 'undefined') {
    ids.forEach(id => {
      const el = document.getElementById(id);
      if (!el || charts[id]) return;
      const io = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
          if (entry.isIntersecting) {
            if (charts[id]) { io.disconnect(); return; }  // 已 init（如主题切换后由 applyTheme 重建），跳过
            charts[id] = echarts.init(el, getEchartsTheme());  // 读实时主题，主题切换后未 init 的会用新主题
            _attachRO(id);  // ResizeObserver 监听容器自身尺寸变化（init 后才挂载）
            io.disconnect();  // init 完成后不再观察
          }
        });
      }, { rootMargin: '50px' });
      io.observe(el);
    });
  } else {
    // 不支持 IntersectionObserver：回退到原 7 实例同步 init
    const theme = getEchartsTheme();
    ids.forEach(id => {
      const el = document.getElementById(id);
      if (el && !charts[id]) {
        charts[id] = echarts.init(el, theme);
        _attachRO(id);
      }
    });
  }
  // 第二阶段：window resize 兜底 + 媒体查询边界监听（全页面只一次，原样）
  window.addEventListener('resize', _resizeAllCharts);

  // 监听媒体查询边界（1000px），布局切换时强制刷新所有图表
  if (typeof window.matchMedia !== 'undefined') {
    const mq = window.matchMedia('(max-width: 1000px)');
    const mqHandler = () => _resizeAllCharts();
    if (mq.addEventListener) mq.addEventListener('change', mqHandler);
    else if (mq.addListener) mq.addListener(mqHandler);  // 老浏览器兼容
  }
}

// border 脉冲：给 chart-box（外容器）加 loading class，完全不碰 chart-body/canvas，
// ECharts 在 canvas 上正常执行入场动画，用户完整看到。
function _getChartBox(chartId) {
  const el = document.getElementById(chartId);
  return el ? el.closest('.chart-box') : null;
}
function showLoading(ids) {
  (ids || Object.keys(charts)).forEach(id => {
    const box = _getChartBox(id);
    if (box) box.classList.add('loading');
  });
}
function hideLoading(ids) {
  (ids || Object.keys(charts)).forEach(id => {
    const box = _getChartBox(id);
    if (box) box.classList.remove('loading');
  });
}

function setStatus(msg, type = '') {
  const el = document.getElementById('statusBar');
  if (!el) return;
  el.textContent = msg;
  el.className = 'status-bar ' + type;
}

function setHeatmapMode(mode) {
  heatmapMode = mode;
  // 更新按钮样式
  const btnCount = document.getElementById('heatmapBtnCount');
  const btnRate  = document.getElementById('heatmapBtnRate');
  if (btnCount) { btnCount.style.background = mode === 'count' ? 'var(--btn-primary)' : 'var(--bg-input)'; btnCount.style.color = mode === 'count' ? '#fff' : 'var(--text-secondary)'; }
  if (btnRate)  { btnRate.style.background  = mode === 'rate'  ? 'var(--btn-primary)' : 'var(--bg-input)'; btnRate.style.color  = mode === 'rate'  ? '#fff' : 'var(--text-secondary)'; }
  if (_heatmapRows) renderHeatmap(_heatmapRows);
}

function renderHeatmap(rows) {
  const el = document.getElementById('chartHeatmap');
  if (!el) return;
  if (!heatmapChart) {
    // 防御性清理旧的（正常情况旧值已被 applyTheme 清理）
    if (heatmapRO) { heatmapRO.disconnect(); heatmapRO = null; }
    if (heatmapResizeHandler) { window.removeEventListener('resize', heatmapResizeHandler); heatmapResizeHandler = null; }
    heatmapChart = echarts.init(el, getEchartsTheme());
    // 建 RO（赋给外部变量以便 applyTheme 清理）
    heatmapRO = new ResizeObserver(() => heatmapChart && heatmapChart.resize());
    heatmapRO.observe(el);
    // 建 resize 监听（赋给外部变量以便 applyTheme 清理）
    heatmapResizeHandler = () => heatmapChart && heatmapChart.resize();
    window.addEventListener('resize', heatmapResizeHandler);
  }
  if (!rows || !rows.length) {
    heatmapChart.setOption({
      graphic: [{ type: 'text', left: 'center', top: 'middle',
        style: { text: '暂无数据', fill: '#6a8ab0', fontSize: 11 } }]
    }, true);
    return;
  }
  const dataMap = {};
  rows.forEach(r => { dataMap[r.dt] = r; });
  const todayD = new Date();
  const dates = [];
  for (let i = 89; i >= 0; i--) {
    const d = new Date(todayD); d.setDate(todayD.getDate() - i);
    dates.push(d.toISOString().slice(0, 10));
  }
  _heatmapRows = rows;
  const useRate = heatmapMode === 'rate';
  const maxVal = useRate
    ? Math.max(...rows.map(r => r.rate || 0), 0.001)
    : Math.max(...rows.map(r => r.fault_cnt), 1);
  const seriesData = dates.map(dt => {
    const r = dataMap[dt];
    if (!r) return [dt, 0];
    return [dt, useRate ? (r.rate || 0) : r.fault_cnt];
  });
  heatmapChart.setOption({
    tooltip: {
      trigger: 'item',
      formatter: p => {
        const dt = p.data[0];
        const r = dataMap[dt];
        if (!r || r.fault_cnt === 0) return `${dt}<br/>无数据`;
        const kmStr = r.km > 0 ? r.km.toLocaleString() + ' km' : '暂无里程';
        const rateStr = r.rate != null ? r.rate.toFixed(4) + ' 个/km' : '—';
        return `<div style="font-size:12px;line-height:1.8">
          <b>${esc(dt)}</b><br/>
          故障数：${r.fault_cnt.toLocaleString()} 次<br/>
          行驶里程：${kmStr}<br/>
          报错率：${rateStr}
        </div>`;
      }
    },
    grid: { top: 4, bottom: 4, left: 4, right: 4, containLabel: false },
    xAxis: {
      type: 'category', data: dates,
      axisLabel: {
        interval: idx => dates[idx] && dates[idx].slice(8) === '01',
        formatter: v => v.slice(5, 7) + '月',
        fontSize: 10, color: '#6a8ab0',
      },
      axisLine: { show: false }, axisTick: { show: false },
    },
    yAxis: { show: false },
    visualMap: {
      show: false, min: 0, max: maxVal,
      inRange: { color: useRate ? ['#4a2c00', '#e65100', '#ff7043'] : ['#3a2800', '#f9a825', '#ef5350'] },
    },
    series: [{
      type: 'bar', data: seriesData,
      barWidth: '80%', barCategoryGap: '10%',
      itemStyle: { borderRadius: 2 },
    }],
  }, true);
}

async function loadHeatmap() {
  const statusEl = document.getElementById('heatmapStatus');
  if (statusEl) statusEl.textContent = '加载中...';
  try {
    const { park, supplier, vin, module, version } = getFilters();
    const t = new Date();
    const s90 = new Date(t); s90.setDate(t.getDate() - 89);
    const hStart = s90.toISOString().slice(0, 10) + ' 00:00:00';
    const hEnd   = t.toISOString().slice(0, 10) + ' 23:59:59';
    const pvParams = getIndexPvParams();
    const rows = await api.heatmap(hStart, hEnd, park, supplier, vin, module, version, pvParams);
    renderHeatmap(rows);
    setHeatmapMode(heatmapMode);  // 确保按钮样式与当前模式一致
    if (statusEl) statusEl.textContent = '';
  } catch(e) {
    if (statusEl) {
      statusEl.innerHTML = '<span style="cursor:pointer;color:#ef5350" onclick="loadHeatmap()">加载失败，点击重试</span>';
    }
  }
}

/**
 * 计算环比变化：返回 {cls: 'up'|'down'|'flat'|'', text: '↑ X.X%'|'↓ X.X%'|'持平'|'新增'|'—'}
 * 边界：prev==null → 空；prev==0 && curr==0 → 持平；prev==0 && curr>0 → 新增；
 *      prev>0 && curr==0 → ↓ 100%；相等 → 持平；curr>prev → ↑ X.X%；curr<prev → ↓ X.X%
 */
function calcChange(curr, prev) {
  if (prev == null || curr == null) return { cls: '', text: '—' };
  if (prev === 0 && curr === 0) return { cls: 'flat', text: '持平' };
  if (prev === 0 && curr > 0) return { cls: 'up', text: '新增' };
  if (curr === prev) return { cls: 'flat', text: '持平' };
  const pct = Math.abs((curr - prev) / prev * 100);
  const pctStr = pct.toFixed(1) + '%';
  return curr > prev
    ? { cls: 'up', text: '↑ ' + pctStr }
    : { cls: 'down', text: '↓ ' + pctStr };
}

/**
 * 把环比变化填入 hint 元素
 */
function _fillHint(elementId, curr, prev) {
  const el = document.getElementById(elementId);
  if (!el) return;
  const c = calcChange(curr, prev);
  el.innerHTML = c.text ? `<span class="${c.cls}">${c.text}</span> vs 上周期` : '';
}

function renderSummary(data) {
  const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
  set('sumTotal',    (data.total         || 0).toLocaleString());
  set('sumVehicles', (data.vehicle_count || 0).toLocaleString());
  set('sumTypes',    (data.type_count    || 0).toLocaleString());
  _fillHint('hintTotal',    data.total,         data.prev_total);
  _fillHint('hintVehicles', data.vehicle_count, data.prev_vehicle_count);
  _fillHint('hintTypes',    data.type_count,    data.prev_type_count);
}

let _selectedModule = null;   // 当前点击选中的模块，null = 全部

function renderErrorTypes(data) {
  if (!charts.chartTypes) return;
  charts.chartTypes.setOption({
    tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
    legend: { orient: 'vertical', right: 8, top: 'center', textStyle: { fontSize: 11 } },
    series: [{
      type: 'pie', radius: ['35%', '62%'], center: ['38%', '50%'],
      data,
      label: { formatter: '{b}\n{d}%', fontSize: 10 },
      emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0,0,0,0.5)' } },
      selectedMode: 'single',
      animation: true,
      animationDuration: 800,
      animationEasing: 'cubicOut',
    }],
  });
  charts.chartTypes.off('mouseover');
  charts.chartTypes.off('mouseout');
  charts.chartTypes.off('click');
  charts.chartTypes.on('mouseover', p => { if (p.componentType === 'series') showDrilldownFloat(p.name, p.event.event); });
  charts.chartTypes.on('mouseout', () => hideDrilldownFloat());
  charts.chartTypes.on('click', p => {
    if (p.componentType !== 'series') return;
    if (_selectedModule === p.name) {
      // 再次点击同一模块 → 取消选中，恢复全模块趋势
      _selectedModule = null;
      setTrendTitle('报错趋势');
    } else {
      _selectedModule = p.name;
      setTrendTitle(`「${p.name}」报错趋势`);
    }
    loadTrend();
  });
}

function setTrendTitle(text) {
  const el = document.getElementById('trendTitleText');
  if (el) el.textContent = text;
}

async function loadTrend() {
  if (_loadTrendInFlight) return;
  _loadTrendInFlight = true;
  const { start, end, gran, park, supplier, vin, module, version } = getFilters();
  const mod = _selectedModule || module;
  showLoading(['chartTrend']);
  try {
    const trend = await api.trend(start, end, gran, park, supplier, vin, mod, version, getIndexPvParams());
    hideLoading(['chartTrend']);
    // 重建实例触发动画
    const el = document.getElementById('chartTrend');
    if (el && charts.chartTrend) {
      charts.chartTrend.dispose();
      charts.chartTrend = echarts.init(el, getEchartsTheme());
    }
    renderTrend(trend);
  } catch(e) { /* 静默失败，不影响其他图 */ }
  finally {
    hideLoading(['chartTrend']);
    _loadTrendInFlight = false;
  }
}

function renderTrend(data) {
  if (!charts.chartTrend) return;
  const todayD = today();
  const gran = document.getElementById('granularity') ? document.getElementById('granularity').value : 'day';
  // 按天粒度时，今日数据点标记为未完整（半透明虚线圆点）
  const seriesData = (data.counts || []).map((v, i) => {
    const d = (data.dates || [])[i] || '';
    if (gran === 'day' && d === todayD) {
      return { value: v, symbol: 'circle', symbolSize: 8,
        itemStyle: { color: '#4fc3f7', opacity: 0.5, borderColor: '#4fc3f7', borderWidth: 2 } };
    }
    return v;
  });
  charts.chartTrend.setOption({
    tooltip: {
      trigger: 'axis',
      formatter: params => {
        if (!params || !params.length) return '';
        const axisDate = (params[0].axisValue || '').slice(0, 10);
        let html = `<b>${esc(axisDate)}</b><br/>`;
        if (gran === 'day' && axisDate === todayD) {
          html += `<div style="font-size:10px;color:#ffa726;margin-bottom:2px">⚠ 今日数据统计中，暂不完整</div>`;
        }
        params.forEach(p => { if (p.value != null) html += `${p.marker}报错数：${p.value}<br/>`; });
        return html;
      }
    },
    grid: { left: 20, right: 20, top: 30, bottom: 60, containLabel: true },
    xAxis: { type: 'category', data: data.dates, axisLabel: { rotate: 30, fontSize: 11 } },
    yAxis: { type: 'value', minInterval: 1 },
    dataZoom: [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 8 }],
    series: [{
      type: 'line', data: seriesData, smooth: true,
      areaStyle: { opacity: 0.25 }, lineStyle: { width: 2 }, itemStyle: { color: '#4fc3f7' },
      animation: true, animationDuration: 800, animationEasing: 'cubicOut',
    }],
  });
}

function renderHBar(chartId, data, valueKey, nameKey, clickType, vinKey, tooltipFn) {
  if (!charts[chartId]) return;
  const names  = data.map(d => d[nameKey]).reverse();
  const values = data.map(d => d[valueKey]).reverse();
  charts[chartId].setOption({
    tooltip: {
      trigger: 'item',
      formatter: p => {
        if (p.componentType !== 'series') return '';
        const item = data[data.length - 1 - p.dataIndex];
        if (tooltipFn) return tooltipFn(item);
        const rawLabel = item[nameKey];
        const val   = item[valueKey];
        const rawVin = vinKey ? item[vinKey] : null;
        const extra = rawVin && rawVin !== rawLabel ? `<br/>VIN：${esc(rawVin)}` : '';
        return `<b>${esc(rawLabel)}</b>${extra}<br/>数量：${val.toLocaleString()}`;
      }
    },
    grid: { left: 20, right: 60, top: 20, bottom: 20, containLabel: true },
    xAxis: { type: 'value', minInterval: 1 },
    yAxis: { type: 'category', data: names, axisLabel: { fontSize: 11, width: 140, overflow: 'truncate' } },
    series: [{
      type: 'bar', data: values,
      label: { show: true, position: 'right', fontSize: 11 },
      itemStyle: { color: p => ['#ef5350','#ff7043','#ffa726','#ffca28','#d4e157','#66bb6a','#26c6da','#42a5f5','#7e57c2','#ab47bc'][data.length - 1 - p.dataIndex] || '#42a5f5' },
      animation: true, animationDuration: 600, animationEasing: 'cubicOut',
    }],
  });
  if (clickType) {
    charts[chartId].off('click');
    // vinKey 存在时用真实 vin 跳转（显示的是 vin_id，跳转用真实 vin）
    charts[chartId].on('click', p => {
      if (p.componentType !== 'series') return;
      const item = data[data.length - 1 - p.dataIndex];
      drillToRecords(clickType, vinKey ? item[vinKey] : item[nameKey]);
    });
  }
}

function renderErrorRate(data) {
  if (!charts.chartRate) return;
  const names  = data.map(d => d.vehicle_id).reverse();
  const values = data.map(d => d.rate).reverse();
  const COLORS = ['#ff7043','#ffa726','#ffca28','#26c6da','#42a5f5','#7e57c2','#ab47bc'];
  charts.chartRate.setOption({
    tooltip: {
      trigger: 'item',
      formatter: p => {
        try {
          if (p.componentType !== 'series') return '';
          const r = data[data.length - 1 - p.dataIndex];
          if (!r) return '';
          const vid  = String(r.vehicle_id || '');
          const vin  = String(r.vin || '');
          const park = String(r.park_name || '未知');
          const ec   = Number(r.error_count) || 0;
          const km   = Number(r.km) || 0;
          const rate = Number(r.rate) || 0;
          return `<div style="font-size:12px;line-height:1.8;min-width:180px">
            <b>${esc(vid)}</b><br/>
            VIN：${esc(vin)}<br/>
            园区：${esc(park)}<br/>
            报错数量：<b>${ec.toLocaleString()}</b> 次<br/>
            行驶里程：<b>${km.toFixed(2)}</b> km<br/>
            <b style="color:#ff7043">报错率：${rate.toFixed(3)} 个/km</b><br/>
            <span style="color:#666;font-size:10px">※ 报错数量前500辆中，里程≥0.5km的报错率Top10</span>
          </div>`;
        } catch(e) { return p.name || ''; }
      }
    },
    grid: { left: 20, right: 80, top: 20, bottom: 20, containLabel: true },
    xAxis: { type: 'value', axisLabel: { formatter: v => v.toFixed(2) } },
    yAxis: { type: 'category', data: names, axisLabel: { fontSize: 10, width: 140, overflow: 'truncate' } },
    series: [{
      type: 'bar', data: values,
      label: { show: true, position: 'right', fontSize: 10, formatter: p => p.value.toFixed(3) },
      itemStyle: { color: '#ff7043' },
      animation: true, animationDuration: 600, animationEasing: 'cubicOut',
    }],
  });
  charts.chartRate.off('click');
  charts.chartRate.on('click', p => { if (p.componentType === 'series') drillToRecords('vid', data[data.length - 1 - p.dataIndex].vehicle_id); });
}


function renderBreakdown(moduleName, data) {
  if (!charts.chartBreakdown) return;
  const total = data.reduce((s, d) => s + d.value, 0);
  const ROW_H = 28;  // 每条数据固定行高，确保标签与 bar 一一对应
  const chartH = Math.max(160, data.length * ROW_H + 32);
  const chartEl = document.getElementById('chartBreakdown');
  if (chartEl) chartEl.style.height = chartH + 'px';

  charts.chartBreakdown.setOption({
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: p => `${p[0].name}: ${p[0].value.toLocaleString()} (${(p[0].value/total*100).toFixed(1)}%)` },
    grid: { left: 8, right: 90, top: 8, bottom: 8, containLabel: true },
    xAxis: { type: 'value', minInterval: 1, axisLabel: { fontSize: 10 } },
    yAxis: {
      type: 'category',
      data: data.map(d => d.name).reverse(),
      axisLabel: { fontSize: 11, width: 160, overflow: 'truncate' },
    },
    series: [{
      type: 'bar', data: data.map(d => d.value).reverse(),
      barMaxWidth: 20,
      label: { show: true, position: 'right', fontSize: 10, formatter: p => `${p.value.toLocaleString()} (${(p.value/total*100).toFixed(0)}%)` },
      itemStyle: { color: '#26c6da' },
    }],
  });
  document.getElementById('drilldownTitle').textContent = `「${moduleName}」子模块 (共${total.toLocaleString()}次)`;
  requestAnimationFrame(() => { if (charts.chartBreakdown) charts.chartBreakdown.resize(); });
}

async function showDrilldownFloat(moduleName, mouseEvent) {
  if (window._hideTimer) { clearTimeout(window._hideTimer); window._hideTimer = null; }

  const panel = document.getElementById('drilldownPanel');
  const W = 480;
  const x = mouseEvent.clientX + 16;
  const y = mouseEvent.clientY + 10;
  const left = Math.min(x, window.innerWidth - W - 8);
  const top  = Math.min(y, window.innerHeight - 60);
  Object.assign(panel.style, {
    position: 'fixed',
    left: left + 'px',
    top:  top  + 'px',
    display: 'block',
    margin: '0',
    width: W + 'px',
    zIndex: '9998',
  });

  document.getElementById('drilldownTitle').textContent = `「${moduleName}」子模块`;
  if (drilldownCache[moduleName]) {
    requestAnimationFrame(() => renderBreakdown(moduleName, drilldownCache[moduleName]));
    return;
  }
  if (drilldownTimer) clearTimeout(drilldownTimer);
  drilldownTimer = setTimeout(async () => {
    const { start, end, park, supplier, vin, module } = getFilters();
    const pvParams = getIndexPvParams();
    try {
      const data = await api.breakdown(moduleName, start, end, park, supplier, vin, pvParams);
      drilldownCache[moduleName] = data;
      renderBreakdown(moduleName, data);
    } catch(e) {}
  }, 200);
}

function hideDrilldownFloat() {
  // 延迟关闭，给鼠标移入浮窗的时间
  window._hideTimer = setTimeout(() => {
    document.getElementById('drilldownPanel').style.display = 'none';
    if (drilldownTimer) { clearTimeout(drilldownTimer); drilldownTimer = null; }
    window._hideTimer = null;
  }, 120);
}

// ── 进入明细查询（携带当前所有筛选含部件版本）──
function goToQuery() {
  const f = getFilters();
  const p = new URLSearchParams();
  if (f.start)    p.set('start',    f.start);
  if (f.end)      p.set('end',      f.end);
  if (f.park)     p.set('park',     f.park);
  if (f.supplier) p.set('supplier', f.supplier);
  if (f.module)   p.set('module',   f.module);
  if (f.version)  p.set('version',  f.version);
  if (f.vin)      p.set('vin',      f.vin);
  INDEX_PV_PARTS.forEach(pp => {
    const vals = indexPvMs[pp.key] ? MultiSelect.getValues(indexPvMs[pp.key]) : null;
    if (vals && vals.length > 0) p.set(`${pp.key}_ver`, vals.join(','));
  });
  location.href = '/query?' + p.toString();
}

// ── 点击联动：跳转到独立查询页 ──
function drillToRecords(type, value) {
  const f = getFilters();
  const p = new URLSearchParams();
  if (f.start)    p.set('start',    f.start.slice(0, 16));
  if (f.end)      p.set('end',      f.end.slice(0, 16));
  if (f.park)     p.set('park',     f.park);
  if (f.supplier) p.set('supplier', f.supplier);
  if (f.module)   p.set('module',   f.module);
  if (f.version)  p.set('version',  f.version);
  if (f.vin)      p.set('vin',      f.vin);
  // 传当前部件版本筛选
  INDEX_PV_PARTS.forEach(pp => {
    const vals = indexPvMs[pp.key] ? MultiSelect.getValues(indexPvMs[pp.key]) : null;
    if (vals && vals.length > 0) p.set(`${pp.key}_ver`, vals.join(','));
  });
  if (type === 'vin')    p.set('raw_vin', value);  // 真实VIN精确匹配（报错率图表用）
  if (type === 'vid')    p.set('vin',     value);  // VIN_ID模糊匹配（车辆Top10用）
  if (type === 'code')   p.set('code',   value);
  if (type === 'name')   p.set('name',   value);
  if (type === 'park')   p.set('park',   value);
  if (type === 'module') p.set('module', value);
  p.set('auto', '1');
  location.href = '/query?' + p.toString();
}

// ── esc 工具（下钻面板仍用到） ──
function esc(s) {
  if (s === null || s === undefined) return '';
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

// ── 统计图表加载 ──
async function loadAll() {
  if (_loadAllInFlight) return;
  _loadAllInFlight = true;
  drilldownCache = {};
  _selectedModule = null;
  setTrendTitle('报错趋势');
  const { start, end, gran, park, supplier, vin, module, version } = getFilters();
  const pvParams = getIndexPvParams();
  updateIndexPvBtn();

  const isRefresh = _hasData;

  if (!isRefresh) {
    showLoading(['chartTypes','chartTrend','chartVehicles','chartCodes','chartParks','chartRate']);
  } else {
    setStatus('正在后台刷新数据...', '');
  }

  function _showError(chartId) {
    hideLoading([chartId]);
    // 重建实例（_fire 的 catch 发生时实例已被 dispose）
    const el = document.getElementById(chartId);
    if (!el) return;
    if (charts[chartId]) { try { charts[chartId].dispose(); } catch(e) {} }
    charts[chartId] = echarts.init(el, getEchartsTheme());
    charts[chartId].setOption({
      graphic: [{ type: 'text', left: 'center', top: 'middle',
        style: { text: '加载失败，点击重试', fill: '#ef5350', fontSize: 12, cursor: 'pointer' } }]
    });
    charts[chartId].off('click');
    charts[chartId].on('click', () => loadAll());
  }

  const vehicleTooltip = r => {
    const kmStr = r.km != null ? r.km.toLocaleString() + ' km' : '暂无数据';
    return `<div style="font-size:12px;line-height:1.9;min-width:180px">
      <b>${esc(r.vehicle_id)}</b><br/>
      VIN：${esc(r.vin)}<br/>
      园区：${esc(r.park_name || '未知')}<br/>
      报错数量：${r.count.toLocaleString()} 次<br/>
      行驶里程：${kmStr}
    </div>`;
  };

  let doneCount = 0, failCount = 0;

  // 7个请求全部并发，每个就绪立即渲染——总时间 = max(最慢那个)
  function _fire(fetchFn, renderFn, chartId) {
    fetchFn().then(data => {
      if (!isRefresh && chartId) hideLoading([chartId]);
      // 重建实例：dispose 后重新 init，确保 setOption 触发入场动画（ECharts 入场动画只在新实例第一次渲染时播放）
      if (chartId) {
        const el = document.getElementById(chartId);
        if (el) {
          if (charts[chartId]) { try { charts[chartId].dispose(); } catch(e) {} }
          charts[chartId] = echarts.init(el, getEchartsTheme());
          _attachRO(chartId);  // _fire 绕过 IO 重建实例时也要挂 RO（F-1）
        }
      }
      renderFn(data);
      // 动画播放期间不 resize，等动画结束后再矫正尺寸（动画时长最长 800ms）
      setTimeout(() => {
        if (charts[chartId]) { try { charts[chartId].resize(); } catch(e) {} }
      }, 900);
    }).catch(e => {
      failCount++;
      if (e.message?.includes('401')) { location.href = '/login'; return; }
      if (!isRefresh) _showError(chartId);
    }).finally(() => {
      doneCount++;
      if (doneCount === 7) _onAllDone();
    });
  }

  function _onAllDone() {
    if (failCount < 7) _hasData = true;
    setTimeout(() => {
      Object.values(charts).forEach(c => { try { c.resize(); } catch(e) {} });
    }, 950);
    if (failCount === 0) {
      setStatus(`最后更新: ${new Date().toLocaleTimeString('zh-CN')}`, 'ok');
    } else if (isRefresh) {
      setStatus(`后台刷新完成（${failCount} 项失败，保留旧数据）`, 'error');
    } else if (failCount === 7) {
      setStatus('全部图表加载失败，请确认网络或数据库连接', 'error');
    } else {
      setStatus(`${failCount} 个图表加载失败，其余已显示`, 'error');
    }
    if (!isRefresh) hideLoading(['chartTypes','chartTrend','chartVehicles','chartCodes','chartParks','chartRate']);
    _loadAllInFlight = false;
    // 主题切换在 loadAll 期间被暂缓的，现在 loadAll 完成了，重建图表
    if (_pendingThemeReload) {
      const p = _pendingThemeReload;
      _pendingThemeReload = null;
      applyTheme(p.theme, p.reload);
    }
  }

  // 热力图独立加载，不计入 doneCount，失败不影响其他图表
  loadHeatmap();

  // avg-error-rate 独立加载，不进 doneCount，失败显示 —
  api.avgErrorRate(start, end, park, supplier, vin, module, version, pvParams)
    .then(d => {
      const el = document.getElementById('sumRate');
      if (el) el.textContent = (d && d.rate != null) ? Number(d.rate).toFixed(4) : '—';
      _fillHint('hintRate', d && d.rate, d && d.prev_rate);
    })
    .catch(() => {
      const el = document.getElementById('sumRate');
      if (el) el.textContent = '—';
      const hintEl = document.getElementById('hintRate');
      if (hintEl) hintEl.innerHTML = '';
    });

  try {
    // summary 没有对应图表，单独处理
    api.summary(start, end, park, supplier, vin, module, version, pvParams)
      .then(renderSummary)
      .catch(e => { failCount++; if (e.message?.includes('401')) location.href = '/login'; })
      .finally(() => { doneCount++; if (doneCount === 7) _onAllDone(); });

    _fire(() => api.errorTypes(start, end, park, supplier, vin, module, version, pvParams),
          renderErrorTypes, 'chartTypes');
    _fire(() => api.trend(start, end, gran, park, supplier, vin, module, version, pvParams),
          renderTrend, 'chartTrend');
    // renderHBar 参数：(chartId, data, valueKey, nameKey, clickType, vinKey, tooltipFn)
    // clickType: 'vid'=vin_id模糊搜索  'vin'=真实vin精确  'name'=故障名称  'park'=园区  'module'=模块
    // vinKey: 有值时用 item[vinKey] 作为跳转值，null 时用 item[nameKey]
    _fire(() => api.topVehicles(start, end, 10, park, supplier, vin, module, { ...pvParams, version: version || undefined }),
          v => renderHBar('chartVehicles', v, 'count', 'vehicle_id', 'vid', 'vehicle_id', vehicleTooltip),
          'chartVehicles');
    _fire(() => api.topCodes(start, end, 10, park, supplier, vin, module, { ...pvParams, version: version || undefined }),
          c => renderHBar('chartCodes', c, 'value', 'name', 'name', null),
          'chartCodes');
    _fire(() => api.byPark(start, end, 15, supplier, vin, module, pvParams),
          b => renderHBar('chartParks', b, 'value', 'name', 'park', null),
          'chartParks');
    _fire(() => api.errorRate(start, end, 10, park, supplier, vin, module, version, pvParams),
          renderErrorRate, 'chartRate');

  } catch(e) {
    // 兜底：_fire 内部已处理各自异常，这里只捕获意外
    hideLoading();
    _loadAllInFlight = false;
  }
}

async function loadParksAndVersions() {
  // 各筛选项独立重试，互不影响（使用 api.js 共享的 fetchWithRetry）
  fetchWithRetry(() => api.parks()).then(parks => {
    if (parks) MultiSelect.setOptions(msPark, parks);
  });
  fetchWithRetry(() => api.suppliers()).then(suppliers => {
    if (suppliers) MultiSelect.setOptions(msSupplier, suppliers);
  });
  fetchWithRetry(() => api.versions()).then(vers => {
    if (!vers) return;
    const labels = Array.isArray(vers) && typeof vers[0] === 'object' ? vers.map(v => v.version) : vers;
    MultiSelect.setOptions(msVersion, labels);
  });
  fetchWithRetry(() => api.partVersions()).then(pvData => {
    if (!pvData) return;
    INDEX_PV_PARTS.forEach(p => {
      if (pvData[p.key] && indexPvMs[p.key]) MultiSelect.setOptions(indexPvMs[p.key], pvData[p.key]);
    });
  });
}

function startAutoRefresh() {
  stopAutoRefresh();
  const btn = document.getElementById('btnRefresh');
  if (btn) { btn.textContent = '停止刷新'; btn.className = 'btn btn-stop'; btn.onclick = stopAutoRefresh; }
  setStatus('自动刷新已开启', 'ok');
  refreshTimer = setInterval(loadAll, REFRESH_INTERVAL);
}

function stopAutoRefresh() {
  if (refreshTimer) { clearInterval(refreshTimer); refreshTimer = null; }
  const btn = document.getElementById('btnRefresh');
  if (btn) { btn.textContent = '自动刷新'; btn.className = 'btn btn-success'; btn.onclick = startAutoRefresh; }
}

document.addEventListener('DOMContentLoaded', () => {
  setDateRange(2);
  document.querySelectorAll('input[type="date"]').forEach(el => el.max = today());

  msPark     = document.getElementById('msFilterPark');
  msSupplier = document.getElementById('msFilterSupplier');
  msModule   = document.getElementById('msFilterModule');
  msVersion  = document.getElementById('msFilterVersion');

  MultiSelect.init(msPark, []);
  MultiSelect.init(msSupplier, []);
  MultiSelect.init(msModule, ['CAN-Aurix','CAN-MCU','CAN-EHB','CAN-EPB','CAN-PCM','CAN-EPS','CAN-BCU']);
  MultiSelect.init(msVersion, []);

  // 主页园区：输入关键字时触发服务端搜索（园区数量多，需服务端分页过滤）
  MultiSelect.setSearchCallback(msPark, async (q) => {
    try { return await api.parksSearch(q); } catch(e) { return []; }
  });

  // 主题必须在 initCharts 之前应用，确保 ECharts 实例用正确主题初始化，
  // 且不会在 loadAll() 进行中途被 dispose/重建（否则动画丢失）
  const savedTheme = localStorage.getItem('theme') || 'dark';
  applyTheme(savedTheme, false);
  document.getElementById('themeSwitch').addEventListener('click', () => {
    const current = document.body.getAttribute('data-theme') || 'dark';
    applyTheme(current === 'dark' ? 'light' : 'dark', true);
  });

  initCharts();
  initIndexPvWidget();
  loadParksAndVersions();
  // F-V-02: 不在此处立即调 loadAll()，改为由 index.html 的 /auth/me 成功回调触发。
  // 原因：must_change_password 用户进主页时，/auth/me 异步返回前 loadAll() 已发 7 个 /api/stats/* 请求，
  //   全被中间件 403 拦截，前端显示 7 个"加载失败"——UX 差。
  // 现流程：/auth/me 成功 + must_change_password=false → 调 loadAll()；
  //         /auth/me 成功 + must_change_password=true  → 弹改密窗，不调 loadAll()；
  //         /auth/me 401/403 或网络异常 → 跳 /login，不调 loadAll()。
  // 兜底：若 /auth/me 因网络异常迟迟不返回，用户至多看到空图表框架（initCharts 已建空实例），不会报错。

  document.getElementById('btnQuery').onclick = () => loadAll();
  document.getElementById('btnRefresh').onclick = startAutoRefresh;

  document.getElementById('presetGroup').addEventListener('click', e => {
    const btn = e.target.closest('.preset-btn');
    if (!btn) return;
    document.querySelectorAll('.preset-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    setDateRange(parseInt(btn.dataset.days, 10));
    document.getElementById('startTime').value = '00:00';
    document.getElementById('endTime').value = '23:59';
    loadAll();
  });

  document.getElementById('filterVin').addEventListener('keydown', e => { if (e.key === 'Enter') loadAll(); });
  document.getElementById('startDate').addEventListener('change', () => { document.querySelectorAll('.preset-btn').forEach(b => b.classList.remove('active')); });
  document.getElementById('endDate').addEventListener('change', () => { document.querySelectorAll('.preset-btn').forEach(b => b.classList.remove('active')); });
});

function applyTheme(theme, reload) {
  // 如果 loadAll 在进行中，暂缓 dispose 图表（否则会与 loadAll 抢占，导致空实例不 setOption）
  // 仅更新 CSS 主题属性，等 _onAllDone 触发后再重建图表
  if (_loadAllInFlight) {
    _pendingThemeReload = { theme, reload };
    document.documentElement.setAttribute('data-theme', theme);
    document.body.setAttribute('data-theme', theme);
    localStorage.setItem('theme', theme);
    const btn = document.getElementById('themeSwitch');
    if (btn) btn.textContent = theme === 'dark' ? '🌙' : '☀️';
    return;
  }
  document.documentElement.setAttribute('data-theme', theme);
  localStorage.setItem('theme', theme);
  document.getElementById('themeSwitch').textContent = theme === 'dark' ? '🌙' : '☀️';
  const echartsTheme = theme === 'light' ? '' : 'dark';
  const ids = ['chartTypes','chartTrend','chartVehicles','chartCodes','chartParks','chartRate','chartBreakdown'];
  ids.forEach(id => {
    const el = document.getElementById(id);
    if (el) {
      const box = el.closest('.chart-box');
      if (box) box.classList.remove('loading');  // 清除残留 loading
      if (charts[id]) {
        // 已 init：走原 dispose+init 流程
        charts[id].dispose();
        charts[id] = echarts.init(el, echartsTheme);
      }
      // 未 init（懒加载尚未触发）：跳过，让 IntersectionObserver 回调在下次进入视口时用新主题 init
    }
  });
  // 热力图随主题切换重建（同时清理 RO/resize 监听，避免累积）
  if (heatmapRO) { heatmapRO.disconnect(); heatmapRO = null; }
  if (heatmapResizeHandler) { window.removeEventListener('resize', heatmapResizeHandler); heatmapResizeHandler = null; }
  if (heatmapChart) { heatmapChart.dispose(); heatmapChart = null; }
  if (reload) loadAll();
}

/* ════════════════════════════════════════════════════════
   批 8 阶段 B+C：左侧筛选栏折叠 / 展开
   ════════════════════════════════════════════════════════ */
function toggleFilterPanel() {
  const grid = document.getElementById('mainGrid');
  const btn = document.getElementById('filterToggle');
  if (!grid || !btn) return;
  grid.classList.toggle('collapsed');
  const collapsed = grid.classList.contains('collapsed');
  btn.textContent = collapsed ? '❯' : '❮';
  btn.title = collapsed ? '展开筛选栏' : '收起筛选栏';
  // 折叠动画结束后触发 ECharts resize
  setTimeout(() => { _resizeAllCharts(); }, 300);
}
window.toggleFilterPanel = toggleFilterPanel;  // 暴露给 HTML onclick
