"""The project: tracks down the side, sections along the top, code in the cells."""

from fractions import Fraction
import json
from dataclasses import dataclass, field, asdict
from pathlib import Path

from . import frozen, triggers

VERSION = 2       # 1 held Python cells


@dataclass
class Track:
    id: int
    name: str
    instrument: str
    code: str = ""
    gain: float = 0.8
    mute: bool = False
    solo: bool = False


@dataclass
class Section:
    id: int
    name: str
    bars: int = 4
    code: str = ""
    beats: float = 0           # beats to the bar in this section, which may be 3.5 for seven eighths; 0 is the song's own
    cue: dict = field(default_factory=dict)     # how it plays when it is triggered, where not as the song's do: see triggers


@dataclass
class Project:
    tempo: float = 120.0
    beats_per_bar: int = 4
    seed: int = 1
    indeterminate: bool = False     # a new performance on every play: the chance seed is drawn afresh each time
    setup: str = ""
    form: str = ""         # code that decides which sections play when; empty means left to right
    tracks: list = field(default_factory=list)
    sections: list = field(default_factory=list)
    cells: dict = field(default_factory=dict)  # (track id, section id) -> code
    takes: dict = field(default_factory=dict)  # (track id, section id) -> which take of its chance, where not the first
    synths: dict = field(default_factory=dict)  # the project's own SynthDefs: name -> the compiled file, in base64
    audio: dict = field(default_factory=dict)   # (track id, section id) -> the sound files that play in place of a cell: see frozen
    sounds: dict = field(default_factory=dict)  # name -> a sound file replay( ) can play by that name, and its length
    buses: dict = field(default_factory=dict)   # the name of a bus -> its level, for those not at 1
    cue: dict = field(default_factory=dict)     # how a section plays when it is triggered, where not in the usual way
    next_id: int = 1

    # -- construction -----------------------------------------------------
    @classmethod
    def blank(cls, instrument="boustroTone"):
        p = cls()
        p.add_section("A", 4)
        p.add_track(instrument)
        return p

    def new_id(self):
        self.next_id += 1
        return self.next_id - 1

    def add_track(self, instrument, name=None, index=None):
        taken = {t.name for t in self.tracks}
        base = name or instrument
        name, n = base, 2
        while name in taken:
            name, n = f"{base} {n}", n + 1
        t = Track(self.new_id(), name, instrument)
        self.tracks.insert(len(self.tracks) if index is None else index, t)
        return t

    def add_section(self, name=None, bars=4, index=None):
        if name is None:
            taken = {s.name for s in self.sections}
            name = next(c for c in map(chr, range(65, 91)) if c not in taken) if len(taken) < 26 else "S"
        s = Section(self.new_id(), name, bars)
        self.sections.insert(len(self.sections) if index is None else index, s)
        return s

    def remove_track(self, track):
        self.tracks.remove(track)
        self.cells = {k: v for k, v in self.cells.items() if k[0] != track.id}
        self.takes = {k: v for k, v in self.takes.items() if k[0] != track.id}
        self.audio = {k: v for k, v in self.audio.items() if k[0] != track.id}

    def remove_section(self, section):
        self.sections.remove(section)
        self.cells = {k: v for k, v in self.cells.items() if k[1] != section.id}
        self.takes = {k: v for k, v in self.takes.items() if k[1] != section.id}
        self.audio = {k: v for k, v in self.audio.items() if k[1] != section.id}

    def split_section(self, section, bar):
        """Divide a section at a bar line. The cells stay with the first part."""
        if not 0 < bar < section.bars:
            raise ValueError("split inside the section, on a bar line")
        i = self.sections.index(section)
        new = self.add_section(section.name + "′", section.bars - bar, i + 1)
        new.code, new.beats = section.code, section.beats
        new.cue = {k: v for k, v in section.cue.items() if k != "address"}
        section.bars = bar
        return new

    def duplicate_section(self, section):
        i = self.sections.index(section)
        new = self.add_section(section.name + " copy", section.bars, i + 1)
        new.code, new.beats = section.code, section.beats
        new.cue = {k: v for k, v in section.cue.items() if k != "address"}     # which only one of them can answer to
        for t in self.tracks:
            if (t.id, section.id) in self.cells:
                self.cells[(t.id, new.id)] = self.cells[(t.id, section.id)]
            if (t.id, section.id) in self.takes:
                self.takes[(t.id, new.id)] = self.takes[(t.id, section.id)]
            if (t.id, section.id) in self.audio:
                self.audio[(t.id, new.id)] = self.audio[(t.id, section.id)]
        return new

    # -- time --------------------------------------------------------------
    def bar_beats(self, section):
        """Beats to the bar in a section: its own metre if it has one, else the song's."""
        own = section.beats
        if own and own != int(own):
            return Fraction(own).limit_denominator(64)      # exact, so that bars of seven eighths add up
        return int(own) or self.beats_per_bar

    def section_beats(self, section):
        return section.bars * self.bar_beats(section)

    def section_start(self, section):
        beat = 0
        for s in self.sections:
            if s is section:
                return beat
            beat += self.section_beats(s)
        raise ValueError("no such section")

    @property
    def length(self):
        return sum(self.section_beats(s) for s in self.sections)

    def audible(self, track):
        for t in self.tracks:
            if t.solo:
                return track.solo
        return not track.mute

    def bus_level(self, name):
        return self.buses.get(name, 1.0)

    def set_bus_level(self, name, level):
        """A bus is known by its name in the code, so its level waits here even while no code names it."""
        if abs(level - 1) > 1e-6:
            self.buses[name] = level
        else:
            self.buses.pop(name, None)

    def cell(self, track, section):
        return self.cells.get((track.id, section.id), "")

    def set_cell(self, track, section, code):
        if code.strip():
            self.cells[(track.id, section.id)] = code
        else:
            self.cells.pop((track.id, section.id), None)

    def take(self, track, section):
        """Which take of its chance a cell plays: 0 is the first."""
        return self.takes.get((track.id, section.id), 0)

    def set_take(self, track, section, take):
        if take > 0:
            self.takes[(track.id, section.id)] = int(take)
        else:
            self.takes.pop((track.id, section.id), None)

    def set_audio(self, track, section, entry):
        """The sound that plays in place of a cell's code, or None to go back to its code."""
        if entry:
            self.audio[(track.id, section.id)] = entry
        else:
            self.audio.pop((track.id, section.id), None)

    def audio_files(self):
        """The names of every sound file the project uses."""
        return {take["file"] for entry in self.audio.values() for take in entry["takes"]} | {s["file"] for s in self.sounds.values()}

    # -- files -------------------------------------------------------------
    def to_json(self):
        d = asdict(self)
        d["cells"] = [{"track": t, "section": s, "code": c} for (t, s), c in self.cells.items()]
        for s in d["sections"]:     # a section in the song's own metre is written as it always was
            if not s["beats"]:
                del s["beats"]
            s["cue"] = triggers.tidy(s["cue"])      # in the same order however they were chosen
            if not s["cue"]:
                del s["cue"]
        d["cue"] = triggers.tidy(d["cue"], address=False)
        if not d["cue"]:
            del d["cue"]
        takes = [{"track": t, "section": s, "take": n} for (t, s), n in sorted(d.pop("takes").items()) if n]
        if takes:               # left out of a project that has none, so older files are written as they were
            d["takes"] = takes
        rendered = [{"track": t, "section": s, **entry} for (t, s), entry in sorted(d.pop("audio").items())]
        if rendered:
            d["audio"] = rendered
        if not d["sounds"]:
            del d["sounds"]
        if not d["buses"]:
            del d["buses"]
        if not d["synths"]:
            del d["synths"]
        if not d["indeterminate"]:
            del d["indeterminate"]
        else:                   # the seed is drawn afresh at every play, so it is no part of what is kept
            del d["seed"]
        d["version"] = VERSION
        return json.dumps(d, indent=2, ensure_ascii=False)

    @classmethod
    def from_json(cls, text):
        d = json.loads(text)
        version = d.pop("version", None)
        if version == 1:
            raise ValueError("its cells are written in the earlier Python-style language, which tesserae no longer runs")
        if version != VERSION:
            raise ValueError("not a tesserae project this version can read")
        tracks = [Track(**t) for t in d.pop("tracks")]
        sections = [Section(**{**s, "cue": triggers.tidy(s.get("cue"))}) for s in d.pop("sections")]
        d["cue"] = triggers.tidy(d.pop("cue", None), address=False)
        cells = {(c["track"], c["section"]): c["code"] for c in d.pop("cells")}
        takes = {(c["track"], c["section"]): int(c["take"]) for c in d.pop("takes", [])}
        synths = d.pop("synths", {})
        if not isinstance(synths, dict) or not all(isinstance(x, str) for x in synths.values()):
            raise ValueError("its SynthDefs are damaged")
        d["synths"] = synths
        # What is said of a rendered cell but makes no sense is dropped: its code plays.
        d["audio"] = {(a["track"], a["section"]): {k: a[k] for k in ("takes", "plays", "source", "beats", "wet") if k in a}
                      for a in d.pop("audio", []) if frozen.well_formed(a)}
        d["sounds"] = {name: {k: kept[k] for k in ("file", "seconds", "from") if isinstance(kept.get(k), str if k != "seconds" else (int, float))} for name, kept in dict(d.pop("sounds", {})).items()
                       if frozen.sound_formed(name, kept)}
        d["buses"] = {str(name): min(max(float(level), 0.0), 1.5) for name, level in dict(d.pop("buses", {})).items()
                      if isinstance(level, (int, float)) and level == level}
        return cls(tracks=tracks, sections=sections, cells=cells, takes=takes, **d)

    def save(self, path):
        Path(path).write_text(self.to_json(), encoding="utf8")

    @classmethod
    def load(cls, path):
        return cls.from_json(Path(path).read_text(encoding="utf8"))
