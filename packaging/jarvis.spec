# PyInstaller spec: one folder, four programs sharing one runtime (prompt 18 §8.1–8.2).
#
#   dist/JARVIS/jarvis.exe           the desktop app (windowed)
#   dist/JARVIS/jarvis-stt.exe       speech-recognition worker (console, started hidden)
#   dist/JARVIS/jarvis-piper.exe     Piper text-to-speech (console, started hidden)
#   dist/JARVIS/jarvis-elevated.exe  administrator helper (started only through UAC)
#   dist/JARVIS/_internal/           shared Python runtime, libraries, config/
#
# Build with scripts/build_release.ps1 (or: uv run pyinstaller packaging/jarvis.spec --noconfirm).
# ruff: noqa
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "src"))
import jarvis  # noqa: E402

VERSION = jarvis.__version__
NUMS = tuple(int(x) for x in VERSION.split(".")) + (0,)
ICON = str(ROOT / "packaging" / "jarvis.ico") if (ROOT / "packaging" / "jarvis.ico").exists() else None


def version_info(name: str, description: str) -> VSVersionInfo:
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=NUMS, prodvers=NUMS),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "JARVIS (personal project)"),
                StringStruct("FileDescription", description),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", name),
                StringStruct("OriginalFilename", f"{name}.exe"),
                StringStruct("ProductName", "JARVIS"),
                StringStruct("ProductVersion", VERSION),
                StringStruct("LegalCopyright", "Personal project. Third-party licences: THIRD_PARTY_LICENSES.md"),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
        ],
    )


datas = [
    (str(ROOT / "config"), "config"),
    (str(ROOT / "THIRD_PARTY_LICENSES.md"), "."),
    (str(ROOT / "packaging" / "licenses"), "licenses"),  # GPL/LGPL texts and the source offer
]
datas += collect_data_files("jarvis", excludes=["**/__pycache__/**"])  # prompts, migrations, templates
datas += collect_data_files("faster_whisper")          # Silero VAD model
datas += collect_data_files("piper")                   # espeak-ng data
datas += collect_data_files("_sounddevice_data")       # PortAudio
datas += collect_data_files("playwright")              # driver (drives the installed Chrome)
datas += collect_data_files("pywinauto")
binaries = []
binaries += collect_dynamic_libs("ctranslate2")
binaries += collect_dynamic_libs("onnxruntime")

hidden = []
hidden += collect_submodules("jarvis")
hidden += collect_submodules("winrt")
hidden += ["keyring.backends.Windows", "win32timezone", "comtypes.stream"]

EXCLUDES = ["tkinter", "pytest", "_pytest", "hypothesis", "PyInstaller", "setuptools", "pip",
            "IPython", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
            "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia"]


def analysis(script: str, *, full: bool) -> Analysis:
    """``full``: the app, with every JARVIS module (many are imported lazily). Helpers get only
    what their own entry script imports; COLLECT de-duplicates the shared files."""
    return Analysis(
        [str(ROOT / "packaging" / script)],
        pathex=[str(ROOT / "src")],
        binaries=binaries if full else [],
        datas=datas if full else [],
        hiddenimports=hidden if full else [],
        excludes=EXCLUDES,
        noarchive=False,
        optimize=0,  # asserts and docstrings are used at runtime (pydantic, argparse help)
    )


def exe(a: Analysis, name: str, description: str, console: bool) -> EXE:
    pyz = PYZ(a.pure)
    return EXE(
        pyz, a.scripts, [],
        exclude_binaries=True,
        name=name,
        console=console,
        icon=ICON,
        version=version_info(name, description),
        upx=False,  # UPX-packed files trip antivirus scanners more often
    )


app = analysis("entry_jarvis.py", full=True)
stt = analysis("entry_stt.py", full=False)
piper = analysis("entry_piper.py", full=False)
elevated = analysis("entry_elevated.py", full=False)

app_exe = exe(app, "jarvis", "JARVIS personal AI assistant", console=False)
stt_exe = exe(stt, "jarvis-stt", "JARVIS speech recognition worker", console=True)
piper_exe = exe(piper, "jarvis-piper", "JARVIS speech output (Piper)", console=True)
elevated_exe = exe(elevated, "jarvis-elevated", "JARVIS administrator helper", console=True)

coll = COLLECT(
    app_exe, app.binaries, app.datas,
    stt_exe, stt.binaries, stt.datas,
    piper_exe, piper.binaries, piper.datas,
    elevated_exe, elevated.binaries, elevated.datas,
    strip=False,
    upx=False,
    name="JARVIS",
)
