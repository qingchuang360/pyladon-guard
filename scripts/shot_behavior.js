/* 行为特征页三端截图。用法：node scripts/shot_behavior.js <base-url> <out-dir> */
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const CHROME = "C:/Users/iwush/AppData/Local/ms-playwright/chromium_headless_shell-1223/chrome-headless-shell-win64/chrome-headless-shell.exe";
const BASE = process.argv[2];
const OUT = process.argv[3];
const PORT = 9335, W = 1440, H = 1120, DPR = 2;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const getJSON = (u) => new Promise((res, rej) => {
  http.get(u, (r) => { let d = ""; r.on("data", (c) => (d += c));
    r.on("end", () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } }); }).on("error", rej);
});

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const child = spawn(CHROME, [`--remote-debugging-port=${PORT}`,
    `--user-data-dir=${path.join(OUT, ".cp")}`, `--window-size=${W},${H}`,
    "--hide-scrollbars", "--no-first-run", "--disable-gpu",
    `${BASE}#/behavior`], { stdio: "ignore" });

  let page = null;
  for (let i = 0; i < 60; i++) {
    await sleep(300);
    try {
      const l = await getJSON(`http://127.0.0.1:${PORT}/json/list`);
      page = l.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) break;
    } catch (e) {}
  }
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
  const js = async (e) => (await send("Runtime.evaluate",
    { expression: e, returnByValue: true, awaitPromise: true })).result.value;

  await send("Page.enable");
  await send("Emulation.setDeviceMetricsOverride",
    { width: W, height: H, deviceScaleFactor: DPR, mobile: false });

  for (let i = 0; i < 60; i++) {
    await sleep(250);
    if (await js(`!!document.querySelector('#bh-stats .stat-v')`)) break;
  }
  await sleep(500);

  const shot = async (name) => {
    const r = await send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, name), Buffer.from(r.data, "base64"));
    console.log("saved", name);
  };

  await shot("30-behavior-claude.png");

  // Codex 的记录在更早时间，切到「全部」才看得到
  await js(`document.querySelectorAll('#bh-profiles button')[1].click()`);
  await sleep(900);
  await js(`document.querySelector('#bh-range button[data-d="365"]').click()`);
  await sleep(1600);
  await shot("31-behavior-codex.png");

  await js(`document.querySelectorAll('#bh-profiles button')[2].click()`);
  await sleep(1600);
  await shot("32-behavior-gemini.png");

  // 整页长图（全部展开的 24h 视图下方还有每日用量与来源）
  await js(`document.querySelectorAll('#bh-profiles button')[0].click()`);
  await js(`document.querySelector('#bh-range button[data-d="30"]').click()`);
  await sleep(1400);
  const geo = await js(`(()=>{const b=document.querySelector('.scroll');
    return {h:b.scrollHeight,c:b.clientHeight};})()`);
  const pages = Math.min(4, Math.ceil(geo.h / (geo.c - 60)));
  for (let i = 0; i < pages; i++) {
    await js(`document.querySelector('.scroll').scrollTop = ${i * (geo.c - 60)}`);
    await sleep(320);
    await shot("33-behavior-scroll-" + (i + 1) + ".png");
  }

  ws.close(); child.kill();
})().catch((e) => { console.error("fail:", e.message); process.exit(1); });
