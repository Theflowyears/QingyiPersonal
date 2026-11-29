(() => {
  'use strict';
  const byId = id => document.getElementById('dc-' + id);
  const feed = byId('feed'), input = byId('input'), form = byId('form');
  const previews = byId('previews'), picker = byId('file'), send = byId('send');
  const status = byId('status-bar'), link = byId('lightbox');
  const readOnly = document.body.dataset.readOnly === 'true';
  const prefix = '/admin/api/direct-chat/';
  const dateFormat = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' });
  const supportedImages = new Set(['image/jpeg', 'image/png', 'image/webp', 'image/gif']);
  const themes = {daylight:'#edf2ff', aurora:'#f1eafa', abyss:'#11162c'};
  let files = [], previewUrls = [], promptEvent, timer, historyRequest, writing = false;
  let busyUntil = 0, networkWarning = false, standalone = false;

  function announce(text) { status.textContent = text; }

  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    byId('theme-color').content = themes[theme];
  }
  applyTheme(document.documentElement.dataset.theme);
  byId('theme-btn').onclick = () => {
    const order = Object.keys(themes);
    const theme = order[(order.indexOf(document.documentElement.dataset.theme) + 1) % order.length];
    applyTheme(theme);
    try { localStorage.setItem('ceylan_theme', theme); } catch (_) {}
  };

  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/admin/sw.js', {scope:'/admin/'}).catch(() => {});
  standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  byId('install-btn').hidden = standalone;
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    promptEvent = event;
  });
  window.addEventListener('appinstalled', () => { byId('install-btn').hidden = true; });
  byId('install-btn').onclick = async () => {
    if (!promptEvent) {
      announce(!isSecureContext ? '请通过 HTTPS 或本机地址打开，再安装直连私聊。'
        : /iPad|iPhone|iPod/.test(navigator.userAgent) ? '在 Safari 的分享菜单里选择「添加到主屏幕」。'
        : '在浏览器菜单里选择「安装应用」或「添加到主屏幕」。');
      return;
    }
    const event = promptEvent;
    promptEvent = null;
    try {
      await event.prompt();
      if ((await event.userChoice).outcome === 'accepted') byId('install-btn').hidden = true;
    } catch (_) { announce('请从浏览器菜单安装直连私聊。'); }
  };

  function shortTime(value) {
    const d = new Date(Number(value) * 1000);
    return value && Number.isFinite(d.getTime()) ? dateFormat.format(d) : '';
  }
  function openImage(src) {
    byId('lb-img').src = src;
    link.showModal();
    byId('lb-close').focus();
  }
  byId('lb-close').onclick = () => link.close();
  link.addEventListener('click', event => { if (event.target === link) link.close(); });
  link.addEventListener('close', () => byId('lb-img').removeAttribute('src'));

  function resizeInput() {
    input.style.height = 'auto';
    input.style.height = Math.min(140, input.scrollHeight + 2) + 'px';
  }

  function renderPreviews() {
    previewUrls.forEach(src => URL.revokeObjectURL(src));
    previewUrls = [];
    previews.replaceChildren();
    previews.hidden = !files.length;
    files.forEach((file, index) => {
      const item = document.createElement('div');
      item.className = 'dc-prev-item';
      const img = document.createElement('img');
      img.alt = file.name;
      img.src = URL.createObjectURL(file);
      previewUrls.push(img.src);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = '×';
      remove.setAttribute('aria-label', '移除图片 ' + file.name);
      remove.onclick = () => { if (!writing) { files.splice(index, 1); renderPreviews(); } };
      item.append(img, remove);
      previews.append(item);
    });
  }

  function addFiles(list) {
    if (readOnly || writing) return;
    let rejected = false;
    for (const file of list) {
      if (file && files.length < 4 && supportedImages.has(file.type)) files.push(file);
      else rejected = true;
    }
    renderPreviews();
    announce(rejected ? '最多添加 4 张 JPEG、PNG、WebP 或 GIF 图片。' : '');
  }

  function makePhoto(mark, sticker) {
    const button = document.createElement('button');
    button.className = 'dc-photo';
    button.type = 'button';
    button.setAttribute('aria-label', sticker ? '查看表情包' : '查看图片');
    const image = document.createElement('img');
    image.src = (sticker ? '/admin/api/bot/sticker/' : '/admin/api/bot/photo/file?name=') + encodeURIComponent(mark);
    image.alt = sticker ? '表情包' : '聊天图片';
    image.loading = 'lazy';
    image.className = sticker ? 'dc-sticker' : '';
    button.onclick = () => openImage(image.src);
    button.append(image);
    return button;
  }

  function makeRow(message) {
    const user = message.role === 'user';
    const images = Array.isArray(message.images) ? message.images : [];
    const stickers = Array.isArray(message.stickers) ? message.stickers : [];
    const row = document.createElement('article');
    row.className = 'dc-msg-row ' + (user ? 'user' : 'assistant') + (message.status === 'error' ? ' error' : '');
    row.setAttribute('aria-label', user ? '你' : '助手');
    if (message.text || !images.length && !stickers.length) {
      const bubble = document.createElement('div');
      bubble.className = 'dc-bubble';
      bubble.textContent = message.text || '';
      row.append(bubble);
    }
    if (images.length || stickers.length) {
      const gallery = document.createElement('div');
      gallery.className = 'dc-imgs';
      gallery.append(...images.map(mark => makePhoto(mark, false)), ...stickers.map(mark => makePhoto(mark, true)));
      row.append(gallery);
    }
    const meta = document.createElement('div');
    meta.className = 'dc-meta';
    const part = {pending:'已入队', processing:'回复中', error:'失败'};
    meta.textContent = [shortTime(message.ts), user ? part[message.status]
      : message.elapsed_ms ? (message.elapsed_ms / 1000).toFixed(1) + ' 秒' : ''].filter(Boolean).join(' · ');
    row.append(meta);
    return row;
  }

  let initial = true;
  function renderMessages(messages) {
    const atBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 85;
    const rows = new Map(Array.from(feed.querySelectorAll('[data-msg-id]'), n => [n.dataset.msgId, n]));
    const welcome = byId('welcome');
    welcome.hidden = messages.length > 0;
    let previous = welcome;
    for (const message of messages) {
      const id = String(message.id);
      const signature = JSON.stringify(message);
      let row = rows.get(id);
      rows.delete(id);
      if (!row || row.dataset.signature !== signature) {
        const updated = makeRow(message);
        updated.dataset.msgId = id;
        updated.dataset.signature = signature;
        if (row) row.replaceWith(updated);
        else updated.classList.add('dc-msg-enter');
        row = updated;
      }
      if (previous.nextElementSibling !== row) previous.after(row);
      previous = row;
    }
    rows.forEach(row => row.remove());
    if (initial || atBottom || Date.now() < busyUntil) feed.scrollTop = feed.scrollHeight;
    initial = false;
  }

  function schedule(wait) {
    clearTimeout(timer);
    timer = setTimeout(loadHistory, wait);
  }

  async function jsonRequest(path, options) {
    const response = await fetch(prefix + path, {credentials:'same-origin', cache:'no-store', ...options});
    if (response.status === 401) {
      location.assign('/admin/login?next=/admin/chat');
      return null;
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.ok) {
      const message = response.status === 403 ? '观察员权限仅可查看'
        : typeof data.error === 'string' ? data.error.slice(0, 100) : '请求失败（' + response.status + '）';
      throw new Error(message);
    }
    return data;
  }

  async function loadHistory() {
    if (writing || historyRequest || document.hidden) return;
    const request = historyRequest = new AbortController();
    const deadline = setTimeout(() => request.abort(), 8000);
    let active = false;
    try {
      const data = await jsonRequest('history', {signal:request.signal});
      if (!data || request.signal.aborted) return;
      if (networkWarning) announce(readOnly ? '观察员 · 只读' : '');
      networkWarning = false;
      const brain = Boolean(data.brain_online);
      byId('brain-dot').className = 'dc-pulse ' + (brain ? 'on' : 'off');
      byId('subtitle').textContent = brain ? '会话服务在线' : '会话服务待上线';
      byId('mobile-status').textContent = brain ? '· 在线' : '· 等待服务';
      byId('qq-dot').className = 'dot ' + (data.onebot_online ? 'on' : 'off');
      byId('qq-label').textContent = (data.backend_name || 'QQ') + (data.onebot_online ? ' 在线' : ' 未连接');
      byId('typing').hidden = !data.processing;
      active = Boolean(data.processing || data.pending > 0);
      renderMessages(Array.isArray(data.messages) ? data.messages : []);
    } catch (_) {
      if (!writing && !document.hidden) {
        announce('暂时无法读取会话，正在重连。');
        networkWarning = true;
      }
    } finally {
      clearTimeout(deadline);
      historyRequest = null;
      if (!writing && !document.hidden) schedule(active ? 600 : 2500);
    }
  }

  function beginWrite() {
    if (readOnly || writing) return false;
    writing = true;
    send.disabled = true;
    byId('clear-yes').disabled = true;
    if (historyRequest) historyRequest.abort();
    clearTimeout(timer);
    return true;
  }
  function endWrite() {
    writing = false;
    send.disabled = false;
    byId('clear-yes').disabled = false;
    schedule(0);
  }

  if (readOnly) announce('观察员 · 只读');
  else {
    byId('attach-btn').onclick = () => { if (!writing) picker.click(); };
    picker.onchange = () => { addFiles(Array.from(picker.files)); picker.value = ''; };
    input.oninput = resizeInput;
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229 &&
          matchMedia('(hover: hover) and (pointer: fine)').matches) {
        event.preventDefault();
        if (!writing) form.requestSubmit();
      }
    });
    input.addEventListener('paste', event => {
      const items = Array.from(event.clipboardData?.files || []);
      if (items.length) addFiles(items);
    });
    byId('chips').onclick = event => {
      const button = event.target.closest('button[data-prompt]');
      if (button && !writing) { input.value = button.dataset.prompt; resizeInput(); input.focus(); }
    };
    byId('clear-btn').onclick = () => { if (!writing) { byId('clear-bar').hidden = false; byId('clear-no').focus(); } };
    byId('clear-no').onclick = () => { byId('clear-bar').hidden = true; byId('clear-btn').focus(); };
    byId('clear-yes').onclick = async () => {
      if (!beginWrite()) return;
      try {
        const data = await jsonRequest('clear', {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
        if (data) { byId('clear-bar').hidden = true; renderMessages([]); announce('已清空直连记录。'); }
      } catch (error) { announce(error.message || '清空失败，请稍后重试。'); }
      finally { endWrite(); }
    };
    form.onsubmit = async event => {
      event.preventDefault();
      const text = input.value.trim();
      if ((!text && !files.length) || !beginWrite()) return;
      const options = {method:'POST'};
      if (files.length) {
        const data = new FormData();
        data.append('text', text);
        files.forEach(file => data.append('image', file));
        options.body = data;
      } else {
        options.headers = {'Content-Type':'application/json'};
        options.body = JSON.stringify({text});
      }
      try {
        const data = await jsonRequest('send', options);
        if (data) {
          if (input.value.trim() === text) input.value = '';
          files = [];
          renderPreviews();
          resizeInput();
          announce('已交给会话服务。');
          busyUntil = Date.now() + 1400;
        }
      } catch (error) { announce(error.message || '未收到发送回执。'); }
      finally { endWrite(); }
    };
  }

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      clearTimeout(timer);
      if (historyRequest) historyRequest.abort();
    } else schedule(0);
  });
  window.addEventListener('online', () => schedule(0));
  loadHistory();
})();
