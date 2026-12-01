# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['D:/WorkBuddyWorkSpace/spaces/2026_11_26_11-34-52/pyladon-guard/run_sidecar.py'],
    pathex=[],
    binaries=[],
    datas=[('D:/WorkBuddyWorkSpace/spaces/2026_11_26_11-34-52/pyladon-guard/webui', 'webui'), ('D:/WorkBuddyWorkSpace/spaces/2026_11_26_11-34-52/pyladon-guard/pyladon_guard/profiles', 'pyladon_guard/profiles'), ('D:/WorkBuddyWorkSpace/spaces/2026_11_26_11-34-52/pyladon-guard/pyladon_guard/profiles', 'pyladon_guard/profiles')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'unittest', 'pydoc', 'doctest', 'test', 'matplotlib', 'numpy', 'pandas', 'PIL', 'IPython', 'setuptools', 'pip', 'wheel', 'pytest'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='pyladon-guard',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='pyladon-guard',
)
