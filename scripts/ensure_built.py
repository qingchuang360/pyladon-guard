"""打包 dist 里的 exe。

两种用法：
    python scripts/ensure_built.py           # 只在源码比 exe 新时才重打
    python scripts/ensure_built.py --force   # 每次都重打（启动脚本用这个）

失败不阻断启动——打包坏了大不了继续跑源码。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist" / "pyladon-guard" / "pyladon-guard.exe"
BUILD = ROOT / "scripts" / "build_sidecar.py"


def newest_source() -> tuple[float, str]:
    """源码里最新的改动时间。"""
    best, where = 0.0, ""
    targets = list((ROOT / "pyladon_guard").glob("*.py"))
    targets += list((ROOT / "webui").glob("*.html"))
    targets.append(ROOT / "run_sidecar.py")
    for p in targets:
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if m > best:
            best, where = m, p.name
    return best, where


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true",
                    help="无条件重新打包（启动脚本默认行为）")
    args = ap.parse_args()

    if args.force:
        print("  [*] 每次启动都重新打包，约需 1~2 分钟")
        print("      想跳过可设 PYLADON_SKIP_BUILD=1")
    elif not EXE.exists():
        print("  [*] 还没有打包产物，先构建一次 ...")
    else:
        src_t, why = newest_source()
        stale = src_t > EXE.stat().st_mtime + 1
        if not stale:
            print(f"  [=] 打包产物已是最新（{time.strftime('%m-%d %H:%M', time.localtime(EXE.stat().st_mtime))}）")
            return 0
        print(f"  [!] dist 里的 exe 比源码旧（{why} 有改动），自动重新打包")
        print("      约需 1~2 分钟。想跳过可设 PYLADON_SKIP_BUILD=1")

    t0 = time.time()
    r = subprocess.run([sys.executable, str(BUILD)], cwd=str(ROOT))
    dt = time.time() - t0
    if r.returncode == 0:
        print(f"  [✓] 重新打包完成，用时 {dt:.0f}s")
        return 0
    print(f"  [x] 打包失败（{r.returncode}），继续用源码运行")
    return 0      # 不阻断启动


if __name__ == "__main__":
    sys.exit(main())
