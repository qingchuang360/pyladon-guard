/**
 * 把用户手绘的 v2.0 位图 logo 矢量化。
 *
 * 思路：只提取"红色主体"这一个色域，其余（含 AI 水印的浅灰）自然被排除。
 * 输出单一路径的 SVG，之后可任意缩放、换色、做单色版。
 */
const fs = require("fs");
const path = require("path");
const Jimp = require("jimp");
const potrace = require("potrace");

const SRC = path.join(__dirname, "src-v3.png");
const OUT = path.join(__dirname, "v3-trace.svg");

// 判断是否属于红色块：红通道高、且明显高于绿蓝
function isRed(r, g, b) {
  const max = Math.max(g, b);
  return r > 120 && r - max > 45;
}

Jimp.read(SRC).then((img) => {
  // 1024 已足够描摹，且显著更快
  if (img.bitmap.width > 1024) img.resize(1024, Jimp.AUTO);
  const W = img.bitmap.width, H = img.bitmap.height;
  console.log("源图", W + "x" + H);

  let redPixels = 0;
  let x0 = W, y0 = H, x1 = 0, y1 = 0;   // 主体包围盒，用来把画布裁紧
  img.scan(0, 0, W, H, function (x, y, idx) {
    const d = this.bitmap.data;
    if (isRed(d[idx], d[idx + 1], d[idx + 2])) {
      d[idx] = d[idx + 1] = d[idx + 2] = 0;
      redPixels++;
      if (x < x0) x0 = x;
      if (y < y0) y0 = y;
      if (x > x1) x1 = x;
      if (y > y1) y1 = y;
    } else {
      d[idx] = d[idx + 1] = d[idx + 2] = 255;
    }
    d[idx + 3] = 255;
  });
  console.log("红色像素占比", ((redPixels / (W * H)) * 100).toFixed(1) + "%",
              "包围盒", `${x0},${y0} ${x1 - x0}x${y1 - y0}`);

  potrace.trace(img, {
    threshold: 128,
    turdSize: 3,          // 丢掉 3px 以下的碎点（AI 生成的毛刺）
    optCurve: true,
    optTolerance: 0.25,   // 曲线拟合精度，越小越贴合原始锯齿
    alphaMax: 1.0,
  }, (err, svg) => {
    if (err) {
      console.error("描摹失败", err.message);
      process.exit(1);
    }
    // 统一成 viewBox 与品牌红，方便后续换色
    // potrace 会给 path 写死 fill="black"，盖掉外层颜色，这里去掉让它继承
    const inner = svg
      .replace(/^[\s\S]*?<svg[^>]*>/, "")
      .replace(/<\/svg>[\s\S]*$/, "")
      .replace(/\sfill="black"/g, "")
      .replace(/\sfill-rule="evenodd"/g, "");
    // 裁到主体 + 4% 安全边距，避免图形在画布里显得偏小
    const pad = Math.round(Math.max(x1 - x0, y1 - y0) * 0.04);
    const vx = Math.max(0, x0 - pad), vy = Math.max(0, y0 - pad);
    const vw = Math.min(W - vx, x1 - x0 + pad * 2);
    const vh = Math.min(H - vy, y1 - y0 + pad * 2);
    const out =
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${vx} ${vy} ${vw} ${vh}" ` +
      `width="${vw}" height="${vh}">\n` +
      `<g fill="#e8556a" fill-rule="evenodd">\n${inner.trim()}\n</g>\n</svg>\n`;
    fs.writeFileSync(OUT, out, "utf8");
    const paths = (out.match(/<path/g) || []).length;
    console.log("输出", path.basename(OUT), "路径数", paths,
                "大小", (out.length / 1024).toFixed(1) + "KB");
  });
}).catch((e) => {
  console.error("读取失败", e.message);
  process.exit(1);
});
