/* Is this still the view we trust? Pixel work only, on two pictures of one fixed camera.
 *
 * Both pictures are brought to 640 wide. The trusted one is cut into about two hundred small patches that have something to hold on
 * to: a corner, an edge. Each patch is looked for in the new picture, and then they vote. Patches on a robot arm, a cube or a hand go
 * their own ways; patches on everything that stands still can only all move together, and only if the view did. So one vote says how
 * the view moved, how sure that is, and which patches to leave out of every other question: is it sharp, is it darker, what is new.
 *
 * Positions inside are counted from the middle of the picture, in pixels of the 640-wide one, x to the right and y down. */

const W = 640, CELL = 32;                          // the working width, and one patch for each 32 x 32 square that has any
const clamp = (x, lo, hi) => x < lo ? lo : x > hi ? hi : x;
const round = (x, n = 2) => { const k = 10 ** n; return Math.round(x * k) / k + 0; };
export function middle(list) { if (!list.length) return NaN; const a = Float64Array.from(list).sort(), n = a.length >> 1; return a.length % 2 ? a[n] : (a[n - 1] + a[n]) / 2; }

/* ------------------------------------------------------------------------------------------------ getting pictures ready */

export function pixels(picture, most = 2 * W, canvas = null, turned = false) {
  if (picture.data) return picture; canvas = canvas || document.createElement("canvas");
  const w = picture.videoWidth || picture.naturalWidth || picture.width, h = picture.videoHeight || picture.naturalHeight || picture.height;
  if (!w || !h) throw new Error("There is no picture to compare yet.");
  const wide = w >= 2 * W && most >= 2 * W ? 2 * W : W, high = Math.round(h * wide / w); if (canvas.width !== wide || canvas.height !== high) { canvas.width = wide; canvas.height = high; }
  const g = canvas.getContext("2d", { willReadFrequently: true }); g.imageSmoothingQuality = "high"; if (turned) { g.translate(wide, high); g.rotate(Math.PI); } g.drawImage(picture, 0, 0, wide, high);
  return { data: g.getImageData(0, 0, wide, high).data, width: wide, height: high, from: [w, h] };
}

function half({ a, w, h }) {
  const W2 = w >> 1, H2 = h >> 1, out = new Float32Array(W2 * H2);
  for (let y = 0, o = 0; y < H2; y++) for (let x = 0, i = 2 * y * w; x < W2; x++, i += 2, o++) out[o] = (a[i] + a[i + 1] + a[i + w] + a[i + w + 1]) * 0.25;
  return { a: out, w: W2, h: H2 };
}

/** Everything about one picture that comparing needs. Do it once for the trusted picture and keep the result: it can be compared again and again. */
export function prepare(picture) {
  if (picture.levels) return picture;
  const { data, width, height, from } = pixels(picture), step = width >= 2 * W ? 2 : 1, w = width / step | 0, h = height / step | 0, grey = new Float32Array(w * h);
  const cw = w >> 2, ch = h >> 2, colour = new Float32Array(cw * ch * 3), count = new Int32Array(256), row = width * 4;
  for (let y = 0, o = 0; y < h; y++) for (let x = 0, i = y * step * row, cy = y >> 2; x < w; x++, o++, i += 4 * step) {
    let r = data[i], g = data[i + 1], b = data[i + 2];
    if (step === 2) { const j = i + row; r = (r + data[i + 4] + data[j] + data[j + 4]) * 0.25; g = (g + data[i + 5] + data[j + 1] + data[j + 5]) * 0.25; b = (b + data[i + 6] + data[j + 2] + data[j + 6]) * 0.25; }
    const v = grey[o] = r * 0.299 + g * 0.587 + b * 0.114, cx = x >> 2; count[v | 0]++;
    if (cy < ch && cx < cw) { const c = (cy * cw + cx) * 3; colour[c] += r / 16; colour[c + 1] += g / 16; colour[c + 2] += b / 16; }
  }
  const zero = { a: grey, w, h }, one = half(zero), at = share => { let v = 0, sum = 0; while (v < 255 && (sum += count[v]) < share * w * h) v++; return v; };
  let white = 0; for (let v = 250; v < 256; v++) white += count[v];
  return { size: from || [width, height], w, h, levels: [zero, one, half(one)], colour: { a: colour, w: cw, h: ch }, bright: at(0.5), lightest: at(0.98), white: white / (w * h), grain: grainOf(zero) };
}

/** How much a picture sparkles by itself, in steps of brightness, measured where nothing else is going on. */
function grainOf({ a, w, h }) {
  const list = [];
  for (let y = 8; y + 24 < h; y += 24) for (let x = 8; x + 24 < w; x += 24) {
    let sum = 0;
    for (let j = 0; j < 16; j += 2) for (let i = 0; i < 16; i += 2) { const o = (y + j) * w + x + i; sum += Math.abs(a[o - w - 1] - 2 * a[o - w] + a[o - w + 1] - 2 * a[o - 1] + 4 * a[o] - 2 * a[o + 1] + a[o + w - 1] - 2 * a[o + w] + a[o + w + 1]); }
    list.push(sum / 64 * 0.2089);
  }
  return list.length ? list.sort((p, q) => p - q)[Math.floor(list.length * 0.2)] : 0;
}

/** For each spot of a level: how strongly the picture changes there in its weakest and its strongest direction, over a square of 2r+1. */
function edges({ a, w, h }, r) {
  const xx = new Float32Array(w * h), xy = new Float32Array(w * h), yy = new Float32Array(w * h), n = (2 * r + 1) ** 2, row = w + 1;
  for (let y = 1; y < h - 1; y++) for (let x = 1, o = y * w + 1; x < w - 1; x++, o++) { const gx = (a[o + 1] - a[o - 1]) / 2, gy = (a[o + w] - a[o - w]) / 2; xx[o] = gx * gx; xy[o] = gx * gy; yy[o] = gy * gy; }
  const sums = v => { const S = new Float64Array(row * (h + 1)); for (let y = 0, o = 0; y < h; y++) { let sum = 0; for (let x = 0; x < w; x++, o++) { sum += v[o]; S[(y + 1) * row + x + 1] = S[y * row + x + 1] + sum; } } return S; };
  const X = sums(xx), XY = sums(xy), Y = sums(yy);
  return (x, y) => {
    const a1 = (y + r + 1) * row + x + r + 1, a2 = (y - r) * row + x + r + 1, a3 = a1 - 2 * r - 1, a4 = a2 - 2 * r - 1;
    const p = (X[a1] - X[a2] - X[a3] + X[a4]) / n, q = (XY[a1] - XY[a2] - XY[a3] + XY[a4]) / n, s = (Y[a1] - Y[a2] - Y[a3] + Y[a4]) / n, m = (p + s) / 2, d = Math.sqrt(((p - s) / 2) ** 2 + q * q);
    return [Math.max(0, m - d), m + d];
  };
}

/* ------------------------------------------------------------------------------------------------ patches */

/** The best patch of each square: one where the picture changes in two directions, or else an edge. */
function patches(pic) {
  if (pic.patches) return pic.patches;
  const { w, h } = pic.levels[1], at = edges(pic.levels[1], 5), out = [], cell = CELL / 2, edge = 8, least = 0.6 + pic.grain * 0.5;       // clearly more than the camera's own sparkle
  for (let cy = 0; cy < h; cy += cell) for (let cx = 0; cx < w; cx += cell) {
    let best = null;
    for (let y = Math.max(edge, cy); y < Math.min(h - edge, cy + cell); y += 2) for (let x = Math.max(edge, cx); x < Math.min(w - edge, cx + cell); x += 2) {
      const [weak, strong] = at(x, y), score = weak + 0.04 * strong; if (!best || score > best.score) best = { px: 2 * x + 1, py: 2 * y + 1, weak: Math.sqrt(weak), strong: Math.sqrt(strong), score };
    }
    if (best && best.strong > least) out.push({ px: best.px, py: best.py, x: best.px - pic.w / 2, y: best.py - pic.h / 2, corner: best.weak > least, worth: best.weak > least ? 1 : 0.4 });
  }
  return pic.patches = out;
}

function sample({ a, w, h }, x, y) {               // x, y with the middle of a pixel at .5; outside there is nothing
  x -= 0.5; y -= 0.5; if (!(x >= 0 && y >= 0 && x < w - 1 && y < h - 1)) return NaN;
  const i = x | 0, j = y | 0, u = x - i, v = y - j, o = j * w + i;
  return (a[o] * (1 - u) + a[o + 1] * u) * (1 - v) + (a[o + w] * (1 - u) + a[o + w + 1] * u) * v;
}

const tmpl = new Float32Array(121), wide = new Float32Array(29 * 29);

// A patch belongs to one prepared reference image, including when mirrored. Its template
// and spatial derivatives do not depend on the new frame, search position or gain.
function template(L, patch, level, r, scale) {
  if (patch[level]) return patch[level];
  const px = patch.px / scale, py = patch.py / scale, n = (2 * r + 1) ** 2;
  const tmpl = new Float32Array(n), gx = new Float32Array(n), gy = new Float32Array(n);
  let k = 0, mean = 0, power = 0, A = 0, B = 0, C = 0;
  for (let j = -r; j <= r; j++) for (let i = -r; i <= r; i++, k++) {
    mean += tmpl[k] = sample(L, px + i, py + j); const u = gx[k] = (sample(L, px + i + 1, py + j) - sample(L, px + i - 1, py + j)) / 2, v = gy[k] = (sample(L, px + i, py + j + 1) - sample(L, px + i, py + j - 1)) / 2;
    A += u * u; B += u * v; C += v * v;
  }
  mean /= n; for (k = 0; k < n; k++) { tmpl[k] -= mean; power += tmpl[k] * tmpl[k]; }
  return patch[level] = { n, tmpl, gx, gy, power, A, B, C };
}

/** Look for one patch of `before` in `now`, starting where T puts it: first a small search on the coarse picture, then finer and finer.
 *  `sure` says how well its place is known in each direction, so that an edge only speaks for the way across it. */
function follow(before, now, patch, T, reach) {
  const [cx, cy] = put(T, patch.x, patch.y), { a, b } = turnOf(T, patch.x, patch.y), nx = cx + now.w / 2, ny = cy + now.h / 2; let dx = 0, dy = 0, z = 0, gain = 1, sure = null;
  if (reach) {
    const L = before.levels[2], N = now.levels[2], r = 5, R = r + reach, size = 2 * R + 1; let n = 0, mean = 0, power = 0, best = -2;
    for (let j = -r; j <= r; j++) for (let i = -r; i <= r; i++) mean += tmpl[n++] = sample(L, patch.px / 4 + i, patch.py / 4 + j);
    mean /= n; for (let k = 0; k < n; k++) { tmpl[k] -= mean; power += tmpl[k] * tmpl[k]; } if (!(power > 0)) return null;
    for (let j = -R, k = 0; j <= R; j++) for (let i = -R; i <= R; i++, k++) wide[k] = sample(N, nx / 4 + a * i - b * j, ny / 4 + b * i + a * j);
    for (let sy = -reach; sy <= reach; sy++) for (let sx = -reach; sx <= reach; sx++) {
      let s = 0, ss = 0, st = 0;
      for (let j = 0, k = 0; j <= 2 * r; j++) for (let i = 0, o = (sy + reach + j) * size + sx + reach; i <= 2 * r; i++, k++, o++) { const v = wide[o]; s += v; ss += v * v; st += v * tmpl[k]; }
      const c = st / Math.sqrt(power * Math.max(1e-6, ss - s * s / n)) - 0.004 * (sx * sx + sy * sy);                          // of two equal places the nearer one
      if (c > best) { best = c; dx = sx * 4; dy = sy * 4; }
    }
    if (best < 0.35) return null;
  }
  for (const [level, r] of [[1, 6], [0, 8]]) {
    const scale = level ? 2 : 1, N = now.levels[level];
    const { n, tmpl, gx, gy, power, A, B, C } = template(before.levels[level], patch, level, r, scale);
    if (!(power > n * 0.5) || !(A + C > 0)) return null;
    let k;
    const damp = n * 0.3, det = (A + damp) * (C + damp) - B * B; let ux = dx / scale, uy = dy / scale, rest = 0;
    for (let turn = 0; turn < 7; turn++) {
      let s = 0, ss = 0, st = 0, p = 0, q = 0; k = 0;
      for (let j = -r; j <= r; j++) for (let i = -r; i <= r; i++, k++) { const v = wide[k] = sample(N, nx / scale + a * (i + ux) - b * (j + uy), ny / scale + b * (i + ux) + a * (j + uy)); s += v; ss += v * v; st += v * tmpl[k]; }
      if (s !== s) return null;                    // it left the picture
      const m = s / n, spread = Math.max(1e-6, ss - s * m); gain = Math.sqrt(power / spread); z = st / Math.sqrt(power * spread); rest = 0;                             // brighter or darker does not matter
      for (k = 0; k < n; k++) { const e = (wide[k] - m) * gain - tmpl[k]; p += gx[k] * e; q += gy[k] * e; rest += e * e; }
      const sx = -((C + damp) * p - B * q) / det, sy = -((A + damp) * q - B * p) / det; ux += clamp(sx, -2, 2); uy += clamp(sy, -2, 2); if (sx * sx + sy * sy < 1e-4) break;
    }
    dx = ux * scale; dy = uy * scale; const noise = Math.max(rest / (n - 4), 0.3) * 2.5; sure = [A / noise, B / noise, C / noise];
  }
  const ux = a * dx - b * dy, uy = b * dx + a * dy, s = a * a + b * b, [A, B, C] = sure;                // from here on everything is said in the directions of the new picture
  return { patch, x: patch.x, y: patch.y, qx: cx + ux, qy: cy + uy, z, gain, A: (a * a * A - 2 * a * b * B + b * b * C) / s / s, B: (a * b * (A - C) + (a * a - b * b) * B) / s / s, C: (b * b * A + 2 * a * b * B + a * a * C) / s / s };
}

function follows(before, now, T, reach) { const list = []; for (const patch of patches(before)) { const one = follow(before, now, patch, T, reach); if (one) list.push(one); } return list; }

/* ------------------------------------------------------------------------------------------------ the vote */

/** A way the view can move: [a b c; d e f; g h 1], the picture of a flat table from another place. Most are a shift, a turn and a zoom with g = h = 0. */
export const STAY = [1, 0, 0, 0, 1, 0, 0, 0];
const like = (a, b, x, y) => [a, -b, x, b, a, y, 0, 0];
export function put(T, x, y) { const w = T[6] * x + T[7] * y + 1; return [(T[0] * x + T[1] * y + T[2]) / w, (T[3] * x + T[4] * y + T[5]) / w]; }
/** The turn and the zoom near one spot, as [a -b; b a]. */
function turnOf(T, x, y) { const w = T[6] * x + T[7] * y + 1, [X, Y] = put(T, x, y); return { a: (T[0] - X * T[6] + T[4] - Y * T[7]) / 2 / w, b: (T[3] - Y * T[6] - T[1] + X * T[7]) / 2 / w }; }

/** How far a spot of the picture is moved, as one number for the whole picture: the root of the mean square over 7 x 5 spots. */
export function far(T, w, h, from = STAY) {
  let sum = 0; for (let j = -2; j <= 2; j++) for (let i = -3; i <= 3; i++) { const x = i * w / 7, y = j * h / 5, [p, q] = put(T, x, y), [r, s] = put(from, x, y); sum += (p - r) ** 2 + (q - s) ** 2; }
  return Math.sqrt(sum / 35);
}

/** How far a patch is from where T would put it, counted in its own uncertainty. `slack` is what T cannot express: a lens that bends, things that stand higher. */
function off(one, T, slack) {
  const w = T[6] * one.x + T[7] * one.y + 1, u = one.qx - (T[0] * one.x + T[1] * one.y + T[2]) / w, v = one.qy - (T[3] * one.x + T[4] * one.y + T[5]) / w, { A, B, C } = one, S = slack * slack, a = 1 + S * A, c = 1 + S * C, b = S * B;
  return ((A * c - B * b) * u * u + 2 * B * u * v + (C * a - B * b) * v * v) / (a * c - b * b);
}

const LOOSE = 0.02, TIGHT = 0.006;                 // slack for each pixel the view moved: for a shift, turn and zoom, and for the full motion of a flat table
const slackOf = (T, w, h, k) => 0.05 + k * Math.min(60, far(T, w, h));

function votes(list, T, w, h, k = LOOSE) { const slack = slackOf(T, w, h, k); let sum = 0; for (const one of list) if (one.z > 0.7 && off(one, T, slack) < 9) sum += one.patch.worth; return sum; }

function solve(M, V, n) {                          // M x = V, and the inverse of M, for a small M
  const a = Array.from({ length: n }, (_, i) => [...M.slice(i * n, i * n + n), ...Array.from({ length: n }, (_, j) => +(i === j)), V[i]]);
  for (let i = 0; i < n; i++) {
    let p = i; for (let r = i + 1; r < n; r++) if (Math.abs(a[r][i]) > Math.abs(a[p][i])) p = r; if (Math.abs(a[p][i]) < 1e-9) return null;
    [a[i], a[p]] = [a[p], a[i]]; const d = a[i][i]; for (let c = 0; c <= 2 * n; c++) a[i][c] /= d;
    for (let r = 0; r < n; r++) if (r !== i && a[r][i]) { const f = a[r][i]; for (let c = 0; c <= 2 * n; c++) a[r][c] -= f * a[i][c]; }
  }
  return { x: a.map(row => row[2 * n]), inverse: a.map(row => row.slice(n, 2 * n)) };
}

const UNIT = W / 2;
/** What moves when each number of a motion changes a little: 4 numbers for a shift, turn and zoom, 8 for a flat table. Lengths are counted in half picture widths. */
function slopes(T, x, y, full) {
  const u = x / UNIT, v = y / UNIT; if (!full) return [[u, -v, 1, 0], [v, u, 0, 1]];
  const w = T[6] * x + T[7] * y + 1, [X, Y] = put(T, x, y);
  return [[u / w, v / w, 1 / w, 0, 0, 0, -X * u / w, -X * v / w], [0, 0, 0, u / w, v / w, 1 / w, -Y * u / w, -Y * v / w]];
}

/** The way most patches moved, by weighted least squares, again and again without the ones that disagree. */
function settle(list, T, w, h, full = false) {
  const n = full ? 8 : 4, start = T; let cov = null, chi = 1, used = 0;
  for (let turn = 0; turn < 12; turn++) {
    const slack = full ? slackOf(T, w, h, turn < 4 ? LOOSE - (LOOSE - TIGHT) * turn / 4 : TIGHT) : slackOf(T, w, h, LOOSE), S = slack * slack, M = new Float64Array(n * n), V = new Float64Array(n); let sum = 0, weight = 0; used = 0;
    for (const one of list) {
      const e = off(one, T, slack), limit = turn < 3 ? 25 : 12; if (e > limit || one.z < 0.6) continue;
      const k = (1 - e / limit) ** 2, { A, B, C } = one, da = 1 + S * A, db = S * B, dc = 1 + S * C, det = (da * dc - db * db) / k, p = (A * dc - B * db) / det, q = B / det, r = (C * da - B * db) / det;            // its certainty after allowing the slack
      const [X, Y] = put(T, one.x, one.y), ex = one.qx - X, ey = one.qy - Y, [J, K] = slopes(T, one.x, one.y, full);
      for (let i = 0; i < n; i++) { const u = p * J[i] + q * K[i], v = q * J[i] + r * K[i]; V[i] += u * ex + v * ey; for (let j = 0; j < n; j++) M[i * n + j] += u * J[j] + v * K[j]; }
      used++; sum += k * e; weight += k * (one.patch.corner ? 2 : 1);
    }
    if (used < n) return null;
    if (full) for (let i = 0; i < 8; i++) M[i * 9] += i > 5 ? 40 : i % 3 === 2 ? 0 : 1e-3;             // without enough to go by, it stays a shift, turn and zoom
    const got = solve(M, V, n); if (!got) return null;
    const [a, b, c, d, e, f, g, k] = got.x, next = full ? [T[0] + a / UNIT, T[1] + b / UNIT, T[2] + c, T[3] + d / UNIT, T[4] + e / UNIT, T[5] + f, T[6] + g / UNIT, T[7] + k / UNIT] : like(T[0] + a / UNIT, T[3] + b / UNIT, T[2] + c, T[5] + d);
    const step = far(next, w, h, T); if (!(step < 400)) return null; T = next; cov = got.inverse; chi = Math.max(1, sum / Math.max(1, weight - n) * 1.6); if (step < 0.002 && turn > 5) break;
  }
  let give = 0; for (let j = -2; j <= 2; j++) for (let i = -3; i <= 3; i++) for (const J of slopes(T, i * w / 7, j * h / 5, full)) for (let p = 0; p < n; p++) for (let q = 0; q < n; q++) give += J[p] * cov[p][q] * J[q];
  return { T, give: Math.sqrt(chi * give / 35), used, start };
}

let seed = 1; const chance = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x80000000; };         // the same two pictures always get the same answer

function between(p, q) {                           // the one shift, turn and zoom that takes two patches to where they were found
  const ux = q.x - p.x, uy = q.y - p.y, vx = q.qx - p.qx, vy = q.qy - p.qy, n = ux * ux + uy * uy; if (n < 900) return null;
  const a = (ux * vx + uy * vy) / n, b = (ux * vy - uy * vx) / n, s = Math.hypot(a, b); return s < 0.4 || s > 2.5 ? null : like(a, b, p.qx - a * p.x + b * p.y, p.qy - b * p.x - a * p.y);
}

/** Follow every patch from where `start` puts it, let them vote, and settle on what the most agree on. */
function agree(before, now, start, reach = 5) {
  const { w, h } = before, all = patches(before); let list = follows(before, now, start, reach), best = start, most = votes(list, start, w, h) * 1.05;
  const strong = list.filter(one => one.patch.corner && one.z > 0.75), pool = strong.length > 7 ? strong : list.filter(one => one.z > 0.75); seed = 7;
  if (pool.length > 2) for (let i = 0; i < 220; i++) { const T = between(pool[chance() * pool.length | 0], pool[chance() * pool.length | 0]), n = T ? votes(list, T, w, h) : 0; if (n > most) { most = n; best = T; } }
  let found = settle(list, best, w, h); if (!found) return { T: start, give: Infinity, votes: 0, of: all.length, list, now };
  if (far(found.T, w, h, start) > 0.7) { const again = follows(before, now, found.T, 2), better = settle(again, found.T, w, h); if (better) { list = again; found = better; } }      // once more from the better place
  // Seen from elsewhere, a flat table does not only shift, turn and grow: its far edge shrinks. Said only where the patches ask for it.
  const full = settle(list, found.T, w, h, true);
  if (full && full.used > 12 && far(full.T, w, h, found.T) < 6 + 0.35 * far(found.T, w, h) && votes(list, full.T, w, h, TIGHT) > votes(list, found.T, w, h, TIGHT) * 1.06 + 1.5) {
    found = full; if (far(found.T, w, h, start) > 6) { const again = follows(before, now, found.T, 1), better = settle(again, found.T, w, h, true); if (better) { list = again; found = better; } }
  }
  const k = found === full || found.T[6] ? TIGHT * 2 : LOOSE; let of = 0;                              // only patches that should still be inside the new picture can agree
  for (const one of all) { const [x, y] = put(found.T, one.x, one.y); if (Math.abs(x) < now.w / 2 - 10 && Math.abs(y) < now.h / 2 - 10) of += one.worth; }
  return { ...found, votes: votes(list, found.T, w, h, k), of, list, now, slack: k };
}

/* ------------------------------------------------------------------------------------------------ a view that moved a lot */

function at({ a, w, h }, x, y) {                   // the nearest value inside the picture, with the middle of a pixel at whole numbers
  x = clamp(x, 0, w - 1.001); y = clamp(y, 0, h - 1.001); const i = x | 0, j = y | 0, u = x - i, v = y - j, o = j * w + i;
  return (a[o] * (1 - u) + a[o + 1] * u) * (1 - v) + (a[o + w] * (1 - u) + a[o + w + 1] * u) * v;
}
function blur({ a, w, h }) {
  const t = new Float32Array(w * h), out = new Float32Array(w * h);
  for (let y = 0, o = 0; y < h; y++) for (let x = 0; x < w; x++, o++) t[o] = (a[o - (x > 0)] + 2 * a[o] + a[o + (x < w - 1)]) / 4;
  for (let y = 0, o = 0; y < h; y++) for (let x = 0; x < w; x++, o++) out[o] = (t[o - (y > 0 ? w : 0)] + 2 * t[o] + t[o + (y < h - 1 ? w : 0)]) / 4;
  return { a: out, w, h };
}
function smaller(level, k) {
  const w = level.w * k | 0, h = level.h * k | 0, a = new Float32Array(w * h), from = blur(level);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) a[y * w + x] = at(from, (x + 0.5) / k - 0.5, (y + 0.5) / k - 0.5);
  return { a, w, h };
}

/** Corners, each with a small upright picture of what is around it, in three sizes, so that they are found again after a turn, a step closer, or in a mirror. */
function corners(pic) {
  if (pic.corners) return pic.corners;
  const out = [], least = (0.5 + pic.grain * 0.4) ** 2;
  for (const [level, scale, most] of [[pic.levels[1], 2, 170], [smaller(pic.levels[1], Math.SQRT1_2), 2 * Math.SQRT2, 110], [pic.levels[2], 4, 70]]) {
    const { w, h } = level, edge = 7, weak = edges(level, 3), score = new Float32Array(w * h), found = [], kept = [], soft = blur(level);
    for (let y = edge; y < h - edge; y++) for (let x = edge; x < w - edge; x++) score[y * w + x] = weak(x, y)[0];
    for (let y = edge; y < h - edge; y++) for (let x = edge; x < w - edge; x++) {
      const v = score[y * w + x]; let top = v > least; for (let j = -3; top && j <= 3; j++) for (let i = -3; i <= 3; i++) if (score[(y + j) * w + x + i] > v) { top = false; break; }
      if (top) found.push([v, x, y]);
    }
    for (const f of found.sort((p, q) => q[0] - p[0])) { if (kept.length >= most) break; if (kept.every(k => Math.abs(k[1] - f[1]) + Math.abs(k[2] - f[2]) > 7)) kept.push(f); }
    for (const [, x, y] of kept) {
      let mx = 0, my = 0, mean = 0, power = 0; for (let j = -9; j <= 9; j++) for (let i = -9; i <= 9; i++) if (i * i + j * j <= 81) { const v = at(soft, x + i, y + j); mx += i * v; my += j * v; }           // which way is up here: towards the brighter side
      const len = Math.hypot(mx, my) || 1, c = mx / len, s = my / len, look = new Float32Array(64);
      for (let j = 0, k = 0; j < 8; j++) for (let i = 0; i < 8; i++, k++) { const u = (i - 3.5) * 3.2, v = (j - 3.5) * 3.2; mean += look[k] = at(soft, x + c * u - s * v, y + s * u + c * v); }
      mean /= 64; for (let k = 0; k < 64; k++) { look[k] -= mean; power += look[k] * look[k]; } power = Math.sqrt(power) || 1; for (let k = 0; k < 64; k++) look[k] /= power;
      out.push({ x: (x + 0.5) * scale - pic.w / 2, y: (y + 0.5) * scale - pic.h / 2, scale, c, s, look });
    }
  }
  return pic.corners = out;
}

/** Guesses for a large move, best first: pairs of corners that look alike in both pictures and agree on one move with many others. */
function guesses(before, now, most = 2) {
  const P = corners(before), Q = corners(now), match = [], found = [], out = [], { w, h } = before;
  P.forEach((p, i) => {
    let a = -1, b = -1, u = null, v = null; for (const q of Q) { let s = 0; for (let k = 0; k < 64; k++) s += p.look[k] * q.look[k]; if (s > a) { b = a; v = u; a = s; u = q; } else if (s > b) { b = s; v = q; } }
    for (const [s, q] of [[a, u], [b, v]]) if (q && s > 0.72) match.push({ i, s, x: p.x, y: p.y, qx: q.x, qy: q.y, c: p.c * q.c + p.s * q.s, d: p.c * q.s - p.s * q.c, grow: q.scale / p.scale });
  });
  match.sort((m, n) => n.s - m.s); seed = 11;
  for (let i = 0; i < Math.min(match.length, 220); i++) for (let k = 0; k < 14; k++) {
    const m = match[i], n = match[chance() * match.length | 0]; if (m.i === n.i || m.c * n.c + m.d * n.d < 0.85 || Math.abs(Math.log(m.grow / n.grow)) > 0.5) continue;
    const T = between(m, n); if (!T) continue; const s = Math.hypot(T[0], T[3]); if ((T[0] * m.c + T[3] * m.d) / s < 0.85 || Math.abs(Math.log(s / m.grow)) > 0.5) continue;
    let count = 0; const [a, b, x, , , y] = T, near = (5 + 0.02 * Math.min(200, far(T, w, h))) ** 2; for (const o of match) { const X = a * o.x + b * o.y + x - o.qx, Y = a * o.y - b * o.x + y - o.qy; if (X * X + Y * Y < near) count += o.s; }
    found.push({ T, count });
  }
  for (const f of found.sort((p, q) => q.count - p.count)) { if (out.length >= most || f.count < 3) break; if (out.every(T => far(T, w, h, f.T) > 15)) out.push(f.T); }
  return out;
}

function flipped(pic) {
  if (pic.flip) return pic.flip;
  const turn = ({ a, w, h }) => { const out = new Float32Array(a.length); for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) out[y * w + x] = a[y * w + w - 1 - x]; return { a: out, w, h }; };
  const { a, w, h } = pic.colour, c = new Float32Array(a.length); for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) for (let m = 0; m < 3; m++) c[(y * w + x) * 3 + m] = a[(y * w + w - 1 - x) * 3 + m];
  return pic.flip = { ...pic, levels: pic.levels.map(turn), colour: { a: c, w, h }, patches: null, corners: null, fine: null };
}

/** Enough patches say the same. Close to where it was, fewer are enough: hundreds of pairs of unrelated pictures never gave more than ten there. */
const good = (found, w, h) => found.votes >= 12 && found.votes > (far(found.T, w, h) < 16 ? 0.1 : 0.2) * found.of;

/** Too few say the same to be sure, but it is worth a guess: a camera that was knocked can move like that. Close to where it was, one patch is enough; for a longer way, a tenth of them. */
const maybe = (found, w, h) => !found.mirrored && Math.abs(turnedBy(found.T)) < 60 && Math.abs(Math.log(zoomedBy(found.T))) < 0.45 && found.votes > (far(found.T, w, h) < 60 ? 0 : 0.1) * found.of;

/** What only the first of two motions explains: patches that are where it says, and that the second still has in the picture, but not there. An edge along the
 *  way a camera went fits itself before and after, and so does a row of equal things: they speak for neither. */
function only(one, two, w, h) {
  const fits = found => new Set(found.list.filter(p => p.z > 0.7 && off(p, found.T, slackOf(found.T, w, h, found.slack)) < 9).map(p => p.patch)), also = fits(two); let sum = 0;
  for (const patch of fits(one)) if (!also.has(patch)) { const [x, y] = put(two.T, patch.x, patch.y); if (Math.abs(x) < two.now.w / 2 - 10 && Math.abs(y) < two.now.h / 2 - 10) sum += patch.worth; }
  return sum;
}

/** How the view moved from one picture to the other, tried from small to large: hardly, a lot, in a mirror. `from` is where it was a moment ago.
 *  A small vote is only believed after other places had their turn. That it stayed holds against a bigger vote when enough patches say so that the other motion
 *  cannot explain: then something large was moved on the table, and not the camera. */
export function motion(before, now, from = STAY) {
  before = prepare(before); now = prepare(now); const { w, h } = before, over = (found, share) => found.votes >= 12 && found.votes > share * found.of; let best = { ...agree(before, now, from), mirrored: false };
  const stayed = over(best, 0.1) && far(best.T, w, h, from) < 2 ? best : null;
  if (!over(best, 0.6)) search: for (const mirrored of stayed ? [false] : [false, true]) {
    const other = mirrored ? flipped(now) : now;
    for (const T of guesses(before, other)) { const found = agree(before, other, T); if (found.votes > best.votes * 1.2 + 2 && !(stayed && only(stayed, found, w, h) >= 12)) { best = { ...found, mirrored }; if (over(best, 0.35)) break search; } }
    if (over(best, 0.35)) break;
  }
  return { ...best, good: good(best, w, h) };
}

/* ------------------------------------------------------------------------------------------------ sharp, dark, new */

function fine(pic) {                               // what is left of a picture without its soft parts: the edges a blurred lens loses first
  if (pic.fine) return pic.fine;
  const { a, w, h } = pic.levels[0], soft = blur(pic.levels[0]).a, out = new Float32Array(w * h), list = []; for (let i = 0; i < out.length; i++) out[i] = (a[i] - soft[i]) ** 2;
  const at = (x, y, r = 8) => { x |= 0; y |= 0; if (x < r || y < r || x + r >= w || y + r >= h) return NaN; let sum = 0; for (let j = -r; j <= r; j++) for (let i = -r, o = (y + j) * w + x - r; i <= r; i++, o++) sum += out[o]; return sum / (2 * r + 1) ** 2; };
  for (let y = 12; y < h - 12; y += 18) for (let x = 12; x < w - 12; x += 18) list.push(at(x, y));
  return pic.fine = { at, floor: list.sort((p, q) => p - q)[list.length >> 3] || 0 };
}

/** How sharp the new picture is next to the trusted one, 1 when it is as sharp, measured only on patches that show the same thing in both. */
function sharpness(before, found) {
  const b = fine(before), n = fine(found.now), slack = slackOf(found.T, before.w, before.h, found.slack), list = [];
  for (const one of found.list) {
    if (one.z < 0.7 || off(one, found.T, slack) > 9) continue;
    const was = b.at(one.patch.px, one.patch.py) - b.floor, is = n.at(one.qx + found.now.w / 2, one.qy + found.now.h / 2) - n.floor; if (!(was > 2) || is !== is) continue;
    list.push({ one, sharp: Math.sqrt(Math.max(0, is) / was) * one.gain });
  }
  const sharp = middle(list.map(one => one.sharp)) * zoomedBy(found.T);                                  // a closer look at an edge is a softer edge
  // A finger mark is soft in one place and keeps the colours about as they were, which a thing that was put down or taken away does not.
  const faded = [], gain = middle(found.list.map(one => 1 / one.gain)) || 1, grey = (pic, x, y) => at(pic.levels[2], x / 4 - 0.5, y / 4 - 0.5);
  for (const one of patches(before)) {
    const [X, Y] = put(found.T, one.x, one.y), x = X + found.now.w / 2, y = Y + found.now.h / 2, was = b.at(one.px, one.py) - b.floor, is = n.at(x, y) - n.floor; if (!(was > 4) || is !== is) continue;
    const soft = Math.sqrt(Math.max(0, is) / was) < 0.3 * Math.min(1, sharp), change = Math.abs(Math.log((grey(found.now, x, y) / gain + 10) / (grey(before, one.px, one.py) + 10))); faded.push({ x: one.px / before.w, y: one.py / before.h, soft: soft && change < 0.4 });
  }
  const spot = faded.filter(one => one.soft), cx = middle(spot.map(one => one.x)), cy = middle(spot.map(one => one.y)), from = one => Math.hypot(one.x - cx, (one.y - cy) * before.h / before.w), near = spot.filter(one => from(one) < 0.2), inside = faded.filter(one => from(one) < 0.1);
  const soft = near.length >= 8 && near.length > 0.7 * spot.length && inside.length > 3 && inside.filter(one => one.soft).length > 0.8 * inside.length ? [Math.min(...near.map(one => one.x)), Math.min(...near.map(one => one.y)), Math.max(...near.map(one => one.x)), Math.max(...near.map(one => one.y))] : null;
  if (soft) { soft[2] -= soft[0]; soft[3] -= soft[1]; for (let i = 0; i < 4; i++) soft[i] = round(soft[i], 3); }
  return { sharp, n: list.length, soft };
}

const LEAST = 1.2;                                 // how many times more than light, noise and a small misfit can explain

/** The new picture laid over the trusted one, in 160 x 90 small squares: which of them look different, once a change of light and the move of the view are taken out? */
function news(before, now, T, moved) {
  const B = before.colour, N = now.colour, w = B.w, h = B.h, n = w * h, G = before.levels[2].a, lay = new Float32Array(n * 3), g = new Float32Array(n), seen = new Uint8Array(n), diff = [new Float32Array(n), new Float32Array(n), new Float32Array(n)], over = new Float32Array(n), came = new Float32Array(n), ratio = [];
  for (let y = 0, o = 0; y < h; y++) for (let x = 0; x < w; x++, o++) {
    const [X, Y] = put(T, 4 * x + 2 - before.w / 2, 4 * y + 2 - before.h / 2), u = (X + now.w / 2) / 4 - 0.5, v = (Y + now.h / 2) / 4 - 0.5; if (!(u >= 0 && v >= 0 && u < N.w - 1 && v < N.h - 1)) continue;
    const i = u | 0, j = v | 0, p = u - i, q = v - j, k = (j * N.w + i) * 3, d = N.w * 3; seen[o] = 1;
    for (let m = 0; m < 3; m++) { const value = lay[o * 3 + m] = (N.a[k + m] * (1 - p) + N.a[k + 3 + m] * p) * (1 - q) + (N.a[k + d + m] * (1 - p) + N.a[k + d + 3 + m] * p) * q; g[o] += value * [0.299, 0.587, 0.114][m]; }
    if (G[o] > 16 && g[o] < 244 && !(o % 3)) ratio.push(g[o] / G[o]);
  }
  const gain = clamp(middle(ratio) || 1, 0.05, 20);
  for (let o = 0; o < n; o++) if (seen[o]) { const c = [0, 1, 2].map(m => Math.log((lay[o * 3 + m] / gain + 10) / (B.a[o * 3 + m] + 10))), light = (c[0] + c[1] + c[2]) / 3; diff[0][o] = light; diff[1][o] = c[0] - light; diff[2][o] = c[2] - light; g[o] /= gain; }
  const noise = diff.map(d => level(d, seen, w, h)), mis = 0.06 + 0.02 * moved, grain = 1.2 * (before.grain + now.grain / gain) + 1 + 1 / Math.min(1, gain), dim = Math.min(1, gain);
  const [sb, sn, bb, nn, bn, ok] = around(seen, w, h, 2, o => G[o], o => g[o], o => G[o] * G[o], o => g[o] * g[o], o => G[o] * g[o], () => 1);
  let differs = 0, all = 0;
  for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
    const o = y * w + x, m = ok[o]; if (!seen[o] || m < 15) continue; all++; if (Math.max(lay[o * 3], lay[o * 3 + 1], lay[o * 3 + 2]) > 244 && Math.max(B.a[o * 3], B.a[o * 3 + 1], B.a[o * 3 + 2]) * gain > 215) continue;           // too bright to tell
    const vb = Math.max(0, bb[o] / m - (sb[o] / m) ** 2), vn = Math.max(0, nn[o] / m - (sn[o] / m) ** 2), c = bn[o] / m - sb[o] * sn[o] / m / m, alike = c > 0 ? c * c / Math.max(1e-6, vb * vn) : 0, most = Math.sqrt(Math.max(vb, vn));
    const slope = Math.max(Math.abs(G[o + 1] - G[o - 1]), Math.abs(G[o + w] - G[o - w])) / 2, shape = most * Math.sqrt(1 - alike) / (4 * grain + 3 * mis * most + mis * slope), dark = (G[o] + 10) / (G[o] + 30);
    const light = diff[0][o] * dark, tint = Math.max(Math.abs(diff[1][o]), Math.abs(diff[2][o])) * dark;                 // a shadow makes things darker and keeps their colour and shape, so darker alone has to be a lot
    over[o] = Math.max(light > 0 ? light / Math.max(0.22, 5 * noise[0].spread, 0.08 / dim) : -light / Math.max(0.5, 6 * noise[0].spread), tint / Math.max(0.1, 0.04 / dim, 6 * Math.max(noise[1].spread, noise[2].spread)), shape) / (1 + mis * slope / 8);
    if (over[o] > LEAST) differs++; if (vn > 1.15 * vb) came[o] = over[o];             // more to see here than before: something came, rather than went
  }
  return { over, came, seen, w, h, light: gain, differs: all ? differs / all : 0 };
}

/** Sums of some values over squares of 2r+1 around every spot. */
function around(seen, w, h, r, ...values) {
  return values.map(value => {
    const S = new Float64Array((w + 1) * (h + 1)), out = new Float32Array(w * h);
    for (let y = 0, o = 0; y < h; y++) { let sum = 0; for (let x = 0; x < w; x++, o++) { if (seen[o]) sum += value(o); S[(y + 1) * (w + 1) + x + 1] = S[y * (w + 1) + x + 1] + sum; } }
    for (let y = 0, o = 0; y < h; y++) for (let x = 0; x < w; x++, o++) { const x0 = Math.max(0, x - r), x1 = Math.min(w, x + r + 1), y0 = Math.max(0, y - r) * (w + 1), y1 = Math.min(h, y + r + 1) * (w + 1); out[o] = S[y1 + x1] - S[y1 + x0] - S[y0 + x1] + S[y0 + x0]; }
    return out;
  });
}

/** Takes the slow changes of light out of a map, square by square with middles that a new object cannot shift, and says how much is left where nothing happened. */
function level(d, seen, w, h) {
  const S = 10, gw = Math.ceil(w / S), gh = Math.ceil(h / S), grid = new Float32Array(gw * gh).fill(NaN), soft = new Float32Array(gw * gh);
  for (let y = 0; y < gh; y++) for (let x = 0; x < gw; x++) { const list = []; for (let j = y * S; j < Math.min(h, y * S + S); j++) for (let i = x * S; i < Math.min(w, x * S + S); i++) if (seen[j * w + i]) list.push(d[j * w + i]); if (list.length > 25) grid[y * gw + x] = middle(list); }
  const all = middle([...grid].filter(v => v === v)) || 0;
  for (let y = 0; y < gh; y++) for (let x = 0; x < gw; x++) { const list = []; for (let j = -1; j <= 1; j++) for (let i = -1; i <= 1; i++) { const v = grid[(y + j) * gw + x + i]; if (y + j >= 0 && y + j < gh && x + i >= 0 && x + i < gw && v === v) list.push(v); } soft[y * gw + x] = list.length ? middle(list) : all; }
  const left = [], field = { a: soft, w: gw, h: gh };
  for (let y = 0, o = 0; y < h; y++) for (let x = 0; x < w; x++, o++) if (seen[o]) { d[o] -= at(field, (x + 0.5) / S - 0.5, (y + 0.5) / S - 0.5); if (!(o % 3)) left.push(Math.abs(d[o])); }
  return { middle: all, spread: (middle(left) || 0) * 1.48 };
}

/** Squares that look different, gathered into boxes: [x, y, width, height] in shares of the trusted picture, the largest first. */
function boxes({ over, w, h }, least = 12, most = 8) {
  const hot = new Uint8Array(w * h), out = []; for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) { let n = 0; for (let j = -1; j <= 1; j++) for (let i = -1; i <= 1; i++) if (over[(y + j) * w + x + i] > LEAST) n++; if (n > 4) hot[y * w + x] = 1; }
  const stack = [];
  for (let s = 0; s < hot.length; s++) {
    if (hot[s] !== 1) continue; let x0 = w, x1 = 0, y0 = h, y1 = 0, n = 0, sum = 0; hot[s] = 2; stack.push(s);
    while (stack.length) { const o = stack.pop(), x = o % w, y = o / w | 0; n++; sum += over[o]; x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); for (let j = -1; j <= 1; j++) for (let i = -1; i <= 1; i++) { const p = o + j * w + i; if (x + i >= 0 && x + i < w && hot[p] === 1) { hot[p] = 2; stack.push(p); } } }
    if (n >= least) out.push({ box: [round(x0 / w, 4), round(y0 / h, 4), round((x1 - x0 + 1) / w, 4), round((y1 - y0 + 1) / h, 4)], squares: n, strength: round(sum / n, 1) });
  }
  return out.sort((p, q) => q.squares * q.strength - p.squares * p.strength).slice(0, most);
}
/** Do two pictures have the same light and dark places, however blurred? 1 is the same layout, 0 has nothing in common. */
function layout(before, now) {
  const small = pic => { const { a, w, h } = pic.levels[2], out = new Float64Array(24 * 14), n = new Float64Array(24 * 14); for (let y = 0, o = 0; y < h; y++) for (let x = 0; x < w; x++, o++) { const k = (y * 14 / h | 0) * 24 + (x * 24 / w | 0); out[k] += a[o]; n[k]++; } return out.map((v, i) => v / n[i]); };
  const p = small(before), q = small(now), mp = p.reduce((s, v) => s + v, 0) / p.length, mq = q.reduce((s, v) => s + v, 0) / q.length; let pq = 0, pp = 1e-6, qq = 1e-6;
  for (let i = 0; i < p.length; i++) { pq += (p[i] - mp) * (q[i] - mq); pp += (p[i] - mp) ** 2; qq += (q[i] - mq) ** 2; } return pq / Math.sqrt(pp * qq);
}

const turnedBy = T => { const { a, b } = turnOf(T, 0, 0); return Math.atan2(b, a) * 180 / Math.PI; };
export const zoomedBy = T => { const { a, b } = turnOf(T, 0, 0); return Math.hypot(a, b); };

/** How the picture moved, in numbers a person can check with a ruler on the screen. */
function measured(found, before, now) {
  const { w, h } = before, unit = now.size[0] / W, px = far(found.T, w, h);
  return { px: round(px * unit), share: round(px / W, 5), right: round(found.T[2] * unit), down: round(found.T[5] * unit), turn: round(turnedBy(found.T), 3), zoom: round(zoomedBy(found.T), 4), give: round(Math.max(0.02, found.give) * unit) };
}

/** compare(trusted, now): what is different between two pictures of one fixed camera. Both may be a canvas, a video, an image, or what prepare() made.
 *
 *  view      "same", "moved", "upside down", "mirrored"; or, when too little of the trusted view is found again, "dark", "blurred", "covered", "other"; or "unsure"
 *  sure      0 to 1, from how many patches say the same
 *  by        how the picture moved: px (over the whole picture, root mean square), share of the picture's width, right, down (px, at its middle),
 *            turn (degrees, clockwise), zoom, and give: how far off px may be
 *  sharp     1 is as sharp as the trusted one; light: how many times brighter; grain: its own sparkle; white: the share that is only white
 *  smudge    a box where the picture went soft while the rest stayed sharp
 *  new       boxes that look different, in shares of the trusted picture, and `differs`, the share of the picture they are; `came`: only where something came
 *  motion    the eight numbers put() takes, for drawing one picture over the other; `guess`: the same, when too little is found again to be sure of it */
export function compare(before, now, { from, table = true } = {}) {
  return assessment(before, now, { from, table, report: true });
}

// Watching needs the view and the transform. Keep the blur check for an
// unrecognised view, even when nobody has requested a comparison report.
function assessment(before, now, { from, table, report } = {}) {
  before = prepare(before); now = prepare(now);
  const { w, h } = before, found = motion(before, now, from), px = far(found.T, w, h), out = { view: "unsure", sure: 0, size: now.size, was: before.size, grain: round(now.grain), white: round(now.white, 3), bright: now.bright };
  out.votes = [round(found.votes, 1), round(found.of, 1)];
  if (!found.good) {
    const like = layout(before, now), left = patches(now).length, had = patches(before).length; out.sure = round(clamp((found.votes - 4) / 16, 0, 0.5)); out.like = round(like);
    if (now.lightest < 24) out.view = "dark"; else if (like > 0.8 && sharpAll(now) < 0.35 * sharpAll(before)) out.view = "blurred";
    else if (left < 0.3 * had) out.view = "covered"; else if (found.votes < 7 && like < 0.75) out.view = "other";
    if (out.view === "blurred") out.sharp = round(sharpAll(now) / sharpAll(before));
    if (like > 0.75 && now.bright < 0.7 * before.bright) out.guess = STAY; else if (maybe(found, w, h)) out.guess = found.T;          // much darker, and light and dark lie as before: it is the same place
    return out;
  }
  out.sure = round(clamp(0.55 + found.votes / 80 + found.votes / found.of / 2, 0, 1)); out.motion = found.T.map(v => +v.toPrecision(7));
  out.by = measured(found, before, now);
  out.view = found.mirrored ? "mirrored" : px <= Math.max(0.3, 4 * found.give) ? "same" : Math.abs(out.by.turn) > 135 ? "upside down" : "moved";
  if (report) {
    const { sharp, soft } = sharpness(before, found); out.sharp = round(sharp); if (soft) out.smudge = soft;
  }
  if (table && px < W / 3) { const map = news(before, found.now, found.T, px); out.light = round(map.light); out.new = boxes(map); out.came = boxes({ ...map, over: map.came }).map(one => one.box); out.differs = round(map.differs, 3); }
  return out;
}

/** The sharpest eighth of a whole picture, when no single patch can be found again. */
function sharpAll(pic) { const f = fine(pic), list = []; for (const one of patches(pic)) list.push(f.at(one.px, one.py)); return list.length ? Math.sqrt(Math.max(0, list.filter(v => v === v).sort((p, q) => q - p)[list.length >> 3] - f.floor)) : 0; }

/* ------------------------------------------------------------------------------------------------ does this camera still show the whole job? */

const INSIDE = 0.97;                               // this much of where the work happens has to be in the picture still
const spots = ([x, y, w, h], n = 7) => Array.from({ length: n * n }, (_, i) => [x + w * (i % n + 0.5) / n, y + h * ((i / n | 0) + 0.5) / n]);

/** The share of some boxes that is still inside the picture after it moved. */
function kept(T, boxes, before, now) {
  let all = 0, good = 0;
  for (const box of boxes) for (const [x, y] of spots(box)) { const [X, Y] = put(T, (x - 0.5) * before.w, (y - 0.5) * before.h), size = box[2] * box[3]; all += size; if (Math.abs(X) < now.w / 2 && Math.abs(Y) < now.h / 2) good += size; }
  return all ? good / all : 1;
}

/** `start` and `end` are the practice run's pictures from before and after it: what differs between them is where the work happens. `now` is from
 *  a later job of the same camera. It does not matter that the camera moved, only what it shows. Said only when it is certain; "" is all right.
 *  "outside": a part of the work is out of the picture. "other": none of it is left in it. Only "unsure" is a doubt: nothing speaks for the work being in it.
 *  → "" | "dark" | "blurred" | "covered" | "other" | "outside" | "unsure" */
export function hides(start, end, now) {
  start = prepare(start); end = prepare(end); now = prepare(now);
  end.work = end.work || (compare(start, end).new || []).map(one => one.box);
  const left = (T, before) => kept(T, end.work, before, now);
  let from = end, seen = assessment(end, now), some = seen.guess && left(seen.guess, end);
  if (!seen.motion) {                                                     // an unfinished one can look more like before
    const other = assessment(start, now); some = some || other.guess && left(other.guess, start);
    if (other.motion || other.view === "unsure") { from = start; seen = other; }
  }
  if (!seen.motion) return seen.view !== "unsure" ? seen.view : some ? "" : "unsure";
  if (seen.view === "mirrored") return "";
  const share = left(seen.motion, from); return share >= INSIDE ? "" : share ? "outside" : "other";
}
