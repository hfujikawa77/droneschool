const RF = require('../app/static/rf.js'), assert = require('assert');
const near = (a, b, t, m) => assert(Math.abs(a - b) <= t, `${m}: got ${a}, expected ${b}`);
near(RF.fspl(1000, 2400), 100.05, 0.05, 'path loss at 1 km, 2.4 GHz');
near(RF.fspl(2000, 915) - RF.fspl(1000, 915), 6.02, 0.01, 'double the distance costs 6 dB');
near(RF.horizon(10, 0) / 1000, 4.12 * Math.sqrt(10), 0.05, 'radio horizon, 4.12 sqrt(h)');
near(RF.fresnel(500, 1000, 2400), 5.59, 0.02, 'Fresnel radius mid path');
near(RF.knife(0), 6.0, 0.1, 'knife edge touching the line costs 6 dB');
near(RF.knife(2.4), 20.5, 0.6, 'knife edge, deep shadow');
const k = { tx: 20, gt: 2, gr: 2, loss: 1, sens: -108, freq: 2440 }, r = RF.maxRange(k, 10);
near(RF.predict(k, r), -98, 0.01, 'range formula agrees with prediction');
const flat = new Array(41).fill(0), hill = flat.map((_, i) => i === 20 ? 60 : 0);
assert.equal(RF.diffraction(flat, 1000, 50, 50, 2440), 0, 'high above flat ground: no terrain loss');
const L = RF.diffraction(hill, 1000, 20, 20, 2440);
assert(L > 25 && L < 50, 'hill blocks the path: ' + L);
assert(RF.diffraction(hill, 1000, 20, 20, 433) < L, 'lower frequency bends round a hill better');
near(RF.diffraction(hill, 1000, 20, 45, 2440), RF.diffraction([...hill].reverse(), 1000, 45, 20, 2440), 0.01, 'same in both directions');
assert(RF.clearance(hill, 1000, 20, 20, 2440).ratio < 0);
const f = RF.fit(Array.from({ length: 60 }, (_, i) => [10 + 20 * i, -30 - 27 * Math.log10(10 + 20 * i)]));
near(f.n, 2.7, 1e-6, 'fit recovers the exponent'); near(f.r2, 1, 1e-9, 'fit quality');
assert.equal(RF.fit([[10, -40]]), null);

// RC readings stop at -50 dBm: the fit must not use the flat part
const wave = i => 1.5 * Math.sin(i * 2.4), fly = (n, max) => Array.from({ length: 600 }, (_, i) => {
  const d = 5 + (max - 5) * (1 - Math.abs(i / 300 - 1)); return [d, RF.predict(k, 1) - 10 * n * Math.log10(d) + wave(i)]; });
const flatten = p => p.map(q => [q[0], Math.min(-50, q[1])]);
for (const n of [2, 3]) {
  const p = flatten(fly(n, 500)), u = RF.unclipped(p, 'rc');
  near(RF.fit(u.points).n, n, 0.1, `clipped RC flight, n = ${n}`);
  assert(u.from > 0 && u.points.every(q => q[0] > u.from && q[1] < -51), 'no flat readings left');
}
assert(RF.fit(flatten(fly(2, 500))).n < 1.8, 'without the filter the same flight reads too low');
assert.equal(RF.fit(RF.unclipped(flatten(fly(2, 100)), 'rc').points), null, 'too short a flight gives no n, not a wrong one');
const strong = fly(2, 500);
assert.equal(RF.unclipped(strong, 'telem').points, strong, 'other links keep their strong readings');
assert.equal(RF.unclipped(fly(2, 500).filter(q => q[0] > 200), 'rc').from, 0, 'nothing flat, nothing left out');

// recordings
const rows = RF.parseCsv('time,d3,rc,rc_healthy,rc_freq,rc_tx,rc_gt,rc_gr,rc_loss,rc_sens\r\n2026-12-22T10:00:00.000+09:00,120.5,,True,2440,20,2,2,1,-108\r\n');
assert.equal(rows.length, 1);
assert.equal(rows[0].d3, 120.5); assert.equal(rows[0].rc, null, 'an empty cell is no reading, not 0 dBm');
assert.deepEqual(RF.savedBudget(rows[0], 'rc'), { freq: 2440, tx: 20, gt: 2, gr: 2, loss: 1, sens: -108 });
assert.equal(RF.savedBudget({ d3: 5, rc: -60 }, 'rc'), null, 'older recordings have no settings');
assert.equal(RF.savedBudget(undefined, 'rc'), null);

// relay hops: every radio value must come from the station that has that radio
{ const b = { freq: 5800, tx: 14, loss: 1, gt: 9, gr: 2, sens: -90 }, r = { tx: 25, loss: 3, gain: 5, sens: -80 };
  assert.deepEqual(RF.hopBudgets(b, r, false), [{ ...b, gr: 5, sens: -80 }, { ...b, tx: 25, loss: 3, gt: 5 }], 'GCS sends, relay hears; relay sends, drone hears');
  assert.deepEqual(RF.hopBudgets(b, r, true), [{ ...b, tx: 25, loss: 3, gr: 5 }, { ...b, gt: 5, sens: -80 }], 'relay sends, GCS hears; drone sends, relay hears'); }

// map
const level = m => RF.LEVELS.find(s => s.slice(2).join() === RF.heat(m).join())?.[1] ?? 'No link';
assert.deepEqual([-80, -.1, 0, 9.9, 10, 20, 29.9, 30, 90].map(level), ['No link', 'No link', 'Weak', 'Weak', 'Fair', 'Good', 'Good', 'Excellent', 'Excellent']);
assert(RF.heat(40)[1] > RF.heat(40)[0], 'excellent is green'); assert(RF.heat(5)[0] > 2 * RF.heat(5)[1], 'weak is red');
assert.deepEqual(RF.heat(NaN), RF.heat(-1), 'no value looks like no link');
assert.deepEqual([-1, 0, 9.9, 10].map(m => RF.linkWord(m, 10)), ['no link', 'weak link', 'weak link', 'reliable link']);

// antenna direction and relay
near(RF.bearing([0, 0], [1, 0]), 0, 1e-9, 'north'); near(RF.bearing([0, 0], [0, 1]), 90, 1e-9, 'east'); near(RF.bearing([0, 0], [0, -1]), 270, 1e-9, 'west');
const dish = { aim: 'fixed', azimuth: 350, beam: 40 };
assert.equal(RF.aimLoss(dish, 350), 0); near(RF.aimLoss(dish, 10), 3, 1e-9, 'edge of the beam, across north'); near(RF.aimLoss(dish, 330), 3, 1e-9, 'other edge');
assert.equal(RF.aimLoss(dish, 170), 25, 'behind the antenna');
assert.equal(RF.aimLoss({ ...dish, aim: 'all' }, 170), 0); assert.equal(RF.aimLoss({ ...dish, aim: 'track' }, 170), 0);
assert(RF.viaRelay(-5, 20, 15)); assert(!RF.viaRelay(18, 40, 15), 'direct is better'); assert(!RF.viaRelay(5, -3, 40), 'relay cannot hear the GCS');
console.log('radio maths: all checks passed');
