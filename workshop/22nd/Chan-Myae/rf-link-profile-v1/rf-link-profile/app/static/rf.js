// Radio maths. Distances in metres, frequency in MHz, power in dBm, heights in metres.
// Plain functions with no page access, so `node tests/test_rf.js` can check them.
(function (root) {
  const C = 299792458, RE = 6371000, KE = 4 / 3;   // KE: standard atmosphere bends radio slightly downward
  const log10 = Math.log10;
  const wavelength = mhz => C / (mhz * 1e6);

  // Free space path loss (ITU-R P.525)
  const fspl = (d, mhz) => 20 * log10(4 * Math.PI * Math.max(d, 0.5) / wavelength(mhz));
  // Signal you should receive in open space
  const predict = (k, d) => k.tx + k.gt + k.gr - k.loss - fspl(d, k.freq);
  // Distance where the signal has dropped to the receiver limit plus a reserve
  const maxRange = (k, reserve) =>
    wavelength(k.freq) / (4 * Math.PI) * 10 ** ((k.tx + k.gt + k.gr - k.loss - k.sens - reserve) / 20);
  // Radio horizon over smooth Earth
  const horizon = (h1, h2) => Math.sqrt(2 * KE * RE) * (Math.sqrt(Math.max(h1, 0)) + Math.sqrt(Math.max(h2, 0)));
  // Radius of the first Fresnel zone at d1 along a path of length d
  const fresnel = (d1, d, mhz) => Math.sqrt(Math.max(0, wavelength(mhz) * d1 * (d - d1) / d));
  // Height by which the Earth bulges into the path
  const bulge = (d1, d) => d1 * (d - d1) / (2 * KE * RE);
  // Loss from one knife edge (ITU-R P.526)
  const knife = v => v <= -0.78 ? 0 : 6.9 + 20 * log10(Math.sqrt((v - 0.1) ** 2 + 1) + v - 0.1);

  // Loss from terrain: Bullington construction (ITU-R P.526). It replaces all hills by one equal edge.
  // g: ground heights at equal steps, both ends included. h1, h2: antenna heights above sea level.
  function diffraction(g, d, h1, h2, mhz) {
    const n = g.length - 1, lam = wavelength(mhz);
    if (n < 2 || d < 1) return 0;
    let s1 = -Infinity, s2 = -Infinity, vmax = -Infinity;
    for (let i = 1; i < n; i++) {
      const x = d * i / n, y = g[i] + bulge(x, d);
      s1 = Math.max(s1, (y - h1) / x);
      s2 = Math.max(s2, (y - h2) / (d - x));
      vmax = Math.max(vmax, (y - (h1 * (d - x) + h2 * x) / d) * Math.sqrt(2 * d / (lam * x * (d - x))));
    }
    let v = vmax;
    if (s1 >= (h2 - h1) / d) {                        // line of sight is blocked
      const x = (h2 - h1 + s2 * d) / (s1 + s2);
      v = (h1 + s1 * x - (h1 * (d - x) + h2 * x) / d) * Math.sqrt(2 * d / (lam * x * (d - x)));
    }
    const L = knife(v);
    return L + (1 - Math.exp(-L / 6)) * (10 + 0.02 * d / 1000);
  }

  // Worst clearance along the path, as a share of the Fresnel radius (0.6 or more is good)
  function clearance(g, d, h1, h2, mhz) {
    const n = g.length - 1;
    let worst = { ratio: Infinity, at: 0 };
    for (let i = 1; i < n; i++) {
      const x = d * i / n;
      const r = (h1 + (h2 - h1) * i / n - g[i] - bulge(x, d)) / fresnel(x, d, mhz);
      if (r < worst.ratio) worst = { ratio: r, at: x };
    }
    return worst;
  }

  // Least squares fit of  signal = a - 10 n log10(distance).  n = 2 in free space.
  function fit(points) {
    const p = points.filter(q => q[0] >= 5 && q[1] != null);
    if (p.length < 20) return null;
    const x = p.map(q => log10(q[0])), y = p.map(q => q[1]), m = p.length;
    const span = Math.max(...x) - Math.min(...x);
    if (span < 0.5) return null;                      // needs about a 3x change in distance
    const mx = x.reduce((a, b) => a + b) / m, my = y.reduce((a, b) => a + b) / m;
    let sxy = 0, sxx = 0, syy = 0;
    for (let i = 0; i < m; i++) { sxy += (x[i] - mx) * (y[i] - my); sxx += (x[i] - mx) ** 2; syy += (y[i] - my) ** 2; }
    const b = sxy / sxx;
    return { a: my - b * mx, n: -b / 10, r2: syy ? b * b * sxx / syy : 0 };
  }

  // ArduPilot limits ELRS/Crossfire RSSI to -50 dBm, so close to the ground antenna the readings go flat.
  // Keep only distances beyond the last flat reading. Dropping just the flat readings would leave the weak
  // half of the noise behind and still bend the fit.
  const RC_CEILING = -50;
  function unclipped(points, link) {
    if (link !== 'rc') return { points, from: 0 };
    const from = points.reduce((far, q) => q[1] != null && q[1] >= RC_CEILING - 1 ? Math.max(far, q[0]) : far, 0);
    return { points: points.filter(q => q[0] > from), from };
  }

  // Reads a recording made by server.py. Those files hold no quoted commas.
  function parseCsv(text) {
    const [head, ...lines] = text.trim().split(/\r?\n/), cols = head.split(',');
    return lines.map(line => Object.fromEntries(line.split(',').map((v, i) => [cols[i], v === '' ? null : isNaN(v) ? v : +v])));
  }
  // Radio settings saved with a recorded row, or null for recordings made before they were saved
  function savedBudget(row, link) {
    const b = Object.fromEntries(['freq', 'tx', 'gt', 'gr', 'loss', 'sens'].map(f => [f, row?.[`${link}_${f}`]]));
    return Object.values(b).every(Number.isFinite) ? b : null;
  }

  // Map colour for a margin above the receiver limit in dB. Each level runs up to the next one.
  const LEVELS = [[0, 'Weak', 214, 48, 39], [10, 'Fair', 245, 133, 36], [20, 'Good', 250, 214, 50], [30, 'Excellent', 34, 160, 70]];
  const heat = m => m >= 0 ? LEVELS.findLast(s => s[0] <= m).slice(2) : [95, 102, 108];
  const linkWord = (margin, reserve) => margin < 0 ? 'no link' : margin < reserve ? 'weak link' : 'reliable link';
  // Compass direction from a to b in degrees, both [lat, lon]
  function bearing(a, b) {
    const r = Math.PI / 180, dl = (b[1] - a[1]) * r;
    const y = Math.sin(dl) * Math.cos(b[0] * r), x = Math.cos(a[0] * r) * Math.sin(b[0] * r) - Math.sin(a[0] * r) * Math.cos(b[0] * r) * Math.cos(dl);
    return (Math.atan2(y, x) / r + 360) % 360;
  }
  // Loss in dB for a place off to the side of a fixed directional antenna: 12 (angle / beam width)^2, at most 25 dB
  // (the horizontal pattern 3GPP uses for sector antennas). 3 dB at the edge of the beam.
  function aimLoss(ant, dir) {
    if (ant.aim !== 'fixed') return 0;
    const off = Math.abs(((dir - ant.azimuth) % 360 + 540) % 360 - 180);
    return Math.min(25, 12 * (off / ant.beam) ** 2);
  }
  // A relay is only as good as its weaker hop, and is used only if that beats the direct link
  const viaRelay = (direct, hop1, hop2) => Math.min(hop1, hop2) > direct;

  // Radio values of the two relay hops, GCS side first. down: the drone transmits, as with video.
  // The relay antenna facing the GCS is assumed to point at it.
  const hopBudgets = (b, r, down) => down ? [{ ...b, tx: r.tx, gr: r.gain, loss: r.loss }, { ...b, gt: r.gain, sens: r.sens }]
    : [{ ...b, gr: r.gain, sens: r.sens }, { ...b, tx: r.tx, gt: r.gain, loss: r.loss }];

  const api = { hopBudgets, LEVELS, heat, linkWord, bearing, aimLoss, viaRelay, unclipped, parseCsv, savedBudget, wavelength, fspl, predict, maxRange, horizon, fresnel, bulge, knife, diffraction, clearance, fit };
  if (typeof module !== 'undefined') module.exports = api; else root.RF = api;
})(this);
