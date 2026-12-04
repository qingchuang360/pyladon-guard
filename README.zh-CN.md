# Pyladon Guard

[English](README.md) · **简体中文** · [Français](README.fr.md) · [Español](README.es.md)

<p align="center">
  <img src="brand/out/banner.png" alt="Pyladon Guard · 本地 AI 环境守卫" width="860">
</p>

本地 AI 环境守卫。一个免费客户端，同时保护 **Claude Code**、**Codex**、**Gemini CLI**
三端的本机环境：网卡级监测全部进程的连接、21 项只读环境自检，以及 token 用量与作息一致性。

Pyladon 在**网卡层**看本机所有进程的全部对外连接，逐条给出 放行 / 警告 / 拦截 三种结论。
为什么不是 API 地址层：Claude Code 不止调 API——它开浏览器、跑 python 脚本、拉 git，
只盯 `ANTHROPIC_BASE_URL` 会漏掉这大半流量。

## 产品线

| 产品 | 状态 | 说明 |
|---|---|---|
| **Pyladon Guard** | 本仓库 · 免费 | 监测与防护，支持 Claude Code / Codex / Gemini |
| Pyladon Airlock | 内测 · 付费 | 独立虚拟机隔离，会话结束即销毁 |
| pyladon-portal | 官网 | pyladon.com 静态站，与本仓库无代码依赖 |

三端共用同一套采集与判定内核；客户端差异只收敛在 `pyladon_guard/profiles/*.json` 里。
改名之前，本仓库曾按「Pyladon For Claude / For Codex / For Gemini」分三款发布，
现已合并为一款。

## 下载

Windows 10 / 11（x64），便携版**桌面客户端**，约 86 MB，双击即用：

- [最新版本](https://github.com/qingchuang360/pyladon-guard/releases/latest)
- 下载 `Pyladon-Guard-<版本>-win-x64.exe`，双击运行
- 界面从本地文件加载、数据走 stdio，**不占端口、不打开浏览器**
- 检测用普通用户即可；要自动断开连接，需以管理员运行
- 关窗后留在托盘，右键托盘退出

不需要安装程序，不注册服务，不开机自启；删掉文件夹就是卸载。

## 启动

双击 `pyladon-guard\启动.bat`，起的是**桌面客户端**（Electron 壳）：界面从本地文件加载，
数据走 stdio，不监听任何端口，也不会打开浏览器。

```
[*] 客户端模式：界面走本地文件 + stdio，不占端口、不打开浏览器
[*] 启动中…
```

客户端直接运行源码（`python -m pyladon_guard --rpc`），改完立刻生效，
不需要每次重新打包——这也是它比「先打包再跑 exe」快的地方。

### 三种方式

| 你要做的事 | 用什么 | 说明 |
|---|---|---|
| 日常使用 | `启动.bat` | 客户端形态：托盘常驻，关窗不退出，走 IPC 不占端口 |
| 调试界面 | `cd desktop && npm start` | 与上者相同，只是能看 Electron 的日志 |
| 调试后端 | `python -m pyladon_guard --serve` | **会打开浏览器**，只有这一种模式用端口；面板不是网关 |

最后一种是开发调试用的，不是产品形态。看到浏览器被打开，说明起的是它，
而不是客户端。

### 发布打包

```
python scripts/build_sidecar.py     # 生成 dist/pyladon-guard（onedir）
cd desktop && npm run dist:win      # 打成安装包/便携版，内含 sidecar 与 webui
```

### 版本怎么认

```
0.5.0 · 源码 295e176 · 2026-11-27 00:11      ← 源码
0.5.0 · 打包版 2026-11-27 00:12（2239k）    ← 冻结快照
```

源码版有 7 位哈希，打包版只有时间。界面上左下角也显示同样的标识。

### 不需要改任何环境变量

这是与旧版本最大的区别：**不要**把 `ANTHROPIC_BASE_URL` 或 `HTTPS_PROXY` 指向 Pyladon。
9939 只是控制面板，不代理流量——指着它反而会让 Claude Code 的请求被拒绝
（返回 `pyladon_not_a_proxy`）。

监测发生在网卡层，改不改环境变量都一样覆盖。

## 零、两条边界

**① 只阻断请求，绝不挂起、绝不终止 Claude Code 进程。**

| 允许 | 禁止 |
|---|---|
| 网关拒绝转发（403） | `TerminateProcess` / `taskkill` |
| 掐断已建立的 CONNECT 隧道 | `NtSuspendProcess` / `psutil.Process.suspend()` |
| 枚举连接、读进程名（只读） | `psutil.Process.kill()` / `.terminate()` |

由 `tests/test_policy.py` 静态扫描守住。

**② 所有开关都在客户端设置里，启动参数不带配置。**

命令行只有"命令"：`--serve` / `--selftest` / `--simulate` / `--status` / `--release`。
没有任何 `--interval` / `--no-notify` / `--kill-bypass`。

## 一、设置：唯一事实来源

```
%APPDATA%/pyladon/settings.json
```

| 字段 | 默认 | 范围 / 取值 | 需重启 | 说明 |
|---|---|---|---|---|
| `interval` | 3.0 | 1–60 秒 | 否 | 主循环间隔 |
| `recheck_interval` | 5.0 | 1–60 秒 | 否 | 已放行 CONNECT 隧道的复核间隔 |
| `needles` | `["claude"]` | 1–8 项 | 否 | 进程名 / 命令行关键字 |
| `all_procs` | false | bool | 否 | 监控全部进程 |
| `alert_bypass` | **true** | bool | 否 | 绕过网关的连接是否提醒 |
| `kill_bypass` | false | bool | 否 | 兜底：断开绕过网关的连接 |
| `notify` | true | bool | 否 | 是否弹通知 |
| `log_enabled` | true | bool | 否 | 是否写日志 |
| `log_allow` | true | bool | 否 | 是否记录"放行"（量大，可关） |
| `log_max_mb` | 20 | 1–500 | 否 | 单文件上限，超出轮转，保留 3 份 |
| `log_path` | `""` | 路径 | 否 | 空 = `<app_dir>/logs/journal.jsonl` |
| `port` | 0 | 0–65535 | **是** | 0 = 随机 |
| `upstream` | `https://api.anthropic.com` | http(s) | **是** | 上游地址 |
| `state_dir` | `…/pyladon/guard` | 路径 | **是** | 冻结状态目录 |

写入是**原子**的（临时文件 + `os.replace`），越界值**钳制**而非报错
（`interval: 999` → 60），未知字段与非法值**整批拒绝**，不会半生效。

### 客户端怎么改

走本地控制面（同一个端口，路径前缀 `/_pyladon/`）：

```
GET  /_pyladon/settings          读设置（含 bounds / restart_fields）
PUT  /_pyladon/settings          改设置，立即生效
GET  /_pyladon/status            运行状态 + 冻结主体
POST /_pyladon/release           解除冻结 {"key":"pid:1234"}
```

写入必须带头 `x-pyladon-token: <启动时生成的令牌>`，否则 401。
读设置不需要令牌。

```json
// PUT /_pyladon/settings  {"alert_bypass": false, "interval": 9}
{"ok": true, "changed": ["alert_bypass","interval"],
 "restart_required": [], "settings": { ... }}
```

改 `port` / `upstream` / `state_dir` 会返回 `restart_required` 提示重启。

## 二、两个入口

### 2.1 HTTP 网关（`ANTHROPIC_BASE_URL`）

```
Claude Code ──HTTP──▶ 127.0.0.1:<port> ──▶ api.anthropic.com
                          ├─ 每个请求调 guard.decide()
                          ├─ 放行 → 转发（8KB 分块，SSE 不缓冲）
                          └─ 冻结 → 403 + 结构化错误体，不转发
```

### 2.2 CONNECT 隧道（`HTTPS_PROXY`）

```
Claude Code ──CONNECT host:443──▶ 网关 ──TCP──▶ host:443
                                    ├─ 建隧道前查一次
                                    └─ 存续期间每 recheck_interval 复核，命中即掐断
```

隧道里是加密流量，看不到具体路径，粒度是「会话 + 周期」；要严格到请求级用 2.1。

**403 的形态**：

```json
{"type":"error","error":{
  "type":"pyladon_blocked",
  "message":"Pyladon 已阻断本次请求：claude.exe 因「代理泄露」被冻结，剩余 2h10m…"
}}
```

## 三、状态机

```
NORMAL ──第 1 次泄露──▶ WATCH ──窗口内累计 N 次──▶ TRIPPED（冻结至当日 23:59:59）
   ▲                                                  │
   │                                          到期且本轮无泄露
   └────────── 半开窗口内仍干净 ── HALF_OPEN ◀────────┘
                                     │
                                  又泄露 → 重新 TRIPPED
```

`TRIPPED` 期间每一次请求都被拒。冻结写盘，重启不解冻。状态机带 `RLock`
（网关线程每请求读、检测线程写）。

## 四、三类泄露

| 类型 | 判据 | 阈值 | 处理 |
|---|---|---|---|
| **代理泄露** `proxy_leak` | 公网连接未经过代理/TUN | 15s / 5 次 | **只告警**（网关看不见，拦不住） |
| **DNS 泄露** `dns_leak` | TUN 生效但 DNS 仍在物理网卡 | 60s / 3 次 | 冻结 → 全部请求被拒 |
| **IP 泄露** `ip_leak` | 公网回显 IP 在模式未变时漂移 | 300s / 3 次 | 冻结 → 全部请求被拒 |

绕过网关的连接带 `alert_only=True`，默认**不升级**；只有开了 `kill_bypass` 才计入。
只有 `high` / `critical` 升级，`warn` 只提示（否则「物理网卡残留 DNS」会把正常环境判成故障）。

## 五、做法对比

| 方案 | 结论 |
|---|---|
| 定时扫连接 + 逐个 RST | ✗ 轮询空窗、重试风暴；已废弃为主路径 |
| 防火墙按程序 block | ✗ Claude Code 跑在 `node.exe`，会误杀所有 Node |
| 挂起 / 终止进程 | ✗ 产品禁止 |
| **网关逐请求判定** | ✓ 零空窗、可解释、不碰进程 |
| **CONNECT + 周期复核** | ✓ 覆盖 `HTTPS_PROXY`，粒度退化为会话级 |

## 六、用法

```bash
pip install psutil

python -m pyladon_guard --serve          # 监测 + 面板
python -m pyladon_guard --selftest       # 体检（含当前设置）
python -m pyladon_guard --simulate       # 判定逻辑（7 例）
python -m pyladon_guard --status
python -m pyladon_guard --release pid:1234
python -m pyladon_guard --logs 50        # 看最近 50 条日志
python -m unittest discover -s tests -v  # 88 个单测
```

调试用环境变量（不是启动参数）：`PYLADON_CONFIG` 指设置文件、`PYLADON_NO_NOTIFY=1` 静音。

## 七、上线前必做的一次验证

**订阅模式下 `ANTHROPIC_BASE_URL` 是否被接受，是整个方案唯一未被证实的假设。**

```bash
python scripts/verify_base_url.py                 # [1] 环境 + [2] 透传
python scripts/verify_base_url.py --live --yes    # [3] 真机（一次极小调用）
```

判定标准：**`requests == 0` 就说明 CLI 没走 BASE_URL，方案不成立**。

## 八、关键局限

1. **只有经过网关的流量才会被拦。** 产品化时必须由壳自动注入
   `ANTHROPIC_BASE_URL` / `HTTPS_PROXY`，而不是让用户手配。
2. **CONNECT 隧道内只能按会话 + 周期复核。**
3. **订阅兼容性待第七节验证。**
4. **仅 IPv4**（兜底 `SetTcpEntry` 不覆盖 IPv6）。
5. **PAC 模式无法静态验证**，只提醒。

## 九、与 Electron 壳集成

- 壳启动 sidecar 后，从 banner 或环境变量拿到 `port` 与 `control_token`
- 设置页直接 `GET/PUT /_pyladon/settings`，不需要额外 IPC
- 「解除阻断」按钮 → `POST /_pyladon/release`
- 状态机不自动恢复：用户必须知道"刚才被拦过"

## 十、日志

一份 JSONL，三种记录，UI 按 `kind` 分开渲染即可。

| kind | 对应界面 | 关键字段 |
|---|---|---|
| `gateway` | **放行日志 / 拦截日志** | `action`(allow/block) `method` `host` `path` `status` `bytes_in/out` `duration_ms` `detector` `subject` `reason` |
| `event` | 事件时间线 | `event`（mode_on / trip / findings / release…） |
| `process` | **进程明细** | `count` + `items[]`（pid / name / exe / cmdline / conns / public_conns / state） |

**拦截日志**是 `action=block` 的那批，`reason` 里带冻结主体与剩余时间；
**日志明细**即上表全部字段——列表显示摘要，点开看全量；
**进程明细**另有实时接口 `GET /_pyladon/processes`，不必等落盘。

```
GET    /_pyladon/logs?kind=gateway&action=block&limit=100&since=<ms>
DELETE /_pyladon/logs          # 清空（需令牌）
GET    /_pyladon/processes
```

两个实现细节：

- 内存 ring（4000 条）负责快查，磁盘负责持久。`--logs` 走 `disk_fallback`，
  新进程也能读到历史；控制面接口只读 ring（进程在跑，ring 就是热的）。
- `log_allow` 关掉后只记拦截，不影响检测与阻断。

## 十一、平台层

所有 OS 调用收敛在 `platform/`，业务代码一行平台判断都没有：

```
platform/
├── base.py     Platform 接口 + ProxyState + parse_proxy_server
├── windows.py  注册表 / DNS 查询 / SetTcpEntry / WinRT toast
├── macos.py    scutil 解析 / osascript（断连接明确返回"不支持"）
└── null.py     Linux 等：环境变量读代理，其余降级
```

macOS 的解析写成纯函数（`parse_scutil_proxy` / `parse_scutil_dns`），
用固定样本在 Windows 上跑测试，因此那部分不依赖真机验证。

新增平台只需实现接口，`netmode` / `sysprobe` / `blocker` / `notify` 全部不动。

## 十二、客户端

启动 `--serve` 后控制台会打印一个带令牌的地址，浏览器打开即是完整客户端：

```
客户端界面：
  http://127.0.0.1:<port>/_pyladon/app?t=<token>
```

令牌只在开页那一次出现在 URL 里，页面立即把它挪进 `sessionStorage` 并用
`history.replaceState` 抹掉。**页面 HTML 本身不含令牌**，所以别的本地程序
拿不到页面也拿不到写权限。

| 页面 | 内容 |
|---|---|
| 概览 | 模式/出口/强制状态、四个 KPI、最近事件 |
| 设置 | 按 §15.4 渲染，滑块范围取自接口返回的 `bounds`，改动即时生效 |
| 日志 | 放行 / 拦截 / 全部明细三个 tab，可暂停、可清空 |
| 进程明细 | pid / 路径 / 连接数 / 公网连接 / 状态 |
| 冻结管理 | 列出 TRIPPED 主体，倒计时与解除按钮 |

UI 是**单文件、零构建**（`webui/index.html`），Electron 里加载同一份，不需要打包前端。

### 桌面壳

`desktop/` 是 Electron 壳，只做四件事：拉起 sidecar、开窗口、托盘、开机自启。
业务规则一条都不许写进壳里。

- 单实例锁 + 关窗收进托盘（托盘右键才有「退出」）
- 通过 stdout 握手行 `PYLADON_READY {port, token, app}` 拿连接信息
- sidecar 异常退出时托盘变灰并提示，不阻止用户重开

Windows 源码已就绪；`npm i && npm start` 即可跑壳。**壳未在本机实际启动验证**
（本环境无 Electron），Python 侧与 UI 均已实测。

## 十三、当前边界

| 项 | 状态 |
|---|---|
| 检测 / 状态机 / 网关 / CONNECT / 日志 / 设置 / UI | Windows 已实现并验证 |
| Electron 壳（托盘 / 自启 / 单实例） | 源码就绪，未运行验证 |
| PyInstaller 打包 | 脚本未写，`build` 配置已留位 |
| macOS | 平台层接口与解析已就绪，`kill_connection` 不支持 |

## 十四、界面规范

客户端按 **Octop Design System v3** 做，与设计文档、探针客户端同一套 token：

| 项 | 取值 |
|---|---|
| 侧栏 | 240px，分组标题（监测 / 配置 / 管理），选中态=浅品牌底+品牌色文字 |
| 卡片 | 圆角 12，边框 `#e5e7eb`，内边距 18/20 |
| 控件 | 高度 32，圆角 8；输入聚焦 3px 品牌光晕 |
| 表格 | 表头 11px/600、浅灰底；表体 12.5px；`table-layout:fixed` + `colgroup` 控列宽 |
| 数字 | 等宽字体 + `tabular-nums`，KPI 26px |
| 状态 | 绿/橙/红三档语义标签，状态胶囊带呼吸点 |
| 主题 | 浅色为主（`data-theme="light"`），token 已为深色留位 |

界面截图见项目官网 pyladon.com，或本地 `docs/screenshots/`（该目录不随仓库分发）。

## 十五、打包

```bash
python scripts/build_sidecar.py            # onedir，约 24MB，zip 后 9MB
python scripts/ensure_built.py             # 仅当源码比 exe 新时才打包
```

产物 `dist/pyladon-guard/`，用 `--add-data` 把 `webui/` 塞进 `_MEIPASS`，
`Gateway.app_html()` 会按 PyInstaller → exe 同级 → 源码目录的顺序找页面。

实测：打包后启动、握手、`/_pyladon/app` 返回 200（37.9KB 页面）全部通过。

## 十六、桌面壳

```bash
cd desktop && npm install
npm start                                   # 正常启动（托盘常驻）
PYLADON_SMOKE=1 npx electron .              # 冒烟：加载完页面自动退出
```

冒烟输出（本机实测）：

```
SMOKE_OK {"port":18080,"title":"AI 安全沙箱 · Pyladon","domNodes":8,"sidecarAlive":true}
```

`domNodes` 是 `.view.on / .kpi / .tbl` 的命中数——它证明渲染进程真的拿到了页面，
而不是白屏。这一步比"窗口弹出来了"可靠。

## 十七、控制面板不是网关

早期实现里 9939 是转发网关，现在它只是面板。差别必须讲清楚，否则用户会误以为
"把流量指过来就能被管住"：

| | 旧（转发网关） | 现在（控制面板） |
|---|---|---|
| 收请求 | 转发到上游 | **拒绝**，返回 `pyladon_not_a_proxy` |
| CONNECT | 建隧道 | **405 Not a Proxy** |
| 覆盖范围 | 只有走它的流量 | 网卡层，全部进程 |
| 需要改环境变量 | 是 | **否** |

面板只做三件事：托管界面、读写设置、查询状态。

## 十八、环境自检

代理防护只回答「这条连接走没走代理」。环境自检回答另一个问题：
**这台机器本身是不是被改过**——这决定了风险是偶发还是长期的。

页面沿用初版《ClaudeCode 环境风险自检报告》的骨架：**七层分类 + 权重打分 + 风险等级 + 处置优先级**，
换成 Pyladon 的样式，并接上真实检测数据。

### 评分

```
分数 = Σ(权重 × 系数) / Σ(已测权重) × 100     系数：风险 1.0 / 注意 0.55 / 正常 0
```

| 分数 | 等级 |
|---|---|
| 0–19 | 低风险 |
| 20–44 | 中等风险 |
| 45–69 | 高风险 |
| 70+ | 极高风险 |

**未测项不计入分母**——"没测"不等于"没问题"，也不能当成没问题来拉低分数。

### 21 个本机实测项，按问题域分组

分组不再用风险层编号（会和隔离层级撞名），改成 5 个问题域：

| 问题域 | 检查项（权重） | 项数 |
|---|---|---|
| 出口与解析 | 系统代理 8 / DNS 归属 7 / hosts 6 / 公网 IPv6 5 / 代理环境变量 4 | 5 |
| 身份与硬件 | 名称与路径中的个人信息 4 / 硬件标识暴露面 4 / 自动化特征 4 / 硬件资源 1 / 分辨率 1 | 5 |
| 区域与时间 | 地区与声明一致性 9 / 时区自洽 6 / 系统时钟 6 / 语言与 locale 4 | 4 |
| 客户端与配置 | 环境变量 10 / 客户端配置 9 / 配置目录隔离 6 / CLI 版本 2 / 全局 Git 身份 2 | 5 |
| 运行条件 | 运行权限 3 / 代理客户端 2 | 2 |

**性质标签**区分三类，避免「读到 = 安全」的误读：

| 性质 | 含义 | 例子 |
|---|---|---|
| 风险 | 可能暴露或自相矛盾 | 代理未开、hosts 劫持、配置目录未隔离 |
| 现状 | 只记录「能被看到什么」 | 硬件标识、MAC、分辨率、CLI 版本 |
| 能力 | 能不能做 | 是否管理员 |

「现状」类在正常时显示灰色「记录」，不显示绿色「正常」。

**隔离覆盖**：顶部按 L0–L3 汇总「待处理 / 总项数」，点任一格可筛选整页，
直接看「哪些只能上 VM」。

L0 / L4 / L5 / L6 共 11 项本机无法客观判定，作为**自评项**列出但不计分。

### 地区基线：先声明，再比对

自检和行为统计都需要一个基准：**这台机器应该像哪个国家的普通用户**。
在设置里选「目标地区」，或留「自动」按本机时区推断。

| 维度 | 比对方式 | 不符合时 |
|---|---|---|
| 时区偏移 | 本机 UTC 偏移是否落在该地区范围内（美国有 7 个时区，都算） | 注意 |
| 系统语言 | locale 主语言是否属于该地区常用语言 | 注意 |
| 两者同时偏离 | 时区与语言都不符 | **风险** |

这一步的理由很直接：平台判断账号异常，不看你说自己在哪，看的是环境事实。
一个声称在加州、时区却是 UTC+8、系统语言是中文的账号，不需要任何技术手段就能被识别。

「自动」推断只按本机时区猜，**它不能证明一致性**——所以界面上会明确标注来源是
「手动设定」还是「按本机推断」，不会把推断结果当成你声明过的事实。

### 24 小时自动预警

`selfcheck_enabled`（默认开）+ `selfcheck_interval_h`（默认 24）。

- 启动即跑一次，之后每 N 小时一次
- **只对新出现的风险项弹通知**，同一项冷却 6 小时
- 面板「环境自检」页可立即重跑，显示上次 / 下次时间

接口：`GET /_pyladon/selfcheck`、`POST /_pyladon/selfcheck/run`。

## 十九、产品档案（一款产品 = 一个 JSON）

内核（采集 / 判定 / 执行）不认产品名。产品差异全部收敛在
`pyladon_guard/profiles/*.json`：

| 字段 | 作用 |
|---|---|
| `display` / `short` / `tagline` | 标题栏、启动横幅、界面文案 |
| `config_dir` / `config_files` | 客户端配置位置（`~/.claude`、`~/.codex`…） |
| `env_keys` | 判断"端点被改到第三方"的环境变量（`ANTHROPIC_BASE_URL`…） |
| `official_hosts` | 官方端点，用于识别中转 |
| `hosts_patterns` | hosts 劫持的关键字 |
| `process_needles` | 进程识别关键字 |
| `labels` | 检查项名称（`Claude 配置` / `Codex 配置`） |
| `usage` | 行为统计的数据源：`sources` 通配符 + `format` 解析器名 |

切换产品只改一个设置项：

```json
{ "profile": "codex" }
```

已内置 `claude` / `codex` / `gemini` 三份。新加一款产品只需加 JSON，
`tests/test_profiles.py` 会守住"代码里不许再写死产品名"这条线。

## 二十、实时监测仪表盘

```
状态带（总开关 + 自动断开 + 本窗放行/拦截）
指标卡 ×4（可点：放行/警告/拦截→对应日志，冻结→冻结进程）
连接趋势（堆叠柱：绿放行 / 橙警告 / 红拦截，可切 15 分钟 / 1 小时 / 6 小时）
三态占比（环形，中心为总数）
活跃进程（横向条形榜）
出口与代理 + 最近连接
```

数据来自 `GET /_pyladon/stats?minutes=60&buckets=30`：只读日志尾部 2MB 分桶，
服务端 8 秒缓存。**KPI 与图表用同一份窗口统计**，不会出现"187 vs 1138"两个数字打架。

图表是手写 SVG，不引任何 CDN——离线、随主题变量变色、无构建步骤。

## 二十一、行为特征（token 用量与作息）

第三个页签，回答的是"这台机器在什么时间、以多大强度在用 AI"，
以及"这个作息和所在时区对得上吗"。

### 数据来源（三端统一）

| 产品 | 位置 | 取哪个字段 |
|---|---|---|
| Claude | `~/.claude/projects/**/*.jsonl` | `message.usage`（input / output / cache_creation / cache_read） |
| Codex | `~/.codex/sessions/**/*.jsonl`、`archived_sessions` | `payload.info.last_token_usage` |
| Gemini | `~/.gemini/tmp/**/chats/*.json` | `messages[].tokens`（结构随版本变，递归查找带 `tokens` 的对象） |

路径写在 `profiles/*.json` 的 `usage.sources` 里，解析器按 `usage.format` 选。
**只读本地文件，不联网、不上报**；文件最后修改早于统计窗口的直接跳过，
不逐行扫全部历史。

### 口径（这是最容易做错的地方）

| 产品 | 总量算法 | 原因 |
|---|---|---|
| Claude | `input + output + cache_write + cache_read` | Anthropic 的 `input_tokens` **不含**缓存段 |
| Codex | `input + output + cache_write` | OpenAI 的 `input_tokens` **已包含** cached，再加会虚高一倍 |
| Gemini | `tokens.total`，缺失时 `input + output + cached` | 有 total 就以它为准 |

### 聚合与判定

1. **使用时段**：按**目标地区的当地时间**分 24 桶。声明美国时，本机 UTC+8 的 14:00
   会落到美东 01:00——这不是显示口径问题，而是平台看到的形态
2. **高峰时段**：24 小时**环形**取 3 小时窗口，和最大者为高峰（23–02 也能是一个窗口）
3. **作息评估**：拿高峰与三个窗口比对
   - 基准来自设置里的「目标地区」（11 个地区，各含工作、午休、睡眠三段）；
     留「自动」则按本机时区推断
   - 评分 100 起：高峰落睡眠段 −40；高峰在工作段外且工作段占比 <15% −25；
     其他工作段外 −12；睡眠段用量按比例最多 −30；午休仍有调用 −4
   - 结论：≥85 符合 / ≥70 基本符合 / ≥50 有偏移 / <50 明显不符
   - `timezone_shift`：高峰在本地凌晨且睡眠段占比 ≥25% 时置位——
     形态上更像另一个时区的白天，提示核对时区而不是直接判"熬夜"

### 接口

```
GET /_pyladon/behavior?profile=claude&days=30
```

返回 `totals` / `hourly[24]` / `daily[]` / `peak` / `rhythm` / `sources` / `tz` / `region`。
结果缓存 60 秒；`profile` 可传 `claude` / `codex` / `gemini`，与界面上的
产品切换一致（切产品不会改监测主体，只换统计源）。

### 局限

- 样本少于 3 天或 10 次调用时只给"仅供参考"，不下强结论
- 一条长会话可能把某个小时顶成高峰，图表里会标出窗口内调用次数供判断
- Gemini CLI 的会话文件结构变动较频繁，解析不到时按空态处理并说明路径
