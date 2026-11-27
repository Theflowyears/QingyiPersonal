(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var feed = $('dc-feed'), input = $('dc-input'), form = $('dc-form');
  var previews = $('dc-previews'), fileInput = $('dc-file'), sendBtn = $('dc-send');
  var typingEl = $('dc-typing'), statusBar = $('dc-status-bar');
  var pendingFiles = [];
  var lastRenderedSig = '';
  var deferredPrompt = null;
  var pollTimer = null;

  function fmtTime(ts) {
    if (!ts) return '';
    var d = new Date(ts * 1000);
    var p = function (n) { return n < 10 ? '0' + n : '' + n; };
    return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  // Register Service Worker for installable PWA
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/admin/sw.js', { scope: '/admin/' }).catch(function () {});
  }
  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    deferredPrompt = e;
    var btn = $('dc-install-btn');
    if (btn) btn.hidden = false;
  });
  if ($('dc-install-btn')) {
    $('dc-install-btn').addEventListener('click', function () {
      if (!deferredPrompt) return;
      deferredPrompt.prompt();
      deferredPrompt.userChoice.finally(function () {
        deferredPrompt = null;
        $('dc-install-btn').hidden = true;
      });
    });
  }

  // Theme switcher synced with console
  var THEMES = ['abyss', 'aurora', 'daylight'];
  if ($('dc-theme-btn')) {
    $('dc-theme-btn').addEventListener('click', function () {
      var cur = document.documentElement.getAttribute('data-theme') || 'abyss';
      var nxt = THEMES[(THEMES.indexOf(cur) + 1) % THEMES.length];
      document.documentElement.setAttribute('data-theme', nxt);
      try { localStorage.setItem('ceylan_theme', nxt); } catch (e) {}
    });
  }

  // Clear history inline confirmation
  if ($('dc-clear-btn')) {
    $('dc-clear-btn').addEventListener('click', function () {
      if ($('dc-clear-bar')) $('dc-clear-bar').hidden = false;
    });
  }
  if ($('dc-clear-no')) {
    $('dc-clear-no').addEventListener('click', function () {
      if ($('dc-clear-bar')) $('dc-clear-bar').hidden = true;
    });
  }
  if ($('dc-clear-yes')) {
    $('dc-clear-yes').addEventListener('click', async function () {
      $('dc-clear-bar').hidden = true;
      var r = await fetch('/admin/api/direct-chat/clear', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' }, body: '{}'
      });
      if (r.ok) { lastRenderedSig = ''; await loadHistory(); }
    });
  }

  // Lightbox
  function openLightbox(src) {
    if (!$('dc-lightbox') || !$('dc-lb-img')) return;
    $('dc-lb-img').src = src;
    $('dc-lightbox').hidden = false;
  }
  if ($('dc-lb-close')) $('dc-lb-close').addEventListener('click', function () { $('dc-lightbox').hidden = true; });
  if ($('dc-lightbox')) $('dc-lightbox').addEventListener('click', function (e) { if (e.target === $('dc-lightbox')) $('dc-lightbox').hidden = true; });

  function renderPreviews() {
    if (!previews) return;
    previews.innerHTML = '';
    if (!pendingFiles.length) { previews.hidden = true; return; }
    previews.hidden = false;
    pendingFiles.forEach(function (file, idx) {
      var box = document.createElement('div');
      box.className = 'dc-prev-item';
      var img = document.createElement('img');
      img.src = URL.createObjectURL(file);
      img.onload = function () { try { URL.revokeObjectURL(img.src); } catch (e) {} };
      var x = document.createElement('button');
      x.type = 'button'; x.textContent = '×';
      x.addEventListener('click', function () { pendingFiles.splice(idx, 1); renderPreviews(); });
      box.appendChild(img); box.appendChild(x); previews.appendChild(box);
    });
  }
  function addFiles(fileList) {
    Array.from(fileList || []).forEach(function (f) {
      if (pendingFiles.length >= 4) return;
      if (f && String(f.type || '').indexOf('image/') === 0) pendingFiles.push(f);
    });
    renderPreviews();
  }
  if (fileInput) fileInput.addEventListener('change', function () { addFiles(fileInput.files); fileInput.value = ''; });
  if (input) {
    input.addEventListener('paste', function (e) {
      var items = (e.clipboardData && e.clipboardData.items) || [];
      var imgs = [];
      for (var i = 0; i < items.length; i++) {
        if (items[i].kind === 'file' && String(items[i].type || '').indexOf('image/') === 0) {
          imgs.push(items[i].getAsFile());
        }
      }
      if (imgs.length) { e.preventDefault(); addFiles(imgs); }
    });
    input.addEventListener('input', function () {
      input.style.height = 'auto';
      input.style.height = Math.min(140, input.scrollHeight) + 'px';
    });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        form.dispatchEvent(new Event('submit', { cancelable: true }));
      }
    });
  }

  function renderMessages(msgs) {
    var sig = JSON.stringify((msgs || []).map(function (m) {
      return [m.id, m.status, (m.text || '').length, (m.stickers || []).length, (m.images || []).length];
    }));
    if (sig === lastRenderedSig) return;
    var atBottom = (feed.scrollHeight - feed.scrollTop - feed.clientHeight) < 80;
    lastRenderedSig = sig;
    var welcome = $('dc-welcome');
    if (welcome) welcome.hidden = (msgs && msgs.length > 0);
    var existingById = Object.create(null);
    Array.from(feed.querySelectorAll('.dc-msg-row')).forEach(function (n) {
      var idKey = n.dataset ? n.dataset.msgId : '';
      if (idKey) existingById[idKey] = n;
      else n.remove();
    });
    var seenIds = Object.create(null);
    (msgs || []).forEach(function (m) {
      var idKey = String(m.id || '');
      seenIds[idKey] = true;
      var itemSig = JSON.stringify([m.id, m.status, m.text || '', (m.stickers || []).length, (m.images || []).length, m.time || '']);
      var oldRow = existingById[idKey];
      if (oldRow && oldRow.dataset.msgSig === itemSig) {
        if (oldRow.parentNode !== feed) feed.appendChild(oldRow);
        return;
      }
      var isNewRow = !oldRow;
      var row = document.createElement('div');
      row.className = 'dc-msg-row ' + (m.role === 'user' ? 'user' : 'assistant') + (m.status === 'error' ? ' error' : '');
      if (m.text || !((m.images && m.images.length) || (m.stickers && m.stickers.length))) {
        var b = document.createElement('div');
        b.className = 'dc-bubble';
        b.textContent = m.text || '';
        row.appendChild(b);
      }
      if (m.images && m.images.length) {
        var wrap = document.createElement('div');
        wrap.className = 'dc-imgs';
        m.images.forEach(function (mark) {
          var im = document.createElement('img');
          im.src = '/admin/api/bot/photo/file?name=' + encodeURIComponent(mark);
          im.loading = 'lazy';
          im.addEventListener('click', function () { openLightbox(im.src); });
          wrap.appendChild(im);
        });
        row.appendChild(wrap);
      }
      if (m.stickers && m.stickers.length) {
        var sw = document.createElement('div');
        sw.className = 'dc-imgs';
        m.stickers.forEach(function (sid) {
          var sim = document.createElement('img');
          sim.className = 'dc-sticker';
          sim.src = '/admin/api/bot/sticker/' + encodeURIComponent(sid);
          sim.loading = 'lazy';
          sim.addEventListener('click', function () { openLightbox(sim.src); });
          sw.appendChild(sim);
        });
        row.appendChild(sw);
      }
      var meta = document.createElement('div');
      meta.className = 'dc-meta';
      var parts = [fmtTime(m.ts)];
      if (m.role === 'user' && m.status === 'pending') parts.push('已送达队列');
      else if (m.role === 'user' && m.status === 'processing') parts.push('清漪思考中');
      else if (m.role === 'assistant' && m.elapsed_ms) parts.push((m.elapsed_ms / 1000).toFixed(1) + 's');
      meta.textContent = parts.join(' · ');
      row.appendChild(meta);
      row.dataset.msgId = idKey;
      row.dataset.msgSig = itemSig;
      if (isNewRow) row.classList.add('dc-msg-enter');
      if (oldRow && oldRow.parentNode === feed) {
        feed.replaceChild(row, oldRow);
      } else {
        feed.appendChild(row);
      }
    });
    Object.keys(existingById).forEach(function (k) {
      if (!seenIds[k] && existingById[k].parentNode) existingById[k].remove();
    });
    if (atBottom || !msgs || msgs.length <= 2) {
      feed.scrollTop = feed.scrollHeight;
    }
  }

  var typingStartedAt = 0;
  var typingTimer = null;
  function updateTypingText() {
    if (!typingEl) return;
    var span = typingEl.querySelector('span');
    if (!span) return;
    var sec = Math.max(0.1, (Date.now() - typingStartedAt) / 1000).toFixed(1);
    span.textContent = '清漪正在组织语言 · ' + sec + 's';
  }
  function syncTyping(active) {
    if (!typingEl) return;
    typingEl.hidden = !active;
    if (active) {
      if (!typingStartedAt) typingStartedAt = Date.now();
      updateTypingText();
      if (!typingTimer) typingTimer = setInterval(updateTypingText, 250);
    } else {
      typingStartedAt = 0;
      if (typingTimer) {
        clearInterval(typingTimer);
        typingTimer = null;
      }
    }
  }

  var chipsEl = $('dc-chips');
  if (chipsEl) {
    chipsEl.addEventListener('click', function (ev) {
      var btn = ev.target && ev.target.closest ? ev.target.closest('.dc-chip') : null;
      if (!btn) return;
      var prompt = btn.getAttribute('data-prompt') || '';
      var inputEl = $('dc-input');
      var formEl = $('dc-form');
      if (!prompt || !inputEl || !formEl) return;
      inputEl.value = prompt;
      if (typeof formEl.requestSubmit === 'function') formEl.requestSubmit();
      else formEl.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
    });
  }

  function schedulePoll(fast) {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = setTimeout(loadHistory, fast ? 350 : 2200);
  }

  async function loadHistory() {
    if (document.hidden) { schedulePoll(false); return; }
    try {
      var r = await fetch('/admin/api/direct-chat/history', { credentials: 'same-origin' });
      if (r.status === 401) { location.href = '/admin/login?next=/admin/chat'; return; }
      if (!r.ok) { schedulePoll(false); return; }
      var d = await r.json();
      if (!d || !d.ok) { schedulePoll(false); return; }
      if ($('dc-brain-dot')) $('dc-brain-dot').className = 'dc-pulse ' + (d.brain_online ? 'on' : 'off');
      if ($('dc-subtitle')) {
        $('dc-subtitle').textContent = d.brain_online
          ? '核心大脑直连中 · 独立于 QQ 在线'
          : '队列已待命（若长期未回请检查 qqbot 服务）';
      }
      if ($('dc-qq-dot')) $('dc-qq-dot').className = 'dot ' + (d.onebot_online ? 'on' : 'off');
      if ($('dc-qq-label')) $('dc-qq-label').textContent = (d.backend_name || 'QQ') + (d.onebot_online ? ' 在线' : ' 离线');
      syncTyping(Boolean(d.processing));
      renderMessages(d.messages || []);
      schedulePoll(Boolean(d.processing || d.pending > 0));
    } catch (e) {
      if (statusBar) statusBar.textContent = '网络波动，正在自动重连…';
      schedulePoll(false);
    }
  }

  if (form) {
    form.addEventListener('submit', async function (e) {
      e.preventDefault();
      var text = (input.value || '').trim();
      if (!text && !pendingFiles.length) return;
      sendBtn.disabled = true;
      try {
        var r;
        if (pendingFiles.length) {
          var fd = new FormData();
          fd.append('text', text);
          pendingFiles.forEach(function (f) { fd.append('image', f); });
          r = await fetch('/admin/api/direct-chat/send', { method: 'POST', credentials: 'same-origin', body: fd });
        } else {
          r = await fetch('/admin/api/direct-chat/send', {
            method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ text: text })
          });
        }
        if (r.status === 401) { location.href = '/admin/login?next=/admin/chat'; return; }
        var res = await r.json();
        if (!r.ok || !res.ok) {
          if (statusBar) statusBar.textContent = '发送失败：' + (res.error || r.status);
          return;
        }
        input.value = ''; input.style.height = 'auto';
        pendingFiles = []; renderPreviews();
        if (statusBar) statusBar.textContent = '独立加密直连通道 · PWA 可安装';
        await loadHistory();
        feed.scrollTop = feed.scrollHeight;
      } catch (err) {
        if (statusBar) statusBar.textContent = '发送异常，请检查网络';
      } finally {
        sendBtn.disabled = false;
        input.focus();
      }
    });
  }

  // Lightweight particle background
  var canvas = $('dc-bg');
  if (canvas && window.matchMedia && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    var ctx = canvas.getContext('2d');
    if (ctx) {
      var w = 0, h = 0, pts = [];
      function resize() { w = window.innerWidth; h = window.innerHeight; canvas.width = w; canvas.height = h; }
      resize(); window.addEventListener('resize', resize);
      for (var i = 0; i < 24; i++) {
        pts.push({ x: Math.random() * w, y: Math.random() * h, vx: (Math.random() - 0.5) * 0.22, vy: (Math.random() - 0.5) * 0.22, r: Math.random() * 1.4 + 0.6 });
      }
      (function tick() {
        if (!document.hidden) {
          ctx.clearRect(0, 0, w, h);
          ctx.fillStyle = 'rgba(56,232,255,0.28)';
          pts.forEach(function (p) {
            p.x = (p.x + p.vx + w) % w; p.y = (p.y + p.vy + h) % h;
            ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 6.283); ctx.fill();
          });
        }
        requestAnimationFrame(tick);
      })();
    }
  }

  document.addEventListener('visibilitychange', function () { if (!document.hidden) loadHistory(); });
  loadHistory();
})();
