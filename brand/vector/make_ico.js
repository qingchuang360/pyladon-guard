/**
 * 生成 electron-builder 能识别的 .ico。
 *
 * 上一版把 PNG 直接塞进 ICO（Vista+ 支持），但 electron-builder 的图标处理只认
 * 传统 BMP/DIB 条目，读不出来就静默回退到 Electron 默认图标——表现为"exe 图标没换"。
 *
 * 这里按 ICO 规范生成 DIB：40 字节 BITMAPINFOHEADER + BGRA 像素（自下而上）
 * + 1bpp AND 掩码（每行 4 字节对齐）。
 */
const fs = require("fs");
const path = require("path");
const Jimp = require("jimp");
const { Resvg } = require("@resvg/resvg-js");

const SRC = path.join(__dirname, "v3-trace.svg");
const OUT = path.join(__dirname, "..", "out");

const svg = fs.readFileSync(SRC, "utf8");
const viewBox = /viewBox="([^"]+)"/.exec(svg)[1];
const inner = svg.replace(/^[\s\S]*?<g[^>]*>/, "").replace(/<\/g>[\s\S]*$/, "").trim();

function renderPng(size, fill = "#e8556a") {
  const doc = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}" ` +
    `width="${size}" height="${size}"><g fill="${fill}" fill-rule="evenodd">${inner}</g></svg>`;
  return new Resvg(doc, { fitTo: { mode: "width", value: size } }).render().asPng();
}

/** RGBA → ICO 的 DIB 条目（含 AND 掩码） */
function toDib(rgba, w, h) {
  const header = Buffer.alloc(40);
  header.writeUInt32LE(40, 0);          // biSize
  header.writeInt32LE(w, 4);            // biWidth
  header.writeInt32LE(h * 2, 8);        // biHeight = XOR + AND
  header.writeUInt16LE(1, 12);          // biPlanes
  header.writeUInt16LE(32, 14);         // biBitCount
  header.writeUInt32LE(0, 16);          // BI_RGB
  header.writeUInt32LE(w * h * 4, 20);  // biSizeImage

  const pixels = Buffer.alloc(w * h * 4);
  for (let y = 0; y < h; y++) {
    const srcRow = h - 1 - y;           // 自下而上
    for (let x = 0; x < w; x++) {
      const s = (srcRow * w + x) * 4;
      const d = (y * w + x) * 4;
      pixels[d] = rgba[s + 2];          // B
      pixels[d + 1] = rgba[s + 1];      // G
      pixels[d + 2] = rgba[s];          // R
      pixels[d + 3] = rgba[s + 3];      // A
    }
  }

  // AND 掩码：32bpp 靠 alpha，这里全 0，但必须存在且按 4 字节对齐
  const maskRow = Math.ceil(w / 32) * 4;
  const mask = Buffer.alloc(maskRow * h, 0);

  return Buffer.concat([header, pixels, mask]);
}

async function buildIco(sizes) {
  const items = [];
  for (const size of sizes) {
    const jimp = await Jimp.read(renderPng(size));
    items.push({ size, dib: toDib(jimp.bitmap.data, size, size) });
  }

  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(items.length, 4);

  let offset = 6 + items.length * 16;
  const entries = [];
  for (const { size, dib } of items) {
    const e = Buffer.alloc(16);
    e.writeUInt8(size >= 256 ? 0 : size, 0);
    e.writeUInt8(size >= 256 ? 0 : size, 1);
    e.writeUInt8(0, 2);
    e.writeUInt8(0, 3);
    e.writeUInt16LE(1, 4);
    e.writeUInt16LE(32, 6);
    e.writeUInt32LE(dib.length, 8);
    e.writeUInt32LE(offset, 12);
    entries.push(e);
    offset += dib.length;
  }
  return Buffer.concat([header, ...entries, ...items.map((i) => i.dib)]);
}

(async () => {
  fs.writeFileSync(path.join(OUT, "icon.ico"), await buildIco([16, 32, 48, 64, 128, 256]));
  console.log("icon.ico (DIB) 16/32/48/64/128/256");
  fs.writeFileSync(path.join(OUT, "favicon.ico"), await buildIco([16, 32, 48]));
  console.log("favicon.ico (DIB) 16/32/48");

  for (const s of [16, 32, 48, 180]) {
    const name = s === 180 ? "apple-touch-icon.png" : `icon-${s}.png`;
    fs.writeFileSync(path.join(OUT, name), renderPng(s));
  }
  console.log("png: icon-16/32/48, apple-touch-icon");
})();
