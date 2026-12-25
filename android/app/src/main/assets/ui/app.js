/* Giao diện Finder Tag. Chạy trong WebView, nói chuyện với Kotlin qua window.Native. */
'use strict';

// =================================================================== cầu nối
const _waiting = new Map();
let _seq = 0;

/** Gọi một hàm Python. Trả về Promise, ném lỗi nếu Python báo ok=false. */
function py(fn, ...args) {
  return new Promise((resolve, reject) => {
    const id = String(++_seq);
    _waiting.set(id, { resolve, reject, fn });
    try {
      Native.call(id, fn, JSON.stringify(args));
    } catch (e) {
      _waiting.delete(id);
      reject(new Error('Không gọi được lõi: ' + e));
    }
  });
}

window.__reply = function (id, text) {
  const w = _waiting.get(id);
  if (!w) return;
  _waiting.delete(id);
  let data;
  try { data = JSON.parse(text); }
  catch (e) { w.reject(new Error('Lõi trả về dữ liệu hỏng: ' + String(text).slice(0, 180))); return; }
  if (data && data.ok === false) {
    const err = new Error(data.error || 'Lỗi không rõ');
    err.code = data.code; err.data = data;
    w.reject(err);
  } else { w.resolve(data); }
};

window.__event = function (name, text) {
  let d = {};
  try { d = text ? JSON.parse(text) : {}; } catch (e) { d = { raw: text }; }
  if (name === 'cycle-done') { toast(d.note || 'Đã đọc xong'); refresh(); }
  else if (name === 'cycle-start') { setBusy(true, d.note || 'Đang đọc vị trí…'); }
  else if (name === 'cycle-end') { setBusy(false); refresh(); }
  else if (name === 'toast') { toast(d.msg || ''); }
  else if (name === 'login-done') { onLoginDone(d); }
};

// =================================================================== tiện ích
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function fmtDist(m) {
  if (m == null) return '—';
  return m >= 1000 ? (m / 1000).toFixed(2) + ' km' : Math.round(m) + ' m';
}
function fmtAgo(ts) {
  if (!ts) return 'chưa có';
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return 'vừa xong';
  if (s < 3600) return Math.round(s / 60) + ' phút trước';
  if (s < 86400) return Math.round(s / 3600) + ' giờ trước';
  return Math.round(s / 86400) + ' ngày trước';
}
function fmtTime(ts) {
  if (!ts) return '—';
  const d = new Date(ts * 1000);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

// "Dữ liệu cũ": quá stale_hours kể từ lần cuối thực sự có toạ độ.
// Tính theo STATE.now (giờ máy chủ lúc chụp snapshot) để không lệch theo đồng hồ WebView.
const STALE_COL = '#8b93a3';
function staleLimitSec() { return (Number(STATE.settings && STATE.settings.stale_hours) || 0) * 3600; }
function tagAgeSec(t) {
  if (!t || !t.last_seen_ts) return Infinity;
  const base = STATE.now || (Date.now() / 1000);
  return Math.max(0, base - t.last_seen_ts);
}
function isStale(t) {
  const lim = staleLimitSec();
  if (lim <= 0) return false;              // người dùng tắt kiểm tra "mất tin"
  if (!t || !t.last_seen_ts) return false; // chưa từng có vị trí: đã hiện "chưa có" riêng
  return tagAgeSec(t) >= lim;
}

let _toastTimer = null;
function toast(msg) {
  if (!msg) return;
  const el = $('#toast');
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => el.classList.add('hidden'), 3800);
}

function setBusy(on, text) {
  $('#busy').classList.toggle('hidden', !on);
  if (text) $('#busyText').textContent = text;
  $('#btnRefresh').classList.toggle('spin-now', !!on);
}

function banner(text, kind, actionLabel, action) {
  const el = $('#banner');
  if (!text) { el.classList.add('hidden'); el.innerHTML = ''; return; }
  el.className = 'banner' + (kind === 'bad' ? ' bad' : '');
  el.innerHTML = `<span>${esc(text)}</span>`;
  if (actionLabel) {
    const b = document.createElement('button');
    b.textContent = actionLabel;
    b.onclick = action;
    el.appendChild(b);
  }
}

function showError(e) {
  const m = (e && e.message) || String(e);
  if (e && e.code === 'auth') {
    banner(m, 'bad', 'Đăng nhập', () => { go('set'); });
  }
  toast(m.length > 150 ? m.slice(0, 150) + '…' : m);
}

// =================================================================== trạng thái
let STATE = { tags: [], settings: {}, auth: {}, events: [], checks: [], now: 0 };
let SYS = {};

const ZONE_STATE_TEXT = {
  inside: 'Trong vùng', outside: 'NGOÀI VÙNG',
  uncertain: 'Chưa chắc', unknown: 'Chưa rõ',
};

// =================================================================== hộp thoại trong app
// Thay confirm()/prompt() gốc của WebView (chúng chèn dòng "Trang tại …androidplatform.net").
function uiModal(opts) {
  return new Promise((resolve) => {
    const ov = document.createElement('div');
    ov.className = 'modal';
    const hasInput = opts.input !== undefined;
    ov.innerHTML = `<div class="modal-box" role="dialog" aria-modal="true">
      <h3>${esc(opts.title || '')}</h3>
      ${opts.body ? `<p>${esc(opts.body)}</p>` : ''}
      ${hasInput ? `<input type="text" placeholder="${esc(opts.placeholder || '')}">` : ''}
      <div class="modal-acts">
        <button class="btn ghost small cancel">${esc(opts.cancelText || 'Huỷ')}</button>
        <button class="btn small ${opts.danger ? 'red' : ''} ok">${esc(opts.okText || 'OK')}</button>
      </div></div>`;
    document.body.appendChild(ov);
    const inp = ov.querySelector('input');
    const done = (val) => { ov.remove(); resolve(val); };
    ov.querySelector('.cancel').onclick = () => done(hasInput ? null : false);
    ov.querySelector('.ok').onclick = () => done(hasInput ? (inp ? inp.value.trim() : '') : true);
    ov.onclick = (e) => { if (e.target === ov) done(hasInput ? null : false); };
    if (inp) { setTimeout(() => inp.focus(), 60);
      inp.onkeydown = (e) => { if (e.key === 'Enter') ov.querySelector('.ok').click(); }; }
  });
}
const askConfirm = (title, body, opts = {}) =>
  uiModal({ title, body, okText: opts.okText, cancelText: opts.cancelText, danger: opts.danger });
const askPrompt = (title, body, placeholder) =>
  uiModal({ title, body, input: '', placeholder });

// Cảnh báo hiện MỘT LẦN khi mở app lần đầu. Nhắc rõ app không chính thức, dùng cơ
// chế không được Google hỗ trợ, và giữ khoá đăng nhập đặc quyền cao ngay trên máy —
// nên dùng tài khoản phụ. Lưu cờ đã-đọc trong localStorage (WebView đã bật DOM
// storage). Không huỷ được bằng nút Huỷ hay bấm nền: buộc đọc rồi mới vào app.
const DISCLAIMER_KEY = 'ft_disclaimer_ack_v1';

// khối "mời ly cà phê" (tuỳ tâm) — dùng chung cho thông báo lần-đầu và màn Cài đặt
function donateBlock() {
  return `<div class="donate">
    <img class="qr" src="donate-qr.svg" alt="VietQR TPBank 0350 9540 701 LE CHI HIEU">
    <div class="donate-bank">TPBank · 0350 9540 701 · LE CHI HIEU</div>
  </div>`;
}
function maybeShowDisclaimer() {
  try { if (localStorage.getItem(DISCLAIMER_KEY) === '1') return; } catch (e) { /* storage tắt: cứ hiện */ }
  const ov = document.createElement('div');
  ov.className = 'modal';
  ov.style.zIndex = '2100';   // trên cả màn khởi động (#boot=1900) lẫn toast (2000)
  ov.innerHTML = `<div class="modal-box" role="dialog" aria-modal="true">
    <h3>Trước khi dùng</h3>
    <p><b>Finder Tag là app không chính thức.</b> App đọc vị trí thẻ qua mạng Find Hub
    của Google bằng cách <b>Google không hỗ trợ</b>, nên có thể ngừng chạy bất cứ lúc
    nào nếu Google thay đổi.<br><br>
    Để đọc được vị trí, app lưu <b>khoá đăng nhập đặc quyền cao</b> của tài khoản Google
    ngay trên máy này; khoá đó truy cập được nhiều dịch vụ Google của bạn. Vì vậy:<br>
    · Nên đăng nhập bằng một <b>tài khoản Google phụ</b>, không phải tài khoản chính.<br>
    · Đừng dùng app để theo dõi người khác, hay cho việc cần độ tin cậy cao (an toàn
    xe cộ, con người).<br><br>
    Mã nguồn công khai, giấy phép GPL-3.0. Bạn tự chịu trách nhiệm khi sử dụng.</p>
    <hr class="sep">
    <p class="donate-invite">App miễn phí, mã nguồn mở. Nếu thấy hữu ích,
    mời tác giả ly cà phê — hoàn toàn tuỳ tâm.</p>
    ${donateBlock()}
    <div class="modal-acts">
      <button class="btn ok">Tôi đã hiểu</button>
    </div></div>`;
  document.body.appendChild(ov);
  ov.querySelector('.ok').onclick = () => {
    try { localStorage.setItem(DISCLAIMER_KEY, '1'); } catch (e) { /* bỏ qua */ }
    ov.remove();
  };
}

// =================================================================== điều hướng
function go(v) {
  $$('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.v === v));
  $$('.view').forEach((s) => s.classList.toggle('hidden', s.id !== 'view-' + v));
  if (v === 'map') setTimeout(() => { ensureMap(); if (trackState.id) drawTrack(); else drawMap(); }, 30);
}
$$('#tabs button').forEach((b) => b.onclick = () => {
  if (b.dataset.v === 'map' && trackState.id) {   // rời chế độ hành trình → xem tổng quan mọi thẻ
    clearTrackState();
    const sel = $('#mapFocus'); if (sel) sel.value = '*';
  }
  go(b.dataset.v);
});

// Biểu tượng nhận dạng theo loại thẻ (chỉ hiển thị — như Google Find Hub tự gán
// theo loại thiết bị). Suy từ kind + tên thẻ; không khớp thì dùng icon thẻ chung.
function tagIcon(t) {
  if (t && t.kind === 'phone') return 'ic-phone';
  const s = (((t && t.name) || '') + ' ' + ((t && t.kind) || '')).toLowerCase();
  const rules = [
    [/chìa|khoá|khóa|\bkey\b|keys/, 'ic-key'],
    [/ô ?tô|\boto\b|xe hơi|xe hoi|\bcar\b|\bauto\b/, 'ic-car'],
    [/xe máy|xe may|mô ?tô|\bmoto\b|motorbike|honda|yamaha|vespa|\bsh\b|vision|wave|lead/, 'ic-motorbike'],
    [/xe đạp|xe dap|bicycle|pedal|\bbike\b/, 'ic-bike'],
    [/ba ?lô|ba ?lo|balo|backpack|túi|\bbag\b|cặp sách/, 'ic-bag'],
    [/\bví\b|wallet|bóp/, 'ic-wallet'],
    [/vali|va li|luggage|hành lý|hanh ly|suitcase/, 'ic-luggage'],
    [/tai nghe|headphone|headset|airpod|earbud|\bbuds\b/, 'ic-headphones'],
    [/điện thoại|dien thoai|phone|smartphone|tablet|ipad/, 'ic-phone'],
    [/chó|mèo|\bpet\b|thú cưng|thu cung|\bcún\b|boss/, 'ic-pet'],
  ];
  for (const [re, ic] of rules) if (re.test(s)) return ic;
  return 'ic-tag';
}

// Nguồn của một vị trí, suy từ TRƯỜNG status của báo cáo (KHÔNG dùng cờ isOwnReport
// vì nó không đáng tin — Google đặt own=true cho cả báo cáo tổng hợp). Vị trí một
// thẻ thụ động đến từ: một máy Android lạ đi ngang bắt được thẻ (CROWDSOURCED),
// hoặc trung bình nhiều lần thấy như vậy — tính trên máy chủ sở hữu rồi tải ngược
// lên (AGGREGATED), hoặc lần thấy gần nhất đã lưu (LAST_KNOWN, có thể đã cũ).
// Trả về hậu tố kèm dấu phân cách để ghép vào dòng mô tả, hoặc '' nếu không rõ.
function srcSuffix(status, sep) {
  const s = status === 'CROWDSOURCED' ? 'máy gần đó vừa thấy'
    : status === 'AGGREGATED' ? 'tổng hợp từ máy gần đó'
    : status === 'LAST_KNOWN' ? 'vị trí biết gần nhất' : '';
  return s ? (sep || ' · ') + s : '';
}

// =================================================================== màn hình THẺ
function renderTags() {
  const host = $('#tagList');
  const tags = STATE.tags || [];
  if (!tags.length) {
    host.innerHTML = `<div class="empty">Chưa có thẻ nào.<br>
      Bấm nút bên dưới để lấy danh sách từ tài khoản Google.</div>`;
    $('#tagsHint').textContent = '';
    return;
  }
  host.innerHTML = tags.map((t) => {
    const st = t.state || 'unknown';
    const stale = isStale(t);
    const hasZone = t.zone && t.zone.radius_m;
    const pills = [];
    if (stale)
      pills.push(`<span class="pill stale">Dữ liệu cũ · ${fmtAgo(t.last_seen_ts)}</span>`);
    if (hasZone) {
      pills.push(`<span class="pill ${stale ? 'stale-state' : st}">${
        (stale ? 'Lần cuối: ' : '') + (ZONE_STATE_TEXT[st] || st)}</span>`);
      pills.push(`<span class="pill">${esc(t.zone.name || 'vùng')} · bán kính ${fmtDist(t.zone.radius_m)}</span>`);
      if (t.last_distance_m != null)
        pills.push(`<span class="pill">cách tâm ${fmtDist(t.last_distance_m)}</span>`);
    } else {
      pills.push('<span class="pill unknown">Chưa đặt vùng</span>');
    }
    if (t.last_accuracy != null) pills.push(`<span class="pill">sai số ±${fmtDist(t.last_accuracy)}</span>`);
    if (t.kind === 'phone') pills.push('<span class="pill">điện thoại, không phải thẻ</span>');
    if (t.missing) pills.push('<span class="pill missing">Google không còn liệt kê</span>');
    if (t.fail_streak) pills.push(`<span class="pill missing">${t.fail_streak} lượt hỏng</span>`);
    return `<div class="tag ${t.enabled ? '' : 'off'}${stale ? ' stale' : ''}" data-id="${esc(t.id)}">
      <div class="tag-head">
        <div class="tag-ic"><svg class="ic" aria-hidden="true"><use href="#${tagIcon(t)}"/></svg></div>
        <div style="flex:1 1 auto;min-width:0">
          <div class="tag-name">${esc(t.name || t.id.slice(0, 8))}</div>
          <div class="tag-sub">Vị trí mới nhất: ${fmtAgo(t.last_seen_ts)}${
            t.last_seen_ts ? ' · ' + fmtTime(t.last_seen_ts) : ''}${
            srcSuffix(t.last_status)}</div>
        </div>
        <label class="sw"><input type="checkbox" data-act="toggle" ${t.enabled ? 'checked' : ''}><i></i></label>
      </div>
      <div class="tag-body">${pills.join('')}</div>
      <div class="tag-acts">
        <button class="btn small" data-act="locate">Đọc ngay</button>
        <button class="btn small ghost" data-act="zone">${hasZone ? 'Sửa vùng' : 'Đặt vùng'}</button>
        <button class="btn small ghost" data-act="hist">Lịch sử</button>
        ${t.last_lat != null ? '<button class="btn small ghost" data-act="maps">Mở bản đồ</button>' : ''}
      </div>
    </div>`;
  }).join('');

  host.querySelectorAll('.tag').forEach((card) => {
    const id = card.dataset.id;
    card.querySelectorAll('[data-act]').forEach((el) => {
      const act = el.dataset.act;
      if (act === 'toggle') {
        el.onchange = async () => {
          try { await py('set_tag', id, JSON.stringify({ enabled: el.checked })); await refresh(); }
          catch (e) { showError(e); el.checked = !el.checked; }
        };
      } else {
        el.onclick = () => tagAction(act, id);
      }
    });
  });

  const on = tags.filter((t) => t.enabled).length;
  const iv = STATE.settings.interval_minutes || 30;
  $('#tagsHint').textContent =
    `Đang theo dõi ${on}/${tags.length} thẻ, mỗi ${iv} phút một lượt. ` +
    (STATE.last_cycle ? `Lượt gần nhất: ${fmtAgo(STATE.last_cycle)}.` : 'Chưa chạy lượt nào.');
}

async function tagAction(act, id) {
  const t = STATE.tags.find((x) => x.id === id);
  if (!t) return;
  if (act === 'zone') return openZone(t);
  if (act === 'hist') return showTrack(t);
  if (act === 'maps') {
    if (t.last_lat != null)
      Native.openUrl(`https://www.google.com/maps/search/?api=1&query=${t.last_lat},${t.last_lon}`);
    return;
  }
  if (act === 'locate') {
    const before = t.last_seen_ts || 0;
    setBusy(true, `Đang hỏi Google vị trí "${t.name}"…\nViệc này có thể mất tới một phút.`);
    try {
      const r = await py('run_cycle', id);
      const res = (r.results || [])[0];
      await refresh();
      const nt = (STATE.tags || []).find((x) => x.id === id) || t;
      const gotNew = (nt.last_seen_ts || 0) > before;
      if (!gotNew)
        toast(`${t.name}: lượt đọc KHÔNG có vị trí mới. ` +
          (nt.last_seen_ts ? `Vị trí trên bản đồ vẫn từ ${fmtAgo(nt.last_seen_ts)}.`
                           : 'Chưa có vị trí nào cho thẻ này.'));
      else
        toast(res ? `${t.name}: ${res.message}` : (r.note || 'Xong'));
    } catch (e) { showError(e); }
    finally { setBusy(false); }
  }
}

$('#btnSync').onclick = async () => {
  setBusy(true, 'Đang lấy danh sách thẻ từ Google…');
  try {
    const r = await py('refresh_tags');
    const phones = r.count - (r.tags_count || 0);
    toast(`Google trả về ${r.count} thiết bị` +
      (phones ? ` (${r.tags_count} thẻ, ${phones} điện thoại)` : '') + '.' +
      (r.count ? ' Bật công tắc cho thẻ nào cần theo dõi.' : ''));
    await refresh();
  } catch (e) { showError(e); }
  finally { setBusy(false); }
};

$('#btnRefresh').onclick = async () => {
  const on = (STATE.tags || []).filter((t) => t.enabled);
  if (!on.length) { toast('Chưa bật theo dõi thẻ nào.'); return; }
  const before = new Map(on.map((t) => [t.id, t.last_seen_ts || 0]));
  setBusy(true, `Đang đọc vị trí ${on.length} thẻ…\nMỗi thẻ có thể mất tới một phút.`);
  try {
    const r = await py('run_cycle');
    const bad = (r.results || []).filter((x) => !x.ok).length;
    const later = (r.skipped || []).length;
    await refresh();
    const noNew = (STATE.tags || []).filter(
      (t) => t.enabled && before.has(t.id) && (t.last_seen_ts || 0) <= before.get(t.id)).length;
    toast((bad ? `Xong, ${bad}/${r.results.length} thẻ không đọc được.`
               : `Xong ${(r.results || []).length} thẻ.` +
                 (r.alerts && r.alerts.length ? ` ${r.alerts.length} cảnh báo.` : '')) +
          (later ? ` Còn ${later} thẻ để lượt sau.` : '') +
          (noNew ? ` ${noNew} thẻ không có vị trí mới.` : ''));
  } catch (e) { showError(e); }
  finally { setBusy(false); }
};

// =================================================================== BẢN ĐỒ
let MAP = null, LAYERS = {}, satellite = false, mapDrawn = [];
let trackState = { id: null, hours: 72, name: '' };
const ROUTE_COL = '#5aa9ff';
const TILES = {
  street: ['https://mt1.google.com/vt/lyrs=m&x={x}&y={y}&z={z}&hl=vi',
    'Nền bản đồ: Google'],
  sat: ['https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}&hl=vi',
    'Ảnh vệ tinh: Google'],
};
// unknown (chưa đặt vùng / chưa rõ) = xanh dương "đang theo dõi"; xám (STALE_COL) chỉ dành cho mất tín hiệu
const STATE_COL = { outside: '#ff5a5f', inside: '#3ddc97', uncertain: '#ffb020', unknown: '#4c8dff' };
const stateCol = (s) => STATE_COL[s] || STATE_COL.unknown;

function ensureMap() {
  if (MAP) { MAP.invalidateSize(); return MAP; }
  MAP = L.map('map', { zoomControl: false, attributionControl: true })
    .setView([10.7769, 106.7009], 13);
  L.control.zoom({ position: 'bottomleft' }).addTo(MAP);
  LAYERS.tile = L.tileLayer(TILES.street[0], { maxZoom: 20, attribution: TILES.street[1] }).addTo(MAP);
  LAYERS.items = L.layerGroup().addTo(MAP);
  LAYERS.route = L.layerGroup().addTo(MAP);
  return MAP;
}

function pinIcon(color, cls, glyph) {
  const g = glyph ? `<svg class="pin-g" aria-hidden="true"><use href="#${glyph}"/></svg>` : '';
  return L.divIcon({ className: '',
    html: `<div class="pin${glyph ? ' big' : ''} ${cls || ''}" style="background:${color};color:${color}">${g}</div>`,
    iconSize: glyph ? [32, 32] : [16, 16], iconAnchor: glyph ? [16, 16] : [8, 8] });
}
function dotIcon(color, opacity) {
  return L.divIcon({ className: '',
    html: `<div class="dotm" style="background:${color};opacity:${opacity}"></div>`,
    iconSize: [9, 9], iconAnchor: [4.5, 4.5] });
}
function startIcon() {
  return L.divIcon({ className: '', html: '<div class="startm"></div>',
    iconSize: [14, 14], iconAnchor: [7, 7] });
}
function haversine(a, b) {
  const R = 6371000, toR = Math.PI / 180;
  const dLa = (b[0] - a[0]) * toR, dLo = (b[1] - a[1]) * toR;
  const h = Math.sin(dLa / 2) ** 2 +
    Math.cos(a[0] * toR) * Math.cos(b[0] * toR) * Math.sin(dLo / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

function drawZone(t, col) {
  if (!(t.zone && t.zone.radius_m)) return null;
  L.circle([t.zone.lat, t.zone.lon], {
    radius: t.zone.radius_m, color: col, weight: 2, opacity: .85,
    fillColor: col, fillOpacity: .1,
  }).bindPopup(`<b>${esc(t.zone.name || 'Vùng')}</b><br>${esc(t.name)}<br>bán kính ${fmtDist(t.zone.radius_m)}`)
    .addTo(LAYERS.items);
  L.circleMarker([t.zone.lat, t.zone.lon], { radius: 3, color: col, fillOpacity: 1, weight: 1 })
    .addTo(LAYERS.items);
  return L.latLng(t.zone.lat, t.zone.lon).toBounds(t.zone.radius_m * 2.4);
}

// Tổng quan: mọi thẻ (hoặc thẻ đang lọc) với vùng + vị trí mới nhất.
function drawMap() {
  if (!MAP) return;
  LAYERS.items.clearLayers();
  LAYERS.route.clearLayers();
  mapDrawn = [];
  const bounds = [];
  const focus = $('#mapFocus').value;
  (STATE.tags || []).forEach((t) => {
    if (focus && focus !== '*' && t.id !== focus) return;
    const stale = isStale(t);
    const col = stale ? STALE_COL : stateCol(t.state);
    const zb = drawZone(t, stateCol(t.state));
    if (zb) bounds.push(zb);
    if (t.last_lat != null) {
      if (t.last_accuracy)
        L.circle([t.last_lat, t.last_lon], { radius: t.last_accuracy, color: col,
          weight: 1, opacity: .4, fillColor: col, fillOpacity: .07 }).addTo(LAYERS.items);
      L.marker([t.last_lat, t.last_lon], { icon: pinIcon(col, stale ? 'stale' : '', tagIcon(t)) })
        .bindPopup(`<b>${esc(t.name)}</b><br>` +
          (stale ? `<span style="color:#d08b00;font-weight:650">DỮ LIỆU CŨ — có thể không còn ở đây</span><br>` : '') +
          `${stale ? 'Lần cuối: ' : ''}${ZONE_STATE_TEXT[t.state] || ''}<br>` +
          `${fmtTime(t.last_seen_ts)} (${fmtAgo(t.last_seen_ts)})<br>` +
          (t.last_distance_m != null ? `cách tâm ${fmtDist(t.last_distance_m)}<br>` : '') +
          (t.last_accuracy ? `sai số ±${fmtDist(t.last_accuracy)}` : ''))
        .addTo(LAYERS.items);
      bounds.push(L.latLng(t.last_lat, t.last_lon).toBounds(Math.max(t.last_accuracy || 0, 120) * 2.4));
      mapDrawn.push(t);
    }
  });
  if (bounds.length) {
    let b = bounds[0];
    bounds.slice(1).forEach((x) => { b = b.extend(x); });
    MAP.fitBounds(b, { padding: [50, 50], maxZoom: 17 });
  }
}

// Mở hành trình một thẻ: nhảy sang bản đồ rồi vẽ đường đi.
function showTrack(t) {
  trackState = { id: t.id, hours: trackState.hours || 72, name: t.name || '' };
  const panel = $('#trackPanel');
  if (panel) panel.classList.remove('hidden');
  $('#trackTitle').textContent = 'Hành trình · ' + (t.name || '');
  $('#trackSub').textContent = 'Đang tải…';
  $$('#trackWin button').forEach((b) => b.classList.toggle('on', Number(b.dataset.h) === trackState.hours));
  go('map');   // go() thấy trackState.id nên sẽ gọi drawTrack()
}

function clearTrackState() {
  trackState.id = null;
  const panel = $('#trackPanel');
  if (panel) panel.classList.add('hidden');
}

// Vẽ đường đi: đoạn mờ dần theo tuổi (cũ mờ, mới rõ), có điểm đầu/cuối.
async function drawTrack() {
  ensureMap();
  if (!trackState.id) { drawMap(); return; }
  LAYERS.items.clearLayers();
  LAYERS.route.clearLayers();
  const t = (STATE.tags || []).find((x) => x.id === trackState.id);
  const col = stateCol(t ? t.state : 'unknown');
  const stale = t ? isStale(t) : false;
  const liveCol = stale ? STALE_COL : col;
  const liveCls = stale ? 'stale' : 'live';
  const sel = $('#mapFocus'); if (sel) sel.value = trackState.id;
  const bounds = [];
  if (t) { const zb = drawZone(t, col); if (zb) bounds.push(zb); }

  let pts = [];
  try {
    const r = await py('track', trackState.id, trackState.hours);
    pts = (r.points || []).filter((p) => p.lat != null && p.lon != null);
  } catch (e) { $('#trackSub').textContent = (e.message || String(e)); }

  const coords = pts.map((p) => [p.lat, p.lon]);
  let dist = 0;
  for (let i = 1; i < coords.length; i++) {
    const frac = coords.length > 2 ? i / (coords.length - 1) : 1;
    L.polyline([coords[i - 1], coords[i]], {
      color: ROUTE_COL, weight: 4, opacity: 0.22 + 0.73 * frac, lineCap: 'round', lineJoin: 'round',
    }).addTo(LAYERS.route);
    dist += haversine(coords[i - 1], coords[i]);
  }
  pts.forEach((p, i) => {
    bounds.push(L.latLng(p.lat, p.lon).toBounds(80));
    if (i === pts.length - 1) return;               // điểm cuối dùng pin riêng
    const frac = pts.length > 1 ? i / (pts.length - 1) : 1;
    L.marker([p.lat, p.lon], { icon: dotIcon(ROUTE_COL, 0.35 + 0.6 * frac) })
      .bindPopup(`<b>${fmtTime(p.ts)}</b><br>${fmtAgo(p.ts)}` +
        (p.semantic ? '<br>' + esc(p.semantic) : '') +
        (p.accuracy ? '<br>sai số ±' + fmtDist(p.accuracy) : '') +
        srcSuffix(p.status, '<br>'))
      .addTo(LAYERS.route);
  });
  if (pts.length > 1)
    L.marker(coords[0], { icon: startIcon() })
      .bindPopup(`<b>Bắt đầu</b><br>${fmtTime(pts[0].ts)} · ${fmtAgo(pts[0].ts)}`)
      .addTo(LAYERS.route);
  if (pts.length) {
    const last = pts[pts.length - 1], lc = coords[coords.length - 1];
    if (last.accuracy)
      L.circle(lc, { radius: last.accuracy, color: liveCol, weight: 1, opacity: .4,
        fillColor: liveCol, fillOpacity: .07 }).addTo(LAYERS.route);
    L.marker(lc, { icon: pinIcon(liveCol, liveCls, tagIcon(t || trackState)) })
      .bindPopup(`<b>${esc(trackState.name)}</b><br>` +
        (stale ? `<span style="color:#d08b00;font-weight:650">DỮ LIỆU CŨ</span><br>` : '') +
        `Mới nhất · ${fmtTime(last.ts)}<br>${fmtAgo(last.ts)}`)
      .addTo(LAYERS.route);
  } else if (t && t.last_lat != null) {
    L.marker([t.last_lat, t.last_lon], { icon: pinIcon(liveCol, liveCls, tagIcon(t)) }).addTo(LAYERS.route);
    bounds.push(L.latLng(t.last_lat, t.last_lon).toBounds(240));
  }

  const winTxt = trackState.hours >= 168 ? '7 ngày'
    : trackState.hours >= 72 ? '72 giờ' : trackState.hours + ' giờ';
  if (pts.length) {
    const km = dist >= 1000 ? (dist / 1000).toFixed(dist >= 10000 ? 0 : 1) + ' km'
      : Math.round(dist) + ' m';
    $('#trackSub').textContent =
      `${pts.length} điểm · ~${km} · ${fmtTime(pts[0].ts)} → ${fmtTime(pts[pts.length - 1].ts)}`;
  } else {
    $('#trackSub').textContent = `Không có điểm nào trong ${winTxt}.`;
  }
  if (bounds.length) {
    let b = bounds[0];
    bounds.slice(1).forEach((x) => { b = b.extend(x); });
    MAP.fitBounds(b, { padding: [55, 55], maxZoom: 17 });
  }
}

function fillFocus() {
  const sel = $('#mapFocus');
  const cur = sel.value || (trackState.id || '*');
  sel.innerHTML = '<option value="*">Tất cả thẻ</option>' +
    (STATE.tags || []).map((t) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join('');
  sel.value = (STATE.tags || []).some((t) => t.id === cur) ? cur : '*';
  sel.onchange = () => { clearTrackState(); drawMap(); };   // chọn tay = xem tổng quan
}
function redrawMap() { if (trackState.id) drawTrack(); else drawMap(); }
$('#btnFit').onclick = redrawMap;
$('#btnLayer').onclick = () => {
  satellite = !satellite;
  const k = satellite ? 'sat' : 'street';
  LAYERS.tile.setUrl(TILES[k][0]);
  LAYERS.tile.options.attribution = TILES[k][1];
  MAP.attributionControl.removeAttribution(TILES[satellite ? 'street' : 'sat'][1]);
  MAP.attributionControl.addAttribution(TILES[k][1]);
  $('#btnLayer').textContent = satellite ? 'Bản đồ' : 'Vệ tinh';
};
$$('#trackWin button').forEach((b) => b.onclick = () => {
  trackState.hours = Number(b.dataset.h);
  $$('#trackWin button').forEach((x) => x.classList.toggle('on', x === b));
  if (trackState.id) drawTrack();
});
$('#trackClose').onclick = () => {
  clearTrackState();
  const sel = $('#mapFocus'); if (sel) sel.value = '*';
  drawMap();
};
$('#trackList').onclick = () => {
  const t = (STATE.tags || []).find((x) => x.id === trackState.id);
  if (t) openHist(t);
};

// =================================================================== VÙNG AN TOÀN
let zoneMap = null, zoneMarker = null, zoneCircle = null, zoneTag = null, zoneCenter = null;

function openZone(t) {
  zoneTag = t;
  const z = t.zone || {};
  zoneCenter = (z.lat != null) ? { lat: z.lat, lon: z.lon }
    : (t.last_lat != null ? { lat: t.last_lat, lon: t.last_lon } : null);
  $('#zoneTitle').textContent = 'Vùng của ' + (t.name || 'thẻ');
  $('#zoneName').value = z.name || '';
  $('#zoneRadius').value = z.radius_m || 150;
  $('#zoneRadiusLabel').textContent = fmtDist(Number($('#zoneRadius').value));
  $('#zoneSheet').classList.remove('hidden');

  setTimeout(() => {
    if (!zoneMap) {
      zoneMap = L.map('zoneMap', { zoomControl: true, attributionControl: false })
        .setView([10.7769, 106.7009], 15);
      L.tileLayer(TILES.street[0], { maxZoom: 19 }).addTo(zoneMap);
      zoneMap.on('click', (e) => setZoneCenter(e.latlng.lat, e.latlng.lng));
    }
    zoneMap.invalidateSize();
    if (zoneCenter) setZoneCenter(zoneCenter.lat, zoneCenter.lon, true);
    else zoneHintText();
  }, 60);
}

function zoneHintText() {
  $('#zoneHint').textContent = zoneCenter
    ? `Tâm: ${zoneCenter.lat.toFixed(6)}, ${zoneCenter.lon.toFixed(6)}. Chạm chỗ khác để dời.`
    : 'Chạm lên bản đồ để đặt tâm vùng.';
}

function setZoneCenter(lat, lon, fit) {
  zoneCenter = { lat, lon };
  const r = Number($('#zoneRadius').value);
  if (!zoneMarker) {
    zoneMarker = L.marker([lat, lon], { icon: pinIcon('#7c9cff'), draggable: true }).addTo(zoneMap);
    zoneMarker.on('dragend', () => {
      const p = zoneMarker.getLatLng();
      setZoneCenter(p.lat, p.lng);
    });
    zoneCircle = L.circle([lat, lon], { radius: r, color: '#7c9cff', weight: 2,
      fillColor: '#7c9cff', fillOpacity: .13 }).addTo(zoneMap);
  } else {
    zoneMarker.setLatLng([lat, lon]);
    zoneCircle.setLatLng([lat, lon]).setRadius(r);
  }
  if (fit) zoneMap.fitBounds(L.latLng(lat, lon).toBounds(r * 3), { maxZoom: 18 });
  zoneHintText();
}

$('#zoneRadius').oninput = () => {
  const r = Number($('#zoneRadius').value);
  $('#zoneRadiusLabel').textContent = fmtDist(r);
  if (zoneCircle) zoneCircle.setRadius(r);
};
$('#zoneCancel').onclick = () => $('#zoneSheet').classList.add('hidden');
$('#zoneLast').onclick = () => {
  if (zoneTag && zoneTag.last_lat != null) {
    setZoneCenter(zoneTag.last_lat, zoneTag.last_lon, true);
    toast('Đã đặt tâm theo vị trí thẻ gần nhất.');
  } else toast('Thẻ này chưa có vị trí nào.');
};
$('#zoneHere').onclick = () => {
  toast('Đang lấy vị trí máy…');
  navigator.geolocation.getCurrentPosition(
    (p) => { setZoneCenter(p.coords.latitude, p.coords.longitude, true); toast('Đã lấy vị trí máy.'); },
    (e) => toast('Không lấy được vị trí máy: ' + (e.message || e.code) +
                 '. Cần bật quyền vị trí cho app.'),
    { enableHighAccuracy: true, timeout: 20000, maximumAge: 60000 });
};
$('#zoneClear').onclick = async () => {
  if (!zoneTag) return;
  try {
    await py('set_tag', zoneTag.id, JSON.stringify({ zone: null }));
    $('#zoneSheet').classList.add('hidden');
    toast('Đã bỏ vùng. Thẻ này không còn bị cảnh báo.');
    await refresh();
  } catch (e) { showError(e); }
};
$('#zoneSave').onclick = async () => {
  if (!zoneTag) return;
  if (!zoneCenter) { toast('Chưa đặt tâm vùng. Chạm lên bản đồ trước.'); return; }
  const zone = {
    name: ($('#zoneName').value || '').trim() || 'Vùng an toàn',
    lat: zoneCenter.lat, lon: zoneCenter.lon,
    radius_m: Number($('#zoneRadius').value),
  };
  try {
    await py('set_tag', zoneTag.id, JSON.stringify({ zone, enabled: true }));
    $('#zoneSheet').classList.add('hidden');
    toast(`Đã lưu vùng "${zone.name}", bán kính ${fmtDist(zone.radius_m)}.`);
    await refresh();
  } catch (e) { showError(e); }
};

// =================================================================== LỊCH SỬ
async function openHist(t) {
  $('#histTitle').textContent = 'Lịch sử ' + (t.name || '');
  $('#histBody').innerHTML = '<div class="empty">Đang đọc…</div>';
  $('#histSheet').classList.remove('hidden');
  try {
    const r = await py('history', t.id, 120);
    const pts = r.points || [];
    if (!pts.length) { $('#histBody').innerHTML = '<div class="empty">Chưa có vị trí nào.</div>'; return; }
    $('#histBody').innerHTML = pts.map((p) => {
      const where = p.semantic ? esc(p.semantic)
        : (p.lat != null ? `${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}` : '—');
      const st = p.zone_state ? `<span class="pill ${p.zone_state}">${
        ZONE_STATE_TEXT[p.zone_state] || p.zone_state}</span>` : '';
      return `<div class="ev ${p.zone_state || ''}">
        <div class="ev-t">${fmtTime(p.ts)}<span>${fmtAgo(p.ts)}</span></div>
        <div class="ev-m">${where}${p.accuracy ? ' · ±' + fmtDist(p.accuracy) : ''}${
          p.distance_m != null ? ' · cách tâm ' + fmtDist(p.distance_m) : ''}${
          srcSuffix(p.status)}</div>
        <div class="tag-body">${st}</div></div>`;
    }).join('');
  } catch (e) {
    $('#histBody').innerHTML = `<div class="empty">${esc(e.message || e)}</div>`;
  }
}
$('#histCancel').onclick = () => $('#histSheet').classList.add('hidden');

// =================================================================== NHẬT KÝ
let logKind = 'events';
$$('#logSeg button').forEach((b) => b.onclick = () => {
  logKind = b.dataset.k;
  $$('#logSeg button').forEach((x) => x.classList.toggle('on', x === b));
  renderLog();
});

function renderLog() {
  const host = $('#logList');
  const nameOf = (id) => {
    const t = (STATE.tags || []).find((x) => x.id === id);
    return t ? t.name : (id ? id.slice(0, 8) : 'chung');
  };
  if (logKind === 'events') {
    const evs = STATE.events || [];
    if (!evs.length) { host.innerHTML = '<div class="empty">Chưa có cảnh báo nào.</div>'; return; }
    host.innerHTML = evs.map((e) => `<div class="ev ${esc(e.kind)}">
      <div class="ev-t">${esc(e.title)}<span>${fmtAgo(e.at)}</span></div>
      <div class="ev-m">${esc(e.message)}</div>
      <div class="ev-m" style="color:var(--dim)">${fmtTime(e.at)} · ${esc(nameOf(e.tag_id))}</div>
    </div>`).join('');
  } else {
    const cs = STATE.checks || [];
    if (!cs.length) { host.innerHTML = '<div class="empty">Chưa chạy lượt đọc nào.</div>'; return; }
    host.innerHTML = cs.map((c) => `<div class="ev ${c.ok ? '' : 'fail'}">
      <div class="ev-t">${c.ok ? '✓' : '✕'} ${esc(nameOf(c.tag_id))}
        <span>${fmtAgo(c.fetched_at)}</span></div>
      <div class="ev-m">${esc(c.message || '')}</div>
      <div class="ev-m" style="color:var(--dim)">${fmtTime(c.fetched_at)} · ${
        c.n_reports} báo cáo · ${(c.took_ms / 1000).toFixed(1)} giây</div>
    </div>`).join('');
  }
}

// =================================================================== CÀI ĐẶT
function renderAuth() {
  const a = STATE.auth || {};
  const rows = [
    ['Tài khoản', a.username ? `<b>${esc(a.username)}</b>` : '<span class="bad">chưa đăng nhập</span>'],
    ['Quyền gọi API (bước 1)', a.aas_token ? '<span class="good">xong</span>' : '<span class="bad">chưa</span>'],
    ['Khoá mã hoá đầu cuối (bước 2)', a.shared_key ? '<span class="good">xong</span>' : '<span class="bad">chưa</span>'],
    ['Kênh nhận kết quả (FCM)', a.fcm_alive ? '<span class="good">đang mở</span>' : '<span class="warn">chưa mở</span>'],
  ];
  const steps = a.ready
    ? `<div class="row-actions">
         <button class="btn ghost small" id="btnLogin1">Đăng nhập lại</button>
         <button class="btn ghost small" id="btnLogin2">Lấy lại khoá mã hoá</button>
       </div>`
    : `<div class="row-actions">
         <button class="btn small" id="btnLogin1">${a.aas_token ? 'Làm lại bước 1' : 'Bước 1: Đăng nhập Google'}</button>
         ${a.aas_token ? '<button class="btn small" id="btnLogin2">Bước 2: Mở khoá mã hoá</button>'
                       : '<button class="btn small ghost" id="btnLogin2" disabled>Bước 2: Mở khoá mã hoá</button>'}
       </div>
       <p class="hint">Bước 1 cho phép app hỏi Google vị trí thẻ. Bước 2 lấy khoá để giải mã
       vị trí — Google không đọc được vị trí thẻ, chỉ máy bạn mới giải mã được.</p>`;
  $('#authBody').innerHTML =
    rows.map(([k, v]) => `<div class="kv"><span>${k}</span><span>${v}</span></div>`).join('') +
    steps +
    `<div class="row-actions"><button class="btn ghost small" id="btnImport">Dán secrets.json từ máy tính</button></div>`;

  const b1 = $('#btnLogin1'), b2 = $('#btnLogin2'), bi = $('#btnImport');
  if (b1) b1.onclick = () => Native.login('oauth');
  if (b2 && !b2.disabled) b2.onclick = async () => {
    try { const r = await py('vault_url'); Native.loginVault(r.url); }
    catch (e) { showError(e); }
  };
  if (bi) bi.onclick = async () => {
    const text = await askPrompt('Nhập secrets.json',
      'Dán toàn bộ nội dung file secrets.json lấy từ máy tính.', 'Dán vào đây…');
    if (!text) return;
    try { const r = await py('import_secrets', text); toast('Đã nhập: ' + r.imported.join(', ')); await refresh(); }
    catch (e) { showError(e); }
  };
}

function renderSys() {
  const s = SYS || {};
  const yn = (v, good, bad) => v ? `<span class="good">${good}</span>` : `<span class="warn">${bad}</span>`;
  $('#sysBody').innerHTML = [
    ['Thông báo', yn(s.notifications, 'được phép', 'đang bị tắt')],
    ['Tối ưu pin', s.batteryExempt ? '<span class="good">đã miễn</span>'
      : '<span class="warn">đang bị áp dụng</span>'],
    ['Lịch chạy nền', s.scheduled ? `<span class="good">mỗi ${s.scheduleMinutes} phút</span>`
      : '<span class="warn">chưa đặt</span>'],
    ['Lượt nền gần nhất', s.lastWorkerAt ? fmtAgo(s.lastWorkerAt / 1000) : 'chưa có'],
    ['Phiên bản', esc(s.version || '')],
  ].map(([k, v]) => `<div class="kv"><span>${k}</span><span>${v}</span></div>`).join('');
  $('#ver').textContent = `Finder Tag ${s.version || ''} · Python ${s.python || ''} · ` +
    `dữ liệu ở bộ nhớ riêng của app`;
}

function renderSettings() {
  const s = STATE.settings || {};
  const pick = (el, v) => { const o = Array.from(el.options).find((x) => Number(x.value) === Number(v)); if (o) el.value = o.value; };
  pick($('#setInterval'), s.interval_minutes);
  pick($('#setRemind'), s.remind_every_minutes);
  pick($('#setStale'), s.stale_hours);
  pick($('#setHistory'), s.history_days);
  $('#setOutside').value = s.outside_interval_minutes || 5;
  $('#setAccuracy').checked = !!s.use_accuracy;
  $('#setBack').checked = !!s.notify_back_inside;
}

async function saveSetting(patch, note) {
  try {
    await py('set_settings', JSON.stringify(patch));
    if ('interval_minutes' in patch) Native.setSchedule(Number(patch.interval_minutes));
    if (note) toast(note);
    await refresh();
  } catch (e) { showError(e); }
}
$('#setInterval').onchange = (e) => saveSetting({ interval_minutes: Number(e.target.value) },
  `Chu kỳ còn ${e.target.value} phút. Android có thể dời lượt chạy khi máy ngủ.`);
$('#setRemind').onchange = (e) => saveSetting({ remind_every_minutes: Number(e.target.value) });
$('#setStale').onchange = (e) => saveSetting({ stale_hours: Number(e.target.value) });
$('#setHistory').onchange = (e) => saveSetting({ history_days: Number(e.target.value) },
  Number(e.target.value) ? `Giữ lịch sử ${e.target.value} ngày.` : 'Giữ lịch sử không giới hạn (trần 20.000 điểm).');
$('#setOutside').onchange = (e) => {
  let v = Math.round(Number(e.target.value));
  if (!Number.isFinite(v) || v < 1) v = 5;
  v = Math.min(120, Math.max(2, v));   // sàn 2 phút, trần 120
  e.target.value = v;
  saveSetting({ outside_interval_minutes: v }, `Khi có thẻ ngoài vùng sẽ đọc lại mỗi ${v} phút.`);
};
$('#setAccuracy').onchange = (e) => saveSetting({ use_accuracy: e.target.checked });
$('#setBack').onchange = (e) => saveSetting({ notify_back_inside: e.target.checked });

$('#btnBattery').onclick = () => Native.requestBattery();
$('#btnNotifPerm').onclick = () => Native.requestNotif();
$('#btnBgSettings').onclick = () => Native.openBgSettings();
$('#btnTestAlert').onclick = () => { Native.testNotification(); toast('Đã bắn một thông báo thử.'); };

$('#btnSelfTest').onclick = async () => {
  const out = $('#diagOut');
  out.classList.remove('hidden');
  out.textContent = 'Đang chạy…';
  setBusy(true, 'Đang tự kiểm…');
  try {
    const r = await py('self_test');
    out.innerHTML = `<div class="steps">` + r.steps.map((s) =>
      `<div><i class="${s.ok ? 'good' : 'bad'}">${s.ok ? '✓' : '✕'}</i>
       <span>${esc(s.name)}${s.detail ? '<br><span style="color:var(--dim)">' + esc(s.detail) + '</span>' : ''}</span>
       <em>${s.ms} ms</em></div>`).join('') +
      `</div><div style="margin-top:8px;color:var(--mut)">${r.passed}/${r.total} đạt</div>`;
  } catch (e) { out.textContent = 'Lỗi: ' + (e.message || e); }
  finally { setBusy(false); }
};

$('#btnDiag').onclick = async () => {
  const out = $('#diagOut');
  out.classList.remove('hidden');
  out.textContent = 'Đang đọc…';
  try {
    const r = await py('diagnostics');
    const head = `Python ${r.python} · FCM ${r.fcm_alive ? 'đang mở' : 'chưa mở'}` +
      (r.throttle_wait ? ` · đang nghỉ ${r.throttle_wait}s` : '') + '\n' +
      `Thư mục dữ liệu: ${r.data_dir}\n` + '-'.repeat(40) + '\n';
    out.textContent = head + (r.log || []).map((l) =>
      `${fmtTime(l.at)} [${l.level}] ${l.msg}`).join('\n');
  } catch (e) { out.textContent = 'Lỗi: ' + (e.message || e); }
};

$('#btnSignOut').onclick = async () => {
  const ok = await askConfirm('Đăng xuất?',
    'Thao tác này xoá token và khoá mã hoá khỏi máy. Thẻ và vùng vẫn được giữ.',
    { okText: 'Đăng xuất', danger: true });
  if (!ok) return;
  try { await py('sign_out', false); toast('Đã đăng xuất.'); await refresh(); }
  catch (e) { showError(e); }
};

// =================================================================== đăng nhập
async function onLoginDone(d) {
  setBusy(true, 'Đang xử lý kết quả đăng nhập…');
  try {
    if (d.step === 'oauth' && d.token) {
      const r = await py('save_oauth_token', d.token);
      toast('Đăng nhập xong: ' + (r.email || 'đã lưu token'));
      banner('Còn bước 2: mở kho khoá mã hoá để app giải mã được vị trí thẻ.', '',
        'Làm ngay', async () => {
          try { const v = await py('vault_url'); Native.loginVault(v.url); }
          catch (e) { showError(e); }
        });
    } else if (d.step === 'vault' && d.keys) {
      await py('save_vault_keys', d.keys);
      toast('Đã lấy khoá mã hoá. Giờ bấm "Lấy danh sách thẻ từ Google".');
      banner('');
    } else if (d.error) {
      toast('Đăng nhập không xong: ' + d.error);
    } else {
      toast('Đã đóng màn hình đăng nhập.');
    }
    await refresh();
  } catch (e) { showError(e); }
  finally { setBusy(false); }
}

// =================================================================== nạp lại
let _refreshing = false;
let _booted = false;

function bootDone(errText) {
  const el = $('#boot');
  if (!el) return;
  if (errText) {
    $('#bootText').innerHTML = 'Không khởi động được lõi.<br><small>' + esc(errText) + '</small>';
    $('#bootRetry').classList.remove('hidden');
    $('#bootRetry').onclick = () => {
      $('#bootText').textContent = 'Đang thử lại…';
      $('#bootRetry').classList.add('hidden');
      refresh();
    };
    el.classList.remove('hidden');
  } else {
    el.classList.add('hidden');
    _booted = true;
  }
}

async function refresh() {
  if (_refreshing) return;
  _refreshing = true;
  try {
    STATE = await py('snapshot');
    bootDone();
    try { SYS = JSON.parse(Native.sysInfo()); } catch (e) { SYS = {}; }
    renderTags(); renderLog(); renderAuth(); renderSettings(); renderSys();
    fillFocus();
    if (!$('#view-map').classList.contains('hidden')) { ensureMap(); redrawMap(); }

    const a = STATE.auth || {};
    const dot = $('#healthDot');
    const outside = (STATE.tags || []).filter((t) => t.enabled && t.state === 'outside');
    const stale = (STATE.tags || []).filter((t) => t.enabled && isStale(t));
    dot.className = 'dot ' + (!a.ready ? 'bad' : outside.length ? 'warn' : stale.length ? 'warn' : 'ok');

    if (!a.ready) {
      banner('Chưa đăng nhập Google nên app chưa đọc được vị trí thẻ.', 'bad',
        'Đăng nhập', () => go('set'));
    } else if (outside.length) {
      banner(`${outside.length} thẻ đang ngoài vùng: ${outside.map((t) => t.name).join(', ')}`,
        'bad', 'Xem', () => go('tags'));
    } else if (stale.length) {
      banner(`${stale.length} thẻ chưa có vị trí mới quá ${STATE.settings.stale_hours || 0} giờ — ` +
        `vị trí trên bản đồ có thể đã cũ: ${stale.map((t) => t.name).join(', ')}`,
        '', 'Xem', () => go('tags'));
    } else if (SYS.notifications === false) {
      banner('Thông báo đang bị tắt, cảnh báo sẽ không hiện lên.', '', 'Bật',
        () => Native.requestNotif());
    } else if (SYS.batteryExempt === false) {
      banner('Android đang tối ưu pin cho app, lượt đọc trong nền có thể bị bỏ qua.', '',
        'Miễn trừ', () => Native.requestBattery());
    } else if (STATE.throttle_wait) {
      banner(`Google đang giới hạn tần suất, app nghỉ ${STATE.throttle_wait} giây.`, '');
    } else {
      banner('');
    }
  } catch (e) {
    if (!_booted) bootDone(e.message || String(e));
    else showError(e);
  } finally { _refreshing = false; }
}

window.__refresh = refresh;

document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
maybeShowDisclaimer();
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 60000);
