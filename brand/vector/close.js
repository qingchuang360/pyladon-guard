/**
 * 结构性简化：开运算去外刺 + 闭运算填内缝。
 *
 * 视觉上的"碎"来自红块之间夹着的细白缝（盾的双层描边、蛇身与身体之间的间隙）。
 * 调 potrace 的曲线参数没用，填缝才有效——闭运算先膨胀后腐蚀，把窄缝抹平，
 * 外轮廓尺寸基本不变，元素与布局都保留。
 *
 * 用法：node close.js 2 3 4       # 闭运算半径
 */
const fs = require("fs");
const path = require("path");
const Jimp = require("jimp");
const potrace = require("potrace");
const { Resvg } = require("@resvg/resvg-js");

const SRC = path.join(__dirname, "src-v3.png");
const OUT = path.join(__dirname, "..", "out");
const RO = 4;                                   // 开运算（去鳞刺），已定稿
const VIEWBOX = /viewBox="([^"]+)"/.exec(
  fs.readFileSync(path.join(__dirname, "v3-trace.svg"), "utf8"))[1];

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

async function build(Rc) {
  const img = await Jimp.read(SRC);
  if (img.bitmap.width > 1024) img.resize(1024, Jimp.AUTO);
  const W = img.bitmap.width, H = img.bitmap.height;

  let m = new Uint8Array(W * H);
  img.scan(0, 0, W, H, function (x, y, idx) {
    const d = this.bitmap.data;
    m[y * W + x] = isRed(d[idx], d[idx + 1], d[idx + 2]) ? 1 : 0;
  });

  m = dilate(erode(m, W, H, RO), W, H, RO);        // 开：去鳞刺
  if (Rc > 0) m = erode(dilate(m, W, H, Rc), W, H, Rc);  // 闭：填细缝

  img.scan(0, 0, W, H, function (x, y, idx) {
    const d = this.bitmap.data;
    const v = m[y * W + x] ? 0 : 255;
    d[idx] = d[idx + 1] = d[idx + 2] = v;
    d[idx + 3] = 255;
  });

  return new Promise((resolve, reject) => {
    potrace.trace(img, {
      threshold: 128, turdSize: 10, optCurve: true, optTolerance: 0.5, alphaMax: 1.0,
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
      fs.writeFileSync(path.join(__dirname, `v3-close-r${Rc}.svg`), doc, "utf8");
      const png = new Resvg(doc, { fitTo: { mode: "width", value: 1024 } })
        .render().asPng();
      fs.writeFileSync(path.join(OUT, `v3-close-r${Rc}.png`), png);
      const subs = (inner.match(/M/g) || []).length;
      console.log(`闭运算 Rc=${Rc}`.padEnd(16), `子路径 ${subs}`.padEnd(12),
                  (png.length / 1024).toFixed(1) + "KB");
      resolve();
    });
  });
}

(async () => {
  const list = (process.argv.slice(2).length ? process.argv.slice(2) : ["2", "3", "4"]).map(Number);
  for (const Rc of list) await build(Rc);
})().catch((e) => { console.error(e.message); process.exit(1); });
