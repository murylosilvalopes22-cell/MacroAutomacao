# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['smart_macro.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('icone.ico', '.'),
        ('icone.png', '.'),
        ('version.json', '.'),
        ('ui', 'ui'),
    ],
    hiddenimports=['certifi'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'rapidocr_onnxruntime',
        'onnxruntime',
        'shapely',
        'pyclipper',
        'pyautogui',
        'tkinter',
        '_tkinter',
        'matplotlib',
        'IPython',
        'scipy',
        'pandas',
    ],
    noarchive=False,
    optimize=0,
)

# Remove bibliotecas de vídeo ffmpeg do opencv não utilizadas para reduzir o tamanho do executável
a.binaries = [
    (name, path, typ) for (name, path, typ) in a.binaries
    if not name.lower().startswith('opencv_videoio_ffmpeg')
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='MacroAutomacao',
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
    icon=['icone.ico'],
)
