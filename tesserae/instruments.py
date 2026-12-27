"""The instrument library: every compiled SynthDef found under a folder."""

from dataclasses import dataclass
from pathlib import Path

from . import synthdef

LIBRARY = Path(__file__).resolve().parent.parent / "instruments"
ROUTING = {"out", "gate", "freq"}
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


def scan(folder=LIBRARY):
    found = {}
    for path in sorted(Path(folder).rglob("*.scsyndef")):
        try:
            inst = load(path, "basics" if path.parent == Path(folder) else path.parent.name)
        except (synthdef.SynthDefError, OSError, UnicodeDecodeError):
            continue
        found.setdefault(inst.name, inst)
    return found
