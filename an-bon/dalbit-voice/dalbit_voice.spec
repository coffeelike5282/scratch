# -*- mode: python ; coding: utf-8 -*-
"""달빛 보이스 PyInstaller 폴더형 포터블 배포 스펙 (DalbitVoice.exe)."""

block_cipher = None

hiddenimports = [
    "pystray._win32",
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "sounddevice",
    "PIL._tkinter_finder",
    "google.auth.transport.requests",
    "google_auth_oauthlib.flow",
    "requests",
    "pyperclip",
    "zoneinfo",
]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "unittest"],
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
    name="DalbitVoice",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/dalbit_voice.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="DalbitVoice",
)
