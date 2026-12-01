"""行为特征：从三端本地会话记录里统计 token 消耗的时间分布。

只读本地文件，不联网、不上报。三类数据源统一成同一种事件：
    (时间戳, 输入, 输出, 缓存写, 缓存读, 会话键, 模型)

  Claude  ~/.claude/projects/**/*.jsonl        message.usage
  Codex   ~/.codex/sessions/**/*.jsonl         payload.info.last_token_usage
  Gemini  ~/.gemini/tmp/**/chats/*.json        messages[].tokens（宽松递归）

在此之上做三件事：
  1. 使用时段：按本地小时分桶
  2. 高峰时段：24 小时环形取 3 小时窗口
  3. 作息评估：拿高峰与工作/午休/睡眠窗口比对，给分与结论

时区按运行机器的本地时区，不做任何猜测；地区作息表按 tzname 选，
选不到用通用作息。
"""
from __future__ import annotations

import glob
import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import profiles

# 各地区作息（本地时间）：工作窗、午休、睡眠（跨零点的用 end<start 表示）
REGIONS = {
    "cn": {"label": "中国标准时间", "work": (9, 18), "lunch": (12, 14), "sleep": (23, 7)},
    "jp": {"label": "日本标准时间", "work": (9, 18), "lunch": (12, 13), "sleep": (24, 7)},
    "kr": {"label": "韩国标准时间", "work": (9, 18), "lunch": (12, 13), "sleep": (24, 7)},
    "eu": {"label": "欧洲时间", "work": (9, 18), "lunch": (12, 13), "sleep": (23, 7)},
    "us": {"label": "北美时间", "work": (8, 17), "lunch": (12, 13), "sleep": (23, 7)},
    "generic": {"label": "通用作息", "work": (9, 18), "lunch": (12, 13), "sleep": (23, 7)},
}

PEAK_WINDOW = 3          # 高峰判定窗口（小时）
MIN_EVENTS = 10          # 少于这个数只做展示，结论标注样本偏少
MIN_DAYS = 3             # 少于这个活跃天数，作息结论只作参考
CACHE_TTL = 60.0         # 秒，避免界面连续刷新时反复扫盘

_cache: dict[str, tuple[float, dict]] = {}


# ---------------- 时区与地区 ----------------
def local_tz() -> timezone:
    return datetime.now().astimezone().tzinfo or timezone.utc


def region_of(tzname: str, utc_offset_h: float) -> tuple[str, dict]:
    n = (tzname or "").lower()
    if any(k in n for k in ("china", "中国", "shanghai", "上海", "台北", "taipei",
                            "hong kong", "香港", "singapore", "新加坡")):
        return "cn", REGIONS["cn"]
    if any(k in n for k in ("tokyo", "japan", "日本")):
        return "jp", REGIONS["jp"]
    if any(k in n for k in ("korea", "seoul", "韩国", "首尔")):
        return "kr", REGIONS["kr"]
    if any(k in n for k in ("europe", "london", "berlin", "paris", "欧洲")):
        return "eu", REGIONS["eu"]
    if any(k in n for k in ("pacific", "mountain", "central standard",
                            "eastern", "america", "美国")):
        return "us", REGIONS["us"]
    if utc_offset_h in (8.0,):
        return "cn", REGIONS["cn"]
    if utc_offset_h in (9.0,):
        return "jp", REGIONS["jp"]
    if 0.0 <= utc_offset_h <= 3.0:
        return "eu", REGIONS["eu"]
    if -10.0 <= utc_offset_h <= -4.0:
        return "us", REGIONS["us"]
    return "generic", REGIONS["generic"]


def _offset_hours(tz: timezone, now: datetime) -> float:
    try:
        return now.astimezone(tz).utcoffset().total_seconds() / 3600.0
    except Exception:
        return 0.0


# ---------------- 解析 ----------------
def _parse_ts(v) -> datetime | None:
    """尽量把各种写法变成 aware datetime。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        # 秒 / 毫秒
        sec = float(v)
        if sec > 1e12:
            sec /= 1000.0
        try:
            return datetime.fromtimestamp(sec, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(v).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    # 纯数字字符串
    if s.replace(".", "", 1).isdigit():
        return _parse_ts(float(s))
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d %H:%M:%S"):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                dt = None
        if dt is None:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _num(v) -> int:
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def _sources(prof: profiles.Profile) -> list[str]:
    pats = list((prof.usage or {}).get("sources") or ())
    base = Path(prof.config_dir).expanduser()
    out: list[str] = []
    for p in pats:
        p = str(p).replace("~", str(Path.home()))
        # 相对路径按配置目录解析
        if not os.path.isabs(p):
            p = str(base / p)
        out.extend(glob.glob(p, recursive=True))
    # 去重 + 只留文件
    seen, files = set(), []
    for f in out:
        if f in seen or not os.path.isfile(f):
            continue
        seen.add(f)
        files.append(f)
    files.sort()
    return files


def _parse_claude(path: str, since: datetime):
    """每行一个 JSON；assistant 消息带 message.usage。"""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line or '"usage"' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            msg = row.get("message")
            if not isinstance(msg, dict):
                continue
            u = msg.get("usage")
            if not isinstance(u, dict):
                continue
            ts = _parse_ts(row.get("timestamp"))
            if ts is None or ts < since:
                continue
            _in, _out = _num(u.get("input_tokens")), _num(u.get("output_tokens"))
            _cw = _num(u.get("cache_creation_input_tokens"))
            _cr = _num(u.get("cache_read_input_tokens"))
            yield {
                "ts": ts, "in": _in, "out": _out, "cw": _cw, "cr": _cr,
                # Anthropic 的 input 不含缓存部分，四段相加才是真实吞吐
                "t": _in + _out + _cw + _cr,
                "sid": str(row.get("sessionId") or ""),
                "model": str(msg.get("model") or ""),
            }


def _parse_codex(path: str, since: datetime):
    """rollout：event_msg / token_count，info.last_token_usage 是本次增量。"""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line or "token_count" not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            pl = row.get("payload")
            if not isinstance(pl, dict) or pl.get("type") != "token_count":
                continue
            info = pl.get("info") or {}
            u = info.get("last_token_usage") or info.get("total_token_usage") or {}
            if not isinstance(u, dict):
                continue
            ts = _parse_ts(row.get("timestamp"))
            if ts is None or ts < since:
                continue
            sid = (pl.get("thread_id") or (info.get("thread_id"))
                   or Path(path).stem)
            _in, _out = _num(u.get("input_tokens")), _num(u.get("output_tokens"))
            _cw = _num(u.get("cache_write_input_tokens"))
            _cr = _num(u.get("cached_input_tokens"))
            yield {
                "ts": ts, "in": _in, "out": _out, "cw": _cw, "cr": _cr,
                # OpenAI 口径：input 已包含 cached，重复相加会虚高
                "t": _in + _out + _cw,
                "sid": str(sid),
                "model": str(info.get("model") or ""),
            }


def _walk_gemini(node, since: datetime, out: list, sid: str = ""):
    """Gemini 的结构随版本变动，这里递归找带 tokens 的对象。"""
    if isinstance(node, list):
        for x in node:
            _walk_gemini(x, since, out, sid)
        return
    if not isinstance(node, dict):
        return
    sid = str(node.get("sessionId") or node.get("session_id") or sid or "")
    tok = node.get("tokens")
    if isinstance(tok, dict):
        ts = _parse_ts(node.get("timestamp") or node.get("createTime")
                       or node.get("time"))
        if ts is not None and ts >= since:
            _in, _out = _num(tok.get("input")), _num(tok.get("output"))
            _cr = _num(tok.get("cached"))
            out.append({
                "ts": ts, "in": _in, "out": _out, "cw": 0, "cr": _cr,
                "t": _num(tok.get("total")) or (_in + _out + _cr),
                "sid": sid or str(node.get("id") or ""),
                "model": str(node.get("model") or ""),
            })
    for v in node.values():
        if isinstance(v, (dict, list)):
            _walk_gemini(v, since, out, sid)


def _parse_gemini(path: str, since: datetime):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    rows: list[dict] = []
    _walk_gemini(data, since, rows)
    yield from rows


_PARSERS = {"claude": _parse_claude, "codex": _parse_codex,
            "gemini": _parse_gemini}


# ---------------- 采集 ----------------
def collect(profile_id: str = "claude", days: int = 30,
            now: datetime | None = None) -> dict:
    prof = profiles.load(profile_id)
    fmt = str((prof.usage or {}).get("format") or prof.id)
    parser = _PARSERS.get(fmt)
    now = now or datetime.now().astimezone()
    since = now - timedelta(days=days)
    files = _sources(prof)

    events: list[dict] = []
    used: list[dict] = []
    for path in files:
        try:
            st = os.stat(path)
        except OSError:
            continue
        # 文件最后修改早于窗口的，整份跳过（留 2 天余量）
        if st.st_mtime < (since - timedelta(days=2)).timestamp():
            continue
        n0 = len(events)
        if parser:
            try:
                for ev in parser(path, since):
                    events.append(ev)
            except OSError:
                continue
        got = len(events) - n0
        if got:
            used.append({"file": Path(path).name, "events": got,
                         "size": st.st_size})
    return {"profile": prof, "files": files, "sources": used,
            "events": events, "since": since, "now": now, "format": fmt}


# ---------------- 聚合 ----------------
def _hour_list(reg: dict) -> set[int]:
    def span(a: int, b: int) -> set[int]:
        if b > a:
            return set(range(a, b))
        return set(range(a, 24)) | set(range(0, b))
    return span(*reg["work"])


def aggregate(collected: dict) -> dict:
    tz = local_tz()
    now = collected["now"]
    hourly = [{"h": h, "in": 0, "out": 0, "cw": 0, "cr": 0, "total": 0,
               "calls": 0} for h in range(24)]
    daily: dict[str, dict] = {}
    sessions: set[str] = set()
    tot = {"in": 0, "out": 0, "cw": 0, "cr": 0}
    models: dict[str, int] = {}

    for ev in collected["events"]:
        local = ev["ts"].astimezone(tz)
        h = local.hour
        row = hourly[h]
        row["in"] += ev["in"]
        row["out"] += ev["out"]
        row["cw"] += ev["cw"]
        row["cr"] += ev["cr"]
        t = int(ev.get("t") or (ev["in"] + ev["out"] + ev["cw"] + ev["cr"]))
        row["total"] += t
        row["calls"] += 1

        key = local.strftime("%Y-%m-%d")
        d = daily.setdefault(key, {"date": key, "total": 0, "calls": 0})
        d["total"] += t
        d["calls"] += 1

        for k in ("in", "out", "cw", "cr"):
            tot[k] += ev[k]
        if ev.get("sid"):
            sessions.add(ev["sid"])
        m = (ev.get("model") or "").strip()
        if m:
            models[m] = models.get(m, 0) + t

    total = sum(int(e.get("t") or 0) for e in collected["events"])
    series = []
    d0 = collected["since"].date()
    span_days = (now.date() - d0).days + 1
    for i in range(max(1, min(span_days, 400))):
        k = (d0 + timedelta(days=i)).strftime("%Y-%m-%d")
        it = daily.get(k) or {"date": k, "total": 0, "calls": 0}
        series.append(it)

    tzname = now.tzname() or ""
    rid, reg = region_of(tzname, _offset_hours(tz, now))

    return {
        "hourly": hourly,
        "daily": series,
        "totals": {
            "total": total, "in": tot["in"], "out": tot["out"],
            "cw": tot["cw"], "cr": tot["cr"],
            "calls": len(collected["events"]),
            "sessions": len(sessions),
            "days_active": sum(1 for d in series if d["total"]),
        },
        "models": sorted(models.items(), key=lambda kv: -kv[1])[:4],
        "tz": {"name": tzname, "region": rid, "label": reg["label"],
               "offset": _offset_hours(tz, now)},
        "region": reg,
    }


# ---------------- 高峰与作息评估 ----------------
def _ring_sum(vals: list[int], start: int, width: int) -> int:
    return sum(vals[(start + i) % 24] for i in range(width))


def find_peak(hourly: list[dict], width: int = PEAK_WINDOW) -> dict:
    vals = [x["total"] for x in hourly]
    total = sum(vals)
    best, best_i = -1, 0
    for s in range(24):
        v = _ring_sum(vals, s, width)
        if v > best:
            best, best_i = v, s
    # 同分时取更早的起点，结果稳定
    share = (best / total) if total else 0.0
    return {
        "start": best_i, "end": (best_i + width) % 24, "width": width,
        "total": best, "share": round(share, 4),
        "label": f"{best_i:02d}:00–{(best_i + width) % 24:02d}:00",
    }


def _in_span(h: int, span: tuple[int, int]) -> bool:
    a, b = span
    return (a <= h < b) if b > a else (h >= a or h < b)


def judge(hourly: list[dict], region: dict, total: int) -> dict:
    vals = [x["total"] for x in hourly]
    peak = find_peak(hourly)
    if not total:
        return {"peak": peak, "score": None, "verdict": "无数据",
                "work_share": 0, "lunch_share": 0, "sleep_share": 0,
                "flags": [], "note": "还没有可用的用量记录。"}

    def share(span) -> float:
        return sum(v for h, v in enumerate(vals) if _in_span(h, span)) / total

    work = region["work"]
    lunch = region["lunch"]
    sleep = region["sleep"]
    work_share = share(work)
    lunch_share = share(lunch)
    sleep_share = share(sleep)

    # 高峰中心（窗口内 token 的重心）落在哪
    start = peak["start"]
    centered = (start + peak["width"] / 2) % 24
    in_work = any(_in_span(int((start + i) % 24), work) for i in range(peak["width"]))
    in_sleep = any(_in_span(int((start + i) % 24), sleep) for i in range(peak["width"]))
    in_lunch = any(_in_span(int((start + i) % 24), lunch) for i in range(peak["width"]))

    score = 100.0
    flags: list[str] = []
    if in_work:
        flags.append("work_hours")
    if in_sleep:
        score -= 40
        flags.append("late_night")
    elif not in_work:
        flags.append("off_hours")
        # 全天几乎不在工作时段，比"偶尔晚间用"严重得多
        score -= 25 if work_share < 0.15 else 12
    elif work_share >= 0.6:
        score += 3
    if in_lunch:
        score -= 4
        flags.append("lunch_break")
    score -= min(30.0, sleep_share * 120.0)
    if lunch_share > 0.18:
        score -= 4
    score = int(max(0, min(100, round(score))))

    # 高峰期落在本地深夜、但睡眠时段使用量还很高 → 更像另一个时区的白天
    if in_sleep and sleep_share >= 0.25:
        flags.append("timezone_shift")

    if score >= 85:
        verdict = "符合"
    elif score >= 70:
        verdict = "基本符合"
    elif score >= 50:
        verdict = "有偏移"
    else:
        verdict = "明显不符"

    parts = [f"高峰 {peak['label']}，占全天 {peak['share'] * 100:.0f}%；"
             f"工作时段（{work[0]:02d}–{work[1]:02d}）占 {work_share * 100:.0f}%，"
             f"睡眠时段占 {sleep_share * 100:.0f}%。"]
    if "timezone_shift" in flags:
        parts.append("高峰落在本地凌晨，且深夜用量占比偏高，"
                     "形态上更像另一个时区的白天——需确认所在时区或是否跨区办公。")
    elif "late_night" in flags:
        parts.append("高峰部分落在睡眠时段，属于夜间工作形态，与本地作息不完全一致。")
    elif "off_hours" in flags:
        parts.append("高峰在工作时段之外，偏晚间使用；如果确实如此，属于加班型作息。")
    else:
        parts.append("高峰落在工作时段内，与本地作息吻合。")
    if "lunch_break" in flags:
        parts.append("午休时段仍有调用。")

    return {
        "peak": peak, "score": score, "verdict": verdict,
        "work_share": round(work_share, 4),
        "lunch_share": round(lunch_share, 4),
        "sleep_share": round(sleep_share, 4),
        "peak_center": round(centered, 1),
        "flags": flags, "note": "".join(parts),
    }


# ---------------- 对外 ----------------
def report(profile_id: str = "claude", days: int = 30,
           now: datetime | None = None, use_cache: bool = True) -> dict:
    pid = (profile_id or "claude").strip().lower()
    days = max(1, min(int(days or 30), 365))
    key = f"{pid}:{days}"
    if use_cache and now is None:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_TTL:
            return hit[1]

    col = collect(pid, days, now)
    agg = aggregate(col)
    judge_ = judge(agg["hourly"], agg["region"], agg["totals"]["total"])
    prof = col["profile"]

    out = {
        "at": int(time.time()),
        "profile": {"id": prof.id, "display": prof.display,
                    "short": prof.short, "vendor": prof.vendor},
        "range": {"days": days,
                  "from": col["since"].strftime("%Y-%m-%d"),
                  "to": col["now"].strftime("%Y-%m-%d")},
        "available": agg["totals"]["calls"] > 0,
        "sample": {"calls": agg["totals"]["calls"],
                   "days": agg["totals"]["days_active"],
                   "enough": (agg["totals"]["calls"] >= MIN_EVENTS
                              and agg["totals"]["days_active"] >= MIN_DAYS)},
        "sources": col["sources"],
        "source_count": len(col["files"]),
        "format": col["format"],
        "totals": agg["totals"],
        "hourly": agg["hourly"],
        "daily": agg["daily"],
        "models": [{"name": n, "total": t} for n, t in agg["models"]],
        "tz": agg["tz"],
        "rhythm": judge_,
        "window": {"work": agg["region"]["work"],
                   "lunch": agg["region"]["lunch"],
                   "sleep": agg["region"]["sleep"],
                   "label": agg["region"]["label"]},
    }
    if not out["available"]:
        if col["files"]:
            more = ("可切到 90 天查看更早的用量。" if days < 90
                    else "更早的记录不在当前统计窗口内。")
            out["hint"] = (f"找到 {len(col['files'])} 个会话文件，"
                           f"但最近 {days} 天没有 token 记录；" + more)
        else:
            out["hint"] = (f"未在 {prof.config_dir} 下找到会话记录。"
                           "首次使用该客户端并产生对话后即可统计。")
    elif not out["sample"]["enough"]:
        out["hint"] = (f"当前样本为 {agg['totals']['days_active']} 天、"
                       f"{agg['totals']['calls']} 次调用，跨度偏短，"
                       "作息结论只作参考，积累几天后更准。")

    if use_cache and now is None:
        _cache[key] = (time.monotonic(), out)
    return out


def clear_cache() -> None:
    _cache.clear()
