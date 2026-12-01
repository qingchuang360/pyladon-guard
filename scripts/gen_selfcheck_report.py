"""把自检 JSON + 逐项截图拼成一份可浏览的 HTML 报告。

用法：python scripts/gen_selfcheck_report.py
读：docs/screenshots/selfcheck-20261202/{selfcheck,manifest}.json
写：docs/screenshots/selfcheck-20261202/report.html
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs/screenshots/selfcheck-20261202"

LV = {"ok": ("正常", "ok"), "warn": ("注意", "warn"),
      "risk": ("风险", "risk"), "unknown": ("未测", "unknown")}
GROUP_HINT = {"net": "流量从哪出去、解析归谁", "ident": "客户端能看到的机器标识",
              "locale": "时区、语言、时钟是否自洽", "client": "端点、配置目录、版本",
              "run": "权限与代理客户端"}
ISO_NOTE = {"L0": "配置隔离", "L1": "出口绑定", "L2": "身份补丁", "L3": "机器隔离"}


def esc(s) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def main() -> None:
    data = json.loads((OUT / "selfcheck.json").read_text(encoding="utf-8"))
    man = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    items = man["items"]
    results = data["results"]
    assert len(items) == len(results), (len(items), len(results))

    c = data["counts"]
    at = time.strftime("%Y-%m-%d %H:%M", time.localtime(data["at"]))
    measured = len(results) - c.get("unknown", 0)
    bad = c.get("risk", 0) + c.get("warn", 0)
    cov = {x["id"]: x for x in data.get("coverage", [])}

    # 按组聚合
    order = [g["id"] for g in data.get("groups", [])]
    gname = {g["id"]: g["name"] for g in data.get("groups", [])}
    rows = []
    for i, r in enumerate(results):
        m = items[i]
        assert m["name"] == r["name"], (m["name"], r["name"])
        rows.append((i + 1, r, m["file"]))

    def tag(r) -> str:
        txt, cls = LV.get(r["level"], (r["level"], "unknown"))
        if r["nature"] == "inventory" and r["level"] == "ok":
            return '<span class="tag mute">记录</span>'
        return f'<span class="tag {cls}">{txt}</span>'

    # ---- 目录表 ----
    toc = []
    for gi, gid in enumerate(order):
        rs = [x for x in rows if x[1]["group"] == gid]
        if not rs:
            continue
        hot = sum(1 for _, r, _ in rs if r["level"] in ("risk", "warn"))
        toc.append(f"<tr><td class='mono'><a href='#g-{gid}'>{esc(gid.upper())}</a></td>"
                   f"<td class='k'>{esc(gname.get(gid, gid))}</td>"
                   f"<td class='muted'>{esc(GROUP_HINT.get(gid, ''))}</td>"
                   f"<td class='num'>{len(rs)}</td>"
                   f"<td class='num'>{hot or '—'}</td></tr>")

    # ---- 明细表 ----
    detail_rows = []
    for n, r, _f in rows:
        detail_rows.append(
            f"<tr><td class='num muted'>{n:02d}</td><td>{tag(r)}</td>"
            f"<td class='k'><a href='#i-{n}'>{esc(r['name'])}</a></td>"
            f"<td>{esc(r['detail'])}</td><td class='muted'>{esc(r.get('advice') or '—')}</td>"
            f"<td class='mono'>{esc(r.get('iso') or '—')}</td>"
            f"<td class='num'>{r['w']}</td></tr>")

    # ---- 逐项卡片 ----
    cards = []
    for gid in order:
        rs = [x for x in rows if x[1]["group"] == gid]
        if not rs:
            continue
        hot = sum(1 for _, r, _ in rs if r["level"] in ("risk", "warn"))
        cards.append("<section class='grp' id='g-%s'><div class='grp-head'>"
                     "<h2>%s</h2><span class='grp-hint'>%s</span>"
                     "<span class='grp-n'>%s</span></div>"
                     % (gid, esc(gname.get(gid, gid)), esc(GROUP_HINT.get(gid, "")),
                        (f"{hot} 项需处理" if hot else "无需处理")))
        for n, r, fn in rs:
            cards.append(
                f"<article class='item' id='i-{n}'>"
                f"<header><span class='idx mono'>#{n:02d}</span>"
                f"<h3>{esc(r['name'])}</h3>{tag(r)}"
                f"<span class='w mono'>w{r['w']}</span>"
                f"<span class='iso mono'>{esc(r.get('iso') or '')}</span></header>"
                f"<p class='detail'>{esc(r['detail'])}</p>"
                f"<p class='advice'><b>建议</b> {esc(r.get('advice') or '无需处理')}</p>"
                f"<img src='{esc(fn)}' alt='{esc(r['name'])}'>"
                f"</article>")
        cards.append("</section>")

    long_imgs = "".join(
        f"<figure><img src='{esc(x['file'])}'>"
        f"<figcaption>{'第 %d 屏' % (i + 1)} · 滚动位置 {x['top']}px</figcaption></figure>"
        for i, x in enumerate(man["long"]))

    cov_html = "".join(
        f"<div class='cov'><div class='cov-top'><b>{k}</b><span>{esc(ISO_NOTE.get(k, ''))}</span></div>"
        f"<div class='cov-n'>{cov.get(k, {}).get('todo', 0)}<small> / {cov.get(k, {}).get('total', 0)} 项</small></div></div>"
        for k in ("L0", "L1", "L2", "L3"))

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pyladon For Claude · 环境自检报告 {at}</title>
<style>
:root{{
  --brand:#e85d75; --ink:#16181d; --ink-2:#4a5058; --ink-3:#8a9099;
  --line:#e6e8ec; --bg:#f5f6f8; --card:#fff;
  --ok:#0d8a5f; --warn:#a86400; --risk:#c0392b; --mute:#8a9099;
  --mono:"JetBrains Mono","Cascadia Mono",Consolas,monospace;
}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);
  font:14px/1.65 "Inter","Segoe UI",-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased}}
a{{color:inherit;text-decoration:none}}
.mono{{font-family:var(--mono);font-variant-numeric:tabular-nums}}
.wrap{{max-width:1080px;margin:0 auto;padding:40px 28px 80px}}
.top{{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;
  padding-bottom:18px;border-bottom:1px solid var(--line);margin-bottom:22px}}
.brand{{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--ink-3)}}
.brand b{{color:var(--brand)}}
h1{{font-size:26px;line-height:1.25;margin:6px 0 0;font-weight:650;letter-spacing:-.01em}}
.meta{{text-align:right;font-size:12px;color:var(--ink-3);line-height:1.9}}
.summary{{display:grid;grid-template-columns:190px 1fr;gap:26px;background:var(--card);
  border:1px solid var(--line);border-radius:14px;padding:22px 24px;margin-bottom:14px}}
.score{{font-family:var(--mono);font-size:52px;line-height:1;font-weight:600}}
.score small{{font-size:13px;color:var(--ink-3);font-weight:400}}
.lvl{{display:inline-block;margin-top:8px;font-size:12px;padding:3px 9px;border-radius:6px;
  background:#fdf2f3;color:var(--brand);border:1px solid #f6d9de}}
.bar{{height:8px;border-radius:5px;background:#eef0f3;position:relative;margin:14px 0 6px}}
.bar i{{position:absolute;left:0;top:0;bottom:0;border-radius:5px;background:var(--brand)}}
.marks{{position:relative;height:15px;font-size:11px;color:var(--ink-3);
  font-family:var(--mono)}}
.marks span{{position:absolute;top:0;transform:translateX(-50%)}}
.marks span:first-child{{transform:none}}
.marks span:last-child{{transform:translateX(-100%)}}
.nums{{display:flex;gap:30px;margin-top:16px}}
.nums div b{{font-family:var(--mono);font-size:19px;font-weight:600}}
.nums div span{{display:block;font-size:11.5px;color:var(--ink-3)}}
.nums .hot b{{color:var(--risk)}}
.covs{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:26px}}
.cov{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}}
.cov-top{{display:flex;gap:8px;align-items:baseline;font-size:12px;color:var(--ink-2)}}
.cov-top b{{font-family:var(--mono);color:var(--brand);font-size:12px}}
.cov-n{{font-family:var(--mono);font-size:20px;margin-top:4px}}
.cov-n small{{font-size:11px;color:var(--ink-3)}}
h2.sec{{font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink-3);
  margin:34px 0 10px;font-weight:600}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);
  border-radius:12px;overflow:hidden;font-size:13px}}
th{{text-align:left;font-weight:500;font-size:11.5px;color:var(--ink-3);background:#fafbfc;
  padding:9px 12px;border-bottom:1px solid var(--line);white-space:nowrap}}
table.d{{table-layout:fixed}}
table.d td{{word-break:break-word}}
td{{padding:9px 12px;border-bottom:1px solid #f0f2f5;vertical-align:top}}
tr:last-child td{{border-bottom:0}}
td.num,th.num{{text-align:right;white-space:nowrap}}
td.k{{font-weight:550}}
td.muted,.muted{{color:var(--ink-3)}}
.tag{{display:inline-block;font-size:11px;line-height:1.5;padding:1px 7px;border-radius:5px;
  border:1px solid transparent;white-space:nowrap}}
.tag.ok{{color:var(--ok);background:#effaf5;border-color:#d3efe3}}
.tag.warn{{color:var(--warn);background:#fff8ea;border-color:#f6e3bd}}
.tag.risk{{color:var(--risk);background:#fdf0ef;border-color:#f5d4d0}}
.tag.mute,.tag.unknown{{color:var(--mute);background:#f4f5f7;border-color:#e5e7eb}}
.grp{{margin-top:34px;scroll-margin-top:20px}}
.grp-head{{display:flex;align-items:baseline;gap:12px;padding-bottom:8px;
  border-bottom:1px solid var(--line)}}
.grp-head h2{{font-size:16px;margin:0;font-weight:620}}
.grp-hint{{font-size:12px;color:var(--ink-3)}}
.grp-n{{margin-left:auto;font-size:12px;color:var(--ink-3)}}
.item{{background:var(--card);border:1px solid var(--line);border-radius:12px;
  margin-top:18px;padding:16px 18px 0;scroll-margin-top:20px}}
.item header{{display:flex;align-items:center;gap:10px}}
.item h3{{font-size:14.5px;margin:0;font-weight:620}}
.idx{{font-size:11px;color:var(--ink-3)}}
.item .w,.item .iso{{margin-left:auto;font-size:11px;color:var(--ink-3)}}
.item .iso{{margin-left:8px}}
.detail{{margin:8px 0 2px;color:var(--ink-2)}}
.advice{{margin:0 0 12px;font-size:12.5px;color:var(--ink-3)}}
.advice b{{color:var(--brand);font-weight:600;margin-right:6px}}
.item img{{display:block;width:calc(100% + 36px);margin:0 -18px;border-top:1px solid var(--line);
  border-radius:0 0 12px 12px}}
figure{{margin:14px 0 0}}
figure img{{width:100%;display:block;border:1px solid var(--line);border-radius:10px}}
figcaption{{font-size:11.5px;color:var(--ink-3);margin-top:6px;text-align:center}}
.note{{margin-top:40px;padding-top:16px;border-top:1px solid var(--line);
  font-size:12px;color:var(--ink-3);line-height:1.85}}
.note b{{color:var(--ink-2)}}
@media(max-width:820px){{
  .summary{{grid-template-columns:1fr}} .covs{{grid-template-columns:repeat(2,1fr)}}
  .top{{flex-direction:column;align-items:flex-start}} .meta{{text-align:left}}
}}
@media print{{body{{background:#fff}} .item,.summary,.cov,table{{break-inside:avoid}}}}
</style></head><body><div class="wrap">

<div class="top">
  <div>
    <div class="brand">PYLADON <b>FOR CLAUDE</b> · 环境自检</div>
    <h1>本机环境自检报告</h1>
  </div>
  <div class="meta">
    运行时间　{at}<br>
    检测方式　网卡级 + 本机只读探测<br>
    数据范围　本机 {len(results)} 项
  </div>
</div>

<div class="summary">
  <div>
    <div class="score">{data['score']}<small>/100</small></div>
    <div class="lvl">{esc(data['level'])}</div>
  </div>
  <div>
    <div class="bar"><i style="width:{max(2, data['score'])}%"></i></div>
    <div class="marks"><span style="left:0">0</span><span style="left:19%">19</span><span style="left:44%">44</span><span style="left:69%">69</span><span style="left:100%">100</span></div>
    <div class="nums">
      <div><b>{measured}</b><span>项实测</span></div>
      <div class="hot"><b>{bad}</b><span>项需处理</span></div>
      <div><b>{c.get('unknown', 0)}</b><span>项未测</span></div>
      <div><b>{c.get('ok', 0)}</b><span>项正常</span></div>
    </div>
  </div>
</div>

<div class="covs">{cov_html}</div>

<h2 class="sec">分组概览</h2>
<table><thead><tr><th>组</th><th>名称</th><th>关注点</th><th class="num">项数</th><th class="num">需处理</th></tr></thead>
<tbody>{''.join(toc)}</tbody></table>

<h2 class="sec">全部 {len(results)} 项结论</h2>
<table class="d"><colgroup><col style="width:46px"><col style="width:62px">
<col style="width:150px"><col><col style="width:200px">
<col style="width:56px"><col style="width:54px"></colgroup>
<thead><tr><th class="num">#</th><th>结论</th><th>检查项</th><th>详情</th><th>建议</th><th>隔离</th><th class="num">权重</th></tr></thead>
<tbody>{''.join(detail_rows)}</tbody></table>

<h2 class="sec">逐项展开</h2>
{''.join(cards)}

<h2 class="sec">整页全展开（分段）</h2>
{long_imgs}

<div class="note">
<b>口径</b>　分数只统计本机可实测项，未测项不计入分母；「现状 / 记录」类只说明客户端能看到什么，
不代表安全。权重用于排序，不参与分数。<br>
<b>隔离层</b>　L0 配置隔离 · L1 出口绑定 · L2 身份补丁 · L3 机器隔离；每项结论标注能被哪一层消除。<br>
<b>数据</b>　全部结论由本机实时探测产生，不上传任何内容；截图取自客户端「环境自检」页原样渲染。
</div>

</div></body></html>"""

    (OUT / "report.html").write_text(html, encoding="utf-8")
    print("写出", OUT / "report.html", len(html) // 1024, "KB")


if __name__ == "__main__":
    main()
