/**
 * 生成"去鳞刺"版本：对二值图做开运算（腐蚀→膨胀），消掉细于 2R 的结构。
 *
 * 鳞刺根部约 6-8px（1024 画布），R=4 起效；R 越大越干净，
 * 但卷草、眼缝这类同样细的线条也会跟着变粗甚至消失。
 *
 * 用法：node clean.js 4 6
 */
const fs = require("fs");
const path = require("path");
const Jimp = require("jimp");
const potrace = require("potrace");
const { Resvg } = require("@resvg/resvg-js");

const SRC = path.join(__dirname, "src-v2.png");
const OUT = path.join(__dirname, "..", "out");
const VIEWBOX = /viewBox="([^"]+)"/.exec(
  fs.readFileSync(path.join(__dirname, "v2-trace.svg"), "utf8"))[1];

const isRed = (r, g, b) => r > 120 && r - Math.max(g, b) > 45;

function erode(m, W, H, R) {
  const h = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      if (!m[y * W + x]) continue;
      let ok = true;
      for (let k = -R; k <= R && ok; k++) {
        const xx = x + k;
        if (xx < 0 || xx >= W || !m[y * W + xx]) ok = false;
      }
      if (ok) h[y * W + x] = 1;
    }
  }
  const v = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      if (!h[y * W + x]) continue;
      let ok = true;
      for (let k = -R; k <= R && ok; k++) {
        const yy = y + k;
        if (yy < 0 || yy >= H || !h[yy * W + x]) ok = false;
      }
      if (ok) v[y * W + x] = 1;
    }
  }
  return v;
}

function dilate(m, W, H, R) {
  const h = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      if (!m[y * W + x]) continue;
      for (let k = -R; k <= R; k++) {
        const xx = x + k;
        if (xx >= 0 && xx < W) h[y * W + xx] = 1;
      }
    }
  }
  const v = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      if (!h[y * W + x]) continue;
      for (let k = -R; k <= R; k++) {
        const yy = y + k;
        if (yy >= 0 && yy < H) v[yy * W + x] = 1;
      }
    }
  }
  return v;
}

async function build(R) {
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
      threshold: 128, turdSize: 6, optCurve: true, optTolerance: 0.4, alphaMax: 1.0,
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
      const svgFile = path.join(__dirname, `v2-clean-r${R}.svg`);
      fs.writeFileSync(svgFile, doc, "utf8");
      const png = new Resvg(doc, { fitTo: { mode: "width", value: 1024 } })
        .render().asPng();
      const file = path.join(OUT, `logo-clean-r${R}.png`);
      fs.writeFileSync(file, png);
      console.log(`R=${R}`, path.basename(file), "| svg", path.basename(svgFile));
      resolve();
    });
  });
}

(async () => {
  const list = process.argv.slice(2).map(Number).filter((n) => n > 0);
  for (const R of (list.length ? list : [3, 4, 6])) await build(R);
})().catch((e) => { console.error(e.message); process.exit(1); });
