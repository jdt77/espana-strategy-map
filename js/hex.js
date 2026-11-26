// Pointy-top hex grid, odd rows shifted right by half a hex (matches pipeline/build.py).
export const SQRT3 = Math.sqrt(3);

// Neighbour k (0..5): E, NE, NW, W, SW, SE. Its shared edge runs between corners EDGE[k][0] and EDGE[k][1].
const EVEN = [[1, 0], [0, -1], [-1, -1], [-1, 0], [-1, 1], [0, 1]];
const ODD = [[1, 0], [1, -1], [0, -1], [-1, 0], [0, 1], [1, 1]];
export const EDGE = [[0, 1], [5, 0], [4, 5], [3, 4], [2, 3], [1, 2]];

export function makeGrid(world) {
  const R = world.grid.radius;
  const cols = world.grid.cols;
  const rows = world.grid.rows;
  const W = SQRT3 * R;
  const n = cols * rows;
  const cx = new Float32Array(n);
  const cy = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const r = (i / cols) | 0;
    const c = i - r * cols;
    cx[i] = (c + 0.5 * (r & 1)) * W + W / 2;
    cy[i] = r * 1.5 * R + R;
  }
  // corner k at angle 60k - 30 degrees (screen y down): 0 upper-right, 1 lower-right, 2 bottom, 3 lower-left, 4 upper-left, 5 top
  const corners = [];
  for (let k = 0; k < 6; k++) {
    const a = ((60 * k - 30) * Math.PI) / 180;
    corners.push([R * Math.cos(a), R * Math.sin(a)]);
  }
  const nb = new Int32Array(n * 6).fill(-1);
  for (let i = 0; i < n; i++) {
    const r = (i / cols) | 0;
    const c = i - r * cols;
    const d = r & 1 ? ODD : EVEN;
    for (let k = 0; k < 6; k++) {
      const cc = c + d[k][0];
      const rr = r + d[k][1];
      if (cc >= 0 && cc < cols && rr >= 0 && rr < rows) nb[i * 6 + k] = rr * cols + cc;
    }
  }

  function cellAt(x, y) {
    const px = x - W / 2;
    const py = y - R;
    const q = ((SQRT3 / 3) * px - py / 3) / R;
    const rr = ((2 / 3) * py) / R;
    let rx = Math.round(q);
    let rz = Math.round(rr);
    let ry = Math.round(-q - rr);
    const dx = Math.abs(rx - q);
    const dy = Math.abs(ry - (-q - rr));
    const dz = Math.abs(rz - rr);
    if (dx > dy && dx > dz) rx = -ry - rz;
    else if (dz >= dy) rz = -rx - ry;
    const row = rz;
    const col = rx + (row - (row & 1)) / 2;
    if (col < 0 || col >= cols || row < 0 || row >= rows) return -1;
    return row * cols + col;
  }

  // Cells whose hexes may intersect a world-space rectangle.
  function forEachInRect(x0, y0, x1, y1, fn) {
    const r0 = Math.max(0, Math.floor((y0 - 2 * R) / (1.5 * R)));
    const r1 = Math.min(rows - 1, Math.ceil(y1 / (1.5 * R)));
    const c0 = Math.max(0, Math.floor(x0 / W) - 1);
    const c1 = Math.min(cols - 1, Math.ceil(x1 / W));
    for (let r = r0; r <= r1; r++) {
      const base = r * cols;
      for (let c = c0; c <= c1; c++) fn(base + c);
    }
  }

  function hexPath(ctx, i, grow = 0) {
    const x = cx[i];
    const y = cy[i];
    const f = 1 + grow / R;
    ctx.moveTo(x + corners[0][0] * f, y + corners[0][1] * f);
    for (let k = 1; k < 6; k++) ctx.lineTo(x + corners[k][0] * f, y + corners[k][1] * f);
    ctx.closePath();
  }

  return { R, W, cols, rows, n, cx, cy, corners, nb, cellAt, forEachInRect, hexPath };
}

// Deterministic per-cell noise in [0, 1)
export function hash01(i, salt = 0) {
  let h = (i * 374761393 + salt * 668265263) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  h ^= h >>> 16;
  return (h >>> 0) / 4294967296;
}
