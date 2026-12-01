"""打包 sidecar：PyInstaller onedir + 把 webui 一起塞进去。

用法：
    python scripts/build_sidecar.py            # 完整构建
    python scripts/build_sidecar.py --no-webui # 只打后端（前端走 electron 资源）

产物：dist/sidecar/pyladon-guard.exe + _internal/（必须整目录分发）
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
NAME = "pyladon-guard"

# Windows 上这些包要么用不到，要么会拖进几十 MB
# 只排掉确定用不到的重包；email / http / urllib 是 http.client 的依赖，绝不能排
EXCLUDES = [
    "tkinter", "unittest", "pydoc", "doctest", "test",
    "matplotlib", "numpy", "pandas", "PIL", "IPython",
    "setuptools", "pip", "wheel", "pytest",
]


def run(cmd: list[str]) -> None:
    print("$", " ".join(cmd))
    r = subprocess.run(cmd, cwd=str(ROOT))
    if r.returncode != 0:
        sys.exit(r.returncode)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-webui", action="store_true",
                    help="不打包前端（由 electron 资源提供）")
    ap.add_argument("--clean", action="store_true", help="先清空 build/dist")
    args = ap.parse_args()

    if args.clean:
        for d in (DIST, BUILD):
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--console",
        "--name", NAME,
        "--distpath", str(DIST),
        "--workpath", str(BUILD),
        "--specpath", str(BUILD),
    ]
    for e in EXCLUDES:
        cmd += ["--exclude-module", e]
    if not args.no_webui:
        # 解包到 sys._MEIPASS/webui，app_html() 会优先找这里
        cmd += ["--add-data", f"{ROOT / 'webui'}{';' if sys.platform == 'win32' else ':'}webui"]

    # 产品档案是数据文件，PyInstaller 不会自动带上；路径要与 profiles.py 的
    # Path(__file__).parent / "profiles" 对得上
    sep = ";" if sys.platform == "win32" else ":"
    cmd += ["--add-data",
            f"{ROOT / 'pyladon_guard' / 'profiles'}{sep}pyladon_guard/profiles"]

    # 产品档案是数据文件，PyInstaller 不会自动带上；路径要与 profiles.py 的
    # Path(__file__).parent / "profiles" 对得上
    sep = ";" if sys.platform == "win32" else ":"
    cmd += ["--add-data",
            f"{ROOT / 'pyladon_guard' / 'profiles'}{sep}pyladon_guard/profiles"]
    cmd.append(str(ROOT / "run_sidecar.py"))

    run(cmd)

    out = DIST / NAME
    exe = out / f"{NAME}.exe"
    if not exe.exists():
        print("构建失败：未生成 exe", file=sys.stderr)
        return 1

    # 体检：真起一次进程，3 秒内不崩即算通过
    print("\n冒烟：--selftest")
    r = subprocess.run([str(exe), "--selftest"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace",
                       timeout=90)
    # 控制台编码随系统走，这里只认 ASCII 标记与退出码，避免中文被误判
    ok = r.returncode == 0 and "Pyladon" in (r.stdout or "")
    print("  退出码", r.returncode, "| 判定", "PASS" if ok else "FAIL")
    if not ok:
        print((r.stdout or "")[:800])
        print((r.stderr or "")[:800])

    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"\n产物：{exe}")
    print(f"体积：{size / 1024 / 1024:.1f} MB（目录版，需整体分发）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
