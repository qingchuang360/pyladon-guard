"""地区基线：把「你声明自己在哪个国家」变成可测量的基准。

防封的核心不是「有没有开代理」，而是**声明地区与本机环境事实是否一致**。
一个声称在加州的账号，如果系统时区是 UTC+8、系统语言是中文、活跃时段是
北京时间的工作时间，那它不需要任何技术手段就能被识别出来。

这里给每个地区一组可比的基线：
  · utc      允许的 UTC 偏移（标准时 + 夏令时都列上，避免误判）
  · tz_kw    时区名关键字（英文 IANA 与 Windows 中文名都覆盖）
  · langs    常见系统语言前缀
  · 作息     work / lunch / sleep，用于行为特征评估
  · tip      一句话建议，命中时直接展示

地区是「声明」，不是「检测结果」。用户选美国、本机却是 +8，这是偏差，
不是错误——偏差要报出来，因为平台看到的也是这样。
"""
from __future__ import annotations

from dataclasses import dataclass

AUTO = "auto"


@dataclass(frozen=True)
class Region:
    id: str
    name: str
    short: str
    utc: tuple[float, ...]
    tz_kw: tuple[str, ...]
    langs: tuple[str, ...]
    work: tuple[int, int]
    lunch: tuple[int, int]
    sleep: tuple[int, int]
    tip: str

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "short": self.short,
            "utc": list(self.utc), "langs": list(self.langs),
            "work": list(self.work), "lunch": list(self.lunch),
            "sleep": list(self.sleep), "tip": self.tip,
        }


# 顺序即自动推断的优先级：偏移命中多个地区时取靠前的
REGIONS: tuple[Region, ...] = (
    Region("us", "美国", "US",
           (-10, -9, -8, -7, -6, -5, -4),
           ("eastern", "central", "mountain", "pacific", "alaska", "hawaii",
            "东部", "中部", "山地", "太平洋", "阿拉斯加", "夏威夷"),
           ("en",), (9, 17), (12, 13), (23, 7),
           "美东/美西的时区与语言都要一起改，只改一个是常见破绽"),
    Region("ca", "加拿大", "CA",
           (-8, -7, -6, -5, -4, -3.5),
           ("atlantic", "newfoundland", "saskatchewan", "yukon", "大西洋"),
           ("en", "fr"), (9, 17), (12, 13), (23, 7),
           "魁北克用法语属正常，其余省份默认英语"),
    Region("gb", "英国", "GB",
           (0, 1), ("london", "belfast", "伦敦"),
           ("en",), (9, 17), (12, 13), (23, 7),
           "英国使用 24 小时制与 DD/MM/YYYY，日期格式也是环境特征"),
    Region("de", "德国", "DE",
           (1, 2), ("berlin", "vienna", "zurich", "柏林", "维也纳"),
           ("de",), (8, 17), (12, 13), (23, 7),
           "德国工作日 8 点开始，晚上 17–18 点就基本停用工具"),
    Region("jp", "日本", "JP",
           (9,), ("tokyo", "osaka", "sapporo", "东京", "大阪"),
           ("ja",), (9, 18), (12, 13), (24, 7),
           "日本加班普遍，但凌晨 1–5 点的使用仍然少见"),
    Region("kr", "韩国", "KR",
           (9,), ("seoul", "pyeongchang", "首尔"),
           ("ko",), (9, 18), (12, 13), (24, 7),
           "韩国夜间活跃度高，但工作日白天占比仍然最大"),
    Region("sg", "新加坡", "SG",
           (8,), ("singapore", "新加坡"),
           ("en", "zh", "ms", "ta"), (9, 18), (12, 14), (23, 7),
           "新加坡英语为主、中文常见，UTC+8 与香港、台湾相同，需靠语言区分"),
    Region("hk", "中国香港", "HK",
           (8,), ("hong kong", "香港"),
           ("zh", "en"), (9, 18), (13, 14), (24, 7),
           "香港午休偏晚（13–14），系统语言多为繁体中文"),
    Region("tw", "中国台湾", "TW",
           (8,), ("taipei", "台北"),
           ("zh",), (9, 18), (12, 13), (24, 7),
           "台湾使用繁体中文与民国纪年并存，日期显示方式要一致"),
    Region("au", "澳大利亚", "AU",
           (8, 9.5, 10, 11), ("sydney", "melbourne", "brisbane", "perth",
                              "adelaide", "悉尼", "墨尔本"),
           ("en",), (9, 17), (12, 13), (22, 6),
           "澳洲时区跨度大（+8 到 +11），确认具体城市再对齐"),
    Region("cn", "中国大陆", "CN",
           (8,), ("china", "shanghai", "chongqing", "urumqi", "beijing",
                  "中国", "上海", "北京"),
           ("zh",), (9, 18), (12, 14), (23, 7),
           "若目标不是国内，声明地区应与代理出口、时区、语言三者一致"),
)

BY_ID = {r.id: r for r in REGIONS}

# 自动推断的优先级：偏移相同的情况下先命中谁
_PRIORITY = ("cn", "hk", "tw", "sg", "jp", "kr", "us", "ca", "gb", "de", "au")

# 每个地区的代表时区（用来把行为时间换算到"当地几点"）
# 美国/加拿大取东部，澳洲取悉尼，其余取首都所在时区
_PRIMARY = {"us": -5, "ca": -5, "gb": 0, "de": 1, "jp": 9, "kr": 9,
            "sg": 8, "hk": 8, "tw": 8, "au": 10, "cn": 8}


def primary_offset(r: Region) -> float:
    return _PRIMARY.get(r.id, r.utc[0])


def get(region_id: str) -> Region | None:
    return BY_ID.get((region_id or "").strip().lower())


def infer(utc_offset: float, tz_name: str = "") -> Region:
    """按本机时区推断地区；推断不出来时返回中国大陆（最常见的使用场景）。"""
    low = (tz_name or "").lower()
    for r in REGIONS:
        if r.tz_kw and any(k in low for k in r.tz_kw):
            return r
    # 偏移相同（+8 有大陆/香港/台湾/新加坡）时按常见度取，而不是声明顺序
    for rid in _PRIORITY:
        r = BY_ID[rid]
        if any(abs(utc_offset - u) < 0.01 for u in r.utc):
            return r
    return BY_ID["cn"]


def resolve(region_id: str, utc_offset: float, tz_name: str = "") -> tuple[Region, str]:
    """返回 (地区, 来源)。来源为 "user" 或 "auto"，界面上要区分，
    因为「按本机推断」本身不能证明一致性。"""
    if region_id and region_id != AUTO:
        r = get(region_id)
        if r:
            return r, "user"
    return infer(utc_offset, tz_name), "auto"


def tz_match(region: Region, utc_offset: float) -> bool:
    return any(abs(utc_offset - u) < 0.01 for u in region.utc)


def lang_match(region: Region, locale: str) -> bool:
    """locale 形如 zh-CN / en_US / English_United States。"""
    s = (locale or "").lower()
    if not s:
        return False
    head = s.split("-")[0].split("_")[0]
    return any(head == lang or s.startswith(lang) for lang in region.langs)


def options() -> list[dict]:
    return [{"id": AUTO, "name": "自动（按本机时区）", "short": "AUTO"}] + \
           [{"id": r.id, "name": r.name, "short": r.short, "utc": list(r.utc)}
            for r in REGIONS]
