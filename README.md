# Pyladon Guard

**English** · [简体中文](README.zh-CN.md) · [Français](README.fr.md) · [Español](README.es.md)

A local guard for AI coding environments. One free client protects **Claude Code**,
**Codex** and **Gemini CLI** on the same machine: NIC-level monitoring of every
process connection, 20 read-only environment checks, and token-usage rhythm analysis.

Pyladon inspects all outbound connections at the **network interface layer** and labels
each one `allow` / `warn` / `block`. Why not at the API-address layer: Claude Code does
more than call an API — it opens browsers, runs Python scripts, pulls from git. Watching
only `ANTHROPIC_BASE_URL` misses most of the traffic.

## Products

| Product | Status | Notes |
|---|---|---|
| **Pyladon Guard** | This repository · free | Monitoring and protection, supports Claude Code / Codex / Gemini |
| Pyladon Airlock | Private beta · paid | Per-session VM isolation, destroyed on exit |
| pyladon-portal | Website | Static site for pyladon.com, no code dependency |

All three clients share one collection and decision engine; per-client differences live
only in `pyladon_guard/profiles/*.json`. This repository was previously published as three
separate builds (`For Claude` / `For Codex` / `For Gemini`) and is now shipped as one.

## What it does

| Capability | Detail |
|---|---|
| NIC-level monitoring | Reads the system connection table, TCP + UDP, every process. No process-name allowlist |
| Three verdicts | `allow` / `warn` / `block`. An allow always carries a reason: loopback, LAN, local proxy, TUN takeover, or proxy off |
| Environment self-check | 20 read-only checks in five groups, each tagged with the isolation layer that would remove it (L0–L3) |
| Behaviour analytics | Token usage by local hour, 3-hour peak window, consistency with the regional daily rhythm |
| Process freeze | Freezes the matching subject on high-severity rules; one click to release |

## Install

Windows 10 / 11 (x64), portable zip of about 24 MB. Extract and run — no installer,
no service, no autostart. Delete the folder to uninstall.

1. Download the latest `pyladon-guard.exe` from [Releases](https://github.com/qingchuang360/pyladon-guard/releases)
2. Run it. The first launch performs one environment self-check (about 6 seconds)
3. Detection works as a normal user; **dropping** connections requires running as
   administrator

From source:

```bash
python -m pyladon_guard --serve      # panel + monitoring
python -m pyladon_guard --selftest   # egress probe
python -m pyladon_guard --simulate   # verdict logic self-test
```

## How it works

```
1. Collect   read the system connection table once per second
2. Decide    compare each connection against the current proxy / TUN state
3. Act       write a log entry, raise a notification, or drop the connection
```

Nothing is proxied, forwarded or tunnelled. Pyladon does not touch
`ANTHROPIC_BASE_URL`, `HTTPS_PROXY`, hosts files or routing tables.

## Verdicts

- **Allow** — loopback, private address, went through the local proxy, taken over by TUN,
  or no proxy is active at all. The reason is recorded with the entry.
- **Warn** — a proxy is on but this connection goes straight to the public internet.
  UDP is explicitly downgraded to a warning because it cannot be dropped.
- **Block** — matched a high-severity rule and automatic disconnect is enabled. Without
  administrator rights it degrades to a log entry, and the UI says so.

## Privacy

Everything runs locally. There is no account, no telemetry endpoint, no upload path.
The client reads the connection table, local configuration files and local session
records; it writes only its own log under `%APPDATA%\pyladon`.

## Scope and limits

- Does not decrypt TLS. Only connection metadata (five-tuple and timing) is inspected.
- Does not modify your configuration: no `settings.json`, no hosts entries, no proxy settings.
- Windows only for now. The platform layer is isolated but macOS/Linux are not implemented.
- Freezing is best-effort: without administrator rights the process is only observed.

## Documentation

The full technical notes — architecture, state machine, leak classification, the 20 check
definitions, the isolation model and the packaging details — are currently written in
Chinese: [README.zh-CN.md](README.zh-CN.md).

## Third-party notices

`webui/octop-theme/` contains stylesheets from the Octop design system, included so the
desktop UI keeps the same visual language. Their redistribution terms have not been
verified. Before a commercial release, either obtain permission or replace them with an
equivalent in-house stylesheet — the CSS custom properties in the client do not depend on
those files existing.

## License

Source available for review and personal use. Commercial redistribution requires
permission. The Pyladon name and logo are trademarks of the project owner.
