/**
 * 在「保留全部元素与布局」的前提下继续简化：
 * 形态学仍用 R=4（保住卷草与蛇头细节），只调描摹参数——
 *   optTolerance 越大，曲线拟合越概括、节点越少
 *   turdSize 越大，越能丢掉细碎孤点
 *
 * 输出 v2-tune-<tol>-<turd>.svg / .png，并打印路径节点数供比较。
 *
 * 用法：node tune.js 0.8,12 1.2,20 1.8,30
 */
const fs = require("fs");
const path = require("path");
const Jimp = require("jimp");
const potrace = require("potrace");
const { Resvg } = require("@resvg/resvg-js");

const SRC = path.join(__dirname, "src-v2.png");
const OUT = path.join(__dirname, "..", "out");
const R = 4;
const VIEWBOX = /viewBox="([^"]+)"/.exec(
  fs.readFileSync(path.join(__dirname, "v2-trace.svg"), "utf8"))[1];

const isRed = (r, g, b) => r > 120 && r - Math.max(g, b) > 45;

function erode(m, W, H, R) {
  const h = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    if (!m[y * W + x]) continue;
    let ok = true;
    for (let k = -R; k <= R && ok; k++) {
      const xx = x + k;
      if (xx < 0 || xx >= W || !m[y * W + xx]) ok = false;
    }
    if (ok) h[y * W + x] = 1;
  }
  const v = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    if (!h[y * W + x]) continue;
    let ok = true;
    for (let k = -R; k <= R && ok; k++) {
      const yy = y + k;
      if (yy < 0 || yy >= H || !h[yy * W + x]) ok = false;
    }
    if (ok) v[y * W + x] = 1;
  }
  return v;
}

function dilate(m, W, H, R) {
  const h = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    if (!m[y * W + x]) continue;
    for (let k = -R; k <= R; k++) {
      const xx = x + k;
      if (xx >= 0 && xx < W) h[y * W + xx] = 1;
    }
  }
  const v = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    if (!h[y * W + x]) continue;
    for (let k = -R; k <= R; k++) {
      const yy = y + k;
      if (yy >= 0 && yy < H) v[yy * W + x] = 1;
    }
  }
  return v;
}

async function build(tol, turd) {
  const img = await Jimp.read(SRC);
  if (img.bitmap.width > 1024) img.resize(1024, Jimp.AUTO);
  const W = img.bitmap.width, H = img.bitmap.height;

  let m = new Uint8Array(W * H);
  img.scan(0, 0, W, H, function (x, y, idx) {
    const d = this.bitmap.data;
    m[y * W + x] = isRed(d[idx], d[idx + 1], d[idx + 2]) ? 1 : 0;
  });
  m = dilate(erode(m, W, H, R), W, H, R);

  img.scan(0, 0, W, H, function (x, y, idx) {
    const d = this.bitmap.data;
    const v = m[y * W + x] ? 0 : 255;
    d[idx] = d[idx + 1] = d[idx + 2] = v;
    d[idx + 3] = 255;
  });

  return new Promise((resolve, reject) => {
    potrace.trace(img, {
      threshold: 128, turdSize: turd, optCurve: true, optTolerance: tol, alphaMax: 1.0,
    }, (err, svg) => {
      if (err) return reject(err);
      const inner = svg
        .replace(/^[\s\S]*?<svg[^>]*>/, "")
        .replace(/<\/svg>[\s\S]*$/, "")
        .replace(/\sfill="black"/g, "")
        .replace(/\sfill-rule="evenodd"/g, "");
      const doc = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${VIEWBOX}" ` +
        `width="1024" height="1024"><g fill="#e8556a" fill-rule="evenodd">` +
        `${inner.trim()}</g></svg>`;

      const nodes = (inner.match(/[Cc]/g) || []).length;      // 曲线段数，越小越概括
      const subs = (inner.match(/M/g) || []).length;          // 子路径数
      const tag = `tol${tol}-turd${turd}`.replace(/\./g, "");
      fs.writeFileSync(path.join(__dirname, `v2-tune-${tag}.svg`), doc, "utf8");
      const png = new Resvg(doc, { fitTo: { mode: "width", value: 1024 } })
        .render().asPng();
      fs.writeFileSync(path.join(OUT, `logo-tune-${tag}.png`), png);
      console.log(`tol=${tol} turd=${turd}`.padEnd(24), `节点 ${nodes}`.padEnd(10),
                  `子路径 ${subs}`.padEnd(10), (png.length / 1024).toFixed(1) + "KB");
      resolve();
    });
  });
}

(async () => {
  const specs = (process.argv.slice(2).length ? process.argv.slice(2)
    : ["0.8,12", "1.2,20", "1.8,30"]).map((s) => s.split(",").map(Number));
  for (const [tol, turd] of specs) await build(tol, turd);
})().catch((e) => { console.error(e.message); process.exit(1); });
