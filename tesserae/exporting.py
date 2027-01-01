"""Writing a project out as sound files, a video or MIDI, away from the window: the whole song, one section of it, or each track by itself.

An export is of the project as it was when it was asked for. It works from a copy, so editing can go on meanwhile."""

import array
import concurrent.futures
import errno
import math
import operator
import random
import re
import shutil
import struct
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import audio, film, midi
from .model import Project
from .score import Score

AT_ONCE = 3             # tracks rendered at the same time
RING = 20.0             # seconds, at most, that an ending is waited for
QUIET = 10 ** (-66 / 20)        # under this it has rung out
CEILING = 10 ** (-1 / 20)       # the peak that a level is brought to: -1 dB
TARGET = -14.0          # LUFS, which the streaming services play at
FORMS = {"wav": ("WAV", ".wav"), "aiff": ("AIFF", ".aiff"), "mp4": ("MP4", ".mp4"), "mid": ("MIDI", ".mid")}
DEPTHS = {"16": "int16", "24": "int24", "float": "float"}
RATES = (44100, 48000, 96000)


@dataclass
class Options:
    """What an export is to be."""
    what: str = "song"          # "song", "section" (the one with the id in `section`), "bars" or "sections" (each in a file)
    section: str = ""
    bars: tuple = (1, 1)        # the first and the last, counting from 1
    parts: str = "mix"          # "mix", "tracks" or "buses": one file, or one for each
    form: str = "wav"           # "wav", "aiff", "mp4" (a video of the stage) or "mid" (its notes, and no sound)
    depth: str = "24"           # "16", "24" or "float"
    rate: int = 48000
    level: str = "heard"        # "heard" (through the limiter), "open" (before it), "peak" (to -1 dB) or "loud" (to -14 LUFS)
    ending: str = "rung"        # "rung" (until it is quiet), "tail" (so many seconds), "cut" (at the last bar) or "loop"
    tail: float = 4.0
    takes: int = 1              # performances: more than one, and each has chance fall another way
    shows: str = "both"         # what a video shows, of the stage's own choices
    size: str = "1080"          # one of film.SIZES
    fps: int = 60

    def __post_init__(self):
        self.bars = tuple(int(b) for b in self.bars)[:2]

    def sound(self):
        """Itself with only what can be: a set of tracks is not limited or made as loud as a song, since they are to add up.
        A video is of the whole song's sound, and has it in the one form. MIDI has no sound, and holds every track in one file."""
        if self.form == "mid":
            usual = Options()
            return Options(**{**asdict(self), **{k: getattr(usual, k) for k in ("parts", "depth", "rate", "level", "ending", "tail")},
                              "takes": max(1, min(int(self.takes), 16))})
        if self.form == "mp4" and (self.parts, self.depth, self.rate) != ("mix", "24", 48000):
            return Options(**{**asdict(self), "parts": "mix", "depth": "24", "rate": 48000}).sound()
        level = self.level if self.parts == "mix" or self.level in ("open", "peak") else "open"
        return Options(**{**asdict(self), "level": level, "takes": max(1, min(int(self.takes), 16))})

    def to_dict(self):
        return {**asdict(self), "bars": list(self.bars)}

    @classmethod
    def from_dict(cls, d):
        """One that was kept, or the usual where what was kept makes no sense."""
        usual, known = cls(), {f.name for f in fields(cls)}
        d = d if isinstance(d, dict) else {}
        got = {k: v for k, v in d.items() if k in known and k not in ("bars", "tail") and type(v) is type(getattr(usual, k))}
        if isinstance(d.get("bars"), (list, tuple)) and len(d["bars"]) == 2 and all(type(b) is int for b in d["bars"]):
            got["bars"] = tuple(d["bars"])
        if type(d.get("tail")) in (int, float):
            got["tail"] = float(d["tail"])
        made = cls(**got)
        allowed = dict(what=("song", "section", "bars", "sections"), parts=("mix", "tracks", "buses"), form=tuple(FORMS), depth=tuple(DEPTHS),
                       rate=RATES, level=("heard", "open", "peak", "loud"), ending=("rung", "tail", "cut", "loop"),
                       shows=("both", "code", "blocks", "cycles", "lines", "depth", "laser"), size=tuple(film.SIZES), fps=film.RATES)
        for name, some in allowed.items():
            if getattr(made, name) not in some:
                setattr(made, name, getattr(usual, name))
        made.tail = max(0.0, min(made.tail, 60.0))
        return made.sound()


PRESETS = {         # the ones that come with it
    "Master": Options(),
    "Stems for a DAW": Options(parts="tracks", depth="float", level="open"),
    "Loop": Options(what="section", ending="loop"),
    "To share": Options(depth="16", rate=44100, level="loud"),
    "Video": Options(form="mp4"),
    "MIDI": Options(form="mid"),
}


class Kept:
    """Where the project's sound files were when the export was asked for."""

    def __init__(self, project, files):
        self.files = files
        self.found = {name: files.find(name) for name in project.audio_files()} if files else {}

    def find(self, name):
        path = self.found.get(name)
        if path and not Path(path).is_file():       # saving moves those the project has stopped using
            path = self.files.find(name)
        return path


@dataclass
class Done:
    files: list = field(default_factory=list)       # what was written
    report: list = field(default_factory=list)      # for each: dict(peak=, loud=, clipped=, held=), in dB and LUFS
    seconds: float = 0.0        # how long the longest is
    alike: bool = True          # whether they are all as long as each other
    left_out: list = field(default_factory=list)    # [(a track's name, why it has no file)]
    missed: list = field(default_factory=list)      # recordings replayed before they were complete
    mistakes: list = field(default_factory=list)    # the cells that are silent for having one
    notes: int = 0              # for MIDI: how many were written,
    told: list = field(default_factory=list)        # and what it could not hold, a sentence for each


def file_name(text):
    """A track's or a section's name as part of a file's."""
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", text)).strip(" .")[:80] or "untitled"


def short(text, most):
    """As much of a name as fits in so many bytes, which is what a disk counts."""
    return text.encode()[:most].decode(errors="ignore").rstrip(" .")


def tracks_of(project, score, library, chance=False):
    """The tracks that get a file, and those that do not: ([(track, its file's name without its folder)], [(name, why)]).
    With chance, a track that is silent in this performance has a file if it has any code, since it may play in another."""
    given, left = [], []
    heard = {t.id for _, t, e, _ in score.placed(0, score.length) if not (e.sample and e.sample[0] == "record")}
    heard |= {t.id for _, t, *_ in score.takes_between(0, score.length)}
    for i, t in enumerate(project.tracks):
        if not project.audible(t):
            left.append((t.name, "muted" if t.mute else "another track is soloed"))
        elif t.id not in heard and not (chance and any(project.cell(t, s).strip() for s in project.sections)):
            left.append((t.name, "nothing plays on it"))
        elif t.instrument not in library:
            left.append((t.name, f"{t.instrument} is not installed"))
        else:
            given.append((t, f"{i + 1:02d} {file_name(t.name)}.wav"))
    return given, left


def bar_lines(project, score):
    """The beat at which each bar of the song begins, each part in its section's own metre, and then where the song ends."""
    out = []
    for part in score.parts:
        metre, beat = project.bar_beats(part.section), part.start
        while beat < part.end - 1e-9:
            out.append(beat)
            beat += metre
    return out + [score.length]


def stage(raw, path, first, body, tail, fold=False, fade=0, progress=None, rate=48000):
    """Copy the part of a WAV of floats that is wanted to another: `body` frames from `first`, and `tail` more. With fold,
    what would come after the body is laid over its start, so that it can go round. The last `fade` frames fade out.
    Returns the peak of what was written."""
    start, peak, chunk = audio.data_start(raw), 0.0, 1 << 16
    frames = body if fold else body + tail
    with open(raw, "rb") as f, open(path, "w+b") as out:
        fmt = struct.pack("<HHIIHH", 3, 2, rate, rate * 8, 8, 32)
        out.write(b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 12 + 8 + frames * 8) + b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt +
                  b"fact" + struct.pack("<II", 4, frames) + b"data" + struct.pack("<I", frames * 8))
        begin = out.tell()

        def read(at, n):
            f.seek(start + (first + at) * 8)
            part = array.array("f")
            got = f.read(n * 8)
            part.frombytes(got[:len(got) // 8 * 8])
            if len(part) < n * 2:
                part.extend(array.array("f", bytes((n * 2 - len(part)) * 4)))
            return part
        rounds = 1 + (math.ceil(tail / body) if fold and body else 0)
        for turn in range(rounds):
            done = 0
            while done < frames:
                n = min(chunk, frames - done)
                part = read(turn * body + done, n) if not turn or turn * body + done < body + tail else None
                if part is None:
                    break
                if turn:
                    if turn * body + done + n > body + tail:        # past the end of what rang on
                        keep = (body + tail - turn * body - done) * 2
                        part[keep:] = array.array("f", bytes((len(part) - keep) * 4))
                    out.seek(begin + done * 8)
                    under = array.array("f")
                    under.frombytes(out.read(n * 8))
                    part = array.array("f", map(operator.add, under, part))
                if fade and not fold and turn == rounds - 1 and done + n > frames - fade:
                    for i in range(max(0, frames - fade - done), n):
                        g = (frames - done - i) / fade
                        part[2 * i] *= g
                        part[2 * i + 1] *= g
                if turn == rounds - 1:
                    peak = max(peak, max(part, default=0.0), -min(part, default=0.0))
                out.seek(begin + done * 8)
                out.write(part.tobytes())
                done += n
                if progress:
                    progress((turn + done / frames) / rounds)
    if rounds > 1:              # an earlier round's peak is not the last one's
        peak = 0.0
        with open(path, "rb") as f:
            f.seek(begin)
            while True:
                part = array.array("f")
                got = f.read(chunk * 8)
                if not got:
                    break
                part.frombytes(got)
                peak = max(peak, max(part), -min(part))
    return peak


def rung(raw, first, body, tail):
    """How many of the `tail` frames after the body of a WAV of floats are worth keeping: up to the last that can be heard."""
    if tail <= 0:
        return 0
    with open(raw, "rb") as f:
        f.seek(audio.data_start(raw) + (first + body) * 8)
        part = array.array("f")
        got = f.read(tail * 8)
        part.frombytes(got[:len(got) // 8 * 8])
    for i in range(len(part) - 1, -1, -1):
        if abs(part[i]) > QUIET:
            return i // 2 + 1
    return 0


class Export:
    def __init__(self, project, files, library, effects=None, score=None):
        """score: the project's own, which has been worked out already, for one that is only to say what it would write."""
        self.library, self.effects = dict(library), None if effects is None else dict(effects)
        if score is not None:
            self.project, self.score = project, score
            return
        self.look, self.name = {}, ""       # for a video: the stage's colours, text and trails, and what the song is called
        copy = Project.from_json(project.to_json())
        copy.seed = project.seed            # the performance that is showing, which a file does not keep
        self.project = copy
        self.kept = Kept(copy, files)
        self.score = self.scored(copy)

    def scored(self, project):
        score = Score(project, self.library, self.effects)
        score.files = self.kept
        return score

    def mistakes(self):
        return [f"{t.name}, {s.name}" for t in self.project.tracks for s in self.project.sections if self.score.result(t, s).error]

    # -- what there is to write ----------------------------------------------------

    def spans(self, o):
        """[(a name for it, the beats it runs from and to, or None for the whole song)]"""
        score, sections = self.score, self.project.sections
        if o.what == "section":
            found = next((s for s in sections if s.id == o.section), None)
            part = found and score.first(found)
            if part is None:
                raise audio.AudioError(f"the form never plays {found.name}" if found else "there is no such section")
            return [(file_name(found.name), (part.start, part.end))]
        if o.what == "bars":
            lines = bar_lines(self.project, score)
            first, last = max(1, min(o.bars)), min(len(lines) - 1, max(o.bars))
            if first > last:
                raise audio.AudioError("the song has no such bars")
            return [(f"bars {first}-{last}" if first != last else f"bar {first}", (lines[first - 1], lines[last]))]
        if o.what == "sections":
            played, seen = [], set()
            for part in score.parts:
                if part.section.id not in seen:
                    seen.add(part.section.id)
                    played.append(part)
            if not played:
                raise audio.AudioError("the form plays no section")
            return [(f"{i + 1:02d} {file_name(part.section.name)}", (part.start, part.end)) for i, part in enumerate(played)]
        return [("", None)]

    def spans_in(self, o, project, score):
        """The same places in another performance, whose form chance may have put in another order, or None if it has not
        got them all."""
        if o.what == "song":
            return self.spans(o)
        if o.what == "bars":
            lines, first, last = bar_lines(project, score), max(1, min(o.bars)), min(len(bar_lines(self.project, self.score)) - 1, max(o.bars))
            return [(name, (lines[first - 1], lines[last])) for name, _ in self.spans(o)] if last < len(lines) else None
        ids = [o.section] if o.what == "section" else list(dict.fromkeys(part.section.id for part in self.score.parts))
        parts = [score.first(s) for i in ids for s in project.sections if s.id == i]
        return [(name, (part.start, part.end)) for (name, _), part in zip(self.spans(o), parts)] if all(parts) else None

    def performances(self, o):
        """[(seed, project, score, spans)] for each performance: the one that is showing, or so many others."""
        if o.takes == 1:
            return [(self.project.seed, self.project, self.score, self.spans(o))]
        out, chance = [], random.Random(self.project.seed)
        for seed in chance.sample(range(1, 2 ** 31 - 1), o.takes * 40):
            project = Project.from_json(self.project.to_json())
            project.seed = seed
            score = self.scored(project)
            spans = self.spans_in(o, project, score)
            if spans is not None:
                out.append((seed, project, score, spans))
                if len(out) == o.takes:
                    return out
        raise audio.AudioError("chance hardly ever plays all of that in one performance")

    def groups(self, o):
        """([(a name for it, the tracks in it, or None for all)], [(a track's name, why it is in none)])"""
        if o.form == "mid":
            all_left = [dict(midi.gathered(self.project, self.score, *(span or ()))[1]) for _, span in self.spans(o)]
            return [("", None)], [(name, why) for name, why in all_left[0].items() if all(name in left for left in all_left)]
        if o.parts == "mix":
            return [("", None)], []
        tracks, left = tracks_of(self.project, self.score, self.library, o.takes > 1)
        if not tracks:
            raise audio.AudioError("there is no track to write: " + "; ".join(f"{name} ({why})" for name, why in left[:4]))
        if o.parts == "tracks":
            return [(name[:-4], (t,)) for t, name in tracks], left
        buses = {}
        for t, _ in tracks:
            buses.setdefault(self.score.bus_of(t) or "", []).append(t)
        named = sorted(b for b in buses if b)
        return [(f"{i + 1:02d} " + (file_name(b) if b else "no bus"), tuple(buses[b])) for i, b in enumerate([*named, *([""] if "" in buses else [])])], left

    def names(self, o, base=""):
        """The names of the files an export would write, without their folder, in the order they are written."""
        o = o.sound()
        spans, (groups, _) = self.spans(o), self.groups(o)
        takes = [f"take {i + 1}" for i in range(o.takes)] if o.takes > 1 else [""]
        ext = FORMS[o.form][1]
        whole = [(base, span, take, group) for take in takes for span, _ in spans for group, _ in groups]
        if max(len(" ".join(parts).encode()) for parts in whole) > 240:         # longer than a disk will have
            whole = [(short(base, 60), short(span, 60), take, short(group, 60)) for base, span, take, group in whole]
        return [" ".join(x for x in parts if x) + ext for parts in whole]

    def seconds(self, o):
        """About how long each file of an export lasts, without what rings on: [seconds], one for each span."""
        m = self.score.tempo_map
        return [m.seconds(float(span[1])) - m.seconds(float(span[0])) if span else m.seconds(self.score.length) for _, span in self.spans(o.sound())]

    def room(self, o):
        """About how many bytes of disk an export takes up while it is being made: what is played, as floats, for every file
        that is worked on together, and a copy or two of one of them."""
        o = o.sound()
        if o.form == "mid":
            return 1 << 20
        tail = {"rung": RING, "tail": o.tail, "cut": 0.0, "loop": RING}[o.ending]
        one = (max(self.seconds(o)) + tail) * o.rate * 8
        picture = sum(self.seconds(o)) * o.takes * film.bits(o.size, o.fps) / 8 if o.form == "mp4" else 0
        return round(one * (len(self.groups(o)[0]) + 2) + picture)

    # -- writing -------------------------------------------------------------------

    def write(self, o, where, base="", progress=None, stop=None):
        """Write what the options ask for. `where` is the file, when there is to be one, or the folder for several, whose
        names then begin with `base`. All the files appear together at the end, or none does."""
        try:
            return self.written(o.sound(), Path(where), base, progress, stop)
        except OSError as e:
            if e.errno == errno.ENOSPC:
                raise audio.AudioError(audio.FULL) from e
            raise

    def written(self, o, where, base, progress, stop):
        names = self.names(o, base)
        single = len(names) == 1
        folder = where.parent if single else where
        groups, left = self.groups(o)
        if o.form == "mid":
            return self.notes(o, names, where, base, left, progress, stop)
        done = Done(left_out=left, mistakes=self.mistakes())
        head, kind = FORMS[o.form][0] if o.form != "mp4" else "WAV", DEPTHS[o.depth]
        sung = 0.12 if o.form == "mp4" else 1.0         # how much of the work is the sound: most of a video's is the picture
        tail = {"rung": RING, "tail": o.tail, "cut": 0.0, "loop": RING}[o.ending]
        batches = [(seed, project, score, spans, span) for seed, project, score, spans in self.performances(o) for _, span in spans]
        steps, missed, at, lasted = [0.0] * (len(batches) * (len(groups) + 1)), set(), 0, set()

        def told(i, low=0.0, high=1.0, share=sung):
            def tell(part):
                steps[i] = (low + (high - low) * part) * share
                if progress:
                    progress(min(1.0, sum(steps) / len(steps)))
            return tell
        with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp, \
                tempfile.TemporaryDirectory(prefix=".tesserae-", dir=folder) as ready, \
                concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
            tmp, tapes = Path(tmp), {}
            for n, (seed, project, score, spans, span) in enumerate(batches):
                self.check(stop)
                batches[n] = None           # a score that has been worked out is large, and this one is not needed again
                slot = n * (len(groups) + 1)
                tape = None
                if self.taped(score, span, o.parts != "mix"):
                    # a recording is of every track, so it cannot be made again from one, or from part of the song: it is
                    # read from the mix, which is played up to there first
                    if seed not in tapes:
                        for old in tapes.values():
                            old.unlink()
                        tapes.clear()
                        tapes[seed] = tmp / f"mix {seed}.wav"
                        upto = max((float(s[1]) for _, s in spans if s), default=score.length) if all(s for _, s in spans) else score.length
                        audio.mixdown(project, score, self.library, tapes[seed], o.rate, span=(0.0, upto), progress=told(slot), stop=stop)
                    tape = tapes[seed]
                steps[slot] = 1.0
                jobs, raws, under_way = [], [], []
                try:
                    for g, (_, tracks) in enumerate(groups):
                        self.check(stop)
                        job = audio.prepare(project, score, self.library, o.rate, span=span, only=tracks, tape=tape, tail=tail,
                                            limited=o.level == "heard" and tracks is None, traces=tmp if o.form == "mp4" else None)
                        missed.update(job.missed)
                        jobs.append(job)
                        raws.append(tmp / f"raw {g}.wav")
                        under_way.append(pool.submit(audio.nrt, job.osc, raws[-1], o.rate, job.seconds + audio.preroll(o.rate), "float",
                                                     told(slot + 1 + g, 0.0, 0.7), stop))
                    for each in under_way:
                        each.result()
                except BaseException:
                    for each in under_way:
                        each.cancel()
                    raise
                self.check(stop)
                # how long they are: all the same, so that a set of tracks lines up
                body, most = round(jobs[0].body * o.rate), round(tail * o.rate)
                firsts = [audio.start_of(job, o.rate) for job in jobs]
                fade = 0
                if o.ending == "loop":
                    after = most
                elif o.ending == "rung":
                    heard = max(rung(raw, first, body, most) for raw, first in zip(raws, firsts))
                    still = heard >= most - round(0.01 * o.rate)            # it never did ring out
                    after = most if still else min(most, heard + round(0.05 * o.rate))
                    fade = min(after, round((2.0 if still else 0.03) * o.rate))
                else:
                    after = most
                    fade = min(body + after, round(0.005 * o.rate)) if o.ending == "cut" else min(after, round(0.03 * o.rate))
                frames = body if o.ending == "loop" else body + after
                if frames <= 0:
                    raise audio.AudioError("there is nothing in it to write")
                staged, peaks = [], []
                for g, (raw, first) in enumerate(zip(raws, firsts)):
                    self.check(stop)
                    staged.append(tmp / f"staged {g}.wav")
                    peaks.append(stage(raw, staged[-1], first, body, after, o.ending == "loop", fade, told(slot + 1 + g, 0.7, 0.8), o.rate))
                    raw.unlink()
                lasted.add(frames)
                loud = [audio.loudness(s, o.rate, frames, stop) if o.parts == "mix" else None for s in staged]
                if o.level == "peak":
                    top = max(peaks)
                    gains = [CEILING / top if top > 0 else 1.0] * len(staged)
                elif o.level == "loud":
                    gains = [1.0 if l is None else 10 ** ((TARGET - l) / 20) for l in loud]
                else:
                    gains = [1.0] * len(staged)
                for g, s in enumerate(staged):
                    self.check(stop)
                    held = o.level == "loud" and peaks[g] * gains[g] > CEILING
                    if held:                    # as loud as it can be without its peaks going over
                        gains[g] = CEILING / peaks[g]
                    path = Path(ready) / names[at]
                    sound = tmp / "sound.wav" if o.form == "mp4" else path
                    audio.convert(s, sound, o.rate, frames, head, kind, gains[g], told(slot + 1 + g, 0.8, 1.0), stop)
                    s.unlink()
                    if o.form == "mp4":
                        self.film(o, project, seed, span or (0.0, float(score.length)), self.name or base or path.stem, jobs[g].body, frames / o.rate, sound, tmp, path,
                                  told(slot + 1 + g, sung, 1.0, 1.0), stop)
                        sound.unlink()
                    steps[slot + 1 + g] = 1.0
                    after_gain = peaks[g] * gains[g]
                    done.files.append(where if single else folder / names[at])
                    done.report.append(dict(peak=20 * math.log10(after_gain) if after_gain > 0 else None,
                                            loud=None if loud[g] is None else loud[g] + 20 * math.log10(gains[g]),
                                            clipped=kind != "float" and after_gain > 1.0, held=held))
                    at += 1
            self.check(stop)
            for name, path in zip(names, done.files):
                (Path(ready) / name).replace(path)
        done.missed, done.seconds, done.alike = sorted(missed), max(lasted) / o.rate, len(lasted) == 1
        return done

    def notes(self, o, names, where, base, left, progress, stop):
        """Write MIDI files, which takes a moment and no sound."""
        folder = where.parent if len(names) == 1 else where
        done, told = Done(left_out=left, mistakes=self.mistakes(), files=[where] if len(names) == 1 else [folder / name for name in names]), {}
        jobs = [(project, score, span) for _, project, score, spans in self.performances(o) for _, span in spans]
        with tempfile.TemporaryDirectory(prefix=".tesserae-", dir=folder) as ready:
            for i, (project, score, span) in enumerate(jobs):
                self.check(stop)
                try:
                    many, _, lost = midi.write(Path(ready) / names[i], project, score, self.library, done.files[i].stem, span)
                except midi.MidiError as e:
                    raise audio.AudioError((f"{Path(names[i]).stem}: " if len(jobs) > 1 else "") + str(e)) from e
                done.notes += many
                told.update(dict.fromkeys(lost))
                if progress:
                    progress((i + 1) / len(jobs))
            self.check(stop)
            for name, path in zip(names, done.files):
                (Path(ready) / name).replace(path)
        lengths = self.seconds(o)
        done.seconds, done.alike, done.told = max(lengths), len({round(t, 3) for t in lengths}) == 1, list(told)
        return done

    def film(self, o, project, seed, span, name, body, seconds, sound, traces, path, progress, stop):
        """Draw the stage to go with a sound that has been written, and put the two in one file."""
        look = {**{k: v for k, v in self.look.items() if k in ("colours", "text", "trails")}, "shows": o.shows}
        try:
            if not film.make(dict(project=project.to_json(), seed=seed, name=name, span=[float(b) for b in span], body=body, seconds=seconds, sound=sound,
                                  traces=traces, look=look, size=o.size, fps=o.fps, out=path), progress, stop):
                raise audio.Stopped()
        except film.FilmError as e:
            raise audio.AudioError(audio.FULL if shutil.disk_usage(path.parent).free < 1 << 24 else str(e)) from e

    def taped(self, score, span, apart):
        """Whether what is written needs the song's own mix to replay: tracks written apart that replay a recording, or a
        part of the song that replays one made before it."""
        if apart:
            events = [e.sample for _, _, e, _ in score.placed(0, score.length) if e.sample]
            own = score.sounds()
            return any(s[0] == "record" for s in events) and any(s[0] == "replay" and s[1] not in own for s in events)
        return bool(span) and span[0] > 0 and self.recalls(score, *span)

    @staticmethod
    def recalls(score, start, end):
        """Whether a stretch of the song replays something that was recorded before it."""
        played = {e.sample[1] for beat, _, e, _ in score.replays() if beat < end and beat + e.hold > start} - set(score.sounds())
        return bool(played) and any(e.sample and e.sample[0] == "record" and e.sample[1] in played
                                    for _, _, e, _ in score.placed(0, start))

    def write_song(self, path, section=None, progress=None, stop=None):
        """Write the song, or the section with this id as it first plays, to a 16-bit WAV file, as it is heard, with four
        seconds after it."""
        return self.write(Options(what="section" if section is not None else "song", section=section or "", depth="16", ending="tail"),
                          path, progress=progress, stop=stop)

    def write_tracks(self, folder, prefix="", progress=None, stop=None):
        """Write each track to a WAV file of its own, as it is heard with the others silent: through its effects, its fader,
        its bus and the effects on the whole song, but not the limiter. All begin where the song does and are as long as
        each other, so they line up. They are files of floats, which cannot clip. All appear together at the end, or none."""
        return self.write(Options(parts="tracks", depth="float", level="open", ending="tail"), folder, prefix.strip(), progress, stop)

    @staticmethod
    def check(stop):
        if stop is not None and stop.is_set():
            raise audio.Stopped()
