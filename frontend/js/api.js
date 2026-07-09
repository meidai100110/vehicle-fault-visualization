const API_BASE = '';
const API_TIMEOUT_MS  = 60000;  // 单次请求超时 60 秒（慢查询 + 连接池等待都在这以内）
const API_MAX_RETRY   = 1;      // 失败后最多重试 1 次（共尝试 2 次，避免慢查询叠加）
const API_RETRY_DELAY = 2000;   // 重试间隔 2 秒，给连接池恢复时间

// 通用重试包装：最多重试 maxRetry 次，间隔递增
// 供 charts.js 和 query.html 共用，不再各自重复实现
async function fetchWithRetry(fn, maxRetry = 3) {
  for (let i = 0; i < maxRetry; i++) {
    try {
      const result = await fn();
      if (result !== null && result !== undefined) return result;
    } catch(e) {}
    if (i < maxRetry - 1) await new Promise(r => setTimeout(r, 800 * (i + 1)));
  }
  return null;
}

async function apiFetch(path, params = {}, _retry = 0) {
  const qs = new URLSearchParams(
    Object.fromEntries(Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== ''))
  ).toString();
  const url = `${API_BASE}${path}${qs ? '?' + qs : ''}`;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), API_TIMEOUT_MS);

  try {
    const res = await fetch(url, { credentials: 'include', signal: controller.signal });
    clearTimeout(timer);

    if (res.status === 401) { location.href = '/login'; throw new Error('未登录'); }

    // 5xx 或网络层错误才重试，4xx 不重试（参数问题重试无意义）
    if (res.status >= 500) {
      throw new Error(`HTTP ${res.status}`);
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);

    const json = await res.json();
    if (json.code !== 0) throw new Error(json.msg || '接口错误');
    return json.data;

  } catch (e) {
    clearTimeout(timer);
    const isTimeout  = e.name === 'AbortError';
    const msg = (e.message || '').toLowerCase();
    const isRetryable = isTimeout || msg.includes('http 5') ||
      msg.includes('failed to fetch') || msg.includes('networkerror') ||
      msg.includes('network error');

    if (isRetryable && _retry < API_MAX_RETRY) {
      await new Promise(r => setTimeout(r, API_RETRY_DELAY * Math.pow(2, _retry)));
      return apiFetch(path, params, _retry + 1);
    }
    throw e;
  }
}

const api = {
  health:         ()                                                    => apiFetch('/api/health'),
  summary:        (start, end, park, supplier, vin, module, ver, extra)        => apiFetch('/api/stats/summary',       { start, end, park, supplier, vin, module, version: ver, ...extra }),
  errorTypes:     (start, end, park, supplier, vin, module, ver, extra)        => apiFetch('/api/stats/error-types',   { start, end, park, supplier, vin, module, version: ver, ...extra }),
  trend:          (start, end, gran, park, supplier, vin, module, ver, extra)  => apiFetch('/api/stats/trend',         { start, end, granularity: gran, park, supplier, vin, module, version: ver, ...extra }),
  topVehicles:    (start, end, limit, park, supplier, vin, module, extra)      => apiFetch('/api/stats/top-vehicles',  { start, end, limit, park, supplier, vin, module, ...extra }),
  topCodes:       (start, end, limit, park, supplier, vin, module, extra)      => apiFetch('/api/stats/top-codes',     { start, end, limit, park, supplier, vin, module, ...extra }),
  byPark:         (start, end, limit, supplier, vin, module, extra)            => apiFetch('/api/stats/by-park',       { start, end, limit, supplier, vin, module, ...extra }),
  breakdown:      (mod, start, end, park, supplier, vin, extra)                => apiFetch('/api/stats/breakdown',     { module: mod, start, end, park, supplier, vin, ...extra }),
  errorRate:      (start, end, limit, park, supplier, vin, module, ver, extra) => apiFetch('/api/stats/error-rate',    { start, end, limit, park, supplier, vin, module, version: ver, ...extra }),
  avgErrorRate:   (start, end, park, supplier, vin, module, ver, extra) => apiFetch('/api/stats/avg-error-rate', { start, end, park, supplier, vin, module, version: ver, ...extra }),
  records:        (opts)                                                => apiFetch('/api/records', opts),
  changePassword: async (old_password, new_password, confirm_password) => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), API_TIMEOUT_MS);
    try {
      const res = await fetch('/auth/change-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        signal: controller.signal,
        body: JSON.stringify({ old_password, new_password, confirm_password }),
      });
      // 会话过期：改密弹窗会显示"修改失败"，但实际应跳登录页
      if (res.status === 401) {
        location.href = '/login';
        return { code: 401, msg: '登录已过期，正在跳转...' };
      }
      return res.json();
    } finally {
      clearTimeout(timer);
    }
  },
  parks:          ()  => apiFetch('/api/filter/parks'),
  parksSearch:    (q) => apiFetch('/api/filter/parks/search', { q }),
  versions:       ()  => apiFetch('/api/filter/versions'),
  suppliers:      ()  => apiFetch('/api/filter/suppliers'),
  partVersions:   ()  => apiFetch('/api/filter/part-versions'),
  heatmap:        (start, end, park, supplier, vin, module, ver, extra) =>
    apiFetch('/api/stats/heatmap', { start, end, park, supplier, vin, module, version: ver, ...extra }),
  vehicleVersions: (vin, start, end) =>
    apiFetch('/api/stats/vehicle-versions', { vin, start, end }),
  vehicleProfile: (vin_id) =>
    apiFetch('/api/stats/vehicle-profile', { vin_id }),
};
