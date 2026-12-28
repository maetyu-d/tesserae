"""The instrument library: every compiled SynthDef found under a folder."""

import atexit
import base64
import hashlib
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import synthdef

LIBRARY = Path(__file__).resolve().parent.parent / "instruments"
EFFECTS = LIBRARY.parent / "effects"
ROUTING = {"out", "gate", "freq"}
OWN = "this project"        # the group a project's own SynthDefs are listed under
_effects = None
_kept = None                # the folder a project's own SynthDefs are written to, for scsynth to read
PRIVATE = ("boustroTo_", "boustroTime_", "t_boustroRamp_", "i_boustroHold")  # boustro's own ramp ports


@dataclass
class Instrument:
    name: str          # the SynthDef's own name, used in /s_new
    path: Path
    group: str         # folder it was found in, for menus
    controls: dict     # control -> (default, fixed)

    @property
    def pitched(self):
        return "freq" in self.controls

    @property
    def gated(self):
        # A gate the note can close later; otherwise the voice ends by itself.
        return "gate" in self.controls and not self.controls["gate"][1]

    @property
    def routed(self):
        return "out" in self.controls

    @property
    def params(self):
        return {k: v[0] for k, v in self.controls.items()
                if k not in ROUTING and not k.startswith(PRIVATE)}


def load(path, group=None):
    path = Path(path)
    name, controls = synthdef.read(path)
    return Instrument(name, path.resolve(), group or path.parent.name, controls)


def effects():
    """The effect library: every SynthDef under effects/ that reads `in` and writes `out`. Scanned once."""
    global _effects
    if _effects is None:
        _effects = {n: e for n, e in scan(EFFECTS).items() if "in" in e.controls and "out" in e.controls}
    return _effects


def effect_params(effect):
    """An effect's controls a score may set: not its routing, nor the gate tesserae closes for it."""
    return {k: v[0] for k, v in effect.controls.items() if k not in ("in", "out", "on")}


def scan(folder=LIBRARY):
    found = {}
    for path in sorted(Path(folder).rglob("*.scsyndef")):
        try:
            inst = load(path, "basics" if path.parent == Path(folder) else path.parent.name)
        except (synthdef.SynthDefError, OSError, UnicodeDecodeError):
            continue
        found.setdefault(inst.name, inst)
    return found


def is_effect(inst):
    return "in" in inst.controls and "out" in inst.controls


def unpack(data):
    """A SynthDef kept in a project, as an Instrument. Its file is named for what is in it, so that a new version
    of a SynthDef is a new file and is loaded again."""
    global _kept
    if _kept is None:
        _kept = Path(tempfile.mkdtemp(prefix="tesserae-synthdefs-"))
        atexit.register(shutil.rmtree, _kept, True)
    raw = base64.b64decode(data)
    synthdef.parse(raw)
    path = _kept / (hashlib.sha256(raw).hexdigest()[:24] + ".scsyndef")
    if not path.exists():
        path.write_bytes(raw)
    return load(path, OWN)


def for_project(project, base=None):
    """What a project can play and pass its sound through: (instruments, effects). Its own SynthDefs come first, in
    place of any of the same name that tesserae has."""
    library, fx = dict(scan() if base is None else base), dict(effects())
    for data in project.synths.values():
        try:
            inst = unpack(data)
        except (synthdef.SynthDefError, OSError, ValueError):
            continue                # damaged: a track that uses it says it is not installed
        (fx if is_effect(inst) else library)[inst.name] = inst
    return library, fx
