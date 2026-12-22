'use strict';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const LINKS = { telem: 'Telemetry', rc: 'RC', wifi: 'Wi-Fi', video: 'VTx' }, KEYS = Object.keys(LINKS);
// The video link runs from the drone to the GCS, and no VTx reports its signal, so it is only predicted
const MEASURED = KEYS.filter(k => k !== 'video'), down = k => k === 'video';
// name: [link, MHz, transmit dBm, GCS antenna dBi, drone antenna dBi, receiver limit dBm]. Sources are in the README.
// Power is the most the device can send. Antenna gains are typical: check them against your own hardware.
const PRESETS = {
  'SiK telemetry 433 MHz, 100 mW': ['telem', 433.9, 20, 2, 2, -105], 'SiK telemetry 915 MHz, 100 mW': ['telem', 915, 20, 2, 2, -105],
  'Holybro SiK V3 433 MHz, 500 mW': ['telem', 433.9, 27, 2, 2, -105], 'Holybro SiK V3 915 MHz, 500 mW': ['telem', 915, 27, 2, 2, -105], 'Holybro SiK V3 915 MHz, 1 W': ['telem', 915, 30, 5, 5, -105],
  'RFD900x, 64 kbit/s': ['telem', 915, 30, 2, 2, -105], 'RFD868x, 64 kbit/s': ['telem', 868, 30, 2, 2, -105],
  'Microhard P900, 57.6 kbit/s': ['telem', 915, 30, 5, 5, -114], 'Microhard P900, 230 kbit/s': ['telem', 915, 30, 5, 5, -107],
  'ELRS 2.4 GHz, 500 Hz': ['rc', 2440, 20, 2, 2, -105], 'ELRS 2.4 GHz, 250 Hz': ['rc', 2440, 20, 2, 2, -108], 'ELRS 2.4 GHz, 150 Hz': ['rc', 2440, 20, 2, 2, -112], 'ELRS 2.4 GHz, 50 Hz': ['rc', 2440, 20, 2, 2, -115],
  'ELRS 2.4 GHz, F1000 or F500': ['rc', 2440, 20, 2, 2, -104],
  'ELRS 900 MHz, 200 Hz': ['rc', 915, 20, 2, 2, -112], 'ELRS 900 MHz, 100 Hz': ['rc', 915, 20, 2, 2, -117], 'ELRS 900 MHz, 50 Hz': ['rc', 915, 20, 2, 2, -120], 'ELRS 900 MHz, 25 Hz': ['rc', 915, 20, 2, 2, -123],
  'TBS Crossfire, best case': ['rc', 915, 20, 2, 2, -130], 'Herelink 2.4 GHz': ['rc', 2440, 20, 2, 2, -99],
  'Wi-Fi 2.4 GHz, slowest rate': ['wifi', 2437, 15, 2, 0, -82], 'Wi-Fi 5 GHz, slowest rate': ['wifi', 5180, 15, 2, 0, -82],
  'HaLow Heltec H7608, 915 MHz, 1 MHz wide': ['wifi', 915, 27, 2, 2, -105], 'HaLow Heltec H7608, 915 MHz, 8 MHz wide': ['wifi', 915, 27, 2, 2, -97],
  'HaLow Heltec H7608, 868 MHz, 1 MHz wide': ['wifi', 868, 16, 2, 2, -105],
  'HaLow Heltec HD01, 915 MHz, 1 MHz wide': ['wifi', 915, 21, 2, 2, -105], 'HaLow Heltec HD01, 915 MHz, 8 MHz wide': ['wifi', 915, 21, 2, 2, -97],
  'HaLow Morse MM6108, 1 MHz wide': ['wifi', 915, 23, 2, 2, -105], 'HaLow Morse MM6108, 8 MHz wide': ['wifi', 915, 23, 2, 2, -97],
  'HaLow other device, typical values': ['wifi', 915, 21, 2, 2, -97],
  'Analog 5.8 GHz, 25 mW': ['video', 5800, 14, 2, 2, -90], 'Analog 5.8 GHz, 200 mW': ['video', 5800, 23, 2, 2, -90], 'Analog 5.8 GHz, 600 mW': ['video', 5800, 28, 2, 2, -90],
  'Analog 5.8 GHz, 600 mW, rapidFIRE': ['video', 5800, 28, 2, 2, -96], 'Analog 1.3 GHz, 800 mW': ['video', 1280, 29, 2, 2, -85],
  'WFB-ng or OpenIPC, MCS 1, 100 mW': ['video', 5825, 20, 2, 2, -79], 'Herelink video, 2.4 GHz': ['video', 2440, 20, 2, 2, -99] };
let S = null, H = [], pick = 'telem', tab = 'live', span = 300, ready = false;

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const num = (v, n = 0, u = '') => v == null || !isFinite(v) ? '–' : (+v).toFixed(n).replace('-', '−') + u;
const dist = m => m == null || !isFinite(m) ? '–' : m < 1000 ? num(m, 0, ' m') : num(m / 1000, m < 10000 ? 2 : 0, ' km');
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
// Wi-Fi reports its own channel, so use that instead of the typed frequency, unless Setup describes another radio (HaLow)
const budget = k => ({ ...S.settings[k], ...(k === 'wifi' && S.links.wifi?.freq && S.settings.wifi.freq >= 1000 ? { freq: S.links.wifi.freq } : {}) });
const fresh = k => S.links[k]?.fresh ? S.links[k] : null;

async function api(path, body) {
  const r = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(j.error || 'The extension did not answer');
  return j;
}
function say(text) { const n = $('#notice'); n.hidden = !text; if (n.textContent !== text) n.textContent = text || ''; }
function tip(e, text) {
  const t = $('#tip'); t.hidden = !text; if (!text) return;
  t.textContent = text;
  t.style.left = Math.min(innerWidth - t.offsetWidth - 8, e.clientX + 14) + 'px';
  t.style.top = Math.max(8, e.clientY - t.offsetHeight - 12) + 'px';
}
// Draw at the real pixel width so text stays readable on a phone
const width = el => Math.max(300, Math.round(el.clientWidth || 700));
const svg = (w, h, body, label) => `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${label}">${body}</svg>`;

// ---------- live ----------
function drawRuler() {
  const el = $('#ruler'), w = width(el), L = 14, R = w - 14, lo = -130, hi = 30, lane = 74, top = 30;
  const x = v => L + (Math.min(hi, Math.max(lo, v)) - lo) / (hi - lo) * (R - L);
  let s = '';
  for (let v = lo; v <= hi; v += w < 560 ? 40 : 20) s += `<line x1="${x(v)}" x2="${x(v)}" y1="${top - 6}" y2="${top + lane * KEYS.length}" stroke="var(--line)"/><text x="${x(v)}" y="16" text-anchor="${v === lo ? 'start' : v === hi ? 'end' : 'middle'}">${num(v)}${v === hi ? ' dBm' : ''}</text>`;
  KEYS.forEach((k, i) => {
    const b = budget(k), l = fresh(k), y = top + lane * i, mid = y + 50, c = `var(--${k})`, noise = l?.noise_dbm;
    const text = l?.dbm != null ? num(l.dbm, 0, ' dBm') : l?.lq != null ? num(l.lq, 0, '% quality') : down(k) ? 'Prediction only' : S.links[k]?.other ? 'HaLow signal cannot be read' : l ? 'Link up, no RSSI' : 'No signal data';
    s += `<text class="ink" x="${L}" y="${y + 24}" style="font-size:15px">${LINKS[k]}</text><text class="big" x="${R}" y="${y + 25}" text-anchor="end">${text}</text>`;
    s += `<line x1="${L}" x2="${R}" y1="${mid}" y2="${mid}" stroke="var(--line2)"/>`;
    if (noise != null) s += `<rect x="${L}" y="${mid - 4}" width="${Math.max(0, x(noise) - L)}" height="8" fill="var(--line2)" opacity=".55"><title>Noise ${num(noise, 0, ' dBm')}</title></rect>`;
    if (l?.dbm != null) {
      const a = x(b.sens), z = x(l.dbm);
      s += `<rect x="${Math.min(a, z)}" y="${mid - 8}" width="${Math.max(2, Math.abs(z - a))}" height="16" rx="2" fill="${l.dbm > b.sens ? c : 'var(--bad)'}"/>`;
    }
    s += `<line x1="${x(b.sens)}" x2="${x(b.sens)}" y1="${mid - 13}" y2="${mid + 13}" stroke="var(--ink)" stroke-width="2"><title>Receiver limit ${num(b.sens, 0, ' dBm')}</title></line>`;
    const pred = predNow(k); if (pred != null) s += `<circle cx="${x(pred)}" cy="${mid}" r="6" fill="var(--surface)" stroke="var(--ink)" stroke-width="2"><title>Predicted ${num(pred, 0, ' dBm')}</title></circle>`;
  });
  const ly = top + lane * KEYS.length + 18;
  s += `<line x1="${L + 2}" x2="${L + 2}" y1="${ly - 10}" y2="${ly + 2}" stroke="var(--ink)" stroke-width="2"/><text x="${L + 9}" y="${ly}">Receiver limit</text><circle cx="${L + 106}" cy="${ly - 4}" r="4.5" fill="none" stroke="var(--ink)" stroke-width="2"/><text x="${L + 116}" y="${ly}">Predicted</text><rect x="${L + 184}" y="${ly - 8}" width="14" height="8" fill="var(--line2)" opacity=".55"/><text x="${L + 204}" y="${ly}">Noise</text>`;
  el.innerHTML = svg(w, ly + 12, s, 'Signal of the links on one dBm scale');
}

function drawNumbers() {
  const f = S.settings.fade, alt = S.vehicle.alt_rel, cell = fn => KEYS.map(k => fn(k, S.links[k], budget(k), fresh(k)));
  const up = (S.vehicle.lat != null) ? alt : 10;
  const peer = (l, key) => l?.peer?.[key];
  const rows = [
    ['State', cell((k, l, b, ok) => l?.other || down(k) ? 'Not measured' : ok ? '<span class="ok">✓ Connected</span>' : l ? '<span class="no">✕ Lost</span>' : 'Not found')],
    ['Margin above receiver limit', cell((k, l, b, ok) => ok?.dbm != null ? num(ok.dbm - b.sens, 0, ' dB') : '–')],
    ['Measured minus predicted', cell((k, l, b, ok) => ok?.dbm != null && predNow(k) != null ? num(ok.dbm - predNow(k), 0, ' dB') : '–')],
    ['Estimated range now', cell((k, l, b, ok) => ok?.dbm != null && S.d3 > 10 && !(S.settings.relay.pos && S.settings.relay.link === k) ? dist(Math.min(S.d3 * 10 ** ((ok.dbm - b.sens - f) / 20), RF.horizon(S.settings.ground_height, up))) : '–')],
    ['Range from the formula', cell((k, l, b) => dist(Math.min(RF.maxRange(b, f), RF.horizon(S.settings.ground_height, up))))],
    ['Signal at the other end', cell((k, l, b, ok) => num(ok?.remote_dbm, 0, ' dBm'))],
    ['Noise', cell((k, l, b, ok) => num(ok?.noise_dbm, 0, ' dBm'))],
    ['Signal to noise', cell((k, l, b, ok) => ok?.dbm != null && ok.noise_dbm != null ? num(ok.dbm - ok.noise_dbm, 0, ' dB') : '–')],
    ['Link quality', cell((k, l, b, ok) => num(ok?.lq, 0, '%'))],
    ['Errors or retries', cell((k, l, b, ok) => !ok ? '–' : k === 'telem' ? `${num(ok.rxerrors)} errors` : k === 'wifi' && ok.peer ? `${num(peer(ok, 'retries'))} retries` : '–')],
    ['Data', cell((k, l, b, ok) => !ok ? '–' : k === 'telem' ? `buffer ${num(ok.txbuf, 0, '%')} free` : k === 'rc' ? `${ok.channels.length} channels` : ok.tx_kbps != null ? `${num(ok.tx_kbps)} out, ${num(ok.rx_kbps)} in kbit/s` : '–')],
    ['Frequency', cell((k, l, b) => num(b.freq, 0, ' MHz'))]];
  $('#numbers').innerHTML = `<thead><tr><th></th>${KEYS.map(k => `<th>${LINKS[k]}</th>`).join('')}</tr></thead><tbody>` +
    rows.map(r => `<tr><th scope="row">${r[0]}</th>${r[1].map(c => `<td>${c}</td>`).join('')}</tr>`).join('') + '</tbody>';
}

function drawHistory() {
  const el = $('#history'), w = width(el), h = 240, L = 42, R = w - 12, T = 12, B = h - 26;
  const now = S.t, rows = H.filter(r => r.t > now - span);
  const vals = rows.flatMap(r => MEASURED.map(k => r[k])).filter(v => v != null);
  const lo = Math.floor(Math.min(-100, ...vals) / 20) * 20, hi = Math.ceil(Math.max(-40, ...vals) / 20) * 20;
  const x = t => R - (now - t) / span * (R - L), y = v => B - (v - lo) / (hi - lo) * (B - T);
  let s = '';
  for (let v = lo; v <= hi; v += 20) s += `<line x1="${L}" x2="${R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${num(v)}</text>`;
  [1, .5, 0].forEach(q => s += `<text x="${R - q * (R - L)}" y="${h - 8}" text-anchor="${q === 1 ? 'start' : q ? 'middle' : 'end'}">${q ? `${num(span * q / 60, span * q % 60 ? 1 : 0)} min ago` : 'now'}</text>`);
  for (const k of MEASURED) {
    let d = '', last = 0;
    for (const r of rows) { if (r[k] == null) continue; d += `${r.t - last > 3 ? 'M' : 'L'}${x(r.t).toFixed(1)} ${y(r[k]).toFixed(1)}`; last = r.t; }
    s += `<path d="${d}" fill="none" stroke="var(--${k})" stroke-width="2" stroke-linejoin="round"/>`;
  }
  if (!vals.length) s += `<text x="${(L + R) / 2}" y="${h / 2}" text-anchor="middle">No signal readings yet</text>`;
  el.innerHTML = svg(w, h, s + '<line id="cross" stroke="var(--ink)" visibility="hidden"/>', 'Signal strength over time in dBm');
  el.onpointermove = e => {
    const px = (e.clientX - el.getBoundingClientRect().left) * w / el.clientWidth, t = now - (R - px) / (R - L) * span;
    const r = rows.reduce((a, b) => !a || Math.abs(b.t - t) < Math.abs(a.t - t) ? b : a, null);
    if (!r || px < L) return el.onpointerleave();
    const c = $('#cross'); if (c) for (const [a, v] of Object.entries({ x1: x(r.t), x2: x(r.t), y1: T, y2: B, visibility: 'visible' })) c.setAttribute(a, v);
    tip(e, `${new Date(r.t * 1000).toLocaleTimeString()}\n` + MEASURED.map(k => `${LINKS[k]}: ${num(r[k], 0, ' dBm')}`).join('\n') + `\nDistance: ${dist(r.d)}`);
  };
  el.onpointerleave = () => { tip(); $('#cross')?.setAttribute('visibility', 'hidden'); };
}

let flown = null, scatterKey = '';   // flown: the recorded flight being shown, or null for live
async function pickFlight(name) {
  if (!name) flown = null;
  else try {
    const r = await fetch(`api/logs/${name}`); if (!r.ok) throw Error('the file could not be read');
    const rows = RF.parseCsv(await r.text());
    if ($('#flown').value !== name) return;   // another choice was made meanwhile
    flown = { name, rows };
  } catch (e) { alert(`Recording not opened: ${e.message}`); $('#flown').value = flown?.name || ''; }
  if (S) draw();
}
function drawScatter() {
  const saved = flown && RF.savedBudget(flown.rows.at(-1), pick), rows = flown ? flown.rows : H;
  const key = flown && JSON.stringify([flown.name, pick, width($('#scatter')), saved || budget(pick)]);
  if (key && key === scatterKey) return;      // a recording does not change, so draw it once
  scatterKey = key;
  const el = $('#scatter'), w = width(el), h = 260, L = 42, R = w - 12, T = 14, B = h - 30, k = pick, b = saved || budget(k);
  const pts = rows.filter(r => r[k] != null && r.d3 >= 1).map(r => [r.d3, r[k]]);
  const far = Math.max(1000, ...pts.map(p => p[0])), near = 5, hiD = 10 ** Math.ceil(Math.log10(far));
  const lo = Math.floor(Math.min(b.sens, ...pts.map(p => p[1])) / 20) * 20, hi = Math.ceil(Math.max(-20, RF.predict(b, near), ...pts.map(p => p[1])) / 20) * 20;
  const x = d => L + Math.log(Math.max(near, d) / near) / Math.log(hiD / near) * (R - L), y = v => B - (v - lo) / (hi - lo) * (B - T);
  let s = '';
  for (let v = lo; v <= hi; v += 20) s += `<line x1="${L}" x2="${R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${num(v)}</text>`;
  for (let d = 10; d <= hiD; d *= 10) s += `<text x="${x(d)}" y="${h - 9}" text-anchor="${d === hiD ? 'end' : 'middle'}">${d < 1000 ? d + ' m' : d / 1000 + ' km'}</text>`;
  s += `<line x1="${L}" x2="${R}" y1="${y(b.sens)}" y2="${y(b.sens)}" stroke="var(--bad)" stroke-dasharray="5 4"/><text x="${L + 6}" y="${y(b.sens) - 5}">Receiver limit</text>`;
  for (const [d, v] of pts) s += `<circle cx="${x(d).toFixed(1)}" cy="${y(v).toFixed(1)}" r="4" fill="var(--${k})" opacity=".32"/>`;
  s += `<line x1="${x(near)}" y1="${y(RF.predict(b, near))}" x2="${x(hiD)}" y2="${y(Math.max(lo, RF.predict(b, hiD)))}" stroke="var(--ink)" stroke-width="2"/><text class="ink" x="${x(near * 3)}" y="${y(RF.predict(b, near * 3)) - 10}">Free space formula</text>`;
  const use = RF.unclipped(pts, k), f = RF.fit(use.points), start = Math.max(10, use.from);
  if (f) s += `<line x1="${x(start)}" x2="${x(far)}" y1="${y(f.a - 10 * f.n * Math.log10(start))}" y2="${y(f.a - 10 * f.n * Math.log10(far))}" stroke="var(--ink)" stroke-width="2" stroke-dasharray="3 5"/>`;
  el.innerHTML = svg(w, h, s, 'Signal strength against distance');
  $('#fit').textContent = down(k) ? 'A VTx does not report its signal, so there are no readings here. The line shows the formula.' : f ? `Dotted line: best fit to your readings. Path loss exponent n = ${num(f.n, 2)} (2.00 is free space, higher means the signal fades faster), R² = ${num(f.r2, 2)}.`
    : flown ? `This recording has too few ${LINKS[k]} readings, or too little change in distance, for a path loss exponent.`
    : `The path loss exponent appears here after the drone has covered distances at least three times apart with ${LINKS[k]} readings.`;
  if (use.from) $('#fit').textContent += ` Readings up to ${dist(use.from)} are left out of the fit, because ArduPilot cannot report RC signals stronger than −50 dBm.`;
  if (!flown && S.settings.relay.pos && S.settings.relay.link === k) $('#fit').textContent += ' A relay is in use, but the distance here is from the GCS, so n is not reliable.';
  if (flown && !saved) $('#fit').textContent += ' This recording has no saved radio settings, so the formula line uses the ones in Setup now.';
}

function drawSticks() {
  const c = fresh('rc')?.channels;
  $('#sticks').innerHTML = c ? c.map((v, i) => v === 65535 || !v ? '' : `<div><span><i>Channel ${i + 1}</i>${v} µs</span><b><i style="left:${Math.min(100, Math.max(0, (v - 1000) / 10))}%"></i></b></div>`).join('') : 'No RC receiver data';
}

// ---------- terrain ----------
const ground = { key: '', state: 'none', z: 0 };
const merc = (lat, lon, z) => { const n = 256 * 2 ** z, r = lat * Math.PI / 180; return [(lon + 180) / 360 * n, (1 - Math.asinh(Math.tan(r)) / Math.PI) / 2 * n]; };
async function loadGround(lat, lon, radius) {
  const z = Math.max(1, Math.min(14, Math.floor(Math.log2(40075016 * Math.cos(lat * Math.PI / 180) * 3 / (2.2 * radius)))));
  const dLat = radius * 1.05 / 111320, dLon = dLat / Math.cos(lat * Math.PI / 180);
  const [x0, y0] = merc(lat + dLat, lon - dLon, z).map(v => Math.floor(v / 256)), [x1, y1] = merc(lat - dLat, lon + dLon, z).map(v => Math.floor(v / 256));
  const key = [z, x0, y0, x1, y1].join();
  if (key === ground.key && (ground.state !== 'failed' || Date.now() < ground.retry)) return;
  const g = ground; Object.assign(g, { key, state: 'loading' });
  const w = (x1 - x0 + 1) * 256, h = (y1 - y0 + 1) * 256, cv = Object.assign(document.createElement('canvas'), { width: w, height: h });
  const cx = cv.getContext('2d', { willReadFrequently: true });
  try {
    const jobs = [];
    for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++) jobs.push((async () => {
      const r = await fetch(`api/tile/${z}/${x}/${y}.png`); if (!r.ok) throw Error('tile');
      cx.drawImage(await createImageBitmap(await r.blob(), { colorSpaceConversion: 'none', premultiplyAlpha: 'none' }), (x - x0) * 256, (y - y0) * 256);
    })());
    await Promise.all(jobs);
    if (g.key !== key) return;
    const px = cx.getImageData(0, 0, w, h).data, e = new Float32Array(w * h);
    for (let i = 0; i < e.length; i++) e[i] = Math.max(0, px[4 * i] * 256 + px[4 * i + 1] + px[4 * i + 2] / 256 - 32768);
    Object.assign(g, { state: 'ok', z, w, h, e, ox: x0 * 256, oy: y0 * 256 });
  } catch { if (g.key === key) Object.assign(g, { state: 'failed', retry: Date.now() + 30000 }); }
  covKey = ''; if (S) draw();
}
function height(lat, lon) {
  const g = ground; if (g.state !== 'ok') return 0;
  let [x, y] = merc(lat, lon, g.z); x = Math.min(g.w - 1.01, Math.max(0, x - g.ox - .5)); y = Math.min(g.h - 1.01, Math.max(0, y - g.oy - .5));
  const i = x | 0, j = y | 0, u = x - i, v = y - j, q = j * g.w + i, e = g.e;
  return (e[q] * (1 - u) + e[q + 1] * u) * (1 - v) + (e[q + g.w] * (1 - u) + e[q + g.w + 1] * u) * v;
}
const cut = (a, b, n) => Array.from({ length: n + 1 }, (_, i) => height(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n));
const groundNote = () => ({ ok: '', loading: 'Loading terrain. ', none: '', failed: 'No terrain data, so the ground is treated as flat. Open this page once with internet at the flying site to save it. ' })[ground.state];

// ---------- GCS, relay and drone ----------
const eastM = () => 111320 * Math.cos(S.ground[0] * Math.PI / 180);
const flat = (a, b) => [(b[1] - a[1]) * eastM(), (b[0] - a[0]) * 111320];          // metres east and north
const offset = (e, n) => [S.ground[0] + n / 111320, S.ground[1] + e / eastM()];
// Places of the three stations. h: height as the user gave it, asl: antenna height above sea level.
function liveDrone() {
  const v = S.vehicle; if (v.lat == null) return null;
  const pos = [v.lat, v.lon];                       // height above take-off, so GPS and map height errors cancel
  return { name: 'Drone', key: 'drone', pos, h: v.alt_rel, asl: Math.max(height(...pos) + .5, height(...(v.home || S.ground)) + v.alt_rel), live: true };
}
function stations() {
  const c = S.settings, r = c.relay, at = (key, name, pos, h) => pos && { key, name, pos, h, asl: height(...pos) + h };
  return { gcs: at('gcs', 'GCS', S.ground, c.ground_height), relay: at('relay', 'Relay', r.pos, r.height), drone: at('drone', 'Drone', c.plan, c.plan_height) || liveDrone() };
}
function hop(from, to, b, ant) {
  const d = Math.hypot(...flat(from.pos, to.pos)), d3 = Math.hypot(d, to.asl - from.asl), g = cut(from.pos, to.pos, 96), dir = RF.bearing(from.pos, to.pos);
  const terrain = RF.diffraction(g, d, from.asl, to.asl, b.freq), turn = RF.aimLoss(ant, dir), dbm = RF.predict(b, d3) - terrain - turn;
  return { from, to, b, d, d3, g, dir, terrain, turn, dbm, margin: dbm - b.sens };
}
// Way the signal takes to a station: direct, or by the relay if that is better
function route(to, k = pick) {
  const { gcs, relay } = stations(), b = budget(k), r = S.settings.relay, direct = hop(gcs, to, b, b);
  if (!relay || r.link !== k) return { hops: [direct], other: [], margin: direct.margin, dbm: direct.dbm, via: false };
  const [b1, b2] = RF.hopBudgets(b, r, down(k)), hops = [hop(gcs, relay, b1, b), hop(relay, to, b2, r)], via = RF.viaRelay(direct.margin, hops[0].margin, hops[1].margin);
  return via ? { hops, other: [direct], margin: Math.min(hops[0].margin, hops[1].margin), dbm: hops[down(k) ? 0 : 1].dbm, via } : { hops: [direct], other: hops, margin: direct.margin, dbm: direct.dbm, via };
}
// Open space prediction at the real drone, for comparing with the live reading
function predNow(k) {
  const to = S.ground && liveDrone(); if (!to) return null;
  const h = route(to, k).hops.at(down(k) ? 0 : -1); return h.d3 > 0 ? h.dbm + h.terrain : null;
}
const groundNeed = () => Math.max(+$('#radius').value, ...Object.values(stations()).filter(n => n).map(n => Math.hypot(...flat(S.ground, n.pos)) * 1.05));
const NEED_GCS = 'The GCS has no place yet. Type its latitude and longitude in the table, or wait for the drone\'s GPS position.';

function profileSvg(h, w) {
  const { b, d, g } = h, n = g.length - 1, h1 = h.from.asl, h2 = h.to.asl, H0 = 250, L = 46, R = w - 12, T = 24, B = H0 - 28;
  const ray = (i, q) => h1 + (h2 - h1) * i / n + q * RF.fresnel(d * i / n, d, b.freq), bend = i => g[i] + RF.bulge(d * i / n, d);
  const lo = Math.min(...g) - 4, hi = Math.max(...g.map((_, i) => Math.max(ray(i, 1), bend(i)))) + 6, X = i => L + i / n * (R - L), Y = m => B - (m - lo) / (hi - lo) * (B - T);
  const line = (f, from = 0, to = n) => { let s = ''; for (let i = from; from < to ? i <= to : i >= to; i += from < to ? 1 : -1) s += `L${X(i).toFixed(1)} ${Y(f(i)).toFixed(1)}`; return s; };
  let s = '';
  for (let i = 0; i <= 3; i++) { const m = lo + (hi - lo) * i / 3; s += `<line x1="${L}" x2="${R}" y1="${Y(m)}" y2="${Y(m)}" stroke="var(--line)"/><text x="${L - 6}" y="${Y(m) + 4}" text-anchor="end">${num(m)}</text>`; }
  s += `<path d="M${line(i => ray(i, 1)).slice(1)}${line(i => ray(i, -1), n, 0)}Z" fill="var(--${pick})" opacity=".16"/><path d="M${line(i => ray(i, .6)).slice(1)}${line(i => ray(i, -.6), n, 0)}Z" fill="var(--${pick})" opacity=".22"/>`;
  s += `<path d="M${X(0)} ${B}${line(bend)}L${X(n)} ${B}Z" fill="var(--soil)" stroke="var(--line2)"/><line x1="${X(0)}" y1="${Y(h1)}" x2="${X(n)}" y2="${Y(h2)}" stroke="var(--ink)" stroke-width="2"/>`;
  s += `<circle cx="${X(0)}" cy="${Y(h1)}" r="5" fill="var(--ink)"/><circle cx="${X(n)}" cy="${Y(h2)}" r="5" fill="var(--ink)"/><text class="ink" x="${X(0) + 8}" y="${Math.max(13, Y(h1) - 12)}">${h.from.name}</text><text class="ink" x="${X(n) - 9}" y="${Math.max(13, Y(h2) - 12)}" text-anchor="end">${h.to.name}</text><text x="${L}" y="${H0 - 8}">0</text><text x="${R}" y="${H0 - 8}" text-anchor="end">${dist(d)}</text><text x="${(L + R) / 2}" y="${H0 - 8}" text-anchor="middle">height in m above sea level</text>`;
  return svg(w, H0, s, `Terrain between ${h.from.name} and ${h.to.name} with Fresnel zone`);
}
const word = m => RF.linkWord(m, S.settings.fade);
function hopFacts(h) {
  const c = RF.clearance(h.g, h.d, h.from.asl, h.to.asl, h.b.freq), clear = c.ratio >= .6 ? '<span class="ok">✓ Clear</span>' : c.ratio >= 0 ? `Partly blocked, ${num(c.ratio * 100)}% clear` : '<span class="no">✕ Blocked by ground</span>';
  return [['Distance', dist(h.d)], ['Direction', num(h.dir, 0, '°')], ['Line of sight', clear], ['Tightest point', `${dist(c.at)} from the ${h.from.name}`], ['Fresnel radius at the middle', num(RF.fresnel(h.d / 2, h.d, h.b.freq), 1, ' m')],
    ['Free space loss', num(RF.fspl(h.d3, h.b.freq), 1, ' dB')], ['Loss from terrain', num(h.terrain, 1, ' dB')], ['Loss from antenna direction', num(h.turn, 1, ' dB')], ['Predicted signal', num(h.dbm, 0, ' dBm')], ['Margin', `${num(h.margin, 0, ' dB')}, ${word(h.margin)}`]]
    .map(f => `<div><dt>${f[0]}</dt><dd>${f[1]}</dd></div>`).join('');
}
function drawPath() {
  drawPoints(); drawMap();
  const box = $('#hops'), n = S.ground && stations();
  if (!n) { $('#verdict').textContent = NEED_GCS; box.innerHTML = ''; return; }
  const to = n.drone || n.relay;
  if (!to) { $('#verdict').textContent = 'The drone has no position yet. Press "Place drone" and click the map to plan one.'; box.innerHTML = ''; return; }
  const r = route(n.drone || n.relay), relayOn = n.relay && S.settings.relay.link === pick, live = n.drone?.live ? fresh(pick)?.dbm : null, w = width(box);
  const show = (!n.drone && relayOn ? [r.other[0] || r.hops[0]] : r.via ? r.hops : [...r.hops, ...r.other]).filter(h => h.d > 5);
  $('#verdict').textContent = groundNote() + (n.drone ? `${LINKS[pick]}: ${word(r.margin)}, ${num(r.dbm, 0, ' dBm')} predicted at the ${down(pick) ? 'GCS' : 'drone'}${live != null ? `, ${num(live, 0, ' dBm')} measured` : ''}. ` : 'The drone has no position yet. ')
    + (relayOn && n.drone ? (r.via ? `The signal goes by the relay: direct would be ${num(r.other[0].dbm, 0, ' dBm')}, ${word(r.other[0].margin)}.` : 'The direct link is better than the relay here.') : n.relay && !relayOn ? `The relay repeats ${LINKS[S.settings.relay.link]}, not ${LINKS[pick]}.` : '');
  box.innerHTML = show.map(h => `<h3>${(down(pick) ? [h.to, h.from] : [h.from, h.to]).map(e => e.name).join(' to ')}${r.hops.includes(h) ? '' : ' (not in use)'}</h3><div class="plot">${profileSvg(h, w)}</div><dl class="facts">${hopFacts(h)}</dl>`).join('') || '<p class="hint">The terrain profile appears when the stations are more than 5 m apart.</p>';
}

// Table with the exact places and heights
let pointsHtml = '';
function drawPoints(force) {
  const box = $('#points'); if (!force && (box.contains(document.activeElement) || box.matches(':hover'))) return;   // do not rebuild it under the user's hands
  const c = S.settings, n = S.ground ? stations() : {}, live = S.vehicle.lat != null;
  const cell = (k, f, v, d, name) => `<td><input type="number" step="any" data-point="${k}" data-f="${f}" value="${v == null ? '' : (+v).toFixed(d).replace(/\.?0+$/, m => d ? '' : m)}" aria-label="${name}"></td>`;
  const act = (a, t) => `<button data-act="${a}">${t}</button>`;
  const aim = (a, to) => ({ all: 'All round', track: 'Follows the drone', fixed: `${num(a.azimuth, 0, '°')}, beam ${num(a.beam, 0, '°')}` })[a.aim] + (to ? ` <button data-aim="${to.from}" data-dir="${to.dir.toFixed(1)}">Point at ${to.name}</button>` : '');
  const next = (from, to) => from && to && Math.hypot(...flat(from.pos, to.pos)) > 1 ? { from: from.key, dir: RF.bearing(from.pos, to.pos), name: to.name.toLowerCase() } : null;
  const relayOn = n.relay && c.relay.link === pick;
  const html = `<thead><tr><th></th><th>Latitude</th><th>Longitude</th><th>Height, m</th><th>Antenna direction</th><th></th></tr></thead><tbody>` + [
    ['gcs', 'GCS', S.ground, c.ground_height, aim(c[pick], next(n.gcs, relayOn ? n.relay : n.drone)), `<small>${S.ground ? S.ground_src : 'no place yet'}</small> ` + (c.ground ? act('home', 'Use autopilot home') : '') + (live ? act('gcshere', 'Put at the drone') : '')],
    ['relay', 'Relay', c.relay.pos, c.relay.height, aim(c.relay, next(n.relay, n.drone)), c.relay.pos ? `<small>repeats ${LINKS[c.relay.link]}</small> ` + act('norelay', 'Remove') : '<small>not used</small>'],
    ['drone', 'Drone', n.drone?.pos, c.plan ? c.plan_height : n.drone?.h ?? c.plan_height, 'All round', c.plan ? '<small>planned</small> ' + act('live', live ? 'Follow the real drone' : 'Remove') : `<small>${live ? 'real drone' : 'no position yet'}</small>`]]
    .map(([k, name, pos, h, dir, more]) => `<tr><th scope="row"><i class="dot ${k}"></i>${name}</th>${cell(k, 'lat', pos?.[0], 6, name + ' latitude')}${cell(k, 'lon', pos?.[1], 6, name + ' longitude')}${cell(k, 'h', h, 1, name + ' height')}<td>${dir}</td><td>${more}</td></tr>`).join('') + '</tbody>';
  if (html !== pointsHtml || force) { box.innerHTML = html; pointsHtml = html; }
}
async function change(set) {
  try { await api('api/settings', set); } catch (e) { say(`Not saved: ${e.message}`); await new Promise(r => setTimeout(r, 2500)); }
  held = null; await poll(); if (S && tab === 'path') drawPoints(true);
}
const PLACE = { gcs: p => ({ ground: p }), relay: p => ({ relay: { pos: p } }), drone: p => ({ plan: p }) };
const HEIGHT = { gcs: h => ({ ground_height: h }), relay: h => ({ relay: { height: h } }), drone: h => ({ plan_height: h }) };
const AIM = { gcs: a => ({ [pick]: { aim: 'fixed', azimuth: a } }), relay: a => ({ relay: { aim: 'fixed', azimuth: a } }) };
const ACT = { home: () => ({ ground: null }), gcshere: () => ({ ground: [S.vehicle.lat, S.vehicle.lon] }), norelay: () => ({ relay: { pos: null } }), live: () => ({ plan: null }) };

// ---------- map ----------
let covKey = '', covImg = null, covShare = 0;
function coverage(rad, agl) {
  const N = 160, M = 40, b = budget(pick), n = stations(), r = S.settings.relay, A = S.ground, em = eastM(), px = 2 * rad / N, g = new Float32Array(M + 1);
  const img = new ImageData(N, N), at = (dx, dy) => height(A[0] + dy / 111320, A[1] + dx / em);
  // margin from a station at (x, y) to a place at (x + dx, y + dy)
  const reach = (x, y, asl, q, ant, dx, dy) => {
    const d = Math.hypot(dx, dy); for (let s = 0; s <= M; s++) g[s] = at(x + dx * s / M, y + dy * s / M);
    const h2 = g[M] + agl;
    return RF.predict(q, Math.hypot(d, h2 - asl)) - RF.diffraction(g, d, asl, h2, q.freq) - RF.aimLoss(ant, Math.atan2(dx, dy) * 180 / Math.PI) - q.sens;
  };
  const relay = n.relay && r.link === pick, [b1, b2] = RF.hopBudgets(b, r, down(pick)), first = relay && hop(n.gcs, n.relay, b1, b).margin, [rx, ry] = relay ? flat(A, n.relay.pos) : [];
  let inside = 0, good = 0;
  for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) {
    const dx = (i + .5 - N / 2) * px, dy = -(j + .5 - N / 2) * px, q = 4 * (j * N + i);
    let m = reach(0, 0, n.gcs.asl, b, b, dx, dy);
    if (relay && first > m) m = Math.max(m, Math.min(first, reach(rx, ry, n.relay.asl, b2, r, dx - rx, dy - ry)));
    const shade = Math.max(.72, Math.min(1.12, 1 + (at(dx - px, dy + px) - at(dx + px, dy - px)) / (px * 3))), c = RF.heat(m);
    if (Math.hypot(dx, dy) <= rad) { inside++; if (m >= S.settings.fade) good++; }
    for (let t = 0; t < 3; t++) img.data[q + t] = Math.min(255, c[t] * shade);
    img.data[q + 3] = 255;
  }
  covShare = good / inside;
  const cv = Object.assign(document.createElement('canvas'), { width: N, height: N }); cv.getContext('2d').putImageData(img, 0, 0);
  return cv;
}
// Background maps. The Pi fetches the pictures and saves them, so a place seen once works offline (not Esri).
// Name, credit line, closest zoom level the service has.
const BASES = {
  none: ['Ground shape only', ''],
  esri_sat: ['Satellite (Esri)', 'Satellite: Esri, Maxar, Earthstar Geographics and the GIS User Community', 18],
  esri_topo: ['Topographic (Esri)', 'Map: Esri and its data providers', 18],
  opentopo: ['Topographic (OpenTopoMap)', 'Map: © OpenStreetMap contributors, SRTM. Style: © OpenTopoMap (CC-BY-SA)', 17],
  gsi: ['Topographic, Japan only (GSI)', 'Map: Geospatial Information Authority of Japan (GSI)', 18],
  osm: ['Streets (OpenStreetMap)', 'Map: © OpenStreetMap contributors', 19] };
const pics = new Map();
let redraw = 0;
function picture(url) {
  let p = pics.get(url);
  if (p && !(p.state === 'failed' && Date.now() > p.retry)) return p;
  if (pics.size > 300) pics.clear();
  p = { state: 'loading', img: new Image() }; pics.set(url, p);
  const done = state => () => { p.state = state; p.retry = Date.now() + 30000; clearTimeout(redraw); redraw = setTimeout(() => tab === 'map' && S && drawMap(), 80); };
  p.img.onload = done('ok'); p.img.onerror = done('failed'); p.img.src = url;
  return p;
}
// Draws the map pictures around centre A, rad metres to each side. P turns latitude and longitude into canvas pixels.
function drawBase(cx, W, base, A, rad, P) {
  const cos = Math.cos(A[0] * Math.PI / 180), dLat = rad / 111320, dLon = dLat / cos;
  const z = Math.max(2, Math.min(BASES[base][2], Math.round(Math.log2(40075016 * cos / 256 / (2 * rad / W))))), n = 2 ** z;
  const [x0, y0] = merc(A[0] + dLat, A[1] - dLon, z).map(v => Math.floor(v / 256)), [x1, y1] = merc(A[0] - dLat, A[1] + dLon, z).map(v => Math.floor(v / 256));
  const lat = y => Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) * 180 / Math.PI, lon = x => x / n * 360 - 180, count = { loading: 0, failed: 0, ok: 0 };
  cx.imageSmoothingEnabled = true;
  for (let x = x0; x <= x1; x++) for (let y = Math.max(0, y0); y <= Math.min(n - 1, y1); y++) {
    const p = picture(`api/map/${base}/${z}/${((x % n) + n) % n}/${y}`); count[p.state]++;
    if (p.state !== 'ok') continue;
    const [l, t] = P(lat(y), lon(x)).map(Math.round), [r, b] = P(lat(y + 1), lon(x + 1)).map(Math.round);
    cx.drawImage(p.img, l, t, r - l, b - t);
  }
  return count;
}
// What part of the map is shown: zoom 1 fits the coverage circle, east and north are metres from the GCS.
const view = { zoom: 1, east: 0, north: 0, fitted: false }, zoomMax = () => +$('#radius').value / 60;
let frame = 0;
const redrawMap = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(() => S && drawMap()); };
// Keeps the place under (px, py) still. Both run from -1 to 1 across the map, y upwards.
function zoomBy(f, px = 0, py = 0) {
  const rad = +$('#radius').value, was = rad / view.zoom; view.fitted = true;
  view.zoom = Math.max(.5, Math.min(zoomMax(), view.zoom * f));
  if (Math.abs(view.zoom - 1) < .01) view.zoom = 1;
  const shift = was - rad / view.zoom; move(px * shift, py * shift);
}
function move(east, north) {
  const far = 2 * $('#radius').value, keep = v => Math.max(-far, Math.min(far, v));
  view.east = keep(view.east + east); view.north = keep(view.north + north); view.fitted = true; redrawMap();
}
// Shows all stations
function fitView() {
  const rad = +$('#radius').value, all = S?.ground ? Object.values(stations()).filter(n => n).map(n => flat(S.ground, n.pos)) : [];
  Object.assign(view, { zoom: 1, east: 0, north: 0, fitted: all.length > 1 });
  if (all.length < 2) return;
  const lo = k => Math.min(...all.map(p => p[k])), hi = k => Math.max(...all.map(p => p[k]));
  view.zoom = Math.max(.5, Math.min(zoomMax(), rad / Math.max((hi(0) - lo(0)) * .75, (hi(1) - lo(1)) * .85, rad * .15)));
  view.east = (lo(0) + hi(0)) / 2; view.north = (lo(1) + hi(1)) / 2 + .05 * rad / view.zoom;
}
const LINK = { 'reliable link': '#4cd964', 'weak link': '#ffb03a', 'no link': '#ff5a4f' };
const PIN = { gcs: '#12e0c8', relay: '#d59bff', drone: '#ffb547' };
// Something being dragged on the Path page: set() puts its new value into S until it is saved
let held = null, tool = '', spots = [];
function drawMap() {
  const cv = $('#cover'), cx = cv.getContext('2d'), W = cv.width, u = W / 720, heat = tab === 'map';
  cx.clearRect(0, 0, W, W); spots = [];
  if (!S.ground) { cx.fillStyle = css('--ink2'); cx.font = `${20 * u}px sans-serif`; cx.textAlign = 'center'; cx.fillText('Waiting for a GPS position', W / 2, W / 2); $('#covtext').textContent = NEED_GCS; $('#credit').textContent = ''; return; }
  const n = stations(), c = S.settings, rad = +$('#radius').value, agl = c.plan_height, A = S.ground, b = budget(pick), f = c.fade;
  if (!held) loadGround(...A, groundNeed());
  if (!view.fitted && (n.drone || n.relay)) fitView();
  if (heat) {
    const key = JSON.stringify([rad, agl, A, pick, b, c.ground_height, f, c.relay, ground.key, ground.state]);
    if (key !== covKey) { covImg = coverage(rad, agl); covKey = key; }
  }
  const half = rad / view.zoom, C = offset(view.east, view.north);      // what is on screen
  const P = (lat, lon) => [W / 2 + (lon - C[1]) * eastM() / half * W / 2, W / 2 - (lat - C[0]) * 111320 / half * W / 2];
  const a = P(...A), size = W * view.zoom, base = $('#base').value, count = base === 'none' ? null : drawBase(cx, W, base, C, half, P);
  cx.imageSmoothingEnabled = true; cx.imageSmoothingQuality = 'high';
  if (heat) { cx.globalAlpha = count ? $('#veil').value / 100 : 1; cx.drawImage(covImg, a[0] - size / 2, a[1] - size / 2, size, size); cx.globalAlpha = 1; }
  $('#veil').disabled = !count;
  $('#credit').textContent = !count ? '' : `${BASES[base][1]}.${count.loading ? ' Loading the map.' : count.failed ? ` ${count.failed} map pictures are missing: ${base === 'gsi' ? 'this map covers only Japan and needs internet the first time' : 'open this place once with internet to save them'}.` : ''}`;

  const line = (path, col, w, under = 'rgba(20,24,26,.75)', extra = 4) => { cx.lineCap = cx.lineJoin = 'round'; for (const [s, t] of [[under, w + extra], [col, w]]) { cx.strokeStyle = s; cx.lineWidth = t * u; cx.beginPath(); path(); cx.stroke(); } };
  const pill = (t, x, y, col, px, edge) => {       // x, y: centre
    cx.font = `500 ${px * u}px "Segoe UI",Roboto,sans-serif`; cx.textAlign = 'center'; cx.textBaseline = 'middle';
    const w = cx.measureText(t).width + px * 1.6 * u, h = px * 1.9 * u;
    cx.beginPath(); cx.roundRect(x - w / 2, y - h / 2, w, h, h * .42); cx.fillStyle = 'rgba(27,31,34,.92)'; cx.fill(); cx.lineWidth = 1.5 * u; cx.strokeStyle = edge || 'rgba(110,125,130,.5)'; cx.stroke();
    cx.fillStyle = col; cx.fillText(t, x, y + u); cx.textBaseline = 'alphabetic';
  };
  const pin = s => {                                // the tip of the pin is the exact place
    const [x, y] = P(...s.pos), r = 13 * u, t = `${s.name} ▲ ${num(s.h, 0, ' m')}`, col = PIN[s.key];
    cx.beginPath(); cx.moveTo(x, y); cx.quadraticCurveTo(x - r * .5, y - r * 1.2, x - r * .95, y - r * 1.9);
    cx.arc(x, y - r * 2.2, r, Math.PI * .9, Math.PI * .1); cx.quadraticCurveTo(x + r * .5, y - r * 1.2, x, y); cx.closePath();
    cx.fillStyle = col; cx.fill(); cx.lineWidth = 2.5 * u; cx.strokeStyle = '#1b1f22'; cx.stroke();
    cx.beginPath(); cx.arc(x, y - r * 2.2, r * .45, 0, 7); cx.fillStyle = '#1b1f22'; cx.fill();
    cx.font = `500 ${17 * u}px "Segoe UI",Roboto,sans-serif`;
    const gap = r + 8 * u + (cx.measureText(t).width + 27 * u) / 2; pill(t, x + (x > W * .72 ? -gap : gap), y - r * 2.2, col, 17);
    spots.push({ what: s.key, x: x / W, y: (y - r * 1.6) / W, r: 26 / 720 });
  };
  // Beam of a directional antenna. On the Path page the dot at its end turns a fixed one.
  const onTop = [], beam = (s, ant, dir, col) => {
    if (ant.aim === 'all' || dir == null) return;
    const [x, y] = P(...s.pos), az = ((ant.aim === 'fixed' ? ant.azimuth : dir) - 90) * Math.PI / 180, side = Math.min(180, ant.beam / 2) * Math.PI / 180, r = 130 * u;
    cx.beginPath(); cx.moveTo(x, y); cx.arc(x, y, r, az - side, az + side); cx.closePath(); cx.globalAlpha = .2; cx.fillStyle = col; cx.fill(); cx.globalAlpha = .8; cx.lineWidth = 1.5 * u; cx.strokeStyle = col; cx.stroke(); cx.globalAlpha = 1;
    if (heat || ant.aim !== 'fixed') return;
    const hx = x + r * Math.cos(az), hy = y + r * Math.sin(az);
    onTop.push(() => { cx.beginPath(); cx.arc(hx, hy, 9 * u, 0, 7); cx.fillStyle = col; cx.fill(); cx.lineWidth = 2.5 * u; cx.strokeStyle = '#1b1f22'; cx.stroke(); pill(num(ant.azimuth, 0, '°'), hx, hy - 24 * u, col, 14); });
    spots.push({ what: 'aim-' + s.key, x: hx / W, y: hy / W, r: 24 / 720 });
  };
  const relayOn = n.relay && c.relay.link === pick, first = relayOn ? n.relay : n.drone;
  cx.strokeStyle = PIN.gcs; cx.globalAlpha = .55; for (const [r, w] of [[29, 3], [43, 1.5]]) { cx.lineWidth = w * u; cx.beginPath(); cx.arc(...a, r * u, 0, 7); cx.stroke(); } cx.globalAlpha = 1;
  beam(n.gcs, b, first ? RF.bearing(A, first.pos) : null, PIN.gcs);
  if (relayOn) beam(n.relay, c.relay, n.drone ? RF.bearing(n.relay.pos, n.drone.pos) : null, PIN.relay);
  if (!c.plan) line(() => { let on = 0; for (const r of H) if (r.lat != null) { const p = P(r.lat, r.lon); on++ ? cx.lineTo(...p) : cx.moveTo(...p); } }, PIN.drone, 1.5, 'rgba(20,24,26,.5)', 2);

  // links: thick for the way the signal takes, thin for the other way
  const ends = h => [P(...h.from.pos), P(...h.to.pos)], none = 'rgba(0,0,0,0)';
  const r = n.drone ? route(n.drone) : relayOn ? { hops: [hop(n.gcs, n.relay, RF.hopBudgets(b, c.relay, down(pick))[0], b)], other: [] } : { hops: [], other: [] };
  const live = n.drone?.live && !r.via ? fresh(pick)?.dbm : null;
  for (const h of r.other) { const [p, q] = ends(h); cx.setLineDash([3 * u, 9 * u]); line(() => { cx.moveTo(...p); cx.lineTo(...q); }, 'rgba(255,255,255,.75)', 2.5, none, 0); cx.setLineDash([]); }
  const labels = [];
  for (const h of r.hops) {
    const [p, q] = ends(h), go = () => { cx.moveTo(...p); cx.lineTo(...q); }, state = word(live != null ? live - h.b.sens : h.margin);
    line(go, 'rgba(20,24,26,.55)', 9, none, 0); cx.setLineDash([24 * u, 18 * u]); line(go, LINK[state], 6, none, 0); cx.setLineDash([]);
    const long = Math.hypot(q[0] - p[0], q[1] - p[1]); labels.push([dist(h.d), (p[0] + q[0]) / 2, (p[1] + q[1]) / 2 + (long < 200 * u ? 34 * u : 0)]);
  }
  for (const s of [n.gcs, n.relay, n.drone]) if (s) pin(s);
  for (const [t, x, y] of labels) pill(t, x, y, '#fff', 20, 'rgba(18,224,200,.6)');
  onTop.forEach(f => f());

  const bar = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000].filter(m => m / half * W / 2 < W * .25).pop(), bl = bar / half * W / 2;
  line(() => { cx.moveTo(24 * u, W - 22 * u); cx.lineTo(24 * u + bl, W - 22 * u); }, '#fff', 3); pill(dist(bar), 24 * u + Math.max(bl / 2, 34 * u), W - 44 * u, '#fff', 14);
  $('#zoomin').disabled = view.zoom >= zoomMax(); $('#zoomout').disabled = view.zoom <= .5;
  cv.style.touchAction = view.zoom > 1 || tool ? 'none' : 'pan-y';   // on a phone the page still scrolls until the map is zoomed in
  cv.style.cursor = tool ? 'crosshair' : 'grab';
  if (!heat) return;
  $('#covkey').innerHTML = [...RF.LEVELS].reverse().map(([m, name, ...c], i) => `<span><i style="background:rgb(${c})"></i>${name}<b>${i ? `${num(b.sens + m)} to ${num(b.sens + m + 10)}` : `${num(b.sens + m)} or stronger`}</b></span>`).join('') + `<span><i style="background:rgb(${RF.heat(-1)})"></i>No link<b>below ${num(b.sens)} dBm</b></span>`;
  const reach = Math.min(RF.maxRange(b, f), RF.horizon(c.ground_height, agl));
  $('#covfacts').innerHTML = [['Reliable area in the circle', `${num(covShare * 100)}%`], ['Range in open space', dist(reach)], ['Receiver limit', num(b.sens, 0, ' dBm')]].map(x => `<div><dt>${x[0]}</dt><dd>${x[1]}</dd></div>`).join('');
  if (document.activeElement !== $('#agl')) $('#agl').value = agl;
  $('#covtext').textContent = `${groundNote()}Reliable means at least ${num(f)} dB in reserve. ${relayOn ? 'With the relay, the colour shows the weaker of the two hops. ' : ''}${b.aim === 'track' ? 'The GCS antenna is assumed to turn towards each place. ' : ''}Trees, buildings and interference are not included.`;
}

// ---------- Wi-Fi ----------
function drawAir() {
  const w = S.links.wifi, head = h => `<thead><tr>${h.map(x => `<th>${x}</th>`).join('')}</tr></thead>`;
  if (!w) { $('#stations').innerHTML = '<tbody><tr><td>No Wi-Fi interface found. The extension needs the Pi\'s own network access: check the permissions in the README.</td></tr></tbody>'; return; }
  const mode = { AP: 'Hotspot', managed: 'Joined to', module: 'Separate module' }[w.type] || w.type;
  $('#stations').innerHTML = head(['Connected device', 'Signal', 'Speed out', 'Speed in', 'Retries', 'Last heard']) + '<tbody>' +
    (w.stations.map(s => `<tr><td>${esc(s.mac)}</td><td>${num(s.dbm, 0, ' dBm')}</td><td>${num(s.tx_mbps, 1, ' Mbit/s')}</td><td>${num(s.rx_mbps, 1, ' Mbit/s')}</td><td>${num(s.retries)}</td><td>${num(s.idle_ms, 0, ' ms ago')}</td></tr>`).join('') || `<tr><td colspan="6">${w.type === 'module' ? `Module signal ${num(w.dbm, 0, ' dBm')}` : 'Nothing connected'}</td></tr>`) +
    `<tr><td colspan="6">${esc(w.iface)}: ${mode} ${esc(w.ssid || '')}${w.freq ? `, ${w.freq} MHz` : ''}</td></tr></tbody>`;
}
const chan = f => f === 2484 ? 14 : f < 2500 ? Math.round((f - 2407) / 5) : Math.round((f - 5000) / 5);
async function scan() {
  const b = $('#scan'), m = $('#scanmsg'); b.disabled = true; m.textContent = 'Scanning, this can take 20 seconds';
  try {
    const nets = (await api('api/wifi/scan')).sort((a, b) => b.signallevel - a.signallevel);
    m.textContent = `${nets.length} networks found`;
    const own = S.links.wifi?.freq, el = $('#channels'), w = width(el), h = 220, L = 42, R = w - 12, B = h - 28, T = 22;
    const lo = -100, y = v => B - (Math.max(lo, Math.min(-30, v)) - lo) / 70 * (B - T), x = f => L + (f - 2400) / 90 * (R - L);
    let s = ''; for (let v = -100; v <= -30; v += 20) s += `<line x1="${L}" x2="${R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${num(v)}</text>`;
    if (own > 2400 && own < 2500) s += `<rect x="${x(own - 10)}" width="${x(own + 10) - x(own - 10)}" y="${T}" height="${B - T}" fill="var(--wifi)" opacity=".2"/><text class="ink" x="${x(own)}" y="15" text-anchor="middle">This drone</text>`;
    for (const n of nets.filter(n => n.frequency < 2500)) { const p = y(n.signallevel); s += `<path d="M${x(n.frequency - 10)} ${B}L${x(n.frequency - 8)} ${p}H${x(n.frequency + 8)}L${x(n.frequency + 10)} ${B}" fill="var(--ink)" fill-opacity=".06" stroke="var(--ink2)" stroke-width="2"><title>${esc(n.ssid || 'Hidden network')} ${n.signallevel} dBm</title></path>`; }
    for (const c of [1, 6, 11]) s += `<text x="${x(2407 + 5 * c)}" y="${h - 9}" text-anchor="middle">channel ${c}</text>`;
    el.innerHTML = svg(w, h, s, '2.4 GHz networks by channel and signal');
    $('#nets').innerHTML = '<thead><tr><th>Network</th><th>Channel</th><th>Signal</th></tr></thead><tbody>' + nets.map(n => `<tr><td>${esc(n.ssid || 'Hidden network')}</td><td>${chan(n.frequency)} (${n.frequency} MHz)</td><td>${num(n.signallevel, 0, ' dBm')}</td></tr>`).join('') + '</tbody>';
  } catch (e) { m.textContent = `Scan failed: ${e.message}`; }
  b.disabled = false;
}

// ---------- setup ----------
function buildForm() {
  const c = S.settings, f = (n, label, v, extra = 'type="number" step="any"') => `<label>${label}<input name="${n}" value="${esc(v)}" ${extra}></label>`;
  const sel = (n, label, v, o) => `<label>${label}<select name="${n}">${Object.entries(o).map(([k, t]) => `<option value="${k}" ${k === v ? 'selected' : ''}>${t}</option>`).join('')}</select></label>`;
  const aim = (k, a, who) => `${sel(k + '.aim', `${who} antenna direction`, a.aim, { all: 'All round (no direction)', track: 'Turns with the drone (tracker)', fixed: 'Fixed direction' })}${f(k + '.azimuth', 'Points to, degrees from north', a.azimuth, 'type="number" step="any" min="0" max="360" data-aimed="fixed"')}${f(k + '.beam', 'Beam width, degrees', a.beam, 'type="number" step="any" min="5" max="360" data-aimed="fixed track"')}`;
  const sender = (k, side) => `<h3 class="wide">Transmitter: ${side} side</h3>${f(k + '.tx', 'Transmit power, dBm', c[k].tx)}${f(k + '.loss', 'Cable loss, dB', c[k].loss)}`, hears = (k, side) => `<h3 class="wide">Receiver: ${side} side</h3>`;
  const gcs = k => f(k + '.gt', 'GCS antenna gain, dBi', c[k].gt) + aim(k, c[k], 'GCS'), own = k => f(k + '.gr', 'Drone antenna gain, dBi', c[k].gr), limit = k => f(k + '.sens', 'Receiver limit, dBm', c[k].sens);
  const link = k => `<fieldset data-link="${k}"><legend>${LINKS[k]}</legend><label class="wide">Fill in from a common radio<select data-preset><option value="">Choose a radio</option>${Object.entries(PRESETS).filter(p => p[1][0] === k).map(p => `<option>${p[0]}</option>`).join('')}</select></label>
    ${f(k + '.name', 'Radio name', c[k].name, 'maxlength="40"')}${f(k + '.freq', 'Frequency, MHz', c[k].freq)}
    ${down(k) ? sender(k, 'drone') + own(k) + hears(k, 'GCS') + gcs(k) + limit(k) : sender(k, 'GCS') + gcs(k) + hears(k, 'drone') + own(k) + limit(k)}${k === 'telem' ? sel('radio_scale', 'Signal report format', c.radio_scale, { sik: 'SiK or RFD900', int8: 'dBm as a signed byte', percent: 'Percent' }) + sel('radio_role', 'Signal report comes from', c.radio_role, { telem: 'Telemetry radio', wifi: 'Wi-Fi telemetry module' }) : k === 'rc' ? sel('rc_scale', 'RC signal format', c.rc_scale, { crsf: 'ELRS or Crossfire, RSSI', crsf_lq: 'ELRS or Crossfire, link quality', percent: 'Other receiver, percent' }) : k === 'wifi' ? f('wifi_iface', 'Interface (empty = automatic)', c.wifi_iface, 'maxlength="15"') : ''}</fieldset>`;
  const r = c.relay, relay = `<fieldset><legend>Relay (optional)</legend><p class="hint wide">A second radio between GCS and drone. It is ${r.pos ? 'in use' : 'off until you place it on the Path page'}.</p>${sel('relay.link', 'Repeats this link', r.link, LINKS)}
    <h3 class="wide">Receiver: hears the GCS (for the VTx: the drone)</h3>${f('relay.sens', 'Receiver limit, dBm', r.sens)}<h3 class="wide">Transmitter: sends to the drone (for the VTx: to the GCS)</h3>${f('relay.tx', 'Transmit power, dBm', r.tx)}${f('relay.loss', 'Cable loss, dB', r.loss)}${f('relay.gain', 'Antenna gain, dBi', r.gain)}${aim('relay', r, 'Relay')}</fieldset>`;
  $('#form').innerHTML = `<fieldset><legend>Connection</legend><label class="check wide"><input type="checkbox" name="demo" ${c.demo ? 'checked' : ''}>Demo flight (pretend data, no drone needed)</label>${f('vehicle', 'Vehicle system ID', c.vehicle)}${f('mavlink_url', 'MAVLink2Rest address (empty = automatic)', c.mavlink_url, 'maxlength="200"')}${f('fade', 'Safety reserve, dB', c.fade)}</fieldset>` + KEYS.map(link).join('') + relay + '<button id="save">Save settings</button> <span id="saved" role="status"></span>';
  showAimed();
}
// Only fields the user changed are sent, so places and directions set on the Path page are not overwritten
const changedFields = () => [...$('#form').elements].filter(el => el.name && (el.type === 'checkbox' ? el.checked !== el.defaultChecked : el.options ? !el.selectedOptions[0]?.defaultSelected : el.value !== el.defaultValue));
function showAimed() { $$('#form [data-aimed]').forEach(el => { el.closest('label').hidden = !el.dataset.aimed.includes(el.form.elements[el.name.split('.')[0] + '.aim'].value); }); }
$('#form').addEventListener('change', e => {
  showAimed();
  const p = e.target.matches('[data-preset]') && PRESETS[e.target.value]; if (!p) return;
  [['name', e.target.value], ['freq', p[1]], ['tx', p[2]], ['gt', p[3]], ['gr', p[4]], ['sens', p[5]]].forEach(([n, v]) => { e.target.form.elements[`${p[0]}.${n}`].value = v; });
});
$('#form').addEventListener('submit', async e => {
  e.preventDefault(); const out = {};
  for (const el of changedFields()) {
    const v = el.type === 'checkbox' ? el.checked : el.type === 'number' ? +el.value : el.value, [a, b] = el.name.split('.');
    if (b) (out[a] ??= {})[b] = v; else out[a] = v;
  }
  const m = $('#saved');
  try { const was = S.settings.demo; await api('api/settings', out); if ('demo' in out && was !== out.demo) { H = []; await new Promise(r => setTimeout(r, 700)); } await poll(); buildForm(); $('#saved').textContent = 'Settings saved. Next: place the stations on the Path page.'; } catch (err) { m.textContent = `Not saved: ${err.message}`; }
});
async function listLogs() {
  const l = await api('api/logs').catch(() => []), box = $('#flown'), now = box.value;
  box.innerHTML = '<option value="">Live, last 15 minutes</option>' + l.filter(f => f.name !== S?.recording?.name).map(f => `<option>${f.name}</option>`).join('');
  box.value = now; if (box.value !== now) { box.value = ''; pickFlight(''); }
  $('#logs').innerHTML = l.map(f => `<li><a href="api/logs/${f.name}" download>${f.name}</a> (${num(f.size / 1024)} kB)</li>`).join('') || '<li>None yet. Press Record flight before take-off.</li>';
}

// ---------- page ----------
function draw() {
  const v = S.vehicle;
  $('#flight').innerHTML = [['Drone', !v.id ? 'not found' : v.alive ? (v.armed ? 'armed' : 'disarmed') : 'connection lost'], ['Distance', dist(S.dist)], ['Height', num(v.alt_rel, 0, ' m')],
    ...(S.board ? [['Pi', `${num(S.board.temp, 0, ' °C')}${S.board.fan == null ? '' : S.board.fan ? `, fan ${num(S.board.fan)} rpm` : ', fan off'}${S.board.low_voltage ? ', low voltage!' : ''}`]] : [])].map(f => `<div><dt>${f[0]}</dt><dd>${f[1]}</dd></div>`).join('');
  const r = $('#rec'); r.classList.toggle('on', !!S.recording); r.textContent = S.recording ? `Stop recording (${S.recording.rows} rows)` : 'Record flight';
  say(S.demo ? 'Demo flight: these readings are made up. Turn this off in Setup before a real flight.' : S.error ? `${S.error}. Check that the flight controller is connected in BlueOS, or turn on the demo flight in Setup.`
    : v.id && !S.links.telem && S.settings.radio_role === 'telem' ? 'No telemetry radio report. ArduPilot does not pass it on by itself: install rf_relay.lua from the project folder.' : '');
  $$('[data-pick] button').forEach(b => b.setAttribute('aria-pressed', b.dataset.v === pick));
  $$('.links button').forEach(b => { const k = b.dataset.v, l = fresh(k); b.lastChild.textContent = l?.dbm != null ? num(l.dbm, 0, ' dBm') : l?.lq != null ? num(l.lq, 0, '%') : down(k) ? 'predicted' : 'no signal'; });
  $$('[data-tool]').forEach(b => b.setAttribute('aria-pressed', b.dataset.tool === tool));
  $$('#span button').forEach(b => b.setAttribute('aria-pressed', +b.dataset.v === span));
  if (tab === 'live') { drawRuler(); drawNumbers(); drawHistory(); drawScatter(); drawSticks(); drawAir(); }
  if (tab === 'path') drawPath();
  if (tab === 'map') drawMap();
}
async function poll() {
  try {
    const s = await api('api/state'); if (!s.vehicle) return;
    if (!ready) H = await api('api/history');
    const last = H.at(-1);
    S = s; held?.set(S);
    if (!last || s.t > last.t + .05) { const dbm = k => s.links[k]?.fresh ? s.links[k].dbm : null; H.push({ t: s.t, lat: s.vehicle.lat, lon: s.vehicle.lon, d: s.dist, d3: s.d3, telem: dbm('telem'), rc: dbm('rc'), wifi: dbm('wifi') }); }
    while (H.length && H[0].t < s.t - 900) H.shift();
    if (!ready) { ready = true; buildForm(); listLogs(); }
    draw();
  } catch (e) { say('The extension is not answering. Check the connection to the drone.'); }
}
function show(t) {
  tab = t; $$('section').forEach(s => s.classList.toggle('on', s.id === t));
  $$('#tabs button').forEach(b => b.setAttribute('aria-selected', b.dataset.tab === t));
  const slot = $(`#${t} .mapslot`); if (slot) { slot.append($('#mapbox')); $(`#${t} .toolslot`).append($('#maptools')); }     // Path and Map share one map
  if (t === 'setup' && ready && !changedFields().length) buildForm();
  if (t === 'live' && ready) listLogs();
  memory.set('tab', t); tool = ''; view.fitted = false;
  if (S) draw();
}
$$('[data-pick]').forEach(p => p.innerHTML = KEYS.map(k => `<button data-v="${k}"><i style="background:var(--${k})"></i>${LINKS[k]}<b></b></button>`).join(''));
$('[data-key]').innerHTML = MEASURED.map(k => `<span><i style="background:var(--${k})"></i>${LINKS[k]}</span>`).join('') + '<span>in dBm</span>';
document.addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.tab) show(b.dataset.tab);
  else if (b.closest('[data-pick]')) { pick = b.dataset.v; memory.set('pick', pick); if (S) draw(); }
  else if (b.closest('#span')) { span = +b.dataset.v; if (S) draw(); }
  else if (b.id === 'scan' && S) scan();
  else if (b.id === 'rec' && S) { try { await api('api/record', { on: !S.recording }); await poll(); listLogs(); } catch (x) { alert(x.message); } }
  else if (b.dataset.tool != null) { tool = tool === b.dataset.tool ? '' : b.dataset.tool; if (S) draw(); }
  else if (b.dataset.act && S) change(ACT[b.dataset.act]());
  else if (b.dataset.aim && S) change(AIM[b.dataset.aim](+b.dataset.dir));
});
const memory = { get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private window */ } } };
$('#base').innerHTML = Object.entries(BASES).map(([k, b]) => `<option value="${k}">${b[0]}</option>`).join('');
$('#base').value = BASES[memory.get('base')] ? memory.get('base') : 'esri_sat';
if (KEYS.includes(memory.get('pick'))) pick = memory.get('pick');
if (memory.get('veil') !== null) $('#veil').value = memory.get('veil');
['radius', 'base'].forEach(i => $('#' + i).addEventListener('change', () => S && draw()));
$('#radius').addEventListener('change', () => { fitView(); if (S) draw(); });
$('#agl').addEventListener('change', e => change({ plan_height: +e.target.value }));
{ // zoom with buttons, mouse wheel or two fingers; drag to move
  const cv = $('#cover'), touch = new Map(), spot = p => { const b = cv.getBoundingClientRect(); return [(p.clientX - b.left) / b.width * 2 - 1, 1 - (p.clientY - b.top) / b.height * 2]; };
  $('#zoomin').onclick = () => zoomBy(1.5); $('#zoomout').onclick = () => zoomBy(1 / 1.5);
  $('#zoomreset').onclick = () => { fitView(); redrawMap(); };
  cv.addEventListener('wheel', e => {
    const was = view.zoom; zoomBy(Math.exp(-Math.max(-100, Math.min(100, e.deltaY * (e.deltaMode ? 30 : 1))) / 300), ...spot(e));
    if (view.zoom !== was) e.preventDefault();       // at the zoom limit the page scrolls again
  }, { passive: false });
  const placeAt = p => { const half = $('#radius').value / view.zoom; return offset(view.east + p[0] * half, view.north + p[1] * half); };
  let start = null;
  cv.addEventListener('pointerdown', e => {
    if (e.button || !S?.ground) return;
    const p = spot(e); touch.set(e.pointerId, p); cv.setPointerCapture(e.pointerId); start = touch.size === 1 ? { p, moved: false } : null;
    if (tab !== 'path' || tool || touch.size > 1) { held = null; return; }
    const x = (p[0] + 1) / 2, y = (1 - p[1]) / 2, hit = spots.filter(s => Math.hypot(s.x - x, s.y - y) < s.r).at(-1);
    if (hit) start.hit = hit.what;
  });
  cv.addEventListener('pointermove', e => {
    const old = touch.get(e.pointerId); if (!old) return;
    const now = spot(e), other = [...touch].find(t => t[0] !== e.pointerId)?.[1], half = $('#radius').value / view.zoom;
    if (start && !start.moved && Math.hypot(now[0] - start.p[0], now[1] - start.p[1]) < .012) return;      // still a click
    if (start) start.moved = true;
    touch.set(e.pointerId, now);
    if (start?.hit) {
      if (start.hit.startsWith('aim-')) {
        const k = start.hit.slice(4), from = stations()[k].pos, link = pick, az = Math.round(RF.bearing(from, placeAt(now))) % 360;
        held = { save: AIM[k](az), set: s => { (k === 'gcs' ? s.settings[link] : s.settings.relay).azimuth = az; } };
      } else {
        const k = start.hit, q = placeAt(now);
        held = { save: PLACE[k](q), set: s => { if (k === 'relay') s.settings.relay.pos = q; else if (k === 'drone') s.settings.plan = q; else s.ground = q; } };
      }
      held.set(S); return redrawMap();
    }
    if (!other) return move((old[0] - now[0]) * half, (old[1] - now[1]) * half);
    const gap = p => Math.max(.05, Math.hypot(p[0] - other[0], p[1] - other[1]));
    move((old[0] - now[0]) * half / 2, (old[1] - now[1]) * half / 2);
    zoomBy(gap(now) / gap(old), (now[0] + other[0]) / 2, (now[1] + other[1]) / 2);
  });
  cv.addEventListener('pointerup', e => {
    if (!touch.delete(e.pointerId)) return;
    if (held) change(held.save);
    else if (start && !start.moved && tab === 'path' && tool) { const k = tool; tool = ''; change(PLACE[k](placeAt(start.p))); }
    start = null;
  });
  cv.addEventListener('pointercancel', e => { touch.delete(e.pointerId); held = start = null; });
}
$('#points').addEventListener('change', e => {
  const { point: k, f } = e.target.dataset; if (!k) return;
  if (f === 'h') { if (e.target.value !== '') change(HEIGHT[k](+e.target.value)); return; }
  const v = ['lat', 'lon'].map(q => $(`[data-point=${k}][data-f=${q}]`).value);
  if (v.every(x => x !== '')) change(PLACE[k](v.map(Number)));
});
$('#veil').addEventListener('input', () => S && drawMap());
['base', 'veil'].forEach(i => $('#' + i).addEventListener('change', e => memory.set(i, e.target.value)));
$('#flown').addEventListener('change', e => pickFlight(e.target.value));
addEventListener('resize', () => S && draw());
show(['setup', 'path', 'live', 'map'].includes(memory.get('tab')) ? memory.get('tab') : 'setup');
(async function loop() { if (!document.hidden) await poll(); setTimeout(loop, 600); })();
document.addEventListener('visibilitychange', () => { if (!document.hidden) ready = ready && H.length > 0 && Date.now() / 1000 - H.at(-1).t < 5; });
