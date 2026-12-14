"use strict";
/* Localisation · Globe — UI globe 3D (MapLibre), thème Apple.
   Deux façons de cibler un point :
     1) le réticule central (on fait tourner le globe, le centre = la cible) ;
     2) un appui long n'importe où -> popup « Changer la loc ici / Favori ».
   « Appliquer » envoie le point au PC, qui le pose sur l'iPhone via pymobiledevice3. */

const $ = s => document.querySelector(s);
const $$ = s => document.querySelectorAll(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fmt = (lat, lon) => lat.toFixed(5) + ', ' + lon.toFixed(5);

// ── Globe (MapLibre) ───────────────────────────────────────────────────────
window.__mapReady = false;
const map = new maplibregl.Map({
  container: 'map',
  style: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',
  center: [2.3522, 48.8566],
  zoom: 2.4,
  attributionControl: false,
  dragRotate: true,
  pitchWithRotate: false,
  maxPitch: 0,
});

let globeReady = false;
map.on('style.load', () => {
  try { map.setProjection({ type: 'globe' }); } catch (_) {}
  try { map.setPaintProperty('background', 'background-color', '#0a0f18'); } catch (_) {}
  try {
    map.setSky({
      'sky-color': '#000000', 'sky-horizon-blend': 0.4,
      'horizon-color': '#22354f', 'horizon-fog-blend': 0.7,
      'fog-color': '#000000', 'fog-ground-blend': 0.1, 'atmosphere-blend': 0.9,
    });
  } catch (_) {}
  globeReady = true;
  updateReadout();
  window.__mapReady = true;
  window.dispatchEvent(new Event('spoofloc:mapready'));
});

// Fin de l'intro : le globe surgit de l'espace puis zoome vers la Terre.
window.addEventListener('spoofloc:land', () => {
  try {
    map.stop();
    map.jumpTo({ center: [2.3522, 48.8566], zoom: 0.55 });
    map.flyTo({ center: [2.3522, 48.8566], zoom: 2.6,
      duration: 2800, curve: 1.5, essential: true });
  } catch (_) {}
}, { once: true });

// Marqueur de la position actuellement APPLIQUÉE sur l'iPhone.
let appliedMarker = null;
function appliedEl() { const d = document.createElement('div'); d.className = 'applied-dot'; return d; }

// ── État du réticule (centre du globe) ──────────────────────────────────────
function center() { const c = map.getCenter(); return { lat: c.lat, lon: c.lng }; }

function updateReadout() {
  const { lat, lon } = center();
  const pill = $('#coord-live');
  if (pill) pill.textContent = fmt(lat, lon);
}
map.on('move', updateReadout);
map.on('movestart', () => $('#reticle').classList.add('lift'));
map.on('moveend', () => $('#reticle').classList.remove('lift'));

function goTo(lat, lon, zoom) {
  map.flyTo({ center: [lon, lat], zoom: zoom || Math.max(map.getZoom(), 14), speed: 1.2, essential: true });
}

// ── Réseau ─────────────────────────────────────────────────────────────────
async function api(path, opts) {
  const r = await fetch(path, Object.assign({
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
  }, opts));
  if (r.status === 401) { location.href = '/login'; throw new Error('auth'); }
  return r.json();
}

// ── Toasts ───────────────────────────────────────────────────────────────
function toast(msg, level = 'info') {
  const t = document.createElement('div');
  t.className = 'toast ' + level;
  t.innerHTML = '<span class="bar"></span><span>' + esc(msg) + '</span>';
  $('#toasts').appendChild(t);
  setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 300); },
    level === 'error' || level === 'warning' ? 5000 : 3200);
  while ($('#toasts').children.length > 3) $('#toasts').firstChild.remove();
}

// ── Statut device ──────────────────────────────────────────────────────────
function setStatus(text, key, meta) {
  const sd = $('#status-dot'), stx = $('#status-text'), sm = $('#status-meta');
  if (sd) sd.className = 'dot ' + (key || '');
  if (stx) stx.textContent = text;
  if (sm) sm.textContent = meta || '';
  const cd = $('#conn-dot'), ct = $('#conn-text');
  if (cd) cd.className = 'cdot ' + (key || '');
  if (ct) ct.textContent = text;
}

async function refreshStatus() {
  try {
    const s = await api('/api/status');
    if (!s.connected) {
      setStatus(s.error || 'iPhone déconnecté', 'err');
    } else if (!s.app_ready) {
      setStatus('iPhone détecté · tunnel ?', 'busy', s.model);
    } else if (s.mocking) {
      setStatus('Position simulée active', 'live', s.model);
      if (s.last) markApplied(s.last[0], s.last[1]);
    } else {
      setStatus('Prêt', 'ok', s.model + ' · iOS ' + s.ios);
    }
  } catch (e) { if (e.message !== 'auth') setStatus('Serveur injoignable', 'err'); }
}

function markApplied(lat, lon) {
  if (!appliedMarker) appliedMarker = new maplibregl.Marker({ element: appliedEl() }).setLngLat([lon, lat]).addTo(map);
  else appliedMarker.setLngLat([lon, lat]);
  $('#reticle').classList.add('live');
  $('#btn-locate').classList.add('live');
}

function clearAppliedPin() {
  if (appliedMarker) { appliedMarker.remove(); appliedMarker = null; }
  $('#reticle').classList.remove('live');
  $('#btn-locate').classList.remove('live');
}

// ── Synchro temps réel du pin entre tous les appareils connectés ─────────────
let lastPinKey = '';
async function syncPin() {
  try {
    const s = await api('/api/state');
    if (s.applied) {
      const key = (+s.lat).toFixed(5) + ',' + (+s.lon).toFixed(5);
      if (key !== lastPinKey) { markApplied(+s.lat, +s.lon); lastPinKey = key; }
    } else if (lastPinKey !== '') {
      clearAppliedPin(); lastPinKey = '';
    }
  } catch (_) { /* silencieux */ }
}

// ── Appliquer une position ───────────────────────────────────────────────────
async function applyAt(lat, lon, opts = {}) {
  try {
    const r = await api('/api/apply', { method: 'POST', body: JSON.stringify({ lat, lon }) });
    if (r.ok) {
      markApplied(lat, lon);
      lastPinKey = lat.toFixed(5) + ',' + lon.toFixed(5);
      if (!opts.silent) toast('Position appliquée ✓', 'success');
      setStatus('Position simulée active', 'live');
      return true;
    }
    toast(r.error || "Échec de l'application", 'error');
  } catch (e) { if (e.message !== 'auth') toast('Erreur réseau', 'error'); }
  return false;
}

$('#btn-apply').addEventListener('click', async () => {
  const { lat, lon } = center();
  const btn = $('#btn-apply');
  btn.disabled = true; const old = btn.innerHTML; btn.classList.add('busy'); btn.innerHTML = '…';
  await applyAt(lat, lon);
  btn.disabled = false; btn.classList.remove('busy'); btn.innerHTML = old;
});

$('#btn-clear').addEventListener('click', async () => {
  try {
    const r = await api('/api/clear', { method: 'POST' });
    if (r.ok) {
      toast('GPS réel restauré', 'info');
      clearAppliedPin(); lastPinKey = '';
      refreshStatus();
    } else toast(r.error || 'Échec', 'error');
  } catch (e) { if (e.message !== 'auth') toast('Erreur réseau', 'error'); }
});

// ── Appui long -> popup de point ─────────────────────────────────────────────
let pointPopup = null;
function closePopup() { if (pointPopup) { pointPopup.remove(); pointPopup = null; } }

function openPointPopup(lngLat) {
  closePopup();
  const lat = lngLat.lat, lon = lngLat.lng;
  const node = document.createElement('div');
  node.className = 'gp';
  node.innerHTML =
    '<div class="gp-head">' +
      '<div class="gp-title"><div class="gp-name">Ce point</div>' +
      '<div class="gp-coords">' + fmt(lat, lon) + '</div></div>' +
      '<div class="gp-x" role="button" aria-label="Fermer">' +
        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>' +
      '</div>' +
    '</div>' +
    '<div class="gp-act">' +
      '<button class="gp-btn go" id="gp-apply">' +
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 21s7-5.7 7-11a7 7 0 1 0-14 0c0 5.3 7 11 7 11z"/><circle cx="12" cy="10" r="2.6"/></svg>' +
        'Changer la loc ici</button>' +
      '<button class="gp-btn fav" id="gp-fav">' +
        '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round"><path d="M5 3h14v18l-7-4-7 4z"/></svg>' +
        'Enregistrer au favori</button>' +
    '</div>';

  node.querySelector('.gp-x').addEventListener('click', closePopup);
  node.querySelector('#gp-apply').addEventListener('click', async () => {
    const ok = await applyAt(lat, lon);
    if (ok) { map.flyTo({ center: [lon, lat], zoom: Math.max(map.getZoom(), 12), essential: true }); closePopup(); }
  });
  node.querySelector('#gp-fav').addEventListener('click', () => { openModal(lat, lon); closePopup(); });

  pointPopup = new maplibregl.Popup({
    closeButton: false, closeOnClick: false, className: 'glass-popup',
    anchor: 'bottom', offset: 14, maxWidth: 'none',
  }).setLngLat([lon, lat]).setDOMContent(node).addTo(map);
}

// Détection de l'appui long (tactile) + clic droit (ordinateur).
(function setupLongPress() {
  const el = map.getCanvasContainer();
  let timer = null, sx = 0, sy = 0, moved = false;
  const rectPt = (cx, cy) => { const r = el.getBoundingClientRect(); return [cx - r.left, cy - r.top]; };
  const cancel = () => { if (timer) { clearTimeout(timer); timer = null; } };

  el.addEventListener('touchstart', e => {
    if (e.touches.length !== 1) { cancel(); return; }
    const t = e.touches[0]; sx = t.clientX; sy = t.clientY; moved = false;
    cancel();
    timer = setTimeout(() => {
      if (!moved) { if (navigator.vibrate) navigator.vibrate(12); openPointPopup(map.unproject(rectPt(sx, sy))); }
    }, 480);
  }, { passive: true });
  el.addEventListener('touchmove', e => {
    const t = e.touches[0]; if (!t) return;
    if (Math.abs(t.clientX - sx) > 9 || Math.abs(t.clientY - sy) > 9) { moved = true; cancel(); }
  }, { passive: true });
  el.addEventListener('touchend', cancel, { passive: true });
  el.addEventListener('touchcancel', cancel, { passive: true });

  map.on('contextmenu', e => openPointPopup(e.lngLat));
})();

// ── Suivi en direct de la position de l'appareil (navigateur) ────────────────
let followId = null, followPending = null, followLastSent = 0, followSending = false;
const FOLLOW_MIN_MS = 2500;

function setFollowUI(on) {
  $('#btn-follow').classList.toggle('on', on);
  $('.follow-label').textContent = on
    ? 'Suivi actif — appuyer pour arrêter'
    : 'Suivre ma position';
}

async function flushFollow() {
  if (followSending || !followPending) return;
  if (Date.now() - followLastSent < FOLLOW_MIN_MS) return;
  const { lat, lon } = followPending;
  followPending = null; followLastSent = Date.now(); followSending = true;
  try {
    const r = await api('/api/apply', { method: 'POST', body: JSON.stringify({ lat, lon, live: true }) });
    if (r.ok) { markApplied(lat, lon); setStatus('Suivi · position en direct', 'live'); }
  } catch (_) { /* on retentera au prochain tick */ }
  finally { followSending = false; }
}

function onFollowPos(pos) {
  const lat = pos.coords.latitude, lon = pos.coords.longitude;
  followPending = { lat, lon };
  map.easeTo({ center: [lon, lat], essential: true });
  flushFollow();
}

function onFollowErr(err) {
  stopFollow();
  toast(err.code === 1 ? 'Localisation refusée — autorise le navigateur à accéder à ta position'
      : err.code === 3 ? 'Position indisponible (timeout)'
      : "Impossible de lire ta position", 'error');
}

function startFollow() {
  if (!navigator.geolocation) { toast('Géolocalisation non supportée', 'error'); return; }
  followId = navigator.geolocation.watchPosition(onFollowPos, onFollowErr,
    { enableHighAccuracy: true, maximumAge: 1000, timeout: 15000 });
  setFollowUI(true);
  toast('Suivi de position activé', 'success');
}

function stopFollow() {
  if (followId !== null) { navigator.geolocation.clearWatch(followId); followId = null; }
  setFollowUI(false);
}

$('#btn-follow').addEventListener('click', () => {
  if (followId === null) startFollow();
  else { stopFollow(); toast('Suivi arrêté', 'info'); }
});
setInterval(flushFollow, 1500);

// ── Recherche / autocomplétion ─────────────────────────────────────────────
let suggTimer = null, suggList = [], lastQ = '', activeIdx = -1, suggReq = 0;
const searchEl = $('#search'), suggBox = $('#suggest'), fieldEl = $('#search-field');

function hideSuggest() { suggBox.classList.remove('show'); suggBox.innerHTML = ''; suggList = []; activeIdx = -1; }
function showState(html) { suggBox.innerHTML = '<div class="sugg-state">' + html + '</div>'; suggBox.classList.add('show'); }

function highlight(text, q) {
  const t = esc(text); if (!q) return t;
  const i = text.toLowerCase().indexOf(q.toLowerCase());
  if (i < 0) return t;
  return esc(text.slice(0, i)) + '<b>' + esc(text.slice(i, i + q.length)) + '</b>' + esc(text.slice(i + q.length));
}

function openSearch() {
  document.body.classList.add('search-open');
  loadFavorites();
  hideSuggest(); showReco();
  setTimeout(() => searchEl.focus(), 120);
}
function closeSearch() {
  document.body.classList.remove('search-open');
  hideSuggest(); hideReco(); searchEl.blur();
}

function chooseSuggestion(s) {
  searchEl.value = s.label; hideSuggest(); searchEl.blur();
  closeSearch();
  goTo(s.lat, s.lon, 15); toast('→ ' + s.label, 'info');
}

function setActive(idx) {
  const items = suggBox.querySelectorAll('.sugg-item');
  if (!items.length) return;
  activeIdx = (idx + items.length) % items.length;
  items.forEach((el, i) => el.classList.toggle('active', i === activeIdx));
  items[activeIdx].scrollIntoView({ block: 'nearest' });
}

function renderSuggest(list) {
  suggList = list; activeIdx = -1;
  if (!list.length) { showState('Aucun résultat'); return; }
  suggBox.innerHTML = '';
  list.forEach((s) => {
    const row = document.createElement('div');
    row.className = 'sugg-item'; row.setAttribute('role', 'option');
    row.innerHTML =
      '<svg class="pin" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#7f8aa3" stroke-width="2"><path d="M12 21s7-5.7 7-11a7 7 0 1 0-14 0c0 5.3 7 11 7 11z"/><circle cx="12" cy="10" r="2.4"/></svg>' +
      '<div class="txt"><div class="t1">' + highlight(s.label, lastQ) + '</div>' +
      (s.sub ? '<div class="t2">' + esc(s.sub) + '</div>' : '') + '</div>';
    row.addEventListener('click', () => chooseSuggestion(s));
    suggBox.appendChild(row);
  });
  suggBox.classList.add('show');
}

async function runSearch(q) {
  const { lat, lon } = center();
  const myReq = ++suggReq;
  showState('<span class="spin"></span>Recherche…');
  try {
    const r = await api('/api/search?q=' + encodeURIComponent(q) + '&lat=' + lat + '&lon=' + lon);
    if (myReq !== suggReq) return;
    renderSuggest(r.results || []);
  } catch (_) { if (myReq === suggReq) hideSuggest(); }
}

searchEl.addEventListener('input', () => {
  const q = searchEl.value.trim(); lastQ = q;
  fieldEl.classList.toggle('has-text', q.length > 0);
  clearTimeout(suggTimer);
  if (q.length === 0) { hideSuggest(); showReco(); return; }
  hideReco();
  if (q.length < 2) { hideSuggest(); return; }
  suggTimer = setTimeout(() => runSearch(q), 260);
});

searchEl.addEventListener('keydown', e => {
  const open = suggBox.classList.contains('show') && suggList.length;
  if (e.key === 'ArrowDown') { e.preventDefault(); if (open) setActive(activeIdx + 1); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); if (open) setActive(activeIdx - 1); }
  else if (e.key === 'Enter') {
    e.preventDefault();
    if (open && activeIdx >= 0) chooseSuggestion(suggList[activeIdx]);
    else if (open) chooseSuggestion(suggList[0]);
    else { const q = searchEl.value.trim(); if (q.length >= 2) { clearTimeout(suggTimer); runSearch(q); } }
  } else if (e.key === 'Escape') { closeSearch(); }
});

searchEl.addEventListener('search', () => { if (!searchEl.value) hideSuggest(); });
$('#search-clear').addEventListener('click', () => {
  searchEl.value = ''; fieldEl.classList.remove('has-text'); hideSuggest(); showReco(); searchEl.focus();
});
document.addEventListener('click', e => {
  if (!fieldEl.contains(e.target) && !suggBox.contains(e.target)) hideSuggest();
});
$('#search-overlay').addEventListener('click', e => {
  if (e.target.id === 'search-overlay') closeSearch();
});

// ── Favoris ───────────────────────────────────────────────────────────────
let favCache = [];
function renderReco(list) {
  favCache = list || [];
  const box = $('#reco-chips'); if (!box) return;
  box.innerHTML = '';
  if (!favCache.length) { box.innerHTML = '<span class="empty">Aucun favori — enregistre-en un avec le bouton signet</span>'; return; }
  favCache.forEach(p => {
    const c = document.createElement('div');
    c.className = 'reco-chip';
    c.innerHTML =
      '<span class="rc-pin"></span>' +
      '<span class="rc-lbl">' + esc(p.label) + '</span>' +
      (p.builtin ? '' : '<span class="rc-x" role="button" aria-label="Supprimer">✕</span>');
    const go = () => { goTo(p.lat, p.lon, 15); toast('→ ' + p.label, 'info'); closeSearch(); };
    c.querySelector('.rc-lbl').addEventListener('click', go);
    c.querySelector('.rc-pin').addEventListener('click', go);
    if (!p.builtin) {
      c.querySelector('.rc-x').addEventListener('click', async e => {
        e.stopPropagation();
        const r = await api('/api/favorites', { method: 'DELETE', body: JSON.stringify({ label: p.label }) });
        if (r.ok) { renderReco(r.favorites); toast('Favori supprimé', 'info'); }
      });
    }
    box.appendChild(c);
  });
}
function renderFavorites(list) { renderReco(list); }

async function loadFavorites() {
  try { const r = await api('/api/favorites'); renderReco(r.favorites); } catch (_) {}
}

function showReco() { const r = $('#reco'); if (r) r.classList.add('show'); }
function hideReco() { const r = $('#reco'); if (r) r.classList.remove('show'); }

// ── Modal favori ───────────────────────────────────────────────────────────
let pendingFav = null;
function openModal(lat, lon) {
  pendingFav = (typeof lat === 'number') ? { lat, lon } : null;
  $('#modal-input').value = '';
  $('#modal-bg').classList.add('show');
  setTimeout(() => $('#modal-input').focus(), 100);
}
function closeModal() { $('#modal-bg').classList.remove('show'); pendingFav = null; }
$('#btn-save').addEventListener('click', () => openModal());
$('#modal-cancel').addEventListener('click', closeModal);
$('#modal-bg').addEventListener('click', e => { if (e.target.id === 'modal-bg') closeModal(); });
$('#modal-ok').addEventListener('click', async () => {
  const label = $('#modal-input').value.trim();
  if (!label) { $('#modal-input').focus(); return; }
  const pt = pendingFav || center();
  const r = await api('/api/favorites', { method: 'POST', body: JSON.stringify({ lat: pt.lat, lon: pt.lon, label }) });
  if (r.ok) { renderFavorites(r.favorites); toast('Favori « ' + label + ' » enregistré', 'success'); closeModal(); }
  else toast(r.error || 'Échec', 'error');
});
$('#modal-input').addEventListener('keydown', e => { if (e.key === 'Enter') $('#modal-ok').click(); });

// ── Boutons divers ─────────────────────────────────────────────────────────
$('#btn-search').addEventListener('click', () => {
  if (document.body.classList.contains('search-open')) closeSearch();
  else openSearch();
});
$('#btn-options').addEventListener('click', () => {
  sheet.classList.toggle('collapsed');
  $('#btn-options').classList.toggle('on', !sheet.classList.contains('collapsed'));
  setTimeout(syncSheetHeight, 340);
});
$('#btn-refresh').addEventListener('click', () => { refreshStatus(); toast('État actualisé', 'info'); });
$('#btn-logout').addEventListener('click', () => { location.href = '/logout'; });
$('#btn-locate').addEventListener('click', () => {
  if (appliedMarker) map.flyTo({ center: appliedMarker.getLngLat(), zoom: Math.max(map.getZoom(), 13), essential: true });
  else toast('Aucune position appliquée', 'info');
});
$('#btn-globe').addEventListener('click', () => {
  closePopup();
  map.flyTo({ center: map.getCenter(), zoom: 2.2, speed: 1.4, essential: true });
});

// ── Détection appareil (mobile vs ordinateur) ──────────────────────────────
const mqDesktop = window.matchMedia('(min-width:900px)');
const isCoarse = window.matchMedia('(pointer:coarse)').matches;
let isDesktop = mqDesktop.matches;
function applyDevice() {
  isDesktop = mqDesktop.matches;
  document.body.classList.toggle('is-desktop', isDesktop);
  document.body.classList.toggle('is-mobile', !isDesktop);
  document.body.classList.toggle('is-touch', isCoarse);
  setTimeout(() => map.resize(), 60);
}
(mqDesktop.addEventListener
  ? mqDesktop.addEventListener('change', applyDevice)
  : mqDesktop.addListener(applyDevice));

const sheet = $('#sheet');
$('#grabber').addEventListener('click', () => { if (!isDesktop) { sheet.classList.toggle('collapsed'); setTimeout(syncSheetHeight, 340); } });

function syncSheetHeight() {
  const h = sheet.classList.contains('collapsed')
    ? (parseInt(getComputedStyle(sheet).getPropertyValue('--peek')) || 176)
    : sheet.offsetHeight;
  document.documentElement.style.setProperty('--sheet-h', h + 'px');
  map.resize();
}
window.addEventListener('resize', syncSheetHeight);

// ── Init ───────────────────────────────────────────────────────────────────
updateReadout();
applyDevice();
syncSheetHeight();
loadFavorites();
refreshStatus();
setInterval(refreshStatus, 8000);
syncPin();
setInterval(syncPin, 2500);
if (window.__DEFAULT_PW__) {
  setTimeout(() => toast('⚠ Mot de passe par défaut — change-le dans config.json', 'warning'), 800);
}
map.on('load', () => setTimeout(() => map.resize(), 200));
