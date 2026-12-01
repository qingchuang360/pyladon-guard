"""PyInstaller 入口。

包内 __main__.py 用的是相对导入，直接当脚本打包会失败，
所以用一个只做转发的启动器包一层。
"""
import sys

from pyladon_guard.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
