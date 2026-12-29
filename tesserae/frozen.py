"""Render to Audio: a cell's notes written to sound files that play in the cell's place, with its code kept.

What is captured is the instrument alone, before its track's effects, fader and bus, so those stay live; or, if it
is asked for, the instrument through its track's own effects, and then it plays past them. A cell
that plays differently each time the form comes round has one file, a take, for each way it plays. The project
holds only the names of the files; a Store finds them, in a folder beside the project or, before it is saved, in
a temporary one."""

import array
import atexit
import hashlib
import re
import shutil
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import audio

RATE = audio.TAKE_RATE
RING = 12.0              # the longest a cell may ring on after its last note ends
FADE = 2.0               # one still sounding then is faded out over this long, and not cut off
QUIET = 10 ** (-90 / 20)     # under this, what is left of the ring is cut off
MOST = 64                # different playings of one cell
NAME = re.compile(r"[0-9a-f]{24}\.wav\Z")
SAID = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")      # a name that can be written in code
_sounds = {}             # (SynthDef file, its time) -> a digest of what is in it


class Refused(Exception):
    """Why a cell cannot be rendered."""


class Silent(Refused):
    """There is nothing in it to render."""


# -- what a playing sounds like --------------------------------------------------

def digest(*what):
    return hashlib.sha256(repr(what).encode()).hexdigest()[:24]


def sound_of(inst):
    """A SynthDef by what is in it, so that importing a new version of one is noticed."""
    if inst is None:
        return ""
    try:
        key = (str(inst.path), inst.path.stat().st_mtime_ns)
        if key not in _sounds:
            _sounds[key] = hashlib.sha256(inst.path.read_bytes()).hexdigest()[:24]
        return _sounds[key]
    except OSError:
        return ""


def timed(score, track, part):
    """The notes one playing of a cell sounds, voices and all, as [(seconds from its start, seconds held, note)]."""
    m = score.tempo_map
    start = float(part.start)
    zero = m.seconds(start)
    return [(m.seconds(start + e.beat) - zero, m.seconds(start + e.beat + e.hold) - m.seconds(start + e.beat), e)
            for e in score.sounding(track, part) if not e.sample or e.sample[0] == "replay"]


def notes_key(score, track, part, wet=False):
    """A digest of everything heard in one playing: the sound, each note and when it falls, what it replays, and its effects."""
    notes, more = timed(score, track, part), []
    if any(e.sample for _, _, e in notes):
        more.append(sorted({(e.sample[1], score.project.sounds.get(e.sample[1], {}).get("file")) for _, _, e in notes if e.sample}))
    if wet:
        m, start = score.tempo_map, float(part.start)
        more.append([(name, sound_of(score.effects[name]), [(round(m.seconds(start + a) - m.seconds(start), 5),
                                                              round(m.seconds(start + b) - m.seconds(start), 5), repr(sorted(v.items())))
                                                             for a, b, v in run], score.project.sounds.get(run[0][2].get("sound"), {}).get("file"))
                     for name, run in score.track_effects(track, part)])
    return digest(sound_of(score.library.get(track.instrument)), sorted(
        (round(at, 5), round(held, 5), e.pitch is not None and round(e.pitch, 6), sorted((k, round(float(v), 6)) for k, v in e.controls.items()),
         repr(e.glide), repr(e.moves)) + ((repr(e.sample),) if e.sample else ()) for at, held, e in notes), *more)


def code_key(score, track, section, wet=False):
    """A digest of what is written, leaving out the chance seed: a song that is performed afresh on every play has
    new notes each time, and its audio is then out of date only when this changes."""
    p = score.project
    plain = lambda code: re.sub(r"//.*", "", code).split()         # comments and spacing are not heard
    code = p.cell(track, section)
    more = [sorted((n, kept["file"]) for n, kept in p.sounds.items() if re.search(r"\\" + n + r"\b", code + track.code + p.setup + section.code))]
    own = [sound_of(effect) for name, effect in sorted(score.effects.items()) if name in p.synths]      # an effect imported afresh
    return digest(plain(p.setup), plain(p.form), p.tempo, p.bar_beats(section), section.bars, plain(section.code), plain(track.code),
                  plain(code), p.take(track, section), sound_of(score.library.get(track.instrument)), *(more if more[0] else []),
                  *(["wet"] if wet else []), *(own if wet and own else []))


# -- making takes ----------------------------------------------------------------

@dataclass
class Job:
    """One cell's rendering, worked out in full so that it can run away from the window."""
    track: int
    section: int
    source: str              # its code_key
    plays: list              # for each time the section plays, which take, or None where the track is silent
    keys: list               # each take's notes_key
    scores: list             # each take's (OSC score, seconds to render)
    spans: list              # how long the section lasts in each, in seconds
    beats: float             # how long the section was
    wet: bool = False        # whether the track's own effects are in it
    label: str = ""


def plan(score, track, section, wet=False):
    """Work out how to render a cell, with its track's own effects if wet. Raises Refused with the reason if it cannot be."""
    p, inst = score.project, score.library.get(track.instrument)
    if inst is None:
        raise Refused(f"{track.instrument} is not installed")
    parts = sorted((part for part in score.parts if part.section is section), key=lambda part: part.visit)
    if not parts:
        raise Silent(f"the form never plays {section.name}")
    plays, keys, scores, spans, treated = [None] * (parts[-1].visit + 1), [], [], [], False
    for part in parts:
        who = [w for w in (track, *score.voices(track)) if part.plays(w)]
        if not who:
            continue
        for w in who:
            if score.result(w, section, part).error:
                raise Refused("it has a mistake; mend it first")
        events = score.sounding(track, part)
        if not inst.routed and any(not e.sample for e in events):
            raise Refused(f"{inst.name} has no control called out, so its sound cannot be caught on its own")
        if any(e.sample and e.sample[0] == "replay" and e.sample[1] not in score.sounds() for e in events):
            raise Refused("it replays a recording, whose sound depends on the rest of the song")
        effects = score.track_effects(track, part)
        by = next((values["by"] for _, run in effects for _, _, values in run if values.get("by")), None)
        if wet and by:
            raise Refused(f"{by} shapes its sound, so with its effects it depends on another track; render it without them")
        treated = treated or bool(effects)
        key = notes_key(score, track, part, wet)
        if key not in keys:
            if len(keys) == MOST:
                raise Refused(f"it plays in more than {MOST} different ways over the song")
            keys.append(key)
            scores.append(write(inst, track, timed(score, track, part), score, part, wet))
            spans.append(score.tempo_map.seconds(part.end) - score.tempo_map.seconds(part.start))
        plays[part.visit] = keys.index(key)
    if not keys or not any(s for s in scores):
        raise Silent("nothing plays here")
    if wet and not treated:
        raise Refused("its track has no effects of its own here; those on a bus or the whole song are always left out")
    return Job(track.id, section.id, code_key(score, track, section, wet), plays, keys, scores, spans,
               float(p.section_beats(section)), bool(wet), f"{track.name}, {section.name}")


def write(inst, track, notes, score, part, wet=False):
    """The scsynth score for one take, or None if it has no notes: the instrument straight to the file, through its
    track's own effects if wet, with no strip and no limiter."""
    if not notes:
        return None
    mix, m = audio.Mix(), score.tempo_map
    group, chain = mix.node(), mix.node()
    mix.tracks[track.id], mix.chains[track.id] = (0, group, None), chain
    first = audio.definition_messages([inst.path, audio.DEFS / f"{audio.REPLAY}.scsyndef"])
    first += [audio.message("/g_new", group, 1, 0), audio.message("/g_new", chain, 1, 0)]
    replayed = {e.sample[1] for _, _, e in notes if e.sample}
    for i, (name, (found, seconds)) in enumerate(sorted(score.sounds().items())):
        if name in replayed:
            mix.sounds[name] = (audio.FIRST_TAKE + i, seconds)
            first.append(audio.message("/b_allocRead", audio.FIRST_TAKE + i, str(found)))
    start, zero = float(part.start), m.seconds(float(part.start))
    events, end = [], 0.0
    if wet:
        spb = lambda beat: m.seconds(beat + 1) - m.seconds(beat)
        for name, run in score.track_effects(track, part):
            if isinstance(run[0][2].get("sound"), str):
                sound, files = run[0][2]["sound"], score.sounds()
                if sound not in files:
                    continue
                if sound not in mix.prints:
                    mix.prints[sound] = audio.PRINTS + 4 * len(mix.prints)
                    first += sum(audio.imprinting(mix.prints[sound], files[sound][0], RATE), [])
            effect, run = score.effects[name], [(start + a, start + b, values) for a, b, values in run]
            first += audio.definition_messages([effect.path])
            node, msgs = mix.effect(("track", track.id), effect, run[0][2], {track.id: track}, lambda t: 1.0, spb(run[0][0]))
            events.append((m.seconds(run[0][0]) - zero, msgs))
            events += [(at - zero, msgs) for at, msgs in mix.changes(effect, node, run, m, spb)]
            if run[-1][1] < float(part.end) - 1e-9:         # one that lasts to the end goes on over what rings after it
                off, free = mix.closing(effect, node)
                at = m.seconds(run[-1][1]) - zero
                events += [(at, off)] + ([(at + audio.FX_TAIL, free)] if free else [])
    for at, held, e in notes:
        if e.sample:
            events.append((at, mix.sample(track, e, 1.0, at, held)[1]))
            end = max(end, at + held)
            continue
        on, off = mix.note(track, inst, e, 1.0, 0)
        events.append((at, on))
        events += [(m.seconds(start + e.beat + after) - zero, msgs) for after, msgs in mix.bends]
        if off:
            events.append((at + held, off))
        end = max(end, at + held)
    events.sort(key=lambda x: x[0])
    return audio.osc_score(first, events, end + RING), end + RING


def read(path, seconds=None):
    """The samples of a stereo WAV of floats, as scsynth writes it: (rate, array of left, right, left, ...). `seconds`: about
    how much of it to read, from the start."""
    with open(path, "rb") as f:
        data = f.read() if seconds is None else f.read(4096 + int(seconds * RATE) * 8)
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    at, rate, kind = 12, RATE, None
    while at + 8 <= len(data):
        name, size = data[at:at + 4], int.from_bytes(data[at + 4:at + 8], "little")
        body = at + 8
        if name == b"fmt ":
            kind = (int.from_bytes(data[body + 2:body + 4], "little"), int.from_bytes(data[body + 14:body + 16], "little"))
            rate = int.from_bytes(data[body + 4:body + 8], "little")
        elif name == b"data":
            if kind != (2, 32):
                raise ValueError("not a stereo file of floats")
            size = min(size, len(data) - body) // 8 * 8
            got = array.array("f", data[body:body + size])
            if sys.byteorder == "big":
                got.byteswap()
            return rate, got
        at = body + size + size % 2
    raise ValueError("the WAV file has no sound in it")


def wav(samples, rate=RATE):
    """A stereo WAV of floats, as bytes."""
    if sys.byteorder == "big":
        samples = array.array("f", samples)
        samples.byteswap()
    body = samples.tobytes()
    number = lambda n, size=4: n.to_bytes(size, "little")
    head = (number(3, 2) + number(2, 2) + number(rate) + number(rate * 8) + number(8, 2) + number(32, 2) + number(0, 2))
    facts = b"fmt " + number(len(head)) + head + b"fact" + number(4) + number(len(body) // 8)
    return b"RIFF" + number(4 + len(facts) + 8 + len(body)) + b"WAVE" + facts + b"data" + number(len(body)) + body


def trimmed(samples):
    """The sound without the silence after it."""
    step, end = 2 * 480, len(samples)
    while end > step:
        part = samples[end - step:end]
        if max(part) > QUIET or min(part) < -QUIET:
            break
        end -= step
    return samples[:end]


def faded(samples):
    """Fade the end of a sound that has not died away by itself, in place."""
    frames = min(int(FADE * RATE), len(samples) // 2)
    first = len(samples) - frames * 2
    for i in range(frames):
        level = 1 - (i + 1) / frames
        samples[first + 2 * i] *= level
        samples[first + 2 * i + 1] *= level


def run(job, folder):
    """Render a job's takes into a folder: what the project keeps about the cell. Can run in any thread."""
    takes = []
    for key, made, span in zip(job.keys, job.scores, job.spans):
        if made is None:                # a playing with no notes in it
            samples = array.array("f", bytes(8 * 480))
        else:
            osc, seconds = made
            with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp:
                out = Path(tmp) / "take.wav"
                audio.nrt(osc, out, RATE, seconds + audio.PREROLL, "float")
                samples = read(out)[1]
            samples = samples[int(audio.PREROLL * RATE) * 2:]
            whole, samples = len(samples), trimmed(samples)
            if len(samples) == whole:
                faded(samples)
        takes.append({"file": keep(samples, folder), "seconds": round(len(samples) / 2 / RATE, 5), "notes": key, "span": round(span, 6)})
    entry = {"takes": takes, "plays": job.plays, "source": job.source, "beats": job.beats}
    return dict(entry, wet=True) if job.wet else entry


def keep(samples, folder):
    """Write a sound into a folder, under a name that goes by what is in it: the name."""
    data = wav(samples)
    name = hashlib.sha256(data).hexdigest()[:24] + ".wav"
    target = Path(folder) / name
    if not target.exists():
        part = target.with_suffix(f".{uuid.uuid4().hex}.part")      # two cells alike may be written at once
        part.write_bytes(data)
        part.replace(target)
    return name


def named(entry, store):
    """The sound of a rendered cell's first playing, for replay( ): cut, or filled out with silence, to exactly as long
    as its section, so that its slices fall on the beat. What the project keeps of it. Raises Refused if it is missing."""
    take = entry["takes"][next((n for n in entry["plays"] if n is not None), 0)]
    found = store.find(take["file"])
    if found is None:
        raise Refused("its audio is missing")
    samples = read(found)[1]
    whole = max(1, round(take.get("span", take["seconds"]) * RATE)) * 2
    samples = samples[:whole] if len(samples) >= whole else samples + array.array("f", bytes(4 * (whole - len(samples))))
    return {"file": keep(samples, store.work), "seconds": round(whole / 2 / RATE, 6)}


def sound_formed(name, kept):
    try:
        return (bool(SAID.match(name)) and bool(NAME.match(kept["file"])) and isinstance(kept["seconds"], (int, float))
                and 0 < kept["seconds"] < 86400)
    except (KeyError, TypeError):
        return False


def well_formed(entry):
    """Whether what a project file says about a rendered cell can be used. File names go no further than its folder."""
    try:
        takes, plays = entry["takes"], entry["plays"]
        return (isinstance(entry["source"], str) and isinstance(entry["beats"], (int, float)) and isinstance(plays, list) and bool(takes) and
                all(isinstance(t["file"], str) and NAME.match(t["file"]) and isinstance(t["notes"], str) and
                    isinstance(t["seconds"], (int, float)) and 0 < t["seconds"] < 86400 and
                    isinstance(t.get("span", 1), (int, float)) and 0 < t.get("span", 1) < 86400 for t in takes) and
                all(n is None or isinstance(n, int) and 0 <= n < len(takes) for n in plays))
    except (KeyError, TypeError):
        return False


# -- the files -------------------------------------------------------------------

class Store:
    """Where a project's sound files are: beside it once it is saved, and until then in a folder for this sitting."""

    def __init__(self, path=None):
        self.work = Path(tempfile.mkdtemp(prefix="tesserae-audio-"))
        atexit.register(shutil.rmtree, self.work, True)
        self.shapes = {}         # file name -> its outline, for drawing
        self.opened(path)

    @staticmethod
    def beside(path):
        path = Path(path)
        return path.with_name(path.stem + ".audio")

    def opened(self, path, names=()):
        """A project was opened: its files are beside it."""
        self.folder = self.beside(path) if path else None
        self.ours = set(names)           # the files in that folder that this project put there

    def find(self, name):
        for folder in (self.work, self.folder):
            if folder and (folder / name).is_file():
                return folder / name
        return None

    def save(self, path, names):
        """Put the files a project uses beside it: the names of any that could not be found. Called before the project is written."""
        folder, lost = self.beside(path), []
        for name in names:
            found = self.find(name)
            if found is None:
                lost.append(name)
            elif found.parent != folder and not (folder / name).is_file():
                folder.mkdir(exist_ok=True)
                shutil.copyfile(found, folder / name)
        return lost

    def saved(self, path, names):
        """The project is written: move away the files of its own that it has stopped using. Undo can still find them."""
        folder, names = self.beside(path), set(names)
        if folder == self.folder:
            for name in self.ours - names:
                if (folder / name).is_file():
                    if (self.work / name).exists():
                        (folder / name).unlink()
                    else:
                        shutil.move(str(folder / name), str(self.work / name))
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
            self.ours = names
        else:
            for name in self.ours - names:      # Save As leaves the old folder as it is, but undo may still want what was in it
                if (self.folder / name).is_file() and not (self.work / name).exists():
                    shutil.copyfile(self.folder / name, self.work / name)
            self.folder, self.ours = folder, names

    def shape(self, name, points=800):
        """A sound's outline, [(lowest, highest), ...] over its length, or None if it is missing."""
        if name not in self.shapes:
            found = self.find(name)
            if found is None:
                return None             # not remembered: it may come back
            try:
                samples = read(found)[1]
            except (OSError, ValueError):
                samples = ()
            step = max(2, (len(samples) // points + 1) // 2 * 2)
            self.shapes[name] = [(min(part), max(part)) for part in (samples[i:i + step] for i in range(0, len(samples), step))]
        return self.shapes[name]
