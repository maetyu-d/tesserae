"""tesserae's own name and icon in the Dock and the menu bar when it is run from its source, where macOS would otherwise show
those of the Python that runs it. The built app has its own and needs none of this.

The Dock takes a program's name from the app it is started from, and Python is started from one called Python. So there is a
small tesserae.app, kept with the caches, that holds a name, an icon and a copy of the few kilobytes that start Python; the
Python itself, and everything installed for it, is the same one."""

import os
import plistlib
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ICON = Path(__file__).with_name("icon.png")
INSIDE = "TESSERAE_IN_ITS_APP"          # set for the program that is started from the small app, so that it starts no other


def program():
    """The file this process is running, which for a Mac's Python is not the one that sys.executable names."""
    import ctypes
    size = ctypes.c_uint32(4096)
    path = ctypes.create_string_buffer(size.value)
    if ctypes.CDLL(None)._NSGetExecutablePath(path, ctypes.byref(size)):
        raise OSError("no path")
    return Path(os.fsdecode(path.value)).resolve()


def folder():
    """Where the small app is kept. TESSERAE_SETTINGS moves it too, which keeps tests off the real one."""
    settings = os.environ.get("TESSERAE_SETTINGS")
    return Path(settings).resolve().parent / "app" if settings else Path.home() / "Library/Caches/tesserae"


def small_app():
    """The program in the small app, which is made if it is not there or was made for another Python. None if it will not run."""
    python, base = program(), folder()
    app = base / "run" / "tesserae.app"
    starter, stamp = app / "Contents/MacOS/tesserae", base / "made-for.txt"
    at = python.stat()
    want = f"1\n{python}\n{at.st_size} {at.st_mtime_ns}\n{ICON.stat().st_size}\n"
    if starter.exists() and stamp.exists() and stamp.read_text() == want:
        return starter
    stamp.unlink(missing_ok=True)
    for part in (starter.parent, app / "Contents/Resources"):
        part.mkdir(parents=True, exist_ok=True)
    fresh = starter.with_name("new")         # put in place whole: another tesserae may be running from the old one
    shutil.copyfile(python, fresh)
    fresh.chmod(0o755)
    fresh.replace(starter)
    for name in ("Python3", "Python"):       # Apple's looks for its library four folders up from itself
        library, link = python.parents[4] / name if len(python.parents) > 4 else None, base / name
        if library and library.is_file():
            link.unlink(missing_ok=True)
            link.symlink_to(library)
    picture = ICON.read_bytes()
    (app / "Contents/Resources/tesserae.icns").write_bytes(
        b"icns" + struct.pack(">I", len(picture) + 16) + b"ic10" + struct.pack(">I", len(picture) + 8) + picture)
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(dict(
        CFBundleName="tesserae", CFBundleDisplayName="tesserae", CFBundleExecutable="tesserae", CFBundlePackageType="APPL",
        CFBundleIdentifier="io.github.maetyu-d.tesserae.source", CFBundleIconFile="tesserae.icns", NSHighResolutionCapable=True)))
    try:
        said = subprocess.run([str(starter), "-c", "import sys, PySide6; print(sys.prefix)"], env=dict(os.environ, PYTHONEXECUTABLE=sys.executable),
                              capture_output=True, text=True, timeout=20)
    except subprocess.SubprocessError:
        return None
    if said.returncode or said.stdout.strip() != sys.prefix:
        return None
    stamp.write_text(want)
    return starter


def start_as_itself(words):
    """Go on as the same process, started again from the small app with these command line words. Returns only if it is there
    already, or cannot be: it is then called Python, and works all the same."""
    if os.environ.pop(INSIDE, None):
        os.environ.pop("PYTHONEXECUTABLE", None)            # it has been read, and is not for any other Python
        return
    if sys.platform != "darwin" or getattr(sys, "frozen", False) or os.environ.get("QT_QPA_PLATFORM", "cocoa") != "cocoa":
        return
    try:
        starter = small_app()
        if starter:
            sys.stdout.flush()
            sys.stderr.flush()
            os.execve(starter, [str(starter), "-m", "tesserae", *words], dict(os.environ, PYTHONEXECUTABLE=sys.executable, **{INSIDE: "1"}))
    except (OSError, AttributeError, ValueError):
        pass


def version():
    """The built app's version, as build_mac.sh wrote it, or None when run from the source, which has none of its own."""
    if not getattr(sys, "frozen", False):
        return None
    try:
        return plistlib.loads((Path(sys.executable).parents[1] / "Info.plist").read_bytes()).get("CFBundleShortVersionString")
    except (OSError, ValueError, IndexError):
        return None


def take_name(name="tesserae"):
    """Go by this name in the menu bar, whatever it was started from. It has to be done before the QApplication is made. Returns whether it could be."""
    if sys.platform != "darwin" or getattr(sys, "frozen", False):
        return False
    try:
        import ctypes
        import ctypes.util
        cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
        ref = ctypes.c_void_p
        cf.CFStringCreateWithCString.restype = ref
        cf.CFStringCreateWithCString.argtypes = [ref, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFBundleGetMainBundle.restype = cf.CFBundleGetInfoDictionary.restype = ref
        cf.CFBundleGetInfoDictionary.argtypes = [ref]
        cf.CFDictionarySetValue.restype, cf.CFDictionarySetValue.argtypes = None, [ref, ref, ref]
        text = lambda words: cf.CFStringCreateWithCString(None, words.encode(), 0x08000100)      # UTF-8
        bundle = cf.CFBundleGetMainBundle()
        info = cf.CFBundleGetInfoDictionary(bundle) if bundle else None
        if not info:
            return False
        for key in ("CFBundleName", "CFBundleDisplayName"):
            cf.CFDictionarySetValue(info, text(key), text(name))
        return True
    except (OSError, AttributeError):        # only a name: never a reason not to start
        return False


def take_icon(app):
    """Show tesserae's icon in the Dock. The built app's comes from its bundle, which macOS draws better."""
    if not getattr(sys, "frozen", False) and ICON.exists():
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(ICON)))
