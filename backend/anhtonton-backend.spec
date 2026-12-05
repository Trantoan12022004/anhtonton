# -*- mode: python ; coding: utf-8 -*-
import dis
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_all, collect_submodules

sys.setrecursionlimit(max(5000, sys.getrecursionlimit()))

# Workaround for Python 3.10.0 stdlib bug bpo-45711 in dis._get_const_info during PyInstaller bytecode scan
if sys.version_info[:3] == (3, 10, 0):
    _orig_get_const_info = dis._get_const_info

    def _safe_get_const_info(const_index, const_list):
        if const_index >= len(const_list):
            return const_index, repr(const_index)
        return _orig_get_const_info(const_index, const_list)

    dis._get_const_info = _safe_get_const_info

spec_dir = Path(SPECPATH).resolve()

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "sqlalchemy.dialects.sqlite",
    "alembic",
    "alembic.runtime.migration",
    "apscheduler.schedulers.asyncio",
    "apscheduler.triggers.interval",
    "apscheduler.triggers.date",
    "apscheduler.triggers.cron",
    "keyring.backends.Windows",
    "multipart",
    "python_multipart",
    "bs4",
    "lxml",
    "lxml.etree",
    "lxml._elementpath",
    "PIL",
    "yt_dlp",
    "httpx",
    "anyio._backends._asyncio",
]

hiddenimports += collect_submodules("app")
hiddenimports += collect_submodules("alembic")

datas = [
    (str(spec_dir / "alembic"), "alembic"),
    (str(spec_dir / "alembic.ini"), "."),
    (str(spec_dir / "app" / "modules" / "studio" / "bundled_assets"), "app/modules/studio/bundled_assets"),
]
binaries = []

# Optional heavy AI packages (faster-whisper / ctranslate2 / rembg / onnxruntime)
for pkg_name in ("faster_whisper", "ctranslate2", "onnxruntime", "rembg", "yt_dlp"):
    try:
        p_datas, p_bins, p_hidden = collect_all(pkg_name)
        datas += p_datas
        binaries += p_bins
        hiddenimports += p_hidden
    except Exception:
        pass

block_cipher = None

a = Analysis(
    [str(spec_dir / "run_server.py")],
    pathex=[str(spec_dir)],
    binaries=binaries,
    datas=datas,
    hiddenimports=list(dict.fromkeys(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "_pytest", "tkinter", "matplotlib"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="anhtonton-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="anhtonton-backend",
)
