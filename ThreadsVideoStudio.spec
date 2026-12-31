# -*- mode: python ; coding: utf-8 -*-


import shutil
import sys
from pathlib import Path

tools = []
for name in ("ffmpeg", "ffprobe"):
    path = shutil.which(name)
    if not path:
        raise SystemExit(f"Missing {name} on build machine")
    tools.append((str(Path(path).resolve()), "bin"))

# Import Python modules through Analysis. Never recursively copy runtime folders.
resources = [
    ("assets/app_icon.png", "assets"),
    ("threads/studio-logo.png", "threads"),
    ("fonts/Roboto-*.ttf", "fonts"),
    ("fonts/LICENSE.txt", "fonts"),
]
a = Analysis(
    ['desktop_app.py'],
    pathex=[],
    binaries=tools,
    datas=resources,
    hiddenimports=['threads_maker', 'threads_gui'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ThreadsVideoStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/app_icon.ico' if sys.platform == 'win32' else 'assets/app_icon.icns',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ThreadsVideoStudio',
)
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name='ThreadsVideoStudio.app',
        icon='assets/app_icon.icns',
        bundle_identifier=None,
    )
