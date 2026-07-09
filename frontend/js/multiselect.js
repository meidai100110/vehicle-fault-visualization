const MultiSelect = (() => {
  const instances = new Map();
  let _scrollListenerRegistered = false;  // window scroll 监听只注册一次（避免每个实例重复注册）

  function _sorted(options) {
    if (!Array.isArray(options) || !options.length) return [];
    return [...options].sort((a, b) => a.localeCompare(b, 'zh-CN'));
  }

  function _renderList(list, options, selected, query) {
    const q = query.trim().toLowerCase();
    const filtered = q ? options.filter(o => o.toLowerCase().includes(q)) : options;
    if (!filtered.length) {
      list.innerHTML = '<div class="ms-empty">无匹配项</div>';
    } else {
      list.innerHTML = filtered.map(opt => {
        const e = opt.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
        return `<label class="ms-option"><input type="checkbox" value="${e}" ${selected.has(opt) ? 'checked' : ''}><span>${e}</span></label>`;
      }).join('');
    }
  }

  function _summary(selected) {
    if (selected.size === 0) return '';
    const arr = [...selected];
    return arr.length <= 2 ? arr.join(', ') : `${arr.slice(0, 2).join(', ')} +${arr.length - 2}`;
  }

  function _restoreInput(input, selected, placeholder) {
    const s = _summary(selected);
    input.value = s;
    input.placeholder = placeholder;
    input.classList.toggle('ms-has-value', selected.size > 0);
  }

  function init(el, options) {
    const placeholder = el.dataset.placeholder || '全部';
    const sorted = _sorted(options);
    const state = { options: sorted, selected: new Set(), open: false, query: '' };
    instances.set(el, state);

    el.innerHTML = `
      <div class="ms-control">
        <input class="ms-input" type="text" placeholder="${placeholder}" autocomplete="off" spellcheck="false">
        <span class="ms-arrow">▾</span>
      </div>
      <div class="ms-dropdown">
        <div class="ms-list"></div>
      </div>
    `;

    const input  = el.querySelector('.ms-input');
    const arrow  = el.querySelector('.ms-arrow');
    const dropdown = el.querySelector('.ms-dropdown');
    const list   = el.querySelector('.ms-list');

    // 页面滚动时关闭所有打开的下拉（capture: true 让嵌套滚动容器也触发；只注册一次）
    if (!_scrollListenerRegistered) {
      window.addEventListener('scroll', (e) => {
        // 跳过 ms-list 内部滚动（避免操作下拉滚动条时立即关闭）
        if (e.target && e.target.classList && e.target.classList.contains('ms-list')) return;
        closeAll();
      }, true);
      _scrollListenerRegistered = true;
    }
    // list 内部滚动 stopPropagation（保险：scroll 默认不冒泡，但显式中止避免误触发）
    list.addEventListener('scroll', e => e.stopPropagation());

    function openDropdown() {
      if (state.open) return;
      closeAll();
      state.open = true;
      el.classList.add('ms-open');
      arrow.classList.add('ms-arrow-up');

      const r  = input.getBoundingClientRect();
      const elR = el.getBoundingClientRect();
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const W  = Math.max(elR.width, 180);
      let left = elR.left;
      if (left + W > vw - 8) left = vw - W - 8;
      if (left < 8) left = 8;
      const spaceBelow = vh - r.bottom - 8;
      const maxH = Math.min(240, Math.max(100, spaceBelow));

      Object.assign(dropdown.style, {
        position:  'fixed',
        top:       (r.bottom + 2) + 'px',
        left:      left + 'px',
        width:     W + 'px',
        right:     'auto',
        maxHeight: maxH + 'px',
        overflow:  'hidden',
        display:   'block',
        zIndex:    '9999',
      });
      list.style.maxHeight  = maxH + 'px';
      list.style.overflowY  = 'auto';
      _renderList(list, state.options, state.selected, state.query);
    }

    function closeDropdown() {
      if (!state.open) return;
      state.open = false;
      el.classList.remove('ms-open');
      arrow.classList.remove('ms-arrow-up');
      dropdown.removeAttribute('style');
      list.style.maxHeight = '';
      list.style.overflowY = '';
      state.query = '';
      _restoreInput(input, state.selected, placeholder);
    }

    // 点击输入框：清空显示，开始输入搜索
    input.addEventListener('focus', () => {
      state.query = '';
      input.value = '';
      input.placeholder = '输入关键字搜索...';
      openDropdown();
    });

    // 实时过滤（服务端搜索实例由 setSearchCallback 接管，此处跳过避免双重渲染）
    input.addEventListener('input', () => {
      if (state.serverSearch) return;
      state.query = input.value;
      _renderList(list, state.options, state.selected, state.query);
      if (!state.open) openDropdown();
    });

    input.addEventListener('click', e => e.stopPropagation());

    input.addEventListener('keydown', e => {
      if (e.key === 'Escape') { closeDropdown(); input.blur(); }
    });

    // 点击箭头：切换下拉（展开翻查）
    arrow.addEventListener('click', e => {
      e.stopPropagation();
      if (state.open) {
        closeDropdown();
        input.blur();
      } else {
        state.query = '';
        input.value = '';
        input.placeholder = '输入关键字搜索...';
        openDropdown();
        input.focus();
      }
    });

    // 勾选项
    list.addEventListener('change', e => {
      if (e.target.type !== 'checkbox') return;
      const val = e.target.value;
      if (e.target.checked) state.selected.add(val);
      else state.selected.delete(val);
    });
    list.addEventListener('click', e => e.stopPropagation());

    _renderList(list, sorted, state.selected, '');
  }

  function closeAll() {
    instances.forEach((state, el) => {
      if (!state.open) return;
      state.open = false;
      el.classList.remove('ms-open');
      const arrow = el.querySelector('.ms-arrow');
      if (arrow) arrow.classList.remove('ms-arrow-up');
      const d = el.querySelector('.ms-dropdown');
      if (d) d.removeAttribute('style');
      const l = el.querySelector('.ms-list');
      if (l) { l.style.maxHeight = ''; l.style.overflowY = ''; }
      state.query = '';
      const input = el.querySelector('.ms-input');
      const placeholder = el.dataset.placeholder || '全部';
      if (input) _restoreInput(input, state.selected, placeholder);
    });
  }

  function getValues(el) {
    const state = instances.get(el);
    if (!state || state.selected.size === 0) return null;
    return [...state.selected];
  }

  function setOptions(el, options) {
    const sorted = _sorted(options);
    // 空结果不覆盖已有选项，避免网络抖动把已加载的列表清空
    const state = instances.get(el);
    if (!state) return sorted.length ? init(el, sorted) : undefined;
    if (!sorted.length) return;
    state.options = sorted;
    state.selected.clear();
    state.query = '';
    const input = el.querySelector('.ms-input');
    const placeholder = el.dataset.placeholder || '全部';
    if (input) _restoreInput(input, state.selected, placeholder);
    const list = el.querySelector('.ms-list');
    if (list) _renderList(list, sorted, state.selected, '');
  }

  function setSelected(el, values) {
    const state = instances.get(el);
    if (!state) return;
    state.selected = new Set(values.filter(v => state.options.includes(v)));
    const list = el.querySelector('.ms-list');
    if (list) _renderList(list, state.options, state.selected, state.query || '');
    const input = el.querySelector('.ms-input');
    const placeholder = el.dataset.placeholder || '全部';
    if (input) _restoreInput(input, state.selected, placeholder);
  }

  function getOptions(el) {
    const state = instances.get(el);
    return state ? [...state.options] : [];
  }

  function clearSelected(el) {
    const state = instances.get(el);
    if (!state) return;
    state.selected.clear();
    state.query = '';
    const input = el.querySelector('.ms-input');
    const placeholder = el.dataset.placeholder || '全部';
    if (input) _restoreInput(input, state.selected, placeholder);
    const list = el.querySelector('.ms-list');
    if (list) _renderList(list, state.options, state.selected, '');
  }

  const searchCallbacks = new Map();  // el → async fn(query) => string[]

  function setSearchCallback(el, fn) {
    searchCallbacks.set(el, fn);
    const state = instances.get(el);
    if (!state) return;
    const list  = el.querySelector('.ms-list');
    const input = el.querySelector('.ms-input');
    if (!input || !list) return;
    // 标记此实例启用服务端搜索，openDropdown/_renderList 中的本地过滤
    // 在有查询词时由下方的 input 事件统一接管，避免双重渲染
    state.serverSearch = true;
    let _debounce = null;
    input.addEventListener('input', () => {
      const q = input.value.trim();
      if (!q) {
        // 清空时恢复初始列表
        _renderList(list, state.options, state.selected, '');
        return;
      }
      clearTimeout(_debounce);
      _debounce = setTimeout(async () => {
        try {
          const results = await fn(q);
          // L-2: 服务端搜索场景只保留"本次搜索结果 + 已选值"，避免历史搜索结果累积
          // 导致 state.options 无限增长（多次搜索后内存慢泄漏）。
          // 已选值需保留，否则已选项会从下拉列表消失（用户看不到自己选了啥）。
          if (state.serverSearch) {
            const preserved = [...state.selected].filter(v => v);
            state.options = [...new Set([...preserved, ...results])].sort((a, b) => a.localeCompare(b, 'zh-CN'));
          } else {
            state.options = [...new Set([...state.options, ...results])].sort((a, b) => a.localeCompare(b, 'zh-CN'));
          }
          _renderList(list, state.options, state.selected, q);
        } catch(e) {}
      }, 400);
    });
  }

  document.addEventListener('click', closeAll);
  return { init, getValues, setOptions, setSelected, getOptions, clearSelected, setSearchCallback };
})();
