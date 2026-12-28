"""Recovery: a copy of work that has not been saved, kept while tesserae runs, for if it ends before it can be.

Each window that has unsaved changes keeps one folder, holding kept.json and the sound files that are nowhere else. It
holds a lock on the folder, which the system lets go of however tesserae ends, so a folder that is not locked was left
behind. Nothing left behind is ever thrown away without being asked for."""

import datetime
import hashlib
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

try:
    import fcntl
except ImportError:         # nowhere but Windows, where nothing is kept
    fcntl = None

from .model import Project


def home():
    """The folder that recovery copies go in. TESSERAE_SETTINGS moves it too, which keeps tests off the real one."""
    settings = os.environ.get("TESSERAE_SETTINGS")
    if settings:
        return Path(settings + ".recovery")
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "tesserae" / "recovery"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "tesserae" / "recovery"


def mark(text):
    return hashlib.sha256(text.encode()).hexdigest()


def claim(folder):
    """Lock a folder: the open lock, or None if a window that is running has it."""
    try:
        lock = open(folder / "lock", "a")
    except OSError:
        return None
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lock
    except OSError:
        lock.close()
        return None


class Keeper:
    """One window's recovery copy."""

    def __init__(self, folder=None):
        self.home = Path(folder or home())
        self.folder = self.lock = None
        self.kept = None            # the project as it was last written, where it is

    def keep(self, text, saved, files, names, path, source):
        """Write a copy of a project that differs from the one saved. files is its Store, names its sound files.
        Raises OSError if it cannot be written; the copy before it is then still there."""
        state = (text, str(path or ""), str(source or ""))
        if fcntl is None or state == self.kept and self.folder.is_dir():
            return
        if self.folder and not self.folder.is_dir():
            self.clear()            # something else has taken it away
        if self.folder is None:
            folder = self.home / uuid.uuid4().hex
            folder.mkdir(parents=True)
            self.folder, self.lock = folder, claim(folder)
        sounds = self.folder / "audio"
        for name in names:
            # One beside the saved project will still be there; one made since is only in a temporary folder.
            if (files.work / name).is_file() and not (sounds / name).exists():
                sounds.mkdir(exist_ok=True)
                put(files.work / name, sounds / name)
        about = {"path": str(Path(path).resolve()) if path else None, "source": str(Path(source).resolve()) if source else None,
                 "when": time.time(), "saved": mark(saved), "project": text}
        part = self.folder / "kept.part"
        with open(part, "w", encoding="utf8") as f:
            json.dump(about, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(part, self.folder / "kept.json")
        self.kept = state
        if sounds.is_dir():
            for old in sounds.iterdir():
                if old.name not in names:
                    old.unlink()

    def clear(self):
        """The work is saved, or is not wanted: nothing is kept."""
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.lock and self.lock.close()
        self.folder = self.lock = self.kept = None


def put(found, target):
    """Have a sound file in a second place, at once and in no more room where the disk allows it. They are never altered."""
    part = target.with_suffix(".part")
    part.unlink() if part.exists() else None
    try:
        os.link(found, part)
    except OSError:
        shutil.copyfile(found, part)
    os.replace(part, target)


class Left:
    """Work that was left behind."""

    def __init__(self, folder, about):
        self.folder = folder
        self.path = Path(about["path"]) if about["path"] else None
        self.source = Path(about["source"]) if about["source"] else None
        self.when, self.saved, self.text = float(about["when"]), str(about["saved"]), str(about["project"])

    @property
    def name(self):
        return self.path.stem if self.path else f"Untitled, from {self.source.stem}" if self.source else "Untitled"

    @property
    def said(self):
        when = datetime.datetime.fromtimestamp(self.when)
        day = {0: "today", 1: "yesterday"}.get((datetime.date.today() - when.date()).days, f"{when.day} {when:%B %Y}")
        return f"{day} at {when:%H:%M}"

    def project(self):
        return Project.from_json(self.text)

    def on_disk(self):
        """The project as it was last saved, if its file is there and is still what these changes were made to; else None."""
        try:
            project = Project.load(self.path) if self.path else None
        except Exception:
            return None
        return project if project and mark(project.to_json()) == self.saved else None

    def bring(self, store):
        """Put its sound files where a window's Store finds them."""
        sounds = self.folder / "audio"
        for found in sounds.iterdir() if sounds.is_dir() else ():
            if found.suffix == ".wav" and not (store.work / found.name).exists():
                put(found, store.work / found.name)


def left(folder=None):
    """What has been left behind by windows that are no longer running, the latest first."""
    found, folder = [], Path(folder or home())
    if fcntl is None or not folder.is_dir():
        return found
    for each in folder.iterdir():
        if not each.is_dir():
            continue
        lock = claim(each)
        if not lock:
            continue                # its window is still open
        with lock:
            try:
                found.append(Left(each, json.loads((each / "kept.json").read_text(encoding="utf8"))))
            except (OSError, ValueError, KeyError, TypeError):
                pass                # nothing in it that can be read
    return sorted(found, key=lambda x: -x.when)


def discard(item):
    shutil.rmtree(item.folder, ignore_errors=True)
