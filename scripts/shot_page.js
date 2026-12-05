/* 通用页面截图：滚动到指定锚点后截视口。用法：
 *   node scripts/shot_page.js <url> <out.png> [selector] [width] [height]
 */
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");
const os = require("os");

const CHROME = "C:/Users/iwush/AppData/Local/ms-playwright/chromium_headless_shell-1223/chrome-headless-shell-win64/chrome-headless-shell.exe";
const [url, out, sel, wArg, hArg, clickSel] = process.argv.slice(2);
const W = Number(wArg || 1180), H = Number(hArg || 1500);
const PORT = 9334;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const getJSON = (u) => new Promise((res, rej) => {
  http.get(u, (r) => { let d = ""; r.on("data", (c) => (d += c));
    r.on("end", () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } }); }).on("error", rej);
});

(async () => {
  const udd = path.join(os.tmpdir(), "pyladon-shot-profile");
  const child = spawn(CHROME, [`--remote-debugging-port=${PORT}`,
    `--user-data-dir=${udd}`, `--window-size=${W},${H}`,
    "--hide-scrollbars", "--no-first-run", "--disable-gpu", url], { stdio: "ignore" });

  let page = null;
  for (let i = 0; i < 60; i++) {
    await sleep(300);
    try {
      const list = await getJSON(`http://127.0.0.1:${PORT}/json/list`);
      page = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) break;
    } catch (e) {}
  }
  if (!page) throw new Error("no debug target");

  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.addEventListener("open", r); ws.addEventListener("error", j); });
  let id = 0; const waits = new Map();
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && waits.has(m.id)) {
      const { res, rej } = waits.get(m.id); waits.delete(m.id);
      m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result);
    }
  });
  const send = (method, params = {}) => new Promise((res, rej) => {
    const i = ++id; waits.set(i, { res, rej });
    ws.send(JSON.stringify({ id: i, method, params }));
  });
  const js = async (expr) => (await send("Runtime.evaluate",
    { expression: expr, returnByValue: true, awaitPromise: true })).result.value;

  await send("Page.enable");
  await send("Network.enable");
  await send("Network.setCacheDisabled", { cacheDisabled: true });   // 静态站改样式后必须关缓存
  await send("Page.reload", { ignoreCache: true });                  // 首次加载可能已用缓存，强制重取
  await send("Emulation.setDeviceMetricsOverride",
    { width: W, height: H, deviceScaleFactor: 1.5, mobile: false });
  await sleep(1200);

  if (sel) {
    await js(`(()=>{const e=document.querySelector(${JSON.stringify(sel)});
      if(e) e.scrollIntoView({block:'start'}); return !!e;})()`);
    await sleep(600);
  }
  if (clickSel) {
    await js(`(()=>{const e=document.querySelector(${JSON.stringify(clickSel)});
      if(e) e.click(); return !!e;})()`);
    await sleep(450);
  }
  // 等图片解码完
  await js(`Promise.all([...document.images].map(i=>i.complete?1:new Promise(r=>{
    i.onload=i.onerror=r;})))`);
  await sleep(400);

  const r = await send("Page.captureScreenshot", { format: "png" });
  fs.writeFileSync(out, Buffer.from(r.data, "base64"));
  console.log("saved", out);
  ws.close(); child.kill();
})().catch((e) => { console.error("fail:", e.message); process.exit(1); });
