"""MIDI files, out and in.

Out: the notes a song plays, a MIDI track for each of its tracks, with its tempo, metres and the names of its sections.
In: a file's notes as ordinary cell code, written as Bake writes them, in a song of their own or in the one that is open.

MIDI holds notes and not sound. It has twelve pitches to the octave and 127 loudnesses, and calls a drum by a number."""

import math
import re
import struct
from bisect import bisect_right
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from . import bake, lang, soundfiles
from .model import Project
from .score import TempoMap

KINDS = (".mid", ".midi", ".kar", ".smf")
TICKS = 960             # to a beat, in what is written
STEP = Fraction(1, 4)   # beats between the tempos a glide is written as
LOUDEST = 100           # the velocity of each track's loudest note, and the one that is as loud as AMPS says when read
BLOCK = 8               # bars to a section, where the file does not say where its sections are
LONG = 32               # and the most in one where it does
TEMPOS = 16             # changes of tempo that sections are divided at; more, and it is a tempo that moves all the time
BIGGEST = 16 << 20      # bytes
SHORTEST = Fraction(1, 32)
DRUMS = 9               # the channel that is for drums, counting from 0
# Drums by their General MIDI numbers: what each is called here, the first of its numbers, what in a name says it is one, and
# the instrument that plays it.
KIT = (("kick", (36, 35), r"kick|kik|\bbd\b|thud|bassdrum", "kick808"),
       ("snare", (38, 40), r"snare|\bsd\b|crack", "snareElectro"),
       ("clap", (39,), r"clap", "clapOto309"),
       ("rim", (37,), r"\brim|stick", "snareElectro"),
       ("openHat", (46,), r"open", "hihat1"),
       ("hat", (42, 44), r"hat|\bhh\b|tick", "hihatElectro"),
       ("cymbal", (49, 51, 52, 53, 55, 57, 59), r"cymbal|crash|ride", "cymbal808"),
       ("tom", (45, 41, 43, 47, 48, 50), r"\btom", "sosTom"),
       ("perc", (60,), r"", "frameDrum"))
# Instruments for General MIDI's programs, by the first of each run of them.
PROGRAMS = ((0, "piano", "everythingRhodes"), (8, "bells", "musicBox"), (12, "marimba", "modalMarimba"), (14, "bells", "tubularBell"),
            (16, "organ", "organDonor"), (24, "guitar", "pluck"), (32, "bass", "moogBass"), (40, "strings", "strings"), (56, "brass", "cs80leadMH"),
            (64, "wind", "boustroTone"), (80, "lead", "boustroSH101PWM"), (88, "pad", "superSaw"), (96, "synth", "boustroTone"),
            (104, "pluck", "pluck"), (112, "perc", "frameDrum"), (120, "effects", "boustroTone"))
USUAL = "boustroTone"
# How loud a note of velocity LOUDEST is on each of those. Their own defaults are more than 30 dB apart: these were measured,
# so that a song comes in with its parts in balance.
AMPS = {"boustroSH101PWM": 0.25, "boustroTone": 0.07, "clapOto309": 0.47, "cs80leadMH": 0.24, "cymbal808": 0.54, "everythingRhodes": 0.24,
        "frameDrum": 0.5, "hihat1": 0.18, "hihatElectro": 0.3, "kick808": 0.67, "modalMarimba": 0.22, "moogBass": 0.25, "musicBox": 0.25,
        "organDonor": 0.6, "pluck": 0.1, "snareElectro": 1.3, "sosTom": 0.3, "strings": 0.6, "superSaw": 0.45, "tubularBell": 0.025}


class MidiError(Exception):
    """Why a file cannot be read, or a song cannot be written."""


# -- writing -------------------------------------------------------------------------

def quantity(n):
    """A number as MIDI writes lengths of time: seven bits to a byte, all but the last marked."""
    out = [n & 0x7F]
    while n > 0x7F:
        n >>= 7
        out.append(0x80 | n & 0x7F)
    return bytes(reversed(out))


def chunk(events):
    """A track from [(tick, which goes first at the same one, bytes)]."""
    out, at = [], 0
    for tick, _, data in sorted(events, key=lambda e: e[:2]):
        out.append(quantity(tick - at) + data)
        at = tick
    data = b"".join(out)
    return b"MTrk" + struct.pack(">I", len(data)) + data


def said(kind, data):
    return bytes([0xFF, kind]) + quantity(len(data)) + data


def ticks(beats):
    return max(0, int(Fraction(beats).limit_denominator(1 << 20) * TICKS + Fraction(1, 2)))


def signature(beats):
    """A bar of so many beats as (upper, power of two of the lower), or None if there is no such time signature."""
    for power in range(2, 7):
        upper = Fraction(beats).limit_denominator(64) * 2 ** power / 4
        if upper.denominator == 1 and 0 < upper < 256 and abs(float(beats) - float(upper) * 4 / 2 ** power) < 1e-9:
            return int(upper), power
    return None


def drum_of(track, inst, pitched):
    """The number of the drum a track is, or None if it plays notes."""
    if pitched and not (inst and inst.group == "drums"):
        return None
    split = lambda name: re.sub(r"([a-z])([A-Z])", r"\1 \2", name).replace("_", " ").lower()
    for name in (track.name, track.instrument):
        for _, numbers, words, _ in KIT[:-1]:
            if re.search(words, split(name)):
                return numbers[0]
    return KIT[-1][1][0]


def pieces(tempo, first, last):
    """[(beat, bpm)]: a tempo map as steps, each of which takes as long as what it stands for."""
    out = []
    for a, b, start, end in tempo.segments:
        a, b = max(a, first), min(b, last)
        if a >= b and out:
            continue
        many = 1 if start == end else max(1, math.ceil((b - a) / float(STEP)))
        for i in range(many):
            x, y = a + (b - a) * i / many, a + (b - a) * (i + 1) / many
            bpm = start if start == end else 60 * (y - x) / (tempo.seconds(y) - tempo.seconds(x))
            if not out or abs(out[-1][1] - bpm) > 1e-6:
                out.append((x, bpm))
    return out


def gathered(project, score, first=None, last=None):
    """The notes each track plays between two beats, or in the whole song: ([(track, [(beat from the first, beats held, the
    note)])], [(a track's name, why it has none)])."""
    first, last = Fraction(first or 0), Fraction(score.length if last is None else last)
    given, left = [], []
    for track in project.tracks:
        if not project.audible(track):
            left.append((track.name, "muted" if track.mute else "another track is soloed"))
            continue
        found, sounds = [], False
        for part in score.parts:
            if part.start < last and part.end > first:
                for e in score.sounding(track, part):
                    at = part.start + Fraction(e.beat).limit_denominator(1 << 20)
                    if e.sample:
                        sounds = True
                    elif first <= at < last:
                        found.append((at - first, min(Fraction(e.hold).limit_denominator(1 << 20), last - at), e))
        if found:
            given.append((track, sorted(found, key=lambda x: x[:2])))
        else:
            left.append((track.name, "it plays recordings, which are not notes" if sounds else "nothing plays on it"))
    return given, left


def write(path, project, score, library, name="", span=None):
    """Write the song's notes, or those that start in `span` of it, to a file. Returns (how many notes, [(a track's name, why
    it is not there)], [a sentence on what MIDI could not hold])."""
    first, last = (Fraction(span[0]), Fraction(span[1])) if span else (Fraction(0), Fraction(score.length))
    if last <= first:
        raise MidiError("there is nothing in it to write")
    events = [(0, 0, said(3, name.encode()))] if name else []
    for beat, bpm in pieces(score.tempo_map, float(first), float(last)):
        events.append((ticks(max(0.0, beat - float(first))), 1, said(0x51, struct.pack(">I", min(0xFFFFFF, round(60e6 / bpm)))[1:])))
    parts, metre, unsaid = sorted(score.parts, key=lambda q: q.start), None, False
    for part in parts:
        if part.end <= first or part.start >= last:
            continue
        at, beats = ticks(max(part.start - first, 0)), project.bar_beats(part.section)
        if beats != metre:
            sign = signature(beats)
            unsaid = unsaid or not sign
            if sign:
                events.append((at, 2, said(0x58, bytes([*sign, 24, 8]))))
            metre = beats
        events.append((at, 3, said(6, part.section.name.encode())))
    events.append((ticks(last - first), 9, said(0x2F, b"")))
    chunks, many = [chunk(events)], 0
    given, left = gathered(project, score, first, last)
    moved = slid = 0
    channels = [c for c in range(16) if c != DRUMS]
    for track, found in given:
        inst = library.get(track.instrument)
        usual = float((inst.controls.get("amp") or (1.0,))[0]) if inst else 1.0
        loud = [abs(float(e.controls.get("amp", usual))) for _, _, e in found]
        top = max(loud) or 1.0
        drum = drum_of(track, inst, any(e.pitch is not None for _, _, e in found))
        channel = DRUMS if drum is not None else channels[len(chunks) % len(channels) - 1]
        sounding, notes = {}, []            # one key can only be down once: struck again, the note before it ends there
        for (at, hold, e), amp in zip(found, loud):
            slid += bool(e.glide or e.moves)
            pitch = drum if drum is not None else e.pitch if e.pitch is not None else 60
            key = max(0, min(127, math.floor(pitch + 0.5)))
            moved += drum is None and abs(pitch - key) > 0.005
            start, end = ticks(at), max(ticks(at + hold), ticks(at) + 1)
            before = sounding.get(key)
            if before is not None and notes[before][1] > start:
                if notes[before][0] == start:           # the same note twice at once is the louder and the longer of them
                    notes[before][1], notes[before][3] = max(end, notes[before][1]), max(notes[before][3], amp)
                    continue
                notes[before][1] = start
            sounding[key] = len(notes)
            notes.append([start, end, key, amp])
        events = [(0, 0, said(3, track.name.encode()))]
        for start, end, key, amp in notes:
            strength = max(1, min(127, round(LOUDEST * math.sqrt(amp / top))))
            events += [(start, 5, bytes([0x90 | channel, key, strength])), (end, 4, bytes([0x80 | channel, key, 0]))]
        events.append((max(ticks(last - first), max(n[1] for n in notes)), 9, said(0x2F, b"")))
        chunks.append(chunk(events))
        many += len(notes)
    if not many:
        raise MidiError("it has no notes" + (": " + "; ".join(f"{who} ({why})" for who, why in left[:4]) if left else ""))
    told = []
    if moved:
        told.append(f"{moved} note{'s' if moved != 1 else ''} between two semitones went to the nearer, since MIDI has no other pitches")
    if slid:
        told.append(f"{slid} note{'s' if slid != 1 else ''} that slide or change as they sound are written without that")
    if unsaid:
        told.append("a bar that no time signature can say is not marked")
    Path(path).write_bytes(b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), TICKS) + b"".join(chunks))
    return many, left, told


# -- reading -------------------------------------------------------------------------

@dataclass
class Voice:
    """The notes of one channel of one track in a file."""
    name: str
    channel: int
    program: int = None
    notes: list = field(default_factory=list)       # (beat, beats held, number, velocity)


@dataclass
class File:
    voices: list
    tempos: list            # (beat, bpm)
    metres: list            # (beat, beats to the bar)
    marks: list             # (beat, name)
    length: Fraction        # beats
    bent: bool = False      # whether it bends notes, which is not read


def number(data, at):
    n = 0
    for i in range(4):
        n = n << 7 | data[at + i] & 0x7F
        if not data[at + i] & 0x80:
            return n, at + i + 1
    raise MidiError("it is damaged")


def text_of(data):
    try:
        text = data.decode("utf8")
    except UnicodeDecodeError:
        text = data.decode("latin1")
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:80]


def read(path):
    """The notes in a MIDI file, and what it says of time: a File. Raises MidiError with the reason if it cannot be read."""
    path = Path(path)
    try:
        if path.stat().st_size > BIGGEST:
            raise MidiError("it is too large to be a song")
        data = path.read_bytes()
    except OSError as e:
        raise MidiError(e.strerror or "it could not be read") from None
    start = data.find(b"MThd", 0, 64) if data[:4] == b"RIFF" else 0         # some are wrapped in another kind of file
    if start < 0 or data[start:start + 4] != b"MThd" or len(data) < start + 14:
        raise MidiError("it is not a MIDI file")
    size, kind, _, division = struct.unpack(">IHHH", data[start + 4:start + 14])
    if kind > 1:
        raise MidiError("it holds several songs, which tesserae cannot read")
    if division & 0x8000 or not division:
        raise MidiError("it is timed in film frames and not in beats, which tesserae cannot read")
    found, at, order = File([], [], [], [], Fraction(0)), start + 8 + size, 0
    ends = []
    while at + 8 <= len(data):
        name, size = data[at:at + 4], struct.unpack(">I", data[at + 4:at + 8])[0]
        if name == b"MTrk":
            try:
                ends.append(one(data[at + 8:at + 8 + size], division, found, order))
            except (IndexError, struct.error):
                raise MidiError("it is damaged") from None
            order += 1
        at += 8 + size
    found.voices = [v for v in found.voices if v.notes]
    if not found.voices:
        raise MidiError("there are no notes in it")
    for v in found.voices:
        v.notes.sort(key=lambda n: (n[0], n[2]))
    last = max(b + h for v in found.voices for b, h, _, _ in v.notes)
    end = Fraction(max(ends), division)
    found.length = end if last <= end <= last + 32 else last        # some have an end put far beyond their last note
    for name in ("tempos", "metres"):       # sorted, with the last word on any one beat, and the usual before the first
        kept = dict(sorted(getattr(found, name), key=lambda x: x[0]))
        kept = {0: 120.0 if name == "tempos" else Fraction(4), **kept}
        out = []
        for beat, value in sorted(kept.items()):
            if not out or out[-1][1] != value:
                out.append((Fraction(beat), value))
        setattr(found, name, out)
    found.marks = [(b, n) for b, n in sorted(dict(sorted(found.marks, key=lambda x: x[0])).items()) if b < found.length]
    return found


def one(data, division, found, order):
    """Read one track of a file into what has been found. Returns the tick it ends on."""
    at = tick = status = 0
    title, voices, down, held, pedal = "", {}, {}, {}, set()

    def voice(channel):
        if channel not in voices:
            voices[channel] = Voice("", channel)
        return voices[channel]

    def stop(channel, start, key, strength):
        length = max(tick - start, 1)
        voice(channel).notes.append((Fraction(start, division), Fraction(length, division), key, strength))
    while at < len(data):
        wait, at = number(data, at)
        tick += wait
        if data[at] & 0x80:
            status = data[at]
            at += 1
        elif status < 0x80 or status >= 0xF0:
            raise MidiError("it is damaged")
        if status == 0xFF:
            kind = data[at]
            size, at = number(data, at + 1)
            body, at = data[at:at + size], at + size
            beat = Fraction(tick, division)
            if kind == 0x2F:
                break
            if kind == 3 and not title:
                title = text_of(body)
            elif kind == 0x51 and len(body) >= 3 and any(body[:3]):
                found.tempos.append((beat, round(60e6 / int.from_bytes(body[:3], "big"), 3)))
            elif kind == 0x58 and len(body) >= 2 and body[0] and body[1] <= 6:
                found.metres.append((beat, Fraction(body[0] * 4, 2 ** body[1])))
            elif kind == 6 and text_of(body):
                found.marks.append((beat, text_of(body)))
            continue
        if status in (0xF0, 0xF7):
            size, at = number(data, at)
            at += size
            continue
        kind, channel, a = status & 0xF0, status & 0x0F, data[at]
        b = data[at + 1] if kind not in (0xC0, 0xD0) else 0
        at += 1 if kind in (0xC0, 0xD0) else 2
        if a > 127 or b > 127:
            raise MidiError("it is damaged")
        key = (channel, a)
        if kind == 0x90 and b:
            for start, strength in held.pop(key, ()):           # the pedal was holding it, and it is struck again
                stop(channel, start, a, strength)
            down.setdefault(key, []).append((tick, b))
        elif kind in (0x80, 0x90):
            if down.get(key):
                struck = down[key].pop(0)
                if channel in pedal:
                    held.setdefault(key, []).append(struck)
                else:
                    stop(channel, struck[0], a, struck[1])
        elif kind == 0xB0 and a == 64:
            if b >= 64:
                pedal.add(channel)
            else:
                pedal.discard(channel)
                for c, k in [x for x in held if x[0] == channel]:
                    for start, strength in held.pop((c, k)):
                        stop(c, start, k, strength)
        elif kind == 0xC0 and voice(channel).program is None:
            voice(channel).program = a
        elif kind == 0xE0 and (b << 7 | a) != 8192:
            found.bent = True
    for some in (down, held):               # those that never were let go
        for (channel, key), struck in some.items():
            for start, strength in struck:
                stop(channel, start, key, strength)
    for v in voices.values():
        v.name = title if len([x for x in voices.values() if x.notes]) == 1 else ""     # a name for several is nobody's
        found.voices.append(v)
    return tick


# -- as tracks -----------------------------------------------------------------------

@dataclass
class Part:
    """What one track is to be."""
    name: str
    instrument: str
    notes: list             # (beat, beats held, pitch or None, velocity)


def program(n):
    return next((name, inst) for first, name, inst in reversed(PROGRAMS) if n >= first)


def parts_of(found, library, taken=()):
    """The tracks a file makes: one for each channel, and for a drum kit, one for each kind of drum."""
    out, taken = [], set(taken)

    def add(name, instrument, notes):
        name = soundfiles.name_for(name.replace(".", " ").replace("/", " ") or "part", taken)
        taken.add(name)
        out.append(Part(name, instrument if instrument in library else USUAL if USUAL in library else next(iter(sorted(library)), USUAL), notes))
    for v in found.voices:
        if v.channel == DRUMS:
            kinds = {}
            for beat, hold, key, strength in v.notes:
                kind = next((k for k in KIT if key in k[1]), KIT[-1])
                inst = library.get(kind[3])
                tuned = kind[0] in ("tom", "perc") and inst and inst.pitched
                kinds.setdefault(kind, []).append((beat, STEP, key if tuned else None, strength))
            for kind in sorted(kinds, key=KIT.index):
                add(v.name if len(kinds) == 1 and v.name else kind[0], kind[3], kinds[kind])
            continue
        name, inst = program(v.program) if v.program is not None else ("", USUAL)
        if v.program is None and re.search(r"bass", v.name, re.I):
            inst = "moogBass"
        add(v.name or name or f"part {len(out) + 1}", inst, v.notes)
    return out


def lined_up(notes, grid):
    """Notes moved to the nearest of a grid: none leaves them as they are, or else the beats between its lines, one or more."""
    if not grid:
        return notes
    near = lambda x: min((round(x / g) * g for g in grid), key=lambda y: abs(y - x))
    out = {}
    for beat, hold, pitch, strength in notes:
        at = near(beat)
        length = max(near(hold), min(grid))
        was = out.get((at, pitch))
        out[at, pitch] = (at, max(length, was[1]) if was else length, pitch, max(strength, was[3]) if was else strength)
    return sorted(out.values(), key=lambda n: (n[0], n[2] or 0))


def code_of(notes, beats, inst):
    """A cell of so many beats that plays some notes, with beats from its start: (its code, the notes
    themselves, how many are too low to be named)."""
    usual = float((inst.controls.get("amp") or (0,))[0]) if inst else 0.0
    usual = usual and AMPS.get(inst.name, usual)
    events, low = [], 0
    for beat, hold, pitch, strength in notes:
        if pitch is not None and pitch < 12:
            low += 1
            continue
        own = {"amp": round(usual * (strength / LOUDEST) ** 2, 4)} if usual else {}
        events.append(lang.Event(beat, max(hold, SHORTEST), pitch if inst is None or inst.pitched else None, own))
    return (bake.phrase(events, beats) if events else ""), events, low


def word(name, taken):
    """A section's name that the form can say: "verse 1" is Verse1."""
    said = "".join(w[0].upper() + w[1:] for w in re.findall(r"[A-Za-z0-9]+", name))[:32]
    said = said if said[:1].isalpha() else "Part" + said
    if said in lang.RESERVED or lang.note_name(said):
        said = "Part" + said
    tried, n = said, 2
    while tried in taken or tried in lang.RESERVED or lang.note_name(tried):
        tried, n = f"{said}_{n}", n + 1
    return tried


def letters():
    """Names for sections that have none. L and R turn a playhead, so in a form they would not play anything."""
    yield from (c for c in map(chr, range(65, 91)) if c not in lang.RESERVED and not lang.note_name(c))
    n = 27
    while True:
        yield f"Part{n}"
        n += 1


def bars_of(found):
    """Where each bar begins, and the last ends: ([beats], [the beats to each bar])."""
    lines, sizes, metres = [Fraction(0)], [], found.metres
    last = max(b for v in found.voices for b, *_ in v.notes)
    changes = [b for b, _ in metres]
    while lines[-1] <= last or lines[-1] + STEP < found.length:     # a note let go just past a bar line does not need another
        size = metres[bisect_right(changes, lines[-1]) - 1][1]
        ahead = next((b for b in changes if b > lines[-1]), None)
        if ahead is not None and ahead < lines[-1] + size:          # a metre that changes part-way through a bar cuts it short
            size = ahead - lines[-1]
        lines.append(lines[-1] + size)
        sizes.append(size)
        if len(sizes) > 5000:
            raise MidiError("it is too long")
    return lines, sizes


def tempo_in(tempos, start, end):
    """The tempo of a section: (bpm, beats to get there or 0, whether that is all it does). Many small steps one way are a glide. Any other
    moving about is its average, so that the section lasts as long as it does in the file."""
    before = [bpm for b, bpm in tempos if b < start]
    inside = [(b, bpm) for b, bpm in tempos if start <= b < end]
    first = inside[0][1] if inside and inside[0][0] == start else before[-1]
    if len(inside) < 2 and (not inside or inside[0][0] == start):
        return first, 0, True
    if len(inside) >= 4 and inside[0][0] == start and all(b[0] - a[0] <= 1 for a, b in zip(inside, inside[1:])):
        speeds = [bpm for _, bpm in inside]
        ahead = next(((b, bpm) for b, bpm in tempos if b >= end), None)
        to = ahead if ahead and ahead[0] == end else inside[-1]
        true, glide = (TempoMap(inside[0][1], [(b - start, bpm, 0) for b, bpm in inside]),
                       TempoMap(before[-1] if before else first, [(0, to[1], to[0] - start)]))
        if speeds in (sorted(speeds), sorted(speeds, reverse=True)) and all(
                abs(true.seconds(x) - glide.seconds(x)) < 0.05 for x in ((end - start) * i / 8 for i in range(1, 9))):
            return round(to[1], 3), to[0] - start, True
    whole = TempoMap(first, [(b - start, bpm, 0) for b, bpm in inside]).seconds(end - start)
    return round(float(end - start) * 60 / whole, 3), 0, False


def song(found, library, grid=None, only=None):
    """A project of its own from a file: (the Project, [a sentence on what it could not keep]). only: which of its tracks."""
    p, told = Project(), []
    parts = [q for i, q in enumerate(parts_of(found, library)) if only is None or i in only]
    if not parts:
        raise MidiError("no track of it was chosen")
    lines, sizes = bars_of(found)
    first = sizes[0]
    p.beats_per_bar = int(first) if first.denominator == 1 else 4
    p.tempo = found.tempos[0][1]
    where, cuts = {line: i for i, line in enumerate(lines[:-1])}, {0}
    cuts |= {i for i in range(1, len(sizes)) if sizes[i] != sizes[i - 1]}
    marks = {where[b]: name for b, name in found.marks if b in where}
    cuts |= set(marks)
    beats = [b for b, _ in found.tempos]
    apart = [beats[0] - 9, *beats, beats[-1] + 9]       # where a tempo starts or stops moving, and not each step on the way
    turns = {where[b] for a, b, c in zip(apart, beats, apart[2:]) if b in where and max(b - a, c - b) >= 2}
    if len(turns) <= TEMPOS:
        cuts |= turns
    whole, most, at = sorted(cuts) + [len(sizes)], LONG if marks else BLOCK, []
    for a, b in zip(whole, whole[1:]):
        at += list(range(a, b, BLOCK if b - a > most else b - a))
    at.append(len(sizes))
    speeds = [tempo_in(found.tempos, lines[a], lines[b]) for a, b in zip(at, at[1:])]
    if not all(kept for _, _, kept in speeds):
        told.append("its tempo moves inside sections, and each of those has the average instead")
    if not speeds[0][1]:
        p.tempo = speeds[0][0]
    steady = len({(bpm, over) for bpm, over, _ in speeds}) == 1 and not speeds[0][1]
    tracks = []
    for q in parts:
        q.notes = lined_up(q.notes, grid)
        tracks.append(p.add_track(q.instrument, q.name))
    known, order, names, taken, low, mark = {}, [], letters(), set(), 0, ""
    starts = [lines[i] for i in at[:-1]]
    dealt = [[[] for _ in starts] for _ in parts]
    for k, q in enumerate(parts):
        for beat, hold, pitch, strength in q.notes:
            i = bisect_right(starts, beat) - 1
            dealt[k][i].append((beat - starts[i], hold, pitch, strength))
    for i, (a, b) in enumerate(zip(at, at[1:])):
        mark = marks.get(a, mark)
        size, length = sizes[a], lines[b] - lines[a]
        key = (mark, size, b - a, speeds[i][:2], speeds[i - 1][0] if i and speeds[i][1] else None, tuple(tuple(d[i]) for d in dealt))
        if key not in known:
            name = word(mark, taken) if mark else next(names)
            taken.add(name)
            s = known[key] = p.add_section(name, b - a)
            s.beats = 0 if size == p.beats_per_bar else float(size)
            if not steady:
                bpm, over, _ = speeds[i]
                s.code = f"tempo({bake.amount(bpm)}" + (f", beats: {bake.ratio(over)}" if over else "") + ")\n"
            for track, d in zip(tracks, dealt):
                code, _, lost = code_of(d[i], length, library.get(track.instrument))
                low += lost
                p.set_cell(track, s, code)
        order.append(known[key])
    if len(order) != len(known):            # what is played again is written once
        p.form = "// the order they were in the file: what comes again there is one section here\n" + " | ".join(s.name for s in order) + " | @\n"
    return p, told + lost_of(found, low)


def lost_of(found, low):
    return (["its pitch bends were left out"] if found.bent else []) + \
        ([f"{low} note{'s' if low != 1 else ''} below C0 {'were' if low != 1 else 'was'} left out"] if low else [])


def into(project, score, found, library, section=None, grid=None, only=None):
    """Add a file's tracks to a project, from one of its sections on, and sections at the end if there are too few. Returns
    (the new tracks, [the new sections], [what it could not keep])."""
    parts = [q for i, q in enumerate(parts_of(found, library, {t.name for t in project.tracks})) if only is None or i in only]
    if not parts:
        raise MidiError("no track of it was chosen")
    sections = project.sections[project.sections.index(section) if section else 0:]
    for q in parts:
        q.notes = lined_up(q.notes, grid)
    last, end, new = max(n[0] for q in parts for n in q.notes), sum(project.section_beats(s) for s in sections), []
    while end <= last:
        taken = {s.name for s in project.sections}
        own = project.beats_per_bar
        s = project.add_section(next(n for n in letters() if n not in taken), min(BLOCK, int((last - end) // own) + 1))
        new.append(s)
        sections.append(s)
        end += project.section_beats(s)
    tracks, low = [], 0
    for q in parts:
        track = project.add_track(q.instrument, q.name)
        tracks.append(track)
        start = Fraction(0)
        for s in sections:
            length = Fraction(project.section_beats(s))
            some = [(b - start, h, pitch, strength) for b, h, pitch, strength in q.notes if start <= b < start + length]
            low += put(project, score, track, s, some, library)
            start += length
    return tracks, new, lost_of(found, low)


def put(project, score, track, section, notes, library):
    """Give a cell some notes, so that they play as they are whatever swing or lateness is set for the song. Returns how many
    are too low."""
    code, want, low = code_of(notes, project.section_beats(section), library.get(track.instrument))
    project.set_cell(track, section, code)
    if code:
        heard = lambda events: sorted((round(float(e.beat), 6), e.pitch or 0, round(e.controls.get("amp", 0), 4)) for e in events)
        got = score.result(track, section)
        if not got.error and heard(got.events) != heard(want):
            project.set_cell(track, section, "swing(50) | loose(0) | accent(1) | set(late: 0) | " + code)
    return low


def fill(project, score, found, library, track, section, grid=None, only=None):
    """Put a file's one track in a cell that is there. Returns (how many notes, how many came after its end, what was lost)."""
    parts = [q for i, q in enumerate(parts_of(found, library)) if only is None or i in only]
    if len(parts) != 1:
        raise MidiError("it has more than one track, and a cell holds one")
    notes, length = lined_up(parts[0].notes, grid), project.section_beats(section)
    inside = [n for n in notes if n[0] < length]
    if not inside:
        raise MidiError("none of its notes come soon enough to be in that cell")
    project.set_audio(track, section, None)
    low = put(project, score, track, section, inside, library)
    return len(inside), len(notes) - len(inside), lost_of(found, low)
