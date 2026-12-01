// dlq — interfaz. Sin frameworks: estado en memoria + eventos SSE del servidor.

const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];

const PLATFORMS = {
  youtube: { label: 'YouTube', color: '#ff3b30', test: /(^|\.)(youtube\.com|youtu\.be)$/ },
  instagram: { label: 'Instagram', color: '#e1306c', test: /(^|\.)instagram\.com$/ },
  x: { label: 'X', color: '#8f8f8f', test: /(^|\.)(x\.com|twitter\.com)$/ },
  tiktok: { label: 'TikTok', color: '#25f4ee', test: /(^|\.)tiktok\.com$/ },
  facebook: { label: 'Facebook', color: '#1877f2', test: /(^|\.)(facebook\.com|fb\.watch)$/ },
  threads: { label: 'Threads', color: '#c9c9c9', test: /(^|\.)threads\.(net|com)$/ },
  reddit: { label: 'Reddit', color: '#ff4500', test: /(^|\.)(reddit\.com|redd\.it)$/ },
  pinterest: { label: 'Pinterest', color: '#e60023', test: /(^|\.)(pinterest\.com(\.mx)?|pin\.it)$/ },
  vimeo: { label: 'Vimeo', color: '#1ab7ea', test: /(^|\.)vimeo\.com$/ },
  soundcloud: { label: 'SoundCloud', color: '#ff7700', test: /(^|\.)soundcloud\.com$/ },
  twitch: { label: 'Twitch', color: '#9146ff', test: /(^|\.)twitch\.tv$/ },
  web: { label: 'Web', color: '#6f6960', test: /.*/ },
};

const QUALITIES = {
  video: [['best', 'Máxima'], ['2160', '4K'], ['1080', '1080p'], ['720', '720p'], ['480', '480p']],
  audio: [['320', '320 kbps'], ['256', '256'], ['192', '192'], ['128', '128']],
};

const STATUS_LABEL = {
  pending: 'En cola', downloading: 'Bajando', processing: 'Procesando',
  completed: 'Lista', failed: 'Falló', canceled: 'Cancelada',
};

const ICON = {
  cancel: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>',
  retry: '<svg viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>',
  remove: '<svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/></svg>',
  open: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
  copy: '<svg viewBox="0 0 24 24"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/></svg>',
  file: '<svg viewBox="0 0 24 24"><path d="M12 4v12M7 11l5 5 5-5M5 20h14"/></svg>',
};

const state = {
  items: new Map(),
  queue: { paused: false, current: null, cooldown_until: null },
  settings: { delay: 20, mode: 'video', video_quality: 'best', audio_quality: '320' },
  ytdlp: '',
  cookies: false,
  filter: 'all',
  online: false,
};
const cards = new Map();

// ---------- utilidades ----------

const platformOf = (key) => PLATFORMS[key] ?? PLATFORMS.web;

function platformFromUrl(url) {
  try {
    const host = new URL(url).hostname.toLowerCase();
    return Object.entries(PLATFORMS).find(([, p]) => p.test.test(host))?.[0] ?? 'web';
  } catch {
    return 'web';
  }
}

function fmtBytes(n) {
  if (!n) return '—';
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(n >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
}

function fmtDuration(s) {
  if (!Number.isFinite(s) || s <= 0) return '';
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${m}:${String(r).padStart(2, '0')}`;
}

function toast(message, tone = '') {
  const el = document.createElement('div');
  el.className = `toast ${tone}`;
  el.textContent = message;
  $('#toasts').append(el);
  setTimeout(() => {
    el.classList.add('out');
    el.addEventListener('transitionend', () => el.remove(), { once: true });
  }, 3800);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  });
  const body = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) throw new Error(body?.detail?.[0]?.msg ?? body?.detail ?? `Error ${res.status}`);
  return body;
}

// Vista previa local de los links: misma idea que el servidor, solo para mostrar al usuario.
const URL_RE = /https?:\/\/[^\s<>"'`]+/gi;
function previewLinks(text) {
  const seen = new Set();
  return [...text.matchAll(URL_RE)].map(([raw]) => {
    const url = raw.replace(/[.,;:!?)\]}>'"»…]+$/, '');
    const key = url.replace(/^https?:\/\/(www\.|m\.|mobile\.)?/, '').replace(/\/$/, '').replace('twitter.com', 'x.com');
    const dup = seen.has(key);
    seen.add(key);
    return { url, dup, platform: platformFromUrl(url) };
  });
}

// ---------- composer ----------

const form = $('#form');
const textarea = $('#links');

function currentMode() {
  return form.elements.mode.value;
}

function renderQualities() {
  const mode = currentMode();
  const selected = mode === 'video' ? state.settings.video_quality : state.settings.audio_quality;
  const box = $('#qualityOpts');
  box.replaceChildren(...QUALITIES[mode].map(([value, label]) => {
    const l = document.createElement('label');
    const input = Object.assign(document.createElement('input'), { type: 'radio', name: 'quality', value, checked: value === selected });
    const span = document.createElement('span');
    span.textContent = label;
    l.append(input, span);
    return l;
  }));
}

function renderPreview() {
  const links = previewLinks(textarea.value);
  const unique = links.filter((l) => !l.dup).length;
  const count = $('#linkCount');
  count.textContent = unique;
  count.classList.toggle('has', unique > 0);
  $('#preview').replaceChildren(...links.slice(0, 60).map((l) => {
    const li = document.createElement('li');
    li.className = l.dup ? 'dup' : '';
    li.title = l.dup ? 'Duplicado: se omite' : l.url;
    const p = platformOf(l.platform);
    const mono = document.createElement('i');
    mono.className = 'mono';
    mono.style.setProperty('--p', p.color);
    mono.textContent = p.label[0];
    const span = document.createElement('span');
    span.textContent = l.url.replace(/^https?:\/\/(www\.)?/, '');
    li.append(mono, span);
    return li;
  }));
  $('#btnAdd').disabled = unique === 0;
}

async function submit(e) {
  e?.preventDefault();
  const text = textarea.value.trim();
  if (!text) return textarea.focus();
  const btn = $('#btnAdd');
  btn.disabled = true;
  try {
    const mode = currentMode();
    const quality = form.elements.quality.value;
    const res = await api('/api/items', { method: 'POST', body: JSON.stringify({ text, mode, quality }) });
    const parts = [`${res.added.length} agregado${res.added.length === 1 ? '' : 's'}`];
    if (res.duplicates) parts.push(`${res.duplicates} duplicado${res.duplicates === 1 ? '' : 's'}`);
    if (res.already_queued) parts.push(`${res.already_queued} ya estaba${res.already_queued === 1 ? '' : 'n'} en cola`);
    toast(parts.join(' · '), res.added.length ? 'ok' : 'warn');
    if (res.added.length) {
      textarea.value = '';
      renderPreview();
    }
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    btn.disabled = previewLinks(textarea.value).length === 0;
  }
}

// ---------- tarjetas ----------

function actionButton(kind, title, onClick, extra = '') {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = `act ${extra}`;
  b.title = title;
  b.setAttribute('aria-label', title);
  b.innerHTML = ICON[kind]; // íconos estáticos propios, nunca datos del usuario
  b.addEventListener('click', onClick);
  return b;
}

function createCard(item) {
  const el = $('#itemTpl').content.firstElementChild.cloneNode(true);
  const img = $('img', el);
  img.addEventListener('load', () => img.classList.add('ok'));
  img.addEventListener('error', () => img.classList.remove('ok'));
  cards.set(item.id, el);
  return el;
}

function updateCard(el, item) {
  const p = platformOf(item.platform);
  el.dataset.status = item.status;
  el.style.setProperty('--p', p.color);
  el.style.setProperty('--progress', item.status === 'downloading' ? item.progress : item.status === 'completed' ? 1 : 0);

  const img = $('img', el);
  if (item.thumbnail && img.src !== item.thumbnail) img.src = item.thumbnail;
  $('.item-mono', el).textContent = p.label[0];

  const title = $('.item-title', el);
  title.textContent = item.title || item.url.replace(/^https?:\/\/(www\.)?/, '');
  title.classList.toggle('is-url', !item.title);
  title.title = item.url;

  $('.tag-platform', el).textContent = p.label;
  const q = item.mode === 'audio' ? `MP3 ${item.quality}` : `MP4 ${item.quality === 'best' ? 'máx' : item.quality === '2160' ? '4K' : `${item.quality}p`}`;
  $('.tag-format', el).textContent = q;
  $('.item-uploader', el).textContent = [item.uploader, fmtDuration(item.duration)].filter(Boolean).join(' · ');

  $('.badge', el).textContent = STATUS_LABEL[item.status] ?? item.status;
  $('.item-readout', el).replaceChildren(...readout(item));

  const error = $('.item-error', el);
  error.hidden = item.status !== 'failed' || !item.error;
  error.textContent = item.error ?? '';

  const files = $('.item-files', el);
  files.hidden = item.status !== 'completed' || !item.files.length;
  if (!files.hidden && files.childElementCount !== item.files.length) {
    files.replaceChildren(...item.files.map((name, i) => {
      const a = document.createElement('a');
      a.className = 'file';
      a.href = `/api/files/${item.id}/${i}`;
      a.download = name;
      a.title = `Guardar ${name}`;
      a.innerHTML = ICON.file;
      const span = document.createElement('span');
      span.textContent = name;
      a.append(span);
      return a;
    }));
  }

  const actions = $('.item-actions', el);
  const sig = `${item.status}`;
  if (actions.dataset.sig !== sig) {
    actions.dataset.sig = sig;
    const btns = [];
    if (['pending', 'downloading', 'processing'].includes(item.status)) {
      btns.push(actionButton('cancel', 'Cancelar', () => act(`/api/items/${item.id}/cancel`, 'POST')));
    }
    if (['failed', 'canceled'].includes(item.status)) {
      btns.push(actionButton('retry', 'Reintentar', () => act(`/api/items/${item.id}/retry`, 'POST')));
    }
    btns.push(actionButton('open', 'Abrir link original', () => window.open(item.url, '_blank', 'noopener')));
    if (['completed', 'failed', 'canceled', 'pending'].includes(item.status)) {
      btns.push(actionButton('remove', 'Quitar de la lista', () => act(`/api/items/${item.id}`, 'DELETE'), 'danger'));
    }
    actions.replaceChildren(...btns);
  }
}

function readout(item) {
  const parts = [];
  const add = (strong, rest = '') => {
    const b = document.createElement('b');
    b.textContent = strong;
    parts.push(b, rest);
  };
  switch (item.status) {
    case 'downloading':
      add(`${Math.round(item.progress * 100)}%`);
      if (item.speed) parts.push(` · ${fmtBytes(item.speed)}/s`);
      if (Number.isFinite(item.eta) && item.eta >= 0) parts.push(` · quedan ${fmtDuration(item.eta) || '0:00'}`);
      break;
    case 'processing':
      parts.push(item.mode === 'audio' ? 'Convirtiendo a MP3 e incrustando portada…' : 'Uniendo audio y video…');
      break;
    case 'pending': {
      const pos = pendingOrder().findIndex((i) => i.id === item.id) + 1;
      parts.push(state.queue.paused ? 'Cola en pausa' : pos === 1 ? 'Sigue' : `Posición ${pos}`);
      break;
    }
    case 'completed':
      add(fmtBytes(item.size));
      parts.push(` · ${item.files.length} archivo${item.files.length === 1 ? '' : 's'}`);
      break;
    case 'canceled':
      parts.push('Cancelada');
      break;
  }
  return parts;
}

async function act(path, method) {
  try {
    await api(path, { method });
  } catch (err) {
    toast(err.message, 'error');
  }
}

// ---------- lista ----------

const isActive = (i) => i.status === 'downloading' || i.status === 'processing';
const pendingOrder = () => [...state.items.values()].filter((i) => i.status === 'pending').sort((a, b) => a.id - b.id);

function filtered() {
  const all = [...state.items.values()];
  const active = all.filter(isActive);
  const pending = pendingOrder();
  const done = all.filter((i) => !isActive(i) && i.status !== 'pending').sort((a, b) => (b.completed_at ?? b.updated_at) - (a.completed_at ?? a.updated_at));
  switch (state.filter) {
    case 'pending': return [['En cola', pending]];
    case 'active': return [['Ahora', active]];
    case 'completed': return [['Listas', done.filter((i) => i.status === 'completed')]];
    case 'failed': return [['Fallidas', done.filter((i) => i.status === 'failed')]];
    default: return [['Ahora', active], ['En cola', pending], ['Historial', done]];
  }
}

function renderList() {
  const list = $('#list');
  const nodes = [];
  for (const [label, items] of filtered()) {
    if (!items.length) continue;
    const h = document.createElement('li');
    h.className = 'list-label';
    h.textContent = `${label} · ${items.length}`;
    nodes.push(h);
    for (const item of items) {
      const el = cards.get(item.id) ?? createCard(item);
      updateCard(el, item);
      nodes.push(el);
    }
  }
  // Reordenar moviendo nodos existentes conserva imágenes y animaciones.
  list.replaceChildren(...nodes);
  $('#empty').hidden = state.items.size > 0;
  renderMeters();
}

function renderMeters() {
  const all = [...state.items.values()];
  const count = (fn) => all.filter(fn).length;
  $('#mPending').textContent = count((i) => i.status === 'pending');
  $('#mActive').textContent = count(isActive);
  $('#mDone').textContent = count((i) => i.status === 'completed');
  const failed = count((i) => i.status === 'failed');
  $('#mFailed').textContent = failed;
  $('#btnRetryFailed').disabled = failed === 0;
  $('#btnClear').disabled = !all.some((i) => ['completed', 'failed', 'canceled'].includes(i.status));
}

function setFilter(filter) {
  state.filter = filter;
  $$('#filters button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.filter === filter)));
  renderList();
}

// Durante la descarga solo se actualiza la tarjeta afectada; la lista completa solo si cambia el estado.
function upsert(item) {
  const prev = state.items.get(item.id);
  state.items.set(item.id, item);
  if (prev && prev.status === item.status && cards.has(item.id)) {
    updateCard(cards.get(item.id), item);
    renderMeters();
  } else {
    renderList();
  }
}

// ---------- estado de la cola ----------

let cooldownTimer = null;
function renderQueue() {
  const status = $('#status');
  const text = $('#statusText');
  const skip = $('#btnSkip');
  const { paused, cooldown_until: until } = state.queue;
  clearInterval(cooldownTimer);
  skip.hidden = true;

  $('#btnPause').classList.toggle('paused', paused);
  $('.board-actions #btnPause span').textContent = paused ? 'Reanudar' : 'Pausar';

  if (!state.online) {
    status.dataset.state = 'offline';
    text.textContent = 'Sin conexión con el servidor';
  } else if (paused) {
    status.dataset.state = 'paused';
    text.textContent = 'Cola en pausa';
  } else if (until) {
    status.dataset.state = 'cooldown';
    skip.hidden = false;
    const total = Math.max(1, until - Date.now() / 1000);
    const tick = () => {
      const left = Math.max(0, until - Date.now() / 1000);
      text.textContent = `Pausa anti-bloqueo · ${Math.ceil(left)} s`;
      $('#dialFill').style.strokeDashoffset = String(100 - (left / total) * 100);
      if (left <= 0) clearInterval(cooldownTimer);
    };
    tick();
    cooldownTimer = setInterval(tick, 250);
  } else if ([...state.items.values()].some(isActive)) {
    status.dataset.state = 'running';
    text.textContent = 'Descargando';
  } else {
    status.dataset.state = 'idle';
    const pending = pendingOrder().length;
    text.textContent = pending ? `${pending} en cola` : 'Lista para descargar';
  }
}

function renderMeta() {
  $('#versionChip').textContent = `yt-dlp ${state.ytdlp || '—'}`;
  const chip = $('#cookieChip');
  chip.classList.toggle('on', state.cookies);
  $('#cookieText').textContent = state.cookies ? 'Sesión cargada' : 'Sin sesión';
  const cs = $('#cookieState');
  cs.classList.toggle('on', state.cookies);
  cs.textContent = state.cookies
    ? '✓ Encontré data/cookies.txt: se usa en cada descarga.'
    : 'No hay data/cookies.txt. Lo público funciona igual; para privado o con login, agrégalo:';
}

// ---------- sincronización ----------

let firstLoad = true;
async function loadState() {
  const s = await api('/api/state');
  if (firstLoad) {
    // El formato por defecto viene de Ajustes; después respeta lo que elija el usuario.
    firstLoad = false;
    const radio = $(`input[name="mode"][value="${s.settings.mode}"]`);
    if (radio) radio.checked = true;
  }
  state.items = new Map(s.items.map((i) => [i.id, i]));
  state.queue = s.queue;
  state.settings = s.settings;
  state.ytdlp = s.ytdlp;
  state.cookies = s.cookies;
  for (const id of cards.keys()) if (!state.items.has(id)) cards.delete(id);
  renderQualities();
  renderList();
  renderQueue();
  renderMeta();
}

function connect() {
  const es = new EventSource('/api/events');
  es.addEventListener('open', async () => {
    state.online = true;
    // Al (re)conectar se pide el estado completo por si se perdieron eventos.
    try { await loadState(); } catch { /* el siguiente open lo intenta otra vez */ }
  });
  es.addEventListener('error', () => {
    state.online = false;
    renderQueue();
  });
  es.addEventListener('item', (e) => {
    upsert(JSON.parse(e.data));
    renderQueue();
  });
  es.addEventListener('removed', (e) => {
    for (const id of JSON.parse(e.data).ids) {
      state.items.delete(id);
      cards.delete(id);
    }
    renderList();
    renderQueue();
  });
  es.addEventListener('queue', (e) => {
    state.queue = JSON.parse(e.data);
    renderQueue();
    renderList();
  });
  es.addEventListener('settings', (e) => {
    state.settings = JSON.parse(e.data);
  });
}

// ---------- ajustes ----------

function openSettings() {
  const dlg = $('#settings');
  $('#delay').value = state.settings.delay;
  $('#delayOut').textContent = `${state.settings.delay} s`;
  const fill = (select, list, value) => {
    select.replaceChildren(...list.map(([v, label]) => new Option(label, v, false, v === value)));
  };
  fill($('#defVideo'), QUALITIES.video, state.settings.video_quality);
  fill($('#defAudio'), QUALITIES.audio, state.settings.audio_quality);
  renderMeta();
  dlg.showModal();
}

async function saveSettings() {
  const body = {
    delay: Number($('#delay').value),
    mode: currentMode(),
    video_quality: $('#defVideo').value,
    audio_quality: $('#defAudio').value,
  };
  try {
    state.settings = await api('/api/settings', { method: 'PUT', body: JSON.stringify(body) });
    renderQualities();
    toast('Ajustes guardados', 'ok');
  } catch (err) {
    toast(err.message, 'error');
  }
}

// ---------- eventos ----------

function wire() {
  form.addEventListener('submit', submit);
  textarea.addEventListener('input', renderPreview);
  textarea.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit(e);
  });
  $$('input[name="mode"]').forEach((r) => r.addEventListener('change', renderQualities));

  $('#btnPaste').addEventListener('click', async () => {
    try {
      const text = await navigator.clipboard.readText();
      textarea.value = textarea.value ? `${textarea.value.trimEnd()}\n${text}` : text;
      renderPreview();
      textarea.focus();
    } catch {
      toast('El navegador no dio permiso para leer el portapapeles. Usa Ctrl+V.', 'warn');
    }
  });

  $$('#filters button').forEach((b) => b.addEventListener('click', () => setFilter(b.dataset.filter)));
  $$('#meters div').forEach((d) => d.addEventListener('click', () => setFilter(d.dataset.filter === 'active' ? 'all' : d.dataset.filter)));

  $('#btnPause').addEventListener('click', () => act(`/api/queue/${state.queue.paused ? 'resume' : 'pause'}`, 'POST'));
  $('#btnSkip').addEventListener('click', () => act('/api/queue/skip-wait', 'POST'));
  $('#btnRetryFailed').addEventListener('click', () => act('/api/queue/retry-failed', 'POST'));
  $('#btnClear').addEventListener('click', () => act('/api/queue/clear', 'POST'));

  $('#btnSettings').addEventListener('click', openSettings);
  $('#delay').addEventListener('input', (e) => { $('#delayOut').textContent = `${e.target.value} s`; });
  $('#settings').addEventListener('close', () => {
    if ($('#settings').returnValue === 'default') saveSettings();
  });

  // "/" enfoca el campo de links, como en un buscador.
  addEventListener('keydown', (e) => {
    if (e.key === '/' && !e.target.closest('input, textarea, select')) {
      e.preventDefault();
      textarea.focus();
    }
  });
}

wire();
renderQualities();
renderPreview();
connect();
