(() => {
  'use strict';
  const byId = id => document.getElementById('dc-' + id);
  const feed = byId('feed'), input = byId('input'), form = byId('form');
  const previews = byId('previews'), picker = byId('file'), send = byId('send');
  const voiceBtn = byId('voice-btn'), voiceIcon = byId('voice-ic'), audioPicker = byId('audio-file');
  const status = byId('status-bar'), link = byId('lightbox');
  const readOnly = document.body.dataset.readOnly === 'true';
  const prefix = '/admin/api/direct-chat/';
  const dateFormat = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' });
  const supportedImages = new Set(['image/jpeg', 'image/png', 'image/webp', 'image/gif']);
  const themes = {daylight:'#edf2ff', aurora:'#f1eafa', abyss:'#11162c'};
  let files = [], previewUrls = [], promptEvent, timer, historyRequest, writing = false;
  let busyUntil = 0, networkWarning = false, standalone = false;
  let recMedia = null, recStream = null, recChunks = [], recTimer = null, recStarted = 0;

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
    const textBody = message.text || message.transcript || '';
    const row = document.createElement('article');
    row.className = 'dc-msg-row ' + (user ? 'user' : 'assistant') + (message.status === 'error' ? ' error' : '');
    row.setAttribute('aria-label', user ? '你' : '助手');
    if (message.audio) {
      const audioEl = document.createElement('audio');
      audioEl.className = 'dc-audio';
      audioEl.controls = true;
      audioEl.preload = 'none';
      audioEl.src = '/admin/api/direct-chat/audio?name=' + encodeURIComponent(message.audio);
      row.append(audioEl);
    }
    if (textBody || (!images.length && !stickers.length && !message.audio)) {
      const bubble = document.createElement('div');
      bubble.className = 'dc-bubble';
      bubble.textContent = textBody;
      row.append(bubble);
    } else if (message.audio) {
      const bubble = document.createElement('div');
      bubble.className = 'dc-bubble';
      bubble.textContent = (message.status === 'pending' || message.status === 'processing')
        ? '语音转写中…' : '语音消息';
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
    const part = {pending:'已入队', processing:'回复中', recovering:'正在补答', error:'失败',
      expired:'已超时', superseded:'已转入新话题', unavailable:'这条未能回复'};
    const durLabel = message.audio && message.audio_duration ? Number(message.audio_duration).toFixed(0) + ' 秒语音' : '';
    meta.textContent = [shortTime(message.ts), durLabel, user ? part[message.status]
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

  const pendingDeliveryTimes = new Map();
  let historyCursor = '';
  let visibleHistory = [];
  async function submitTurn(options) {
    const start = performance.now();
    const result = await jsonRequest('send', options);
    if (result?.message?.id) {
      pendingDeliveryTimes.set(result.message.id, start);
      if (pendingDeliveryTimes.size > 100) pendingDeliveryTimes.delete(pendingDeliveryTimes.keys().next().value);
    }
    return result;
  }

  function measureRenderedReplies(rows) {
    const replies = new Map();
    for (const row of rows) {
      if (row.role !== 'assistant' || !pendingDeliveryTimes.has(row.reply_to)) continue;
      if (!replies.has(row.reply_to)) replies.set(row.reply_to, []);
      replies.get(row.reply_to).push(row);
    }
    for (const [traceId, parts] of replies) {
      const last = parts.at(-1);
      const status = last.status === 'error' ? 'error' : last.delivery_status;
      if (!status || (status !== 'error' && (
        parts.length !== last.reply_parts || parts.some((part, index) => part.reply_part !== index + 1)
      ))) continue;
      const start = pendingDeliveryTimes.get(traceId);
      // A second frame gives the browser a rendering opportunity after DOM insertion.
      requestAnimationFrame(() => requestAnimationFrame(() => {
        if (document.hidden || pendingDeliveryTimes.get(traceId) !== start) return;
        const displayed = new Set(Array.from(feed.querySelectorAll('[data-msg-id]'), node => node.dataset.msgId));
        if (!parts.every(part => displayed.has(part.id))) return;
        pendingDeliveryTimes.delete(traceId);
        performance.clearMeasures('direct-chat:rendered');
        performance.measure('direct-chat:rendered', {start, end:performance.now(),
          detail:{status, trace_id:traceId, parts:parts.length}});
      }));
    }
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
      const query = new URLSearchParams({delta:'1', after:historyCursor});
      const data = await jsonRequest('history?' + query, {signal:request.signal});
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
      const rows = Array.isArray(data.messages) ? data.messages : [];
      if (data.reset === false) {
        const updates = new Map((data.updates || []).map(row => [row.id, row]));
        const merged = new Map(visibleHistory.map(row => [row.id, {...row, ...updates.get(row.id)}]));
        for (const row of rows) merged.set(row.id, row);
        visibleHistory = Array.from(merged.values()).slice(-80);
      } else {
        visibleHistory = rows;
      }
      historyCursor = data.cursor || '';
      for (const row of visibleHistory) {
        if (row.role === 'user' && ['expired', 'superseded', 'unavailable', 'silence'].includes(row.status))
          pendingDeliveryTimes.delete(row.id);
      }
      renderMessages(visibleHistory);
      measureRenderedReplies(visibleHistory);
    } catch (_) {
      if (!writing && !document.hidden) {
        announce('暂时无法读取会话，正在重连。');
        networkWarning = true;
      }
    } finally {
      clearTimeout(deadline);
      historyRequest = null;
      const justSent = [...pendingDeliveryTimes.values()].some(start => performance.now() - start < 3000);
      if (!writing && !document.hidden) schedule(justSent ? 250 : active ? 600 : 2500);
    }
  }

  function beginWrite() {
    if (readOnly || writing) return false;
    writing = true;
    send.disabled = true;
    if (voiceBtn) voiceBtn.disabled = true;
    byId('clear-yes').disabled = true;
    if (historyRequest) historyRequest.abort();
    clearTimeout(timer);
    return true;
  }
  function endWrite() {
    writing = false;
    send.disabled = false;
    if (voiceBtn) voiceBtn.disabled = false;
    byId('clear-yes').disabled = false;
    schedule(0);
  }

  function encodeWavFromAudioBuffer(audioBuffer, targetRate = 16000) {
    const chCount = Math.max(1, audioBuffer.numberOfChannels || 1);
    const len = audioBuffer.length;
    const mono = new Float32Array(len);
    for (let c = 0; c < chCount; c++) {
      const chan = audioBuffer.getChannelData(c);
      for (let i = 0; i < len; i++) mono[i] += chan[i] / chCount;
    }
    const srcRate = audioBuffer.sampleRate || targetRate;
    const ratio = srcRate / targetRate;
    const outLen = Math.max(1, Math.floor(len / ratio));
    const buf = new ArrayBuffer(44 + outLen * 2);
    const view = new DataView(buf);
    const writeStr = (off, s) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
    writeStr(0, 'RIFF');
    view.setUint32(4, 36 + outLen * 2, true);
    writeStr(8, 'WAVE');
    writeStr(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, targetRate, true);
    view.setUint32(28, targetRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, 'data');
    view.setUint32(40, outLen * 2, true);
    for (let i = 0; i < outLen; i++) {
      const pos = i * ratio;
      const i0 = Math.min(len - 1, Math.floor(pos));
      const i1 = Math.min(len - 1, i0 + 1);
      const frac = pos - i0;
      const sample = Math.max(-1, Math.min(1, mono[i0] * (1 - frac) + mono[i1] * frac));
      view.setInt16(44 + i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    }
    return new Blob([buf], {type: 'audio/wav'});
  }

  async function blobToUploadVoiceFile(blob) {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (AudioCtx) {
      let ctx = null;
      try {
        ctx = new AudioCtx();
        const arr = await blob.arrayBuffer();
        const decoded = await ctx.decodeAudioData(arr);
        const wavBlob = encodeWavFromAudioBuffer(decoded, 16000);
        return new File([wavBlob], 'voice.wav', {type: 'audio/wav'});
      } catch (_) {
      } finally {
        if (ctx && typeof ctx.close === 'function') ctx.close().catch(() => {});
      }
    }
    const rawType = String(blob.type || '').toLowerCase();
    const ext = rawType.includes('ogg') ? 'ogg' : rawType.includes('mp4') || rawType.includes('m4a') ? 'm4a'
      : rawType.includes('mpeg') ? 'mp3' : rawType.includes('wav') ? 'wav' : 'webm';
    return new File([blob], 'voice.' + ext, {type: rawType || 'audio/' + ext});
  }

  async function sendVoiceFile(file, durationSec) {
    if (!file || !beginWrite()) return;
    const text = input.value.trim();
    const data = new FormData();
    data.append('text', text);
    data.append('audio', file);
    if (durationSec > 0) data.append('audio_duration', String(Number(durationSec).toFixed(1)));
    try {
      announce('正在上传并识别语音…');
      const res = await submitTurn({method: 'POST', body: data});
      if (res) {
        if (input.value.trim() === text) input.value = '';
        resizeInput();
        announce('语音已交给会话服务。');
        busyUntil = Date.now() + 1800;
      }
    } catch (error) {
      announce(error.message || '语音发送失败。');
    } finally {
      endWrite();
    }
  }

  function resetRecorderUi() {
    clearInterval(recTimer);
    recTimer = null;
    if (voiceBtn) {
      voiceBtn.classList.remove('recording');
      voiceBtn.setAttribute('aria-label', '录制语音');
      voiceBtn.title = '录制语音';
    }
    if (voiceIcon) voiceIcon.setAttribute('href', '#ic-mic');
    if (recStream) {
      try { recStream.getTracks().forEach(t => t.stop()); } catch (_) {}
      recStream = null;
    }
    recMedia = null;
  }

  function stopVoiceRecording() {
    if (recMedia && recMedia.state === 'recording') {
      try { recMedia.stop(); } catch (_) { resetRecorderUi(); }
    } else resetRecorderUi();
  }

  if (readOnly) announce('观察员 · 只读');
  else {
    byId('attach-btn').onclick = () => { if (!writing) picker.click(); };
    picker.onchange = () => { addFiles(Array.from(picker.files)); picker.value = ''; };
    if (audioPicker) {
      audioPicker.onchange = async () => {
        const picked = audioPicker.files && audioPicker.files[0];
        audioPicker.value = '';
        if (picked) await sendVoiceFile(picked, 0);
      };
    }
    if (voiceBtn) {
      voiceBtn.onclick = async () => {
        if (writing) return;
        if (recMedia && recMedia.state === 'recording') {
          stopVoiceRecording();
          return;
        }
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === 'undefined') {
          announce('当前环境不支持直接录音，请选择本地音频文件。');
          if (audioPicker) audioPicker.click();
          return;
        }
        try {
          recStream = await navigator.mediaDevices.getUserMedia({audio: true});
        } catch (_) {
          announce('未能获取麦克风权限，可改选音频文件上传。');
          if (audioPicker) audioPicker.click();
          return;
        }
        try {
          recChunks = [];
          recStarted = Date.now();
          const mimeCandidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
          const chosenMime = (typeof MediaRecorder.isTypeSupported === 'function')
            ? (mimeCandidates.find(t => MediaRecorder.isTypeSupported(t)) || '') : '';
          recMedia = chosenMime ? new MediaRecorder(recStream, {mimeType: chosenMime}) : new MediaRecorder(recStream);
          recMedia.ondataavailable = ev => { if (ev.data && ev.data.size > 0) recChunks.push(ev.data); };
          recMedia.onstop = async () => {
            const elapsedSec = Math.max(0.5, (Date.now() - recStarted) / 1000);
            const rawBlob = new Blob(recChunks, {type: recMedia?.mimeType || 'audio/webm'});
            resetRecorderUi();
            if (!rawBlob.size) { announce('录音为空，请再试一次。'); return; }
            const uploadFile = await blobToUploadVoiceFile(rawBlob);
            await sendVoiceFile(uploadFile, elapsedSec);
          };
          recMedia.start(250);
          voiceBtn.classList.add('recording');
          voiceBtn.setAttribute('aria-label', '停止并发送语音');
          voiceBtn.title = '停止并发送语音';
          if (voiceIcon) voiceIcon.setAttribute('href', '#ic-stop');
          announce('正在录音 00:00 · 再次点击发送');
          recTimer = setInterval(() => {
            const secs = Math.floor((Date.now() - recStarted) / 1000);
            const mm = String(Math.floor(secs / 60)).padStart(2, '0');
            const ss = String(secs % 60).padStart(2, '0');
            announce(`正在录音 ${mm}:${ss} · 再次点击发送`);
            if (secs >= 60) stopVoiceRecording();
          }, 500);
        } catch (_) {
          resetRecorderUi();
          announce('录音初始化失败，请选择本地音频文件。');
          if (audioPicker) audioPicker.click();
        }
      };
    }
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
        if (data) {
          historyCursor = '';
          visibleHistory = [];
          pendingDeliveryTimes.clear();
          byId('clear-bar').hidden = true;
          renderMessages([]);
          announce('已清空直连记录。');
        }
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
        const data = await submitTurn(options);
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
