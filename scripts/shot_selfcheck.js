/* 环境自检逐项截图（CDP，零依赖）
 *
 * 用法：node scripts/shot_selfcheck.js <app-url> <out-dir>
 * 依赖：本机 ms-playwright 的 chrome-headless-shell
 *
 * 做的事：
 *   1. 打开自检页，点「立即自检」跑一次真实检查
 *   2. 注入样式：所有分组展开、详情不省略号截断
 *   3. 逐项截图（每次只留一行，带上组标题与表头）
 *   4. 全部展开后按视口滚动截多张，方便整体浏览
 */
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const http = require("http");

const CHROME = "C:/Users/iwush/AppData/Local/ms-playwright/chromium_headless_shell-1223/chrome-headless-shell-win64/chrome-headless-shell.exe";
const APP_URL = process.argv[2];
const OUT = process.argv[3];
const DBG_PORT = 9333;
const VIEW_W = 1440, VIEW_H = 900;
const DPR = 2;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function getJSON(url) {
  return new Promise((res, rej) => {
    http.get(url, (r) => {
      let d = "";
      r.on("data", (c) => (d += c));
      r.on("end", () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } });
    }).on("error", rej);
  });
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.waiting = new Map();
    ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.waiting.has(msg.id)) {
        const { res, rej } = this.waiting.get(msg.id);
        this.waiting.delete(msg.id);
        msg.error ? rej(new Error(JSON.stringify(msg.error))) : res(msg.result);
      }
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((res, rej) => {
      this.waiting.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.waiting.has(id)) {
          this.waiting.delete(id);
          rej(new Error("timeout: " + method));
        }
      }, 60000);
    });
  }
  async js(expr) {
    const r = await this.send("Runtime.evaluate", {
      expression: expr, returnByValue: true, awaitPromise: true,
    });
    if (r.exceptionDetails) {
      throw new Error("JS error: " + (r.exceptionDetails.exception?.description
        || r.exceptionDetails.text));
    }
    return r.result.value;
  }
  async shot(file, clip) {
    // 不用 captureBeyondViewport：它会临时放大视口，flex 布局重排后坐标全错
    const params = { format: "png" };
    if (clip) params.clip = { ...clip, scale: 1 };
    let last = null;
    for (let i = 0; i < 3; i++) {
      try {
        const r = await this.send("Page.captureScreenshot", params);
        const buf = Buffer.from(r.data, "base64");
        fs.writeFileSync(file, buf);
        // 空白图（渲染竞态）当失败处理，等一下再来
        if (clip && buf.length < 6000) throw new Error("blank capture");
        return file;
      } catch (e) {
        last = e;
        await sleep(900);
      }
    }
    throw last;
  }
}

async function main() {
  fs.mkdirSync(OUT, { recursive: true });
  const udd = path.join(OUT, ".chrome-profile");
  const child = spawn(CHROME, [
    `--remote-debugging-port=${DBG_PORT}`,
    `--user-data-dir=${udd}`,
    `--window-size=${VIEW_W},${VIEW_H}`,
    `--force-device-scale-factor=${DPR}`,
    "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
    "--disable-gpu", "--disable-lcd-text",
    APP_URL,
  ], { stdio: "ignore" });

  // 等调试端口就绪
  let page = null;
  for (let i = 0; i < 80; i++) {
    await sleep(250);
    try {
      const list = await getJSON(`http://127.0.0.1:${DBG_PORT}/json/list`);
      page = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) break;
    } catch (e) { /* 还没起来 */ }
  }
  if (!page) throw new Error("调试端口未就绪");

  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.addEventListener("open", res);
    ws.addEventListener("error", rej);
  });
  const cdp = new CDP(ws);
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: VIEW_W, height: VIEW_H, deviceScaleFactor: DPR, mobile: false,
  });

  // 等自检页渲染出分组
  let ready = false;
  for (let i = 0; i < 100; i++) {
    await sleep(200);
    ready = await cdp.js(`!!document.querySelector('#s-selfcheck.on #sc-groups .grp')`);
    if (ready) break;
  }
  if (!ready) {
    // 可能 hash 没生效，补一次
    await cdp.js(`location.hash = '#/selfcheck'`);
    for (let i = 0; i < 50; i++) {
      await sleep(200);
      ready = await cdp.js(`!!document.querySelector('#s-selfcheck.on #sc-groups .grp')`);
      if (ready) break;
    }
  }
  if (!ready) throw new Error("自检页未渲染");

  // 真实跑一次
  console.log("[shot] 点击立即自检…");
  await cdp.js(`(document.getElementById('btn-selfcheck')||{click(){}}).click()`);
  for (let i = 0; i < 180; i++) {
    await sleep(300);
    const done = await cdp.js(
      `(()=>{const b=document.getElementById('btn-selfcheck');
        return !!b && !b.disabled && !!document.querySelector('#sc-groups tbody tr');})()`);
    if (done && i > 2) break;
  }
  const stamp = await cdp.js(`(document.getElementById('sc-when')||{}).textContent||''`);
  console.log("[shot] 自检时间:", stamp);
  // 等重渲染彻底结束（点按钮后 paintSelfcheck 会重建整个分组 DOM）
  await sleep(2500);
  for (let i = 0; i < 40; i++) {
    const ok = await cdp.js(`(()=>document.querySelectorAll('#sc-groups .grp').length===5
      && document.querySelectorAll('#sc-groups tbody tr').length>=20)()`);
    if (ok) break;
    await sleep(300);
  }

  // 展开 + 详情换行（截完再回到原样）
  await cdp.js(`(()=>{
    let s=document.getElementById('shot-css');
    if(!s){s=document.createElement('style');s.id='shot-css';document.head.appendChild(s);}
    s.textContent = [
      '#sc-groups .tbl{table-layout:fixed!important}',
      '#sc-groups .tbl td.ell{white-space:normal!important;overflow:visible!important;',
      'text-overflow:clip!important;line-height:1.6;word-break:break-word}',
      '#sc-groups .tbl td,#sc-groups .tbl th{padding-top:9px!important;padding-bottom:9px!important}',
      '#sc-groups .grp-hint{display:none!important}',
      '#sc-groups .grp .tbl{display:table!important}',
      '#sc-groups .grp.collapsed .card-body{display:block!important}',
      '#sc-groups .grp .card-head{cursor:default!important}'
    ].join('');
    document.querySelectorAll('#sc-groups .grp').forEach(g=>g.classList.remove('collapsed'));
    return true;
  })()`);
  await sleep(300);

  // 概览：滚到顶部
  await cdp.js(`document.querySelector('.scroll').scrollTop = 0`);
  await sleep(250);
  await cdp.shot(path.join(OUT, "00-overview.png"));

  // 逐项
  const rows = await cdp.js(`(()=>{
    const out=[];
    document.querySelectorAll('#sc-groups .grp').forEach((g,gi)=>{
      const head=g.querySelector('.card-head');
      out.push({gi, ri:-1, grp:head?head.querySelector('.card-title').textContent:''});
      g.querySelectorAll('tbody tr').forEach((r,ri)=>{
        out.push({gi, ri, grp:head?head.querySelector('.card-title').textContent:'',
                  name:(r.children[1]||{}).textContent||'',
                  level:(r.children[0]||{}).textContent||''});
      });
    });
    return out;
  })()`);

  const items = rows.filter((r) => r.ri >= 0);
  const manifest = [];
  // 逐项模式：藏掉评分/覆盖/优先级/自评，只留当前分组，图更聚焦
  await cdp.js(`(()=>{
    const hide=(e)=>{if(e) e.dataset.shotHidden='1', e.style.display='none';};
    hide(document.querySelector('#s-selfcheck .score'));
    ['sc-cov','sc-prio','sc-manual'].forEach(id=>{
      const e=document.getElementById(id); hide(e && e.closest('.card'));
    });
    const b=document.querySelector('.scroll');
    if(b){ b.style.overflowAnchor='none'; b.scrollTop=0; }
    return true;
  })()`);
  let n = 0;
  for (const it of items) {
    n += 1;
    // 幂等重设 + 等高度稳定：即便页面期间重绘也能自愈
    let box = null, prevH = -1;
    for (let k = 0; k < 8; k++) {
      await cdp.js(`(()=>{
        const hide=(e)=>{if(e){e.style.display='none';}};
        hide(document.querySelector('#s-selfcheck .score'));
        ['sc-cov','sc-prio','sc-manual'].forEach(id=>{
          const e=document.getElementById(id); hide(e && e.closest('.card'));
        });
        document.querySelectorAll('#sc-groups .grp').forEach((g,gi)=>{
          g.style.display = gi===${it.gi} ? '' : 'none';
          g.classList.remove('collapsed');
          g.querySelectorAll('tbody tr').forEach((r,ri)=>{
            r.style.display = (gi===${it.gi} && ri===${it.ri}) ? '' : 'none';
          });
        });
        const b=document.querySelector('.scroll');
        if(b){ b.style.overflowAnchor='none'; b.scrollTop=0; }
        window.scrollTo(0, 0);
        return true;
      })()`);
      await cdp.js(`new Promise(r=>requestAnimationFrame(()=>
        requestAnimationFrame(()=>r(1))))`);
      box = await cdp.js(`(()=>{
        const e=document.querySelectorAll('#sc-groups .grp')[${it.gi}];
        const b=e.getBoundingClientRect();
        return {x:b.left, y:b.top, w:b.width, h:b.height, vh:window.innerHeight,
                rows:[...e.querySelectorAll('tbody tr')].filter(r=>r.style.display!=='none').length,
                shown:[...document.querySelectorAll('#sc-groups .grp')].filter(g=>g.style.display!=='none').length};
      })()`);
      const good = box.shown === 1 && box.rows === 1
        && box.y > 40 && box.y < 700 && Math.abs(box.h - prevH) < 1;
      prevH = box.h;
      if (good) break;
      await sleep(160);
    }
    const pad = 8;
    const y0 = Math.max(0, box.y - pad);
    const room = Math.max(60, box.vh - y0 - 4);
    const clip = {
      x: Math.max(0, box.x - pad),
      y: y0,
      width: Math.min(VIEW_W, box.w + pad * 2),
      height: Math.min(box.h + pad * 2, room),
    };
    const fn = String(n).padStart(2, "0") + "-item.png";
    await cdp.shot(path.join(OUT, fn), clip);
    manifest.push({ n, grp: it.grp, name: it.name, level: it.level, file: fn });
    console.log(`[shot] ${fn} ${it.grp} / ${it.name}  y=${Math.round(box.y)} h=${Math.round(box.h)}`);
  }

  // 全部展开，滚动截长图
  await cdp.js(`(()=>{
    document.querySelectorAll('[data-shot-hidden]').forEach(e=>{
      e.style.display=''; delete e.dataset.shotHidden;
    });
    document.querySelectorAll('#sc-groups .grp').forEach(g=>{
      g.style.display=''; g.classList.remove('collapsed');
      g.querySelectorAll('tbody tr').forEach(r=>r.style.display='');
    });
    return true;
  })()`);
  await sleep(300);
  const total = await cdp.js(`(()=>{const b=document.querySelector('.scroll');
    b.scrollTop=0;
    const g=document.getElementById('sc-groups');
    return {h:b.scrollHeight, c:b.clientHeight, gtop:g?g.offsetTop-16:0};})()`);
  const step = total.c - 80;
  // 从分组表格开始截，避免与首屏概览重复
  const start = Math.max(0, Math.min(total.gtop, total.h - total.c));
  const maxTop = Math.max(0, total.h - total.c);
  const span = maxTop - start;
  // 每屏覆盖 85% 视口高（留 15% 重叠方便衔接）
  const pages = Math.min(6, Math.max(1, Math.ceil(span / (total.c * 0.85))));
  const long = [];
  for (let i = 0; i < pages; i++) {
    const top = pages === 1 ? start
      : Math.round(start + span * i / (pages - 1));
    await cdp.js(`document.querySelector('.scroll').scrollTop = ${top}`);
    await sleep(300);
    const fn = "90-long-" + (i + 1) + ".png";
    await cdp.shot(path.join(OUT, fn));
    long.push({ file: fn, top });
    console.log(`[shot] ${fn} scrollTop=${top}`);
  }

  manifest.forEach((m) => {
    m.group = m.grp;
  });
  fs.writeFileSync(path.join(OUT, "manifest.json"),
    JSON.stringify({ stamp, viewport: [VIEW_W, VIEW_H], items: manifest, long }, null, 1));

  ws.close();
  child.kill();
  await sleep(400);
  console.log("[shot] 完成，共", manifest.length, "项 +", long.length, "张长图");
}

main().catch((e) => { console.error("[shot] 失败:", e.message); process.exit(1); });
