/**
 * 从主标生成 .ico（应用图标 / favicon）。
 *
 * 不用 png-to-ico：它内部依赖旧版 Jimp 同步 API，与当前版本不兼容。
 * ICO 容器格式很简单——6 字节目录 + 每张 16 字节条目 + 原始 PNG 数据，
 * 自己拼一个更省事，也没有额外依赖。
 */
const fs = require("fs");
const path = require("path");
const { Resvg } = require("@resvg/resvg-js");

const SRC = path.join(__dirname, "v3-trace.svg");
const OUT = path.join(__dirname, "..", "out");

const svg = fs.readFileSync(SRC, "utf8");
const viewBox = /viewBox="([^"]+)"/.exec(svg)[1];
const inner = svg.replace(/^[\s\S]*?<g[^>]*>/, "").replace(/<\/g>[\s\S]*$/, "").trim();

function pngAt(size, fill = "#e8556a") {
  const doc = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}" ` +
    `width="${size}" height="${size}"><g fill="${fill}" fill-rule="evenodd">${inner}</g></svg>`;
  return new Resvg(doc, { fitTo: { mode: "width", value: size } }).render().asPng();
}

/** 多尺寸 PNG → ICO（Vista+ 支持内嵌 PNG） */
function buildIco(items) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0);          // reserved
  header.writeUInt16LE(1, 2);          // type = icon
  header.writeUInt16LE(items.length, 4);

  const entries = [];
  let offset = 6 + items.length * 16;
  for (const { size, buf } of items) {
    const e = Buffer.alloc(16);
    e.writeUInt8(size >= 256 ? 0 : size, 0);   // 0 表示 256
    e.writeUInt8(size >= 256 ? 0 : size, 1);
    e.writeUInt8(0, 2);                        // palette
    e.writeUInt8(0, 3);                        // reserved
    e.writeUInt16LE(1, 4);                     // planes
    e.writeUInt16LE(32, 6);                    // bpp
    e.writeUInt32LE(buf.length, 8);
    e.writeUInt32LE(offset, 12);
    entries.push(e);
    offset += buf.length;
  }
  return Buffer.concat([header, ...entries, ...items.map((i) => i.buf)]);
}

const appSizes = [16, 24, 32, 48, 64, 128, 256];
fs.writeFileSync(path.join(OUT, "icon.ico"),
  buildIco(appSizes.map((s) => ({ size: s, buf: pngAt(s) }))));
console.log("icon.ico", appSizes.join("/"));

const favSizes = [16, 32, 48];
fs.writeFileSync(path.join(OUT, "favicon.ico"),
  buildIco(favSizes.map((s) => ({ size: s, buf: pngAt(s) }))));
console.log("favicon.ico", favSizes.join("/"));

for (const s of [16, 32, 48, 180]) {
  const name = s === 180 ? "apple-touch-icon.png" : `icon-${s}.png`;
  fs.writeFileSync(path.join(OUT, name), pngAt(s));
}
console.log("png: icon-16/32/48, apple-touch-icon");
