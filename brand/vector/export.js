/**
 * 把矢量化后的主标导出成各尺寸 PNG，并派生单色 / 反白版本。
 *
 * 输出到 brand/out/（与现有 图标套件 同目录，便于统一引用）：
 *   logo-primary-{1024,512,256,128,64}.png   品牌红，透明底
 *   logo-mono-dark-1024.png                  单色深灰，用于浅底
 *   logo-mono-light-1024.png                 单色白，用于深底
 */
const fs = require("fs");
const path = require("path");
const { Resvg } = require("@resvg/resvg-js");

// 主标采用 R=4 去鳞刺版本（用户选定）；带鳞刺的原版作为印刷大图保留
const SRC = path.join(__dirname, "v2-clean-r4.svg");
const OUT = path.join(__dirname, "..", "out");

const svg = fs.readFileSync(SRC, "utf8");
const viewBox = /viewBox="([^"]+)"/.exec(svg)[1];

function render(body, size, file) {
  const doc = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}" ` +
    `width="${size}" height="${size}">${body}</svg>`;
  const png = new Resvg(doc, { fitTo: { mode: "width", value: size } })
    .render().asPng();
  fs.writeFileSync(path.join(OUT, file), png);
  console.log(file, size + "px", (png.length / 1024).toFixed(1) + "KB");
}

// 只保留 path 部分（去掉外层 svg / g）
const inner = svg
  .replace(/^[\s\S]*?<g[^>]*>/, "")
  .replace(/<\/g>[\s\S]*$/, "")
  .trim();

const variants = {
  "#e8556a": (s, f) => render(`<g fill="#e8556a" fill-rule="evenodd">${inner}</g>`, s, f),
  "#16181d": (s, f) => render(`<g fill="#16181d" fill-rule="evenodd">${inner}</g>`, s, f),
  "#ffffff": (s, f) => render(`<g fill="#ffffff" fill-rule="evenodd">${inner}</g>`, s, f),
};

for (const size of [1024, 512, 256, 128, 64, 48]) {
  variants["#e8556a"](size, `logo-primary-${size}.png`);
}
variants["#16181d"](1024, "logo-mono-dark-1024.png");
variants["#ffffff"](1024, "logo-mono-light-1024.png");
