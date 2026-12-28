"""Bringing sound files in from outside: recordings, loops and samples, to be named sounds that replay( ) plays.

Whatever a file's format, rate and channels, what is kept is a copy in the one kind the rest of tesserae uses: stereo
floats, 48000 to the second. The conversion is done by afconvert, which every Mac has, or else by ffmpeg."""

import array
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import frozen
from .importing import ImportProblem

KINDS = (".wav", ".aif", ".aiff", ".aifc", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".caf", ".au", ".snd", ".w64")
LONGEST = 600.0         # seconds: they are held in memory while the song is open
HEAD = len(frozen.wav(array.array("f")))         # bytes of a kept file before its sound
MOST = 200              # files brought in at once
LOOK = 5000             # places looked at in folders, so that a whole disk is not read by mistake


def find(paths):
    """The sound files among some paths and inside any folders there, in order of name: (files, how many more were left out)."""
    found, looked = [], 0
    for path in map(Path, paths):
        if not path.is_dir():
            if path.suffix.lower() in KINDS:
                found.append(path)
            continue
        for folder, inner, names in os.walk(path):
            inner[:] = sorted(n for n in inner if not n.startswith("."))
            for name in sorted(names, key=str.lower):
                looked += 1
                if not name.startswith(".") and Path(name).suffix.lower() in KINDS:
                    found.append(Path(folder) / name)
            if looked > LOOK:
                break
    return found[:MOST], max(0, len(found) - MOST)


def name_for(path, taken=()):
    """A name that code can say, from a file's: "01 Kick (hard).wav" is kickHard. A number is added if it is taken."""
    plain = unicodedata.normalize("NFKD", Path(path).stem).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z0-9]+", plain.replace("'", ""))
    while len(words) > 1 and words[0].isdigit() and any(not w.isdigit() for w in words[1:]):       # a track number
        words = words[1:]
    name = "".join(w if not i else w[0].upper() + w[1:] for i, w in enumerate(words))
    name = name if name[:1].isalpha() else "s" + name if name else "sound"
    name = (name.lower() if name.isupper() else name[0].lower() + name[1:])[:32]
    tried, n = name, 2
    while tried in taken:
        tried, n = f"{name}{'_' if name[-1].isdigit() else ''}{n}", n + 1
    return tried


def seconds_in(path):
    """How long a file says it is, or None if that cannot be told without reading it all."""
    tool = shutil.which("afinfo") or ("/usr/bin/afinfo" if Path("/usr/bin/afinfo").is_file() else None)
    if tool:
        try:
            said = subprocess.run([tool, "-b", str(path)], capture_output=True, text=True, errors="replace", timeout=20).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
        got = re.search(r"^\s*([0-9.]+) sec, format:", said, re.M)
        return float(got.group(1)) if got else None
    return None


def converted(path, out):
    """Write a file out again as a stereo WAV of floats."""
    mac = shutil.which("afconvert") or ("/usr/bin/afconvert" if Path("/usr/bin/afconvert").is_file() else None)
    other = shutil.which("ffmpeg")
    ways = []
    if mac:
        ways.append([mac, "-f", "WAVE", "-d", f"LEF32@{frozen.RATE}", "-c", "2", "--mix", str(path), str(out)])
    if other:
        ways.append([other, "-v", "error", "-nostdin", "-y", "-i", str(path), "-vn", "-t", str(LONGEST + 1), "-ac", "2",
                     "-ar", str(frozen.RATE), "-c:a", "pcm_f32le", "-f", "wav", str(out)])
    if not ways:
        raise ImportProblem("converting sound files needs ffmpeg, which was not found")
    for way in ways:
        try:
            if subprocess.run(way, stdin=subprocess.DEVNULL, capture_output=True, timeout=120).returncode == 0 and out.is_file():
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
    raise ImportProblem("it is not a sound file that can be read")


def bring(path, folder):
    """Convert one file into a folder: what the project keeps about it. Raises ImportProblem with the reason if it cannot be."""
    path = Path(path).absolute()            # so that a name beginning with a dash is not taken for an option
    if not path.is_file():
        raise ImportProblem("it is not there")
    long = f"it is over {LONGEST / 60:.0f} minutes long; cut it shorter first"
    if (seconds_in(path) or 0) > LONGEST:
        raise ImportProblem(long)
    try:
        with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp:
            out = Path(tmp) / "sound.wav"
            converted(path, out)
            samples = frozen.read(out)[1]
        if len(samples) < 2:
            raise ImportProblem("there is no sound in it")
        if len(samples) / 2 / frozen.RATE > LONGEST:
            raise ImportProblem(long)
        if not math.isfinite(sum(samples)):         # one of these would silence everything played with it
            raise ImportProblem("it holds numbers that are not sound")
        return {"file": frozen.keep(samples, folder), "seconds": round(len(samples) / 2 / frozen.RATE, 6), "from": path.name[:200]}
    except (OSError, ValueError) as e:
        raise ImportProblem(str(e) or "it could not be read") from None


def looks(path, points, frames=256):
    """A kept sound's (lowest, highest) at so many places evenly along it, or at fewer if it is very short. All of a short
    one is read, and of a long one only some frames at each place, so that it takes no longer however long it is."""
    with open(path, "rb") as f:
        size = (os.path.getsize(path) - HEAD) // 8
        if size < 1:
            raise ValueError("there is no sound in it")
        points = min(points, size)
        found = []
        for i in range(points):
            at = size * i // points
            f.seek(HEAD + 8 * at)
            got = array.array("f", f.read(8 * min(frames, size * (i + 1) // points - at)))
            if sys.byteorder == "big":
                got.byteswap()
            found.append((min(got), max(got)))
        return found


def outline(path, points=64):
    """How loud a kept sound is at so many places along it, from 0 to 1, for a small picture of it. An unreadable one is
    drawn as an even block."""
    try:
        peaks = [max(high, -low) for low, high in looks(path, points, 512)]
        top = max(peaks)
        return [x / top for x in peaks] if top > 0 else [0.0] * len(peaks)
    except (OSError, ValueError):
        return [1.0] * points


def bring_all(paths, folder):
    """Several files, a few at a time: [(path, what the project keeps about it, or an ImportProblem)], in order."""
    def one(path):
        try:
            return path, bring(path, folder)
        except ImportProblem as e:
            return path, e
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(one, paths))
