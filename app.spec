# -*- mode: python ; coding: utf-8 -*-

import os
import customtkinter

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('config.yaml', '.'),
        ('src', 'src'),
        (os.path.dirname(customtkinter.__file__), 'customtkinter'),
    ],
    hiddenimports=[
        'yaml',
        'openpyxl',
        'requests',
        'bs4',
        'fitz',
        'docx',
        'customtkinter',
        'PIL',
        'src.config',
        'src.excel_utils',
        'src.excel_migration',
        'src.extractors',
        'src.history',
        'src.job_board',
        'src.match_engine',
        'src.utils',
        'src.cache',
    ],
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
    a.binaries,
    a.datas,
    [],
    name='Job Extractor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
