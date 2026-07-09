// 修改密码弹窗（index.html 和 query.html 共用）
// 依赖：api.js 已加载，style.css 已加载

(function () {
  // ── 注入弹窗 HTML ──
  const modalHtml = `
<div id="cpwdModal" style="
  display:none;position:fixed;inset:0;background:rgba(0,0,0,0.65);
  z-index:10000;align-items:center;justify-content:center;">
  <div style="
    background:var(--bg-card);border:1px solid var(--border);border-radius:10px;
    padding:28px 32px;width:360px;box-shadow:0 8px 32px rgba(0,0,0,0.5);">
    <div style="font-size:16px;font-weight:bold;color:var(--accent);margin-bottom:6px" id="cpwdTitle">修改密码</div>
    <div style="font-size:12px;color:var(--text-muted);margin-bottom:20px" id="cpwdSubtitle"></div>
    <div id="cpwdOldGroup" style="margin-bottom:14px">
      <label style="display:block;font-size:12px;color:var(--text-secondary);margin-bottom:5px">旧密码</label>
      <input id="cpwdOld" type="password" autocomplete="current-password"
        style="width:100%;padding:8px 10px;background:var(--bg-input);border:1px solid var(--border-input);
               border-radius:4px;color:var(--text-primary);font-size:13px;font-family:inherit;outline:none">
    </div>
    <div style="margin-bottom:14px">
      <label style="display:block;font-size:12px;color:var(--text-secondary);margin-bottom:5px">新密码</label>
      <input id="cpwdNew" type="password" autocomplete="new-password"
        style="width:100%;padding:8px 10px;background:var(--bg-input);border:1px solid var(--border-input);
               border-radius:4px;color:var(--text-primary);font-size:13px;font-family:inherit;outline:none">
    </div>
    <div style="margin-bottom:18px">
      <label style="display:block;font-size:12px;color:var(--text-secondary);margin-bottom:5px">确认新密码</label>
      <input id="cpwdConfirm" type="password" autocomplete="new-password"
        style="width:100%;padding:8px 10px;background:var(--bg-input);border:1px solid var(--border-input);
               border-radius:4px;color:var(--text-primary);font-size:13px;font-family:inherit;outline:none">
    </div>
    <div id="cpwdMsg" style="font-size:12px;color:#ef5350;min-height:18px;margin-bottom:14px"></div>
    <div style="display:flex;gap:10px;justify-content:flex-end">
      <button id="cpwdCancel" style="
        padding:7px 18px;border:1px solid var(--border-input);border-radius:4px;
        background:var(--bg-input);color:var(--text-secondary);font-size:13px;
        cursor:pointer;font-family:inherit">取消</button>
      <button id="cpwdSubmit" style="
        padding:7px 18px;border:none;border-radius:4px;
        background:var(--btn-primary);color:#fff;font-size:13px;
        cursor:pointer;font-family:inherit">确认修改</button>
    </div>
  </div>
</div>`;

  document.body.insertAdjacentHTML('beforeend', modalHtml);

  const modal    = document.getElementById('cpwdModal');
  const title    = document.getElementById('cpwdTitle');
  const subtitle = document.getElementById('cpwdSubtitle');
  const oldGroup = document.getElementById('cpwdOldGroup');
  const oldInput = document.getElementById('cpwdOld');
  const newInput = document.getElementById('cpwdNew');
  const cfmInput = document.getElementById('cpwdConfirm');
  const msgEl    = document.getElementById('cpwdMsg');
  const submitBtn= document.getElementById('cpwdSubmit');
  const cancelBtn= document.getElementById('cpwdCancel');

  let _isForced = false;   // 是否强制修改（首次登录）

  function _open(forced) {
    _isForced = !!forced;
    oldInput.value = '';
    newInput.value = '';
    cfmInput.value = '';
    msgEl.textContent = '';
    if (forced) {
      title.textContent = '首次登录，请修改密码';
      subtitle.textContent = '为保障账号安全，请立即设置你的专属密码（至少 6 位）';
      subtitle.style.color = '#ffa726';
      oldGroup.style.display = 'none';   // 首次不需要输旧密码
      cancelBtn.style.display = 'none';
    } else {
      title.textContent = '修改密码';
      subtitle.textContent = '';
      oldGroup.style.display = '';
      cancelBtn.style.display = '';
    }
    modal.style.display = 'flex';
    // 首次登录聚焦新密码，否则聚焦旧密码
    setTimeout(() => (forced ? newInput : oldInput).focus(), 50);
  }

  function _close() {
    if (_isForced) return;  // 强制修改时不允许关闭
    modal.style.display = 'none';
  }

  async function _submit() {
    msgEl.textContent = '';
    const oldPwd = _isForced ? '' : oldInput.value;
    const newPwd = newInput.value;
    const cfmPwd = cfmInput.value;
    if (!newPwd) { msgEl.textContent = '请输入新密码'; return; }
    if (newPwd.length < 6) { msgEl.textContent = '新密码至少 6 位'; return; }
    if (newPwd !== cfmPwd) { msgEl.textContent = '两次输入的新密码不一致'; return; }
    if (!_isForced && !oldPwd) { msgEl.textContent = '请输入旧密码'; return; }

    submitBtn.disabled = true;
    submitBtn.textContent = '提交中...';
    try {
      const res = await api.changePassword(oldPwd, newPwd, cfmPwd);
      if (res.code === 0) {
        // 更新本地存储的用户信息，清除强制修改标志
        const u = JSON.parse(localStorage.getItem('user') || '{}');
        u.must_change_password = false;
        localStorage.setItem('user', JSON.stringify(u));
        modal.style.display = 'none';
        // 先提示再 reload，让用户看到成功消息（后端已清空 session，必须重新登录）
        _showToast('密码修改成功，即将跳转登录...');
        setTimeout(() => location.reload(), 1500);
      } else {
        msgEl.textContent = res.msg || '修改失败，请重试';
      }
    } catch (e) {
      msgEl.textContent = '网络错误，请重试';
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = '确认修改';
    }
  }

  // 简易 toast 提示
  function _showToast(msg) {
    const t = document.createElement('div');
    t.textContent = msg;
    Object.assign(t.style, {
      position: 'fixed', bottom: '32px', left: '50%', transform: 'translateX(-50%)',
      background: '#2e7d32', color: '#fff', padding: '10px 24px',
      borderRadius: '6px', fontSize: '13px', zIndex: '10001',
      boxShadow: '0 4px 12px rgba(0,0,0,0.3)', transition: 'opacity 0.4s',
    });
    document.body.appendChild(t);
    setTimeout(() => { t.style.opacity = '0'; setTimeout(() => t.remove(), 400); }, 2000);
  }

  cancelBtn.addEventListener('click', _close);
  submitBtn.addEventListener('click', _submit);
  [oldInput, newInput, cfmInput].forEach(el => {
    el.addEventListener('keydown', e => { if (e.key === 'Enter') _submit(); });
    el.addEventListener('focus', function() { this.style.borderColor = 'var(--accent)'; });
    el.addEventListener('blur',  function() { this.style.borderColor = 'var(--border-input)'; });
  });

  // 暴露给外部调用
  window.ChangePwd = {
    open:       () => _open(false),
    openForced: () => _open(true),
  };
})();
