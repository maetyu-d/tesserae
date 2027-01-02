"""Sound: a private scsynth, spoken to in OSC, live or rendered to a file."""

import array
import atexit
import errno
import heapq
import math
import operator
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

DEFS = Path(__file__).resolve().parent / "defs"
STRIP, LIMITER = "tesseraeStrip", "tesseraeLimiter"
RECORD, REPLAY = "tesseraeRecord", "tesseraeReplay"
TAKE, STREAM = "tesseraeTake", "tesseraeStream"
OWN = (STRIP, LIMITER, RECORD, REPLAY, TAKE, STREAM)
TRACE = "tesseraeTrace"         # for a film: how loud each track is, all the way along
FILE, WEIGH = "tesseraeFile", "tesseraeWeigh"       # for writing an export out, and measuring it
TAPE = 1003           # the group the recorders run in: after everything else, before the limiter
# Between the notes and the limiter, in this order: each track's effects, the track strips, each bus's
# effects, the bus strips, and the effects on the whole song.
FXS, BUSFX, BUSSTRIPS, ALLFX = 1004, 1005, 1006, 1007
WET = 1008            # cells rendered with their track's effects in them: after those effects, before the strips
LIMIT = 0.95          # the limiter lets nothing past this
# Control buses for the meters: the song's left and right as they reach the limiter, then one for each strip.
METER_SONG, FIRST_METER = 0, 8
FIRST_SHARED = 512    # the first bus that tracks share
FX_TAIL = 8.0         # seconds an effect is left to ring after its code stops playing
BUFFERS = 64          # recordings kept at once; the oldest is written over
LONGEST = 60.0        # seconds in one recording
FIRST_TAKE, MOST_BUFFERS = 64, 8192      # buffers after the recordings' hold cells rendered to audio
TAKE_RATE = 48000     # frames a second in their files
LONG = 10.0           # seconds: one longer than this is read from disk as it plays, not held in memory
CUE = 65536           # frames read ahead of one that is
AHEAD = 2.0           # seconds before one starts that it is made ready
JOIN = 0.25           # seconds it takes to join one part-way
LATE = 0.02           # seconds the limiter holds everything back
PREROLL = 3200 / 48000      # seconds before the first note of a cell being rendered: a whole number of blocks
NTP = 2208988800
ROOT, SOURCES, STRIPS = 1000, 1001, 1002
FIRST_BUS = 32
WIRES = 256           # connections a SynthDef may have inside it at once: vocode needs more than scsynth's usual 64
PRINTS = 6144         # recordings made ready for imprint( ) begin here, four buffers each
IMPRINT, PART = 6.0, 2048       # seconds of a recording that are used, and the size of the parts it is worked in
NOWHERE = 30          # a bus that nothing plays into
LOOKAHEAD = 0.18      # seconds of notes sent ahead of the clock
SWIFT = 0.04           # seconds from a trigger to what it starts: the server acts some way ahead of the clock, and must hear first
CLOSING = 0.15        # seconds a long sound fades over when the song ends
WORTH = 0.25          # seconds that must be left of a sound for it to be joined part-way
JOINED = 0.01         # seconds it then fades in over, and that one it takes the place of fades out over
TAIL = 4.0            # seconds rendered after the last bar


class AudioError(Exception):
    pass


# -- OSC -----------------------------------------------------------------------

def _pad(b):
    return b + b"\0" * (-len(b) % 4)


def message(address, *args):
    tags, body = ",", b""
    for a in args:
        if isinstance(a, bool):
            a = int(a)
        if isinstance(a, int):
            tags, body = tags + "i", body + struct.pack(">i", a)
        elif isinstance(a, float):
            tags, body = tags + "f", body + struct.pack(">f", a)
        elif isinstance(a, str):
            tags, body = tags + "s", body + _pad(a.encode() + b"\0")
        elif isinstance(a, (bytes, bytearray, memoryview)):
            tags, body = tags + "b", body + struct.pack(">i", len(a)) + _pad(bytes(a))
        else:
            raise TypeError(f"cannot send {a!r}")
    return _pad(address.encode() + b"\0") + _pad(tags.encode() + b"\0") + body


def bundle(seconds, messages, epoch=NTP):
    """Messages to run together at `seconds` (Unix time live; from zero when rendering)."""
    stamp = int((seconds + epoch) * (1 << 32)) if seconds is not None else 1
    return b"#bundle\0" + struct.pack(">Q", stamp) + b"".join(struct.pack(">i", len(m)) + m for m in messages)


def decode(data):
    end = data.index(b"\0")
    address = data[:end].decode()
    pos = (end + 4) & ~3
    end = data.index(b"\0", pos)
    tags = data[pos + 1:end].decode()
    pos = (end + 4) & ~3
    args = []
    for t in tags:
        if t == "i":
            args.append(struct.unpack_from(">i", data, pos)[0]); pos += 4
        elif t == "f":
            args.append(struct.unpack_from(">f", data, pos)[0]); pos += 4
        elif t == "s":
            end = data.index(b"\0", pos)
            args.append(data[pos:end].decode()); pos = (end + 4) & ~3
        elif t == "b":
            n = struct.unpack_from(">i", data, pos)[0]
            args.append(data[pos + 4:pos + 4 + n]); pos = (pos + 4 + n + 3) & ~3
    return address, args


def scsynth_binary():
    found = shutil.which("scsynth")
    if found:
        return found
    for p in ("/Applications/SuperCollider.app/Contents/Resources/scsynth",
              str(Path.home() / "Applications/SuperCollider.app/Contents/Resources/scsynth")):
        if Path(p).is_file():
            return p
    raise AudioError("scsynth was not found. Install SuperCollider from supercollider.github.io")


def plugin_args(binary):
    """Load only the plug-ins shipped beside scsynth, not every installed extension."""
    stock = Path(binary).resolve().parent / "plugins"
    return ["-U", str(stock)] if stock.is_dir() else []


# -- messages shared by live playback and rendering -----------------------------

@dataclass
class Ringing:
    """A replay that has been started."""
    node: int
    ends: float             # the clock time
    track: str
    name: str
    playing: object         # which playing of its section it is in, the loop's rounds counted apart
    lasts: float            # seconds from its beginning to its end, wherever it was joined
    key: tuple              # what makes it the replay it is: its beat, and all that its code says
    buffer: int


class Mix:
    """Which bus and group each track plays into."""

    def __init__(self):
        self.tracks = {}   # track id -> (bus, group, strip node)
        self.next_node = 2000
        self.rate = 48000  # the server's frames a second, for the size of a recording
        self.takes = {}    # name -> [(buffer, seconds long, the clock time it is complete), ...], newest last
        self.taken = 0
        self.meters = {}   # ("track", its id) or ("bus", its name) -> the control bus its strip's level is kept on
        self.sounds = {}   # name -> (buffer, seconds long): the project's own named sounds, for replay( )
        self.ringing = []       # the replays last started: Ringing
        self.missed = set()     # names replayed before any recording of them was complete
        self.routes = {}   # track id -> the name of the bus it plays into, for tracks that share one
        self.sent_to = {}  # track id -> the bus name its strip was last pointed at
        self.shared = {}   # bus name -> (bus, effects group, strip node)
        self.chains = {}   # track id -> its effects group
        self.named = {}    # a track's name -> its id, for effects that listen to one with by:
        self.prints = {}   # a project's sound -> the first of its buffers for imprint
        self.order = []    # where any does: every track's id, in the order their effects are to be worked out
        self.wets = {}     # track id -> the group after its effects, for its cells rendered with them, where any listens
        self.arranged = []      # the groups as last put in order
        self.bus_levels = {}    # bus name -> its fader, for those not at 1
        self.made_at = {}  # bus name -> what its fader was when it was made
        self.tape = None   # (a file of the song's own mix, the seconds before it starts): recordings are read from it, not made

    def node(self):
        self.next_node += 1
        return self.next_node

    def opening(self, limited=True):
        return [message("/g_new", ROOT, 0, 0),
                *(message("/g_new", group, 1, ROOT) for group in (SOURCES, FXS, WET, STRIPS, BUSFX, BUSSTRIPS, ALLFX, TAPE)),
                *([message("/s_new", LIMITER, self.node(), 1, ROOT, "out", 0)] if limited else [])]

    def meter(self, key):
        if key not in self.meters:
            self.meters[key] = FIRST_METER + len(self.meters)
        return self.meters[key]

    def ensure(self, track, level, msgs):
        if track.id not in self.tracks:
            bus = FIRST_BUS + 2 * len(self.tracks)
            group, strip, chain = self.node(), self.node(), self.node()
            self.tracks[track.id] = (bus, group, strip)
            self.chains[track.id] = chain
            name = self.sent_to[track.id] = self.routes.get(track.id, "")
            out = self.share(name, msgs)[0] if name else 0
            msgs.append(message("/g_new", group, 1, SOURCES))
            msgs.append(message("/g_new", chain, 1, FXS))
            msgs.append(message("/s_new", STRIP, strip, 1, STRIPS, "in", bus, "out", out, "amp", float(level),
                                "meter", self.meter(("track", track.id))))
            self.arrange(msgs)
        return self.tracks[track.id]

    def arrange(self, msgs):
        """Put the tracks' effects in the order that lets one listen to another with by:, if any does."""
        groups = [g for i in self.order for g in (self.chains.get(i), self.wets.get(i)) if g is not None]
        if groups != self.arranged:
            self.arranged = groups
            if len(groups) > 1:
                msgs.append(message("/n_order", 0, FXS, *groups))

    def wet_group(self, track, msgs):
        """Where a cell rendered with its track's effects plays: after those effects, and before any that listens to it."""
        if not self.order:
            return WET
        if track.id not in self.wets:
            self.wets[track.id] = self.node()
            msgs.append(message("/g_new", self.wets[track.id], 1, FXS))
            self.arrange(msgs)
        return self.wets[track.id]

    def share(self, name, msgs):
        """The bus several tracks play into: (bus, its effects group, its strip)."""
        if name not in self.shared:
            bus = FIRST_SHARED + 2 * len(self.shared)
            chain, strip = self.node(), self.node()
            self.shared[name] = (bus, chain, strip)
            self.made_at[name] = float(self.bus_levels.get(name, 1.0))
            msgs.append(message("/g_new", chain, 1, BUSFX))
            msgs.append(message("/s_new", STRIP, strip, 1, BUSSTRIPS, "in", bus, "out", 0,
                                "amp", self.made_at[name], "meter", self.meter(("bus", name))))
        return self.shared[name]

    def reroute(self):
        """Messages that point each strip at the bus its track now names."""
        msgs = []
        for track_id, (_, _, strip) in self.tracks.items():
            name = self.routes.get(track_id, "")
            if self.sent_to.get(track_id, "") != name:
                self.sent_to[track_id] = name
                msgs.append(message("/n_set", strip, "out", self.share(name, msgs)[0] if name else 0))
        return msgs

    def effect(self, scope, effect, values, tracks, level, seconds_a_beat, before=None):
        """Start an effect where `scope` says: (its node, the messages). `tracks` is {id: track}. It goes after those there
        already, or `before` one: another of its kind that is ringing out, and must not pass that on to it."""
        msgs = []
        if scope[0] == "track":
            bus = self.ensure(tracks[scope[1]], level(tracks[scope[1]]), msgs)[0]
            group = self.chains[scope[1]]
        elif scope[0] == "bus":
            bus, group, _ = self.share(scope[1], msgs)
        else:
            bus, group = 0, ALLFX
        node = self.node()
        msgs.append(message("/s_new", effect.name, node, *((1, group) if before is None else (2, before)), "in", bus, "out", bus,
                            *self.settings(effect, values, 0.0, seconds_a_beat)))
        return node, msgs

    def settings(self, effect, values, place, seconds_a_beat):
        """Control names and numbers for /s_new or /n_set. `place` is how far through its stretch the effect is,
        from 0 to 1, for a control with a shape; beats: is a time: in beats."""
        args = []
        for k, v in values.items():
            if k == "sound" and isinstance(v, str):
                args += [k, self.prints.get(v, -1)]
                continue
            if isinstance(v, str):          # by: the bus of the track named, or one with nothing on it if it has gone
                args += [k, self.tracks.get(self.named.get(v), (NOWHERE,))[0]]
                continue
            if isinstance(v, tuple):
                at = min(max(place, 0.0), 1.0) * (len(v) - 1)
                j = min(int(at), len(v) - 2) if len(v) > 1 else 0
                v = v[j] + (v[j + 1] - v[j]) * (at - j) if len(v) > 1 else v[0]
            if k == "beats" and "beats" not in effect.controls:
                k, v = "time", v * seconds_a_beat
            args += [k, float(v)]
        return args

    def has_sound(self, values):
        """Whether the recording an effect plays through, if it names one, is there and ready."""
        return not isinstance(values.get("sound"), str) or values["sound"] in self.prints

    def changes(self, effect, node, run, m, spb):
        """What moves an effect through the stretches of a run, once it has begun with the first: [(seconds, messages)]."""
        timed = []
        for a, b, values in run:
            if a > run[0][0]:
                timed.append((m.seconds(a), [message("/n_set", node, *self.settings(effect, values, 0.0, spb(a)))]))
            moving = {k: v for k, v in values.items() if isinstance(v, tuple)}
            if moving:                          # a control with a shape moves across its stretch, in small steps
                steps = max(2, min(960, round((b - a) * 24)))
                timed += [(m.seconds(a + (b - a) * i / steps),
                           [message("/n_set", node, *self.settings(effect, moving, i / steps, spb(a)))]) for i in range(1, steps + 1)]
        return timed

    @staticmethod
    def closing(effect, node):
        """(messages when its code stops playing, messages once it has rung out or None)."""
        if "on" in effect.controls:
            return [message("/n_set", node, "on", 0)], [message("/n_free", node)]
        return [message("/n_free", node)], None

    def level(self, track, level):
        if track.id in self.tracks:
            return [message("/n_set", self.tracks[track.id][2], "amp", float(level))]
        return []

    def bus_level(self, name, level):
        return [message("/n_set", self.shared[name][2], "amp", float(level))] if name in self.shared else []

    def trim(self, track, start, to, seconds):
        """Move a track's gain( ) trim from one decibel level to another."""
        return [message("/n_set", self.tracks[track.id][2], "trimFrom", float(start), "trimTo", float(to),
                        "trimTime", float(seconds), "t_trim", 1)]

    @staticmethod
    def replay_key(beat, event):
        return (round(beat, 6), round(event.hold, 6), event.sample, tuple(sorted(event.controls.items())))

    def sample(self, track, event, level, when, seconds, playing=None, beat=0.0, into=0.0):
        """A recording or a replay: (messages to send ahead, messages at the start). `when` is the clock time it
        starts and `seconds` how long it lasts. A replay of something not yet recorded sends nothing. `into` joins one
        that many seconds after it began. One that starts in another `playing` of its section than others of its name on
        its track fades what is left of those, so that a long sound never piles up on itself as the song goes round."""
        ahead, start = [], []
        name = event.sample[1]
        if event.sample[0] == "record":
            seconds = min(seconds, LONGEST)
            buffer = self.taken % BUFFERS
            self.taken += 1
            frames = max(int(seconds * self.rate + 0.5), 1)
            if self.tape:               # the recorder would have started at the start of a block
                first = int((when + self.tape[1]) * self.rate + 1e-6) // 64 * 64
                ahead.append(message("/b_allocRead", buffer, str(self.tape[0]), first, frames))
            else:
                ahead.append(message("/b_alloc", buffer, frames, 2))
                start.append(message("/s_new", RECORD, self.node(), 1, TAPE, "buf", buffer, "in", 0))
            self.takes[name] = (self.takes.get(name, []) + [(buffer, seconds, when + seconds)])[-2:]
            return ahead, start
        if name in self.sounds:
            ready = [(*self.sounds[name], 0)]
        else:
            ready = [t for t in self.takes.get(name, []) if t[2] <= when + 1e-6]
        if not ready:
            self.missed.add(name)
            return ahead, start
        buffer, length, _ = ready[-1]
        _, _, a, b, speed, backwards = event.sample
        a, b, span = float(a), float(b), (b - a) * length
        if speed == "fit":
            speed = span / max(seconds, 1e-4) * (-1 if backwards else 1)
        runs = span / abs(speed)
        lasts = min(seconds, runs) - into
        if into and lasts < WORTH:
            return ahead, start         # there is too little of it left to join
        # A sound of the project's own is heard from its first sample and to its last. Anywhere else would click.
        own = name in self.sounds
        fade_in = JOINED if into else 0.0 if own and (b >= 1 if speed < 0 else a <= 0) else 0.002
        fade_out = 0.0 if own and seconds >= runs - 1e-4 and (a <= 0 if speed < 0 else b >= 1) else 0.002
        if into:
            gone = into * abs(speed) / length
            a, b = (a, b - gone) if speed < 0 else (a + gone, b)
        bus, group, _ = self.ensure(track, level, start)
        if playing is not None:
            others = [r for r in self.ringing if r.track == track.id and r.name == name and r.playing != playing]
            start += self.hush(others, when, JOINED)
        node = self.node()
        start.append(message("/s_new", REPLAY, node, 0, group, "out", bus, "buf", buffer, "from", a, "to", b,
                             "rate", float(speed), "dur", float(lasts), "fadeIn", fade_in, "fadeOut", fade_out,
                             "amp", float(event.controls.get("amp", 1.0)), "pan", float(event.controls.get("pan", 0.0))))
        if playing is not None:
            self.ringing.append(Ringing(node, when + lasts, track.id, name, playing, into + lasts, self.replay_key(beat, event), buffer))
        return ahead, start

    def hush(self, some, when, release=0.03):
        """Fade out replays from a clock time on: the messages for it."""
        gone = {r.node for r in some}
        self.ringing = [r for r in self.ringing if r.node not in gone and r.ends > when]
        return [message("/n_set", r.node, "release", float(release), "gate", 0) for r in some if r.ends > when]

    def outlast(self, end):
        """The replays that would sound on after the song's end, other than short ones, which are left to ring as a last
        note is: these stop with the song."""
        return [r for r in self.ringing if r.ends > end and r.lasts > TAIL]

    def take(self, track, buffer, level, at, seconds, wet=False):
        """Play a rendered cell from `at` seconds in, to `seconds`: (its node, the messages)."""
        msgs = []
        bus, group, _ = self.ensure(track, level, msgs)
        node = self.node()
        msgs.append(message("/s_new", TAKE, node, 0, self.wet_group(track, msgs) if wet else group, "out", bus, "buf", buffer, "from", float(at),
                            "dur", float(max(seconds - at, 0.001)), "fade", 0.01 if at > 0 else 0.0))
        return node, msgs

    def stream(self, track, buffer, level, seconds, fade=0.0, wet=False):
        """Play a long rendered cell for `seconds`, from where its buffer was cued: (its node, the messages)."""
        msgs = []
        bus, group, _ = self.ensure(track, level, msgs)
        node = self.node()
        msgs.append(message("/s_new", STREAM, node, 0, self.wet_group(track, msgs) if wet else group, "out", bus, "buf", buffer, "rate", TAKE_RATE / float(self.rate),
                            "dur", float(max(seconds, 0.001)), "fade", float(fade)))
        return node, msgs

    def note(self, track, inst, event, level, spb):
        """([messages at the start], [messages when the hold ends] or None)."""
        start = []
        bus, group, _ = self.ensure(track, level, start)
        node = self.node()
        args = []
        for k, v in event.controls.items():
            args += [k, float(v)]
        self.bends = []         # [(beats after the start, messages)]: a glide is the note's pitch moved in small steps
        if inst.pitched and event.pitch is not None:
            hertz = lambda pitch: 440.0 * 2 ** ((pitch - 69) / 12)
            off = next((points for control, points in event.moves or () if control == "bend"), None)
            source, over = event.glide or (event.pitch, 0)

            def sounding(after):                    # the pitch so far into the note: its glide, and its bend on top
                base = source + (event.pitch - source) * min(after / over, 1) if over else event.pitch
                if off:
                    place = min(after / event.hold, 1) * (len(off) - 1) if event.hold else 0
                    j = min(int(place), len(off) - 2)
                    base += off[j] + (off[j + 1] - off[j]) * (place - j)
                return min(max(base, 0), 127)
            span = event.hold if off else over
            if span:
                steps = max(2, min(480, round(span * 32)))
                self.bends = [(span * i / steps, [message("/n_set", node, "freq", hertz(sounding(span * i / steps)))])
                              for i in range(1, steps + 1)]
            args += ["freq", hertz(sounding(0))]
        for control, points in event.moves or ():      # a control that moves while the note sounds, in small steps
            if control == "bend":
                continue
            steps = max(2, min(480, round(event.hold * 24)))
            last = len(points) - 1
            for i in range(1, steps + 1):
                place = i / steps * last
                j = min(int(place), last - 1)
                self.bends.append((event.hold * i / steps,
                                   [message("/n_set", node, control, points[j] + (points[j + 1] - points[j]) * (place - j))]))
        if inst.routed:
            args += ["out", bus]
        start.append(message("/s_new", inst.name, node, 0, group, *args))
        end = [message("/n_set", node, "gate", 0)] if inst.gated else None
        return start, end


def strip_level(project, track):
    return track.gain if project.audible(track) else 0.0


def remains(event, gone):
    """A note as it goes on so many beats after it began."""
    part = gone / event.hold
    glide = None
    if event.glide and event.glide[1] > gone and event.pitch is not None:
        source, over = event.glide
        glide = (source + (event.pitch - source) * gone / over, over - gone)
    moves = []
    for control, points in event.moves or ():
        last, fine = len(points) - 1, max(len(points), 33)
        at = [(part + (1 - part) * i / (fine - 1)) * last for i in range(fine)]
        moves.append((control, tuple(points[j] + (points[j + 1] - points[j]) * (x - j) for x in at for j in (min(int(x), last - 1),))))
    return replace(event, hold=event.hold - gone, glide=glide, moves=tuple(moves) or None)


def carried(replays, beat, names):
    """Of a song's replays of the sounds named, those that would still be sounding at a beat: what a later playing starts
    over is gone."""
    sounding = {}           # (track, name) -> those of its latest playing
    for start, track, event, part in replays:
        if start >= beat:
            break
        if event.sample[1] in names:
            held = sounding.setdefault((track.id, event.sample[1]), [])
            if held and held[-1][3] != part:
                held.clear()
            held.append((start, track, event, part))
    return [x for held in sounding.values() for x in held if x[0] + x[2].hold > beat]


def definition_messages(paths):
    return [message("/d_recv", Path(p).read_bytes()) for p in paths]


def is_long(path):
    """Whether a rendered cell's file is one to read from disk as it plays."""
    try:
        return Path(path).stat().st_size > LONG * TAKE_RATE * 8
    except OSError:
        return False


def cueing(buffer, path, frame=0):
    """Messages that make a file ready to be read from disk, from a frame on."""
    return [message("/b_alloc", buffer, CUE, 2), message("/b_read", buffer, str(path), int(frame), CUE, 0, 1)]


def uncueing(buffer):
    return [message("/b_close", buffer), message("/b_free", buffer)]


def kernel(path, rate):
    """A project's sound made ready to play others through: (a file of it, frames). Its first seconds only, fading at the
    end if there was more, and at a level that leaves what goes through it about as loud. Made once and kept."""
    from . import frozen
    path = Path(path)
    key = (str(path), path.stat().st_mtime_ns, int(rate))
    if key not in kernels:
        was, got = frozen.read(path, IMPRINT + 0.1)
        frames, whole = min(len(got) // 2, int(IMPRINT * was)), len(got) // 2
        got = got[:frames * 2]
        if whole > frames:
            fade = int(0.5 * was)
            for i in range(fade):
                got[2 * (frames - fade + i)] *= 1 - i / fade
                got[2 * (frames - fade + i) + 1] *= 1 - i / fade
        if int(rate) != int(was):               # it must run at the server's own rate
            step, n = was / rate, int(frames * rate / was)
            got = array.array("f", (got[2 * j + c] + (got[2 * min(j + 1, frames - 1) + c] - got[2 * j + c]) * (i * step - j)
                                    for i in range(n) for j in (min(int(i * step), frames - 1),) for c in (0, 1)))
            frames = n
        power = max(sum(v * v for v in got[side::2]) for side in (0, 1))
        by = power ** -0.5 if power > 0 else 0.0
        if not kernels:
            kernels[None] = tempfile.mkdtemp(prefix="tesserae-imprints-")
            atexit.register(shutil.rmtree, kernels[None], True)
        out = Path(kernels[None]) / f"{len(kernels)}.wav"
        out.write_bytes(frozen.wav(array.array("f", (v * by for v in got)), int(rate)))
        kernels[key] = (str(out), frames)
    return kernels[key]


kernels = {}


def imprinting(buffer, path, rate):
    """Messages that make a recording ready in two buffers, by way of the two after: (to read it, to prepare it, to clear up).
    A server that is playing must have finished each before it is sent the next, or it prepares silence."""
    made, frames = kernel(path, rate)
    size = PART * math.ceil(frames / (PART // 2))
    return ([message("/b_alloc", buffer + side, size, 1) for side in (0, 1)]
            + [message("/b_allocReadChannel", buffer + 2 + side, made, 0, 0, side) for side in (0, 1)],
            [message("/b_gen", buffer + side, "PreparePartConv", buffer + 2 + side, PART) for side in (0, 1)],
            [message("/b_free", buffer + 2 + side) for side in (0, 1)])


def osc_score(first, timed, total, preroll=PREROLL):
    """A score for scsynth's offline mode, as bytes: `first` at the start, then [(seconds, messages)] in order."""
    out = []
    for when, msgs in [(0.0, first), *((w + preroll, m) for w, m in timed), (total + preroll, [message("/c_set", 0, 0)])]:
        data = bundle(when, msgs, epoch=0)
        out.append(struct.pack(">i", len(data)) + data)
    return b"".join(out)


FULL = "the disk is full"


class Stopped(Exception):
    """An export was called off."""


def preroll(rate):
    """Seconds before the first note of something rendered at this many frames a second: a whole number of blocks, and a
    quarter of a frame, so that rounding cannot put the first note a block early."""
    return PREROLL if rate == 48000 else (math.ceil(PREROLL * rate / 64) * 64 + 0.25) / rate


def nrt(osc, path, rate, total, kind="int16", progress=None, stop=None, head="WAV", block=64):
    """Run a score offline, into a stereo file of `total` seconds: a WAV, or what `head` says. progress is called now and
    then with how much of it is done, from 0 to 1. stop is a threading.Event that ends it early, which raises Stopped.
    block: frames worked out at a time, and the file is a whole number of them long."""
    whole = total * rate * {"float": 8, "int24": 6}.get(kind, 4)
    with tempfile.TemporaryDirectory() as tmp:
        written = Path(tmp) / "score.osc"
        written.write_bytes(osc)
        binary = scsynth_binary()
        with open(Path(tmp) / "log", "w+b") as said:
            run = subprocess.Popen([binary, "-N", str(written), "_", str(path), str(rate), head, kind,
                                    "-o", "2", "-z", str(block), "-m", "262144", "-w", str(WIRES), "-b", str(MOST_BUFFERS), *plugin_args(binary)], stdout=said, stderr=said)
            try:
                while True:
                    try:
                        run.wait(0.05 if progress or stop else None)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    if stop is not None and stop.is_set():
                        raise Stopped()
                    if progress:
                        try:
                            progress(min(1.0, Path(path).stat().st_size / whole))
                        except OSError:
                            pass            # not begun yet
            finally:
                if run.poll() is None:
                    run.kill()
                    run.wait()
            said.seek(0)
            log = said.read().decode("utf8", "replace")
    # scsynth can crash while unloading extension plug-ins after the file is complete,
    # so judge the render by the file and the server's own complaints.
    problems = [line for line in log.splitlines() if "FAILURE" in line or "*** ERROR" in line]
    # a disk that fills up leaves the file short, and what is missing would be silence: a twentieth of a second is all it may lack
    if not Path(path).is_file() or Path(path).stat().st_size < whole - min(whole * 0.02, whole / max(total, 1e-9) * 0.05):
        if shutil.disk_usage(Path(path).parent).free < 1 << 21:
            raise AudioError(FULL)
        raise AudioError("scsynth could not render: " + " ".join(problems or log.splitlines()[-3:])[:400])


def cut(source, path, first, frames):
    """Copy a WAV without the frames before `first`, and with so many after that. The file appears at `path` whole or not
    at all: one that is there already is kept until then."""
    part = Path(path).with_name(f".{uuid.uuid4().hex}.part")
    try:
        with open(source, "rb") as f, open(part, "wb") as out:
            if f.read(12)[8:] != b"WAVE":
                raise AudioError("scsynth did not write a WAV file")
            kind = b""
            while True:
                name, size = struct.unpack("<4sI", f.read(8))
                if name == b"data":
                    break
                body = f.read(size + size % 2)
                if name == b"fmt ":
                    kind = body
            wide = struct.unpack("<H", kind[12:14])[0]
            f.seek(first * wide, 1)
            size = frames * wide
            facts = b"fmt " + struct.pack("<I", len(kind)) + kind
            if kind[:2] != b"\1\0":         # anything but whole numbers also says how many frames there are
                facts += b"fact" + struct.pack("<II", 4, frames)
            out.write(b"RIFF" + struct.pack("<I", 12 + len(facts) + size) + b"WAVE" + facts + b"data" + struct.pack("<I", size))
            while size:
                got = f.read(min(size, 1 << 20)) or bytes(min(size, 1 << 20))
                out.write(got)
                size -= len(got)
        part.replace(path)
    finally:
        if part.exists():
            part.unlink()


@dataclass
class Job:
    """Something to be written to a file, worked out in full, so that nothing it was made from is needed again."""
    osc: bytes
    seconds: float          # how long it lasts, with what rings on after it
    limited: bool = True
    missed: tuple = ()      # recordings replayed before they were complete
    body: float = 0.0       # how long it lasts without what rings on


def prepare(project, score, library, rate=48000, span=None, only=None, limited=True, tape=None, tail=TAIL, traces=None):
    """Work out how to write the song, or the beats of it in `span`, as they sound when played from there: a Job.
    `only` leaves out every track but one, which is heard through its bus and the whole song's effects. tape is the
    song's own mix, as `mixdown` writes it, for that track to replay recordings of, or for this part of the song to replay
    those made before it; without it what is recorded is what is heard here. limited: whether the limiter is on.
    `only` may be several tracks, which are then heard together. tail: seconds after the last bar.
    traces is a folder for how loud each track is all the way along, as its meter has it: a file for each, named after its
    id, as `trace` reads them."""
    m = score.tempo_map
    group = None if only is None else tuple(only) if isinstance(only, (list, tuple, set)) else (only,)
    chosen = {t.id for t in group or ()}
    b, end = (float(span[0]), float(span[1])) if span else (0.0, float(score.length))
    zero = m.seconds(b)
    at = lambda beat: m.seconds(beat) - zero
    # they shape what is heard, and are not heard themselves
    helpers = set().union(*(score.needed_for(t) for t in group)) - chosen if group else ()
    level = lambda t: 0.0 if t.id in helpers else strip_level(project, t)
    mine = lambda t: group is None or t.id in chosen or t.id in helpers
    pre = preroll(rate)
    mix = Mix()
    mix.rate, mix.bus_levels = rate, project.buses
    mix.tape = (tape, pre + zero) if tape else None
    mix.routes = {t.id: score.bus_of(t) for t in project.tracks if score.bus_of(t)}
    mix.named, mix.order = {t.name: t.id for t in project.tracks}, score.listening()
    used = {t.instrument for t in project.tracks if mine(t) and t.instrument in library}
    first = definition_messages([*(DEFS / f"{n}.scsyndef" for n in OWN),
                                 *(library[n].path for n in sorted(used))]) + mix.opening(limited)
    loaded = set()
    timed = []
    for i, (name, (found, seconds)) in enumerate(sorted(score.sounds().items())):
        mix.sounds[name] = (MOST_BUFFERS // 2 + i, seconds)
        timed.append((-0.05, [message("/b_allocRead", MOST_BUFFERS // 2 + i, str(found))]))
    files, last = score.sounds(), {}
    for i, name in enumerate(sorted(score.imprinted() & set(files))):
        mix.prints[name] = PRINTS + 4 * i
        timed.append((-0.05, sum(imprinting(mix.prints[name], files[name][0], rate), [])))
    for track in filter(mine, project.tracks):
        # All are made before anything plays. An effect makes the track it is on when it starts, which can be long after
        # the track's first notes, and those would have nowhere to go.
        mix.ensure(track, level(track), first)
        moves = score.trims(track)
        if moves:
            if b > 0:
                now = score.trim_state(track, b)
                timed.append((0.0, mix.trim(track, now[0], now[1], at(b + now[2]))))
            timed += [(at(start), mix.trim(track, a, z, m.seconds(stop) - m.seconds(start))) for start, stop, a, z in moves
                      if start < end and (start > b or b == 0)]
    tracks = {t.id: t for t in project.tracks}
    for scope, name, run in score.effect_uses():
        effect = score.effects.get(name)
        if effect is None or scope[0] == "track" and scope[1] not in tracks or run[-1][1] <= b or run[0][0] >= end:
            continue
        if group is not None and scope != ("all",) and not (scope[0] == "track" and scope[1] in chosen) and \
                not (scope[0] == "bus" and any(mix.routes.get(i) == scope[1] for i in chosen)) and \
                not (scope[0] == "track" and scope[1] in helpers):
            continue
        if effect.name not in loaded:
            loaded.add(effect.name)
            first += definition_messages([effect.path])
        if not mix.has_sound(run[0][2]):
            mix.missed.add(run[0][2]["sound"])
            continue
        start, stop = max(run[0][0], b), run[-1][1]
        spb = lambda beat: m.seconds(beat + 1) - m.seconds(beat)
        here = next(x for x in run if x[1] > start)         # the stretch of it that it begins in
        old = last.get((scope, name))
        node, msgs = mix.effect(scope, effect, here[2], tracks, level, spb(start), old[0] if old and abs(old[1] - start) < 1e-9 else None)
        last[scope, name] = node, stop
        if start > here[0]:
            msgs.append(message("/n_set", node, *mix.settings(effect, here[2], (start - here[0]) / (here[1] - here[0]), spb(start))))
        timed.append((at(start), msgs))
        timed += [(when - zero, msgs) for when, msgs in mix.changes(effect, node, run, m, spb)
                  if when - zero > at(start) + 1e-9 and when < m.seconds(end) + 1e-9]
        if stop < end - 1e-9:
            off, free = mix.closing(effect, node)
            timed.append((at(stop), off))
            if free:
                timed.append((at(stop) + FX_TAIL, free))
    if b > 0:                   # what the sections before this one recorded, and what they are still playing
        names = set(mix.sounds)
        if tape:
            names |= {e.sample[1] for start, _, e, _ in score.replays() if start < end and start + e.hold > b}
            made = {}
            for beat, track, event, part in score.placed(0, b):
                if event.sample and event.sample[0] == "record" and event.sample[1] in names:
                    made.setdefault(event.sample[1], []).append((beat, track, event))
            for beat, track, event in (x for some in made.values() for x in some[-2:]):     # the last may not be complete yet
                timed.append((-0.05, mix.sample(track, event, 0.0, at(beat), at(beat + event.hold) - at(beat))[0]))
        for beat, track, event, part in filter(lambda x: mine(x[1]), carried(score.replays(), b, names)):
            takes = mix.takes
            mix.takes = {name: [t for t in some if t[2] <= at(beat) + 1e-6] for name, some in takes.items()}   # as there were then
            timed.append((0.0, mix.sample(track, event, level(track), 0.0, m.seconds(beat + event.hold) - m.seconds(beat), part, beat,
                                          -at(beat))[1]))
            mix.takes = takes
    for beat, track, event, part in score.placed(b, end):
        if not mine(track) and not (tape and event.sample and event.sample[0] == "record"):
            continue
        if event.sample:
            when = at(beat)
            ahead, start = mix.sample(track, event, level(track), when, at(beat + event.hold) - when, part, beat)
            timed += [(when, msgs) for msgs in (ahead, start) if msgs]
            continue
        inst = library.get(track.instrument)
        if inst is None or not (inst.routed or project.audible(track) and track.id not in helpers):
            continue
        start, stop = mix.note(track, inst, event, level(track), 0)
        timed.append((at(beat), start))
        timed += [(at(beat + after), msgs) for after, msgs in mix.bends]
        if stop:
            timed.append((at(beat + event.hold), stop))
    over = at(end)
    timed.append((over, mix.hush(mix.outlast(over), over, CLOSING)))
    buffers = {}            # cells rendered to audio, each file read once, unless it is long
    streams = MOST_BUFFERS
    for part, track, found, seconds, wet in score.takes_between(b, end):
        into = max(0.0, -at(part.start))        # one that began before is joined
        if not mine(track) or into >= seconds - 0.01:
            continue
        when = at(part.start) + into
        if is_long(found):
            streams -= 1
            timed += [(when, cueing(streams, found, into * TAKE_RATE)),
                      (when, mix.stream(track, streams, level(track), seconds - into, 0.01 if into else 0.0, wet)[1]),
                      (when + seconds - into + 0.1, uncueing(streams))]
            continue
        if found not in buffers:
            buffers[found] = FIRST_TAKE + len(buffers)
            timed.append((-0.05, [message("/b_allocRead", buffers[found], str(found))]))
        timed.append((when, mix.take(track, buffers[found], level(track), into, seconds, wet)[1]))
    timed = sorted((x for x in timed if x[1]), key=lambda x: x[0])
    total = over + tail
    if traces is not None:
        first += definition_messages([DEFS / f"{TRACE}.scsyndef"])
        for i, track in enumerate(filter(mine, project.tracks)):
            buffer = MOST_BUFFERS // 2 - 1 - i          # between the rendered cells' and the named sounds'
            first += [message("/b_alloc", buffer, math.ceil((total + pre + LATE) * rate / 64) + 1, 1),
                      message("/s_new", TRACE, mix.node(), 1, ROOT, "meter", mix.meter(("track", track.id)), "buf", buffer)]
            timed.append((total, [message("/b_write", buffer, str(Path(traces) / f"{track.id}.wav"), "WAV", "float", -1, 0, 0)]))
    return Job(osc_score(first, timed, total + LATE, pre), total, limited, tuple(sorted(mix.missed)), over)


def write(job, path, rate=48000, kind="int16", progress=None, stop=None):
    """Write a Job to a file, which begins exactly where the song does."""
    with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp:
        raw = Path(tmp) / "out.wav"
        nrt(job.osc, raw, rate, job.seconds + preroll(rate), kind, progress, stop)
        cut(raw, path, start_of(job, rate), round(job.seconds * rate))


def trace(path, rate=48000):
    """What `prepare` had written of how loud a track was: an amplitude for each block of 64 frames, from where the song begins."""
    data = Path(path).read_bytes()
    out = array.array("f")
    out.frombytes(data[data_start(path):][:(len(data) - data_start(path)) // 4 * 4])
    return out[round(preroll(rate) * rate / 64):]


def start_of(job, rate):
    """The frame of a Job's own file, as scsynth writes it, at which the song begins."""
    return round(preroll(rate) * rate - 0.2) + (round(LATE * rate) if job.limited else 0)


def mixdown(project, score, library, path, rate=48000, span=None, progress=None, stop=None):
    """Write the song, or the start of it in `span`, as its recorders hear it, before the limiter and with PREROLL still on
    the front, for `prepare` to use as a tape."""
    job = prepare(project, score, library, rate, span, limited=False)
    nrt(job.osc, path, rate, job.seconds + preroll(rate), "float", progress, stop)


def convert(source, path, rate, frames, head="WAV", kind="int16", amp=1.0, progress=None, stop=None):
    """Write a stereo WAV of floats out again as a file of another kind, `amp` times as loud, exactly `frames` long. In a file
    of whole numbers, what is over full scale is held at it."""
    first = definition_messages([DEFS / f"{FILE}.scsyndef"]) + cueing(0, source) + [
        message("/s_new", FILE, 1000, 0, 0, "buf", 0, "amp", float(amp), "top", 1000.0 if kind == "float" else 1.0)]
    osc = b""
    for when, msgs in ((0.0, first), ((frames - (0.5 if head == "WAV" else 1.5)) / rate, [message("/c_set", 0, 0)])):
        data = bundle(when, msgs, epoch=0)
        osc += struct.pack(">i", len(data)) + data
    if head == "WAV":           # a block at a time, and then no longer than it should be
        with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp:
            nrt(osc, Path(tmp) / "out.wav", rate, frames / rate, kind, progress, stop)
            cut(Path(tmp) / "out.wav", path, 0, frames)
    else:                       # these cannot be cut afterwards, so a frame at a time, which ends on the frame
        nrt(osc, path, rate, frames / rate, kind, progress, stop, head, 1)


def weighing(rate):
    """The two filters of ITU-R BS.1770 for a rate, as SOS.ar takes them: a shelf that lifts the top, and a high pass."""
    out = []
    for kind, f0, q, gain in (("shelf", 1681.974450955533, 0.7071752369554196, 3.999843853973347), ("high", 38.13547087602444, 0.5003270373238773, 0.0)):
        k = math.tan(math.pi * f0 / rate)
        if kind == "shelf":
            vh, vb = 10 ** (gain / 20), (10 ** (gain / 20)) ** 0.4996667741545416
            a0 = 1 + k / q + k * k
            b = [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0]
        else:
            a0 = 1 + k / q + k * k
            b = [1.0, -2.0, 1.0]
        out += [*b, -2 * (k * k - 1) / a0, -(1 - k / q + k * k) / a0]
    return out


def loudness(source, rate, frames, stop=None):
    """How loud a stereo WAV of floats is as a whole, in LUFS, as ITU-R BS.1770 measures it: weighed as the ear does, in
    blocks of 400 ms, without those that are silence or far quieter than the rest. None if it is all silence."""
    with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp:
        heard = Path(tmp) / "weighed.wav"
        names = ("a0", "a1", "a2", "b1", "b2", "c0", "c1", "c2", "d1", "d2")
        first = definition_messages([DEFS / f"{WEIGH}.scsyndef"]) + cueing(0, source) + [
            message("/s_new", WEIGH, 1000, 0, 0, "buf", 0, *(x for pair in zip(names, weighing(rate)) for x in pair))]
        osc = b""
        for when, msgs in ((0.0, first), (frames / rate, [message("/c_set", 0, 0)])):
            data = bundle(when, msgs, epoch=0)
            osc += struct.pack(">i", len(data)) + data
        nrt(osc, heard, rate, frames / rate, "float", None, stop)
        step, power = rate // 10, []
        with open(heard, "rb") as f:
            f.seek(data_start(heard))
            left = frames
            while left >= step:
                part = array.array("f")
                part.frombytes(f.read(step * 8))
                if len(part) < step * 2:
                    break
                power.append(sum(map(operator.mul, part, part)) / step)
                left -= step
    blocks = [sum(power[i:i + 4]) / 4 for i in range(len(power) - 3)] or ([sum(power) / len(power)] if power else [])
    level = lambda some: -0.691 + 10 * math.log10(sum(some) / len(some))
    loud = [x for x in blocks if x > 0 and -0.691 + 10 * math.log10(x) > -70]
    if not loud:
        return None
    gate = level(loud) - 10
    return level([x for x in loud if -0.691 + 10 * math.log10(x) > gate] or loud)


def data_start(path):
    """Where the samples begin in a WAV file."""
    with open(path, "rb") as f:
        if f.read(12)[8:] != b"WAVE":
            raise AudioError("not a WAV file")
        while True:
            name, size = struct.unpack("<4sI", f.read(8))
            if name == b"data":
                return f.tell()
            f.seek(size + size % 2, 1)


def render(project, score, library, path, rate=48000):
    """Write the whole song to a stereo WAV with scsynth's offline mode."""
    job = prepare(project, score, library, rate)
    render.missed = list(job.missed)
    write(job, path, rate)
    return job.seconds


# -- live ----------------------------------------------------------------------

# Waits for its input to close, which happens when the program that started it ends in any way at all, and then stops the
# process it was told of, if that is still the scsynth on that port and not another program that has since been given its number.
WATCH = """trap '' INT TERM HUP
read -r _
ps -ww -p "$1" -o command= | grep -qF -e "-u $2 -B 127.0.0.1" && kill -9 "$1"
"""


def watch(pid, port):
    """Start the small process that stops a server if this program is killed or crashes, and so cannot do it itself."""
    try:
        return subprocess.Popen(["/bin/sh", "-c", WATCH, "tesserae-watch", str(pid), str(port)], stdin=subprocess.PIPE, cwd="/",
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None             # the server works without it


class Server:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 17)      # macOS refuses a message of over 9216 bytes otherwise, and a song of many tracks needs one
        self.sock.settimeout(0.05)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        binary = scsynth_binary()
        self.process = subprocess.Popen(
            [binary, "-u", str(self.port), "-B", "127.0.0.1", "-i", "0", "-D", "0", "-R", "0",
             "-m", "131072", "-w", str(WIRES), "-b", str(MOST_BUFFERS), *plugin_args(binary)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.watcher = watch(self.process.pid, self.port)
        atexit.register(self.close)
        self.loaded = {}       # SynthDef name -> the file it was loaded from
        self.held = {}         # a rendered cell's file -> [its buffer, whether it is read in]
        self.prints = {}       # a file made ready for imprint -> [the first of its buffers, whether it is, what is still to be sent]
        self.streams = {}      # buffer -> what it is cued for: {"path", "frame", "ready", "until": the clock time it is done with}
        self.over, self.mended = {}, 0.0        # nodes ended before they were to be, and until when things may be said twice
        self.failures = []     # /fail replies, newest last
        self.levels = []       # the meters as last heard: a peak for each control bus from the first
        deadline = time.monotonic() + 15
        while True:
            self.send(message("/status"))
            status = self.wait("/status.reply", 0.2)
            if status is not None:
                break
            if self.process.poll() is not None:
                raise AudioError("scsynth stopped while starting; is an audio output available?")
            if time.monotonic() > deadline:
                self.close()
                raise AudioError("scsynth did not answer")
        for name in OWN:
            self.load(DEFS / f"{name}.scsyndef", name)
        self.mix = Mix()
        if len(status) > 8 and status[8] > 1000:        # the rate the device really runs at
            self.mix.rate = float(status[8])
        self.send(bundle(None, self.mix.opening()))

    def send(self, data):
        try:
            self.sock.sendto(data, ("127.0.0.1", self.port))
        except OSError as e:
            if e.errno == errno.EMSGSIZE:       # or nothing would say why it is silent
                self.failures.append(f"a message of {len(data)} bytes is too long to send")

    def wait(self, address, seconds=2.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                got, args = decode(self.sock.recv(65536))
            except socket.timeout:
                continue
            except (OSError, ValueError):
                return None
            self.hear(got, args)
            if got == address and not (got == "/done" and args and str(args[0]).startswith("/b_")):
                return args
        return None

    def hear(self, address, args):
        if address == "/fail":
            words = " ".join(str(a) for a in args)
            number = [int(x) for x in words.replace(",", " ").split() if x.isdigit()]
            if "not found" in words and any(n in self.over for n in number) or "duplicate node" in words and time.time() < self.mended:
                return                      # a note that a trigger ended early, or something that it was told of again
            self.failures.append(" ".join(str(a) for a in args))
        elif address == "/c_setn" and args[:1] == [0]:
            self.levels = [float(v) for v in args[2:]]
        elif address == "/done" and args[:1] == ["/b_allocRead"]:
            for held in self.held.values():
                if held[0] == args[1]:
                    held[1] = True
        elif address == "/done" and args[:1] in (["/b_allocReadChannel"], ["/b_gen"]):
            for held in self.prints.values():       # the right side is the last to be read, and to be prepared
                if args[1] == held[0] + (3 if args[0] == "/b_allocReadChannel" else 1) and held[2]:
                    for msg in held[2].pop(0):
                        self.send(msg)
                    held[1] = not held[2]
        elif address == "/done" and args[:1] == ["/b_read"] and args[1] in self.streams:
            self.streams[args[1]]["ready"] = True

    def ask_levels(self):
        """Ask how loud everything is just now. The answer is in self.levels once it has been heard, by drain( )."""
        self.send(message("/c_getn", 0, FIRST_METER + len(self.mix.meters)))

    def peak(self, key):
        """The peak just now of "song" (left and right, as they reach the limiter), ("track", its id) or ("bus", its name):
        as amplitude, where 1 is full scale. None for one that has not sounded, or before anything has been heard."""
        if key == "song":
            return tuple(self.levels[METER_SONG:METER_SONG + 2]) if len(self.levels) >= 2 else None
        bus = self.mix.meters.get(key)
        return self.levels[bus] if bus is not None and bus < len(self.levels) else None

    def spare(self):
        """The number of a buffer nothing is using, or None."""
        used = {held[0] for held in self.held.values()} | set(self.streams)
        return next((n for n in range(FIRST_TAKE, PRINTS) if n not in used), None)

    def cue(self, path, frame=0):
        """Begin to make a long file ready to play from a frame on: its buffer, or None if there are none left."""
        buffer = self.spare()
        if buffer is not None:
            self.streams[buffer] = {"path": str(path), "frame": int(frame), "ready": False, "until": None}
            for msg in cueing(buffer, path, frame):
                self.send(msg)
        return buffer

    def cues(self, path, ready=False):
        """The buffers cued at the start of a file and not yet spoken for."""
        return [b for b, c in self.streams.items() if c["path"] == str(path) and c["frame"] == 0 and c["until"] is None
                and (c["ready"] or not ready)]

    def prepare(self, paths):
        """See that each file is ready to play, as many times over as it is named: True once all are."""
        done = True
        for path in set(map(str, paths)):
            if is_long(path):
                many = sum(str(p) == path for p in paths)
                for _ in range(many - len(self.cues(path))):
                    self.cue(path)
                done = done and len(self.cues(path, ready=True)) >= many
            else:
                done = self.hold(path) is not None and done
        return done

    def reap(self, everything=False):
        """Let go of the buffers of streams that have finished. `everything`: of all that have played, finished or not."""
        now = time.time()
        for buffer in [b for b, c in self.streams.items() if c["until"] is not None and (everything or c["until"] < now)]:
            del self.streams[buffer]
            for msg in uncueing(buffer):
                self.send(msg)

    def hold(self, path):
        """The buffer a rendered cell's file is in, or None while it is still being read."""
        path = str(path)
        if path not in self.held:
            free = self.spare()
            if free is None:
                return None
            self.held[path] = [free, False]
            self.send(message("/b_allocRead", free, path))
        buffer, ready = self.held[path]
        return buffer if ready else None

    def imprint(self, path):
        """The first of the buffers a recording is ready in for imprint, or None while it is still being made ready."""
        path = str(path)
        if path not in self.prints:
            used = {held[0] for held in self.prints.values()}
            free = next((n for n in range(PRINTS, MOST_BUFFERS - 3, 4) if n not in used), None)
            if free is None:
                return None
            try:
                msgs, *then = imprinting(free, path, self.mix.rate)
            except (OSError, ValueError):
                return None
            self.prints[path] = [free, False, then]
            for msg in msgs:
                self.send(msg)
        buffer, ready, _ = self.prints[path]
        return buffer if ready else None

    def let_go(self, wanted):
        """Forget the files that are not among those wanted. Only while nothing plays."""
        for path in [p for p in self.held if p not in wanted and self.held[p][1]]:
            self.send(message("/b_free", self.held.pop(path)[0]))
        for path in [p for p in self.prints if p not in wanted and self.prints[p][1]]:
            first = self.prints.pop(path)[0]
            self.send(message("/b_free", first))
            self.send(message("/b_free", first + 1))
        for cue in self.streams.values():
            if cue["path"] not in wanted:
                cue["until"] = 0
        self.reap()

    def drain(self):
        self.sock.settimeout(0)
        try:
            while True:
                got, args = decode(self.sock.recv(65536))
                self.hear(got, args)
        except (BlockingIOError, OSError, ValueError):
            pass
        finally:
            self.sock.settimeout(0.05)

    def load(self, path, name):
        if self.loaded.get(name) == str(path):
            return
        # Large definitions do not fit a UDP packet, so the server reads those itself.
        try:
            data = Path(path).read_bytes()
        except OSError as e:
            raise AudioError(f"{name} could not be read: {e}")
        self.send(message("/d_recv", data) if len(data) < 8000 else message("/d_load", str(path)))
        if self.wait("/done", 3.0) is None:
            raise AudioError(f"scsynth did not load {name}")
        self.loaded[name] = str(path)

    def load_all(self, defs):
        """Load several at once, which takes little longer than one. One that fails is left for `load` to say so."""
        defs = {d.name: d for d in defs if self.loaded.get(d.name) != str(d.path)}
        names, until = list(defs), time.monotonic() + 2.0
        for some in (names[i:i + 12] for i in range(0, len(names), 12)):
            asked = []
            for name in some:
                try:
                    data = Path(defs[name].path).read_bytes()
                except OSError:
                    continue
                self.send(message("/d_recv", data) if len(data) < 8000 else message("/d_load", str(defs[name].path)))
                asked.append(name)
            if not all(self.wait("/done", until - time.monotonic()) is not None for _ in asked):
                break
            self.loaded.update((name, str(defs[name].path)) for name in asked)

    def plays(self, inst):
        """What stops a SynthDef from being played here, or "": tried in a paused group, so nothing is heard."""
        if self.loaded.get(inst.name) != str(inst.path):
            self.send(message("/d_free", inst.name))      # or an earlier one of the name would answer for it
        try:
            self.load(inst.path, inst.name)
        except AudioError as e:
            return str(e)
        self.drain()
        had, group = len(self.failures), 999
        self.send(message("/g_new", group, 1, 0))
        self.send(message("/n_run", group, 0))
        self.send(message("/s_new", inst.name, 998, 0, group))
        self.send(message("/sync", 998))
        self.wait("/synced", 1.0)
        said = self.failures[had:]
        del self.failures[had:]
        self.send(message("/n_free", group))
        return said[0] if said else ""

    def alive(self):
        return self.process.poll() is None

    def silence(self):
        self.send(message("/clearSched"))
        for group in (SOURCES, FXS, WET, BUSFX, ALLFX):
            self.send(message("/g_deepFree", group))

    def close(self):
        # This scsynth build can crash in its own /quit, so end the process directly.
        if getattr(self, "process", None) and self.process.poll() is None:
            self.send(message("/g_freeAll", 0))
            self.process.kill()
            self.process.wait(2.0)
        if getattr(self, "watcher", None):          # nothing is left for it to do
            self.watcher.kill()
            self.watcher.wait(2.0)
            self.watcher.stdin.close()
            self.watcher = None
        self.sock.close()


def recording(settings):
    """The buffer among an effect's settings, as sent, that holds the recording it plays through, if it has one."""
    return settings[settings.index("sound") + 1] if "sound" in settings else None


class Player:
    """Sends the notes a little ahead of the clock; call pump() often."""

    def __init__(self, project, score, library, server):
        self.project, self.score, self.library, self.server = project, score, library, server
        self.playing = False
        self.loop = None       # (start beat, end beat) or None
        self.within = False    # whether that is bars chosen anywhere, so that notes may reach in or out of it
        self.cue = self.pending = None      # the triggered section that is playing, and the one that waits for its moment
        self.at = self.gone = 0.0           # where that is, in beats sent since the start, and how many have been
        self.began, self.cutting, self.pruned, self.turns = 0.0, False, 0.0, []
        self.until = None                   # the beat a section that plays once ends on
        self.home = None                    # where the song was, for one that goes back there: ((section, visit, beats into it),
        #                                     loop, within, cue, until)
        self.coming, self.counted = [], 0   # the steps that notes are yet to move in: (when, its number, messages, when the note began)
        self.log = []                       # what has been sent for later: (when, messages, when its note began or None, those
        #                                     a note cannot be taken back without, whether it ends the note)
        self.levels = {}
        self.joined, self.trimmed = None, set()
        self.round, self.heard_to = 0, None             # times the song has jumped, and the beat replays are sent up to
        self.known = None                               # the replays there were, and the sounds, when they were last looked at
        self.fx = {}           # (scope, effect name) -> (node, the settings last sent), for effects now running
        self.joining = {}      # the same keys -> (buffer, seconds in, clock time), for long ones being made ready part-way
        self.rendered, self.rendered_to = {}, None      # (track, section, start) -> (node, file, when it ends, the part's end)

    # Beats run on a line that never wraps; `where` folds it into the song. The clock
    # time of each stretch sent comes from the score's tempo map.
    def start(self, beat=0.0, loop=None, within=False, cue=None):
        self.loop = loop if loop and loop[1] > loop[0] else None
        self.within = bool(self.loop and within)
        self.origin = float(beat)
        self.sent = 0.0                    # beats sent since the origin
        self.gone = 0.0                    # and since the start
        self.chunks = []                   # (clock start, clock end, first beat, beats sent before it) of stretches sent
        self.turns = []                    # (beats sent before it, how it was playing until then) of each change of section sent
        self.cue = self.pending = self.until = self.home = None
        self.cutting, self.pruned = False, 0.0      # the log stays: the end of the last performance may still be ringing
        self.asked = {}                    # the instruments and effects that the server has been given, by name
        if cue:
            part = self.part_of(cue)
            if part:
                self.origin = float(part.start)
                self.follow(cue, part)
        self.joined = None     # the beat the last sent stretch ended on
        self.heard_to, self.known, self.ended = None, None, False
        self.rendered, self.rendered_to, self.joining = {}, None, {}
        self.server.reap()
        self.server.let_go({str(path) for path in self.score.files_in_use()})
        if self.project.audio or self.project.sounds:
            patience = time.time() + 0.6            # for what sounds first to be read in: a moment, and only if it is not yet
            while not self.make_ready(self.origin) and time.time() < patience:
                time.sleep(0.005)
                self.server.drain()
        self.t_sent = time.time() + 0.05   # the clock time those beats end at
        self.playing = True
        self.sync_levels(force=True)

    def stop(self):
        self.playing = False
        self.release()
        self.log, self.coming = [], []
        self.fx, self.rendered, self.joining = {}, {}, {}
        self.server.silence()
        self.server.mix.ringing = []
        for cue in self.server.streams.values():
            if cue["frame"]:                # one that was to be joined part-way
                cue["until"] = 0
        self.server.reap(everything=True)

    def make_ready(self, beat):
        """Have the rendered cells that start soon after a beat ready to play: True once they are."""
        m = self.score.tempo_map
        until = m.beat(m.seconds(beat) + AHEAD)
        spans = [(beat, until)]
        if self.loop and beat <= self.loop[1] < until:      # round to the start of the loop
            spans = [(beat, self.loop[1]), (self.loop[0], min(self.loop[1], m.beat(m.seconds(self.loop[0]) + until - self.loop[1])))]
        heard = self.hear_sounds()
        return self.server.prepare([path for a, z in spans for part, _, path, _, _ in self.score.takes_between(a, z)
                                    if a <= float(part.start) < z]) and heard

    def hear_sounds(self):
        """Give replay( ) the project's named sounds, those that have been read in: True if that is all of them."""
        found = self.score.sounds()
        buffers = {name: (self.server.hold(path), seconds) for name, (path, seconds) in found.items()}
        self.server.mix.sounds = {name: got for name, got in buffers.items() if got[0] is not None}
        prints = {name: self.server.imprint(found[name][0]) for name in self.score.imprinted() if name in found}
        self.server.mix.prints = {name: first for name, first in prints.items() if first is not None}
        return len(self.server.mix.sounds) == len(found) and len(self.server.mix.prints) == len(prints)

    def send_replays(self, b, end, when, m):
        """Keep the sounds replay( ) has started in step with the song. Where the song starts or jumps to the middle of
        one, it is joined there; one that an edit has taken away fades out, and one that it has added is joined."""
        mix, all_of_them = self.server.mix, self.score.replays()
        jumped = self.heard_to is None or abs(self.heard_to - b) > 1e-9
        first, self.heard_to = self.heard_to is None, end
        now = (all_of_them, dict(mix.sounds))
        if not jumped and self.known and self.known[0] is now[0] and self.known[1] == now[1]:
            return
        self.known = now
        msgs = []
        if jumped:
            self.round += 1
            if first or self.within or self.cutting:
                msgs += mix.hush(list(mix.ringing), when)       # the tail of the last time it was played, or gone round
        else:
            there = {(track.id, mix.replay_key(beat, event)) for beat, track, event, _ in all_of_them}
            msgs += mix.hush([r for r in mix.ringing if (r.track, r.key) not in there or
                              r.name in mix.sounds and mix.sounds[r.name][0] != r.buffer], when)
        here = [(r.track, r.key, r.playing) for r in mix.ringing]
        for beat, track, event, part in carried(all_of_them, b, {*mix.sounds, *mix.takes} if jumped and (self.within or self.cutting) else mix.sounds):
            mine = (track.id, mix.replay_key(beat, event), (part, self.round))
            if mine in here:
                here.remove(mine)
                continue
            level, began = strip_level(self.project, track), m.seconds(beat)
            msgs += mix.sample(track, event, level, when, m.seconds(beat + event.hold) - began, (part, self.round), beat,
                               m.seconds(b) - began)[1]
            self.levels.setdefault(track.id, level)
        if msgs:
            self.put(when, msgs)

    def send_takes(self, b, end, when, m):
        """Keep the cells rendered to audio playing over this stretch. One that starts here is begun; one that should
        already be sounding, because its cell has just been rendered, is joined part-way; one whose cell has gone back
        to code is faded out."""
        mix, base = self.server.mix, m.seconds(b)
        close = lambda node, until: node and until > when and self.put(when, [message("/n_set", node, "gate", 0)])
        if self.rendered_to is None or abs(self.rendered_to - b) > 1e-9:        # the start, or round the loop again
            for node, _, until, last in self.rendered.values():
                if last > (self.rendered_to or 0) + 1e-9:      # cut off before its section was over
                    close(node, until)
            self.rendered = {}
        self.rendered_to = end
        wanted = {(track.id, part.section.id, float(part.start)): (part, track, str(path), seconds, wet)
                  for part, track, path, seconds, wet in self.score.takes_between(b, end)}
        for key in [k for k in self.rendered if k not in wanted or self.rendered[k][1] != wanted[k][2]]:
            node, _, until, last = self.rendered.pop(key)
            if last > b + 1e-9:         # its section is still going, so the cell itself has changed; else it is ringing on
                close(node, until)
        for key, (part, track, path, seconds, wet) in wanted.items():
            if key in self.rendered:
                continue
            at = max(b, key[2])
            inside, clock = m.seconds(at) - m.seconds(key[2]), when + m.seconds(at) - base
            level, node = strip_level(self.project, track), None
            ends = clock + seconds - inside
            if inside >= seconds - 0.01:
                pass                    # it has already rung out
            elif not is_long(path):
                buffer = self.server.hold(path)
                if buffer is None:
                    continue            # still being read: it is joined as soon as it is ready
                node, msgs = mix.take(track, buffer, level, inside if inside > 1e-6 else 0.0, seconds, wet)
                self.put(clock, msgs)
            else:
                ready = self.server.cues(path, ready=True) if inside <= 1e-6 else []
                if ready:
                    buffer = ready[0]
                    node, msgs = mix.stream(track, buffer, level, seconds, wet=wet)
                else:                   # part-way in: cue it a little further on, and start it when the song gets there
                    buffer, into, clock = self.joining.get(key, (None, 0.0, 0.0))
                    if buffer is None or clock < time.time() + 0.01:
                        if buffer is not None:
                            self.server.streams[buffer]["until"] = 0
                        into = inside + JOIN
                        if into < seconds - 0.05:
                            buffer = self.server.cue(path, max(1, int(into * TAKE_RATE)))
                            if buffer is not None:
                                self.joining[key] = (buffer, into, when + m.seconds(at) - base + JOIN)
                            continue
                        self.joining.pop(key, None)
                    elif not self.server.streams[buffer]["ready"]:
                        continue
                    else:
                        del self.joining[key]
                        node, msgs = mix.stream(track, buffer, level, seconds - into, 0.01, wet)
                if node:
                    self.put(clock, msgs)
                    self.server.streams[buffer]["until"] = ends + 0.3
            self.levels.setdefault(track.id, level)
            self.rendered[key] = (node, path, ends, float(part.end))
        for key in [k for k in self.joining if k not in wanted or k in self.rendered]:
            self.server.streams[self.joining.pop(key)[0]]["until"] = 0
        self.make_ready(end)

    def send_effects(self, b, end, when, m):
        """Keep the effects running that the score asks for over this stretch: start those that begin, move those
        whose settings change, and close those whose code has stopped playing."""
        mix, tracks = self.server.mix, {t.id: t for t in self.project.tracks}
        mix.routes = {t.id: self.score.bus_of(t) for t in self.project.tracks if self.score.bus_of(t)}
        mix.named, mix.order = {t.name: t.id for t in self.project.tracks}, self.score.listening()
        moved = mix.reroute()
        for ident in mix.order:         # one that is listened to must be there to be heard
            mix.ensure(tracks[ident], strip_level(self.project, tracks[ident]), moved)
            if ident not in self.levels:
                self.levels[ident] = strip_level(self.project, tracks[ident])
        mix.arrange(moved)
        if moved:
            self.put(when, moved)
        base = m.seconds(b)
        spb = lambda beat: m.seconds(beat + 1) - m.seconds(beat)
        clock = lambda beat: when + m.seconds(beat) - base
        wanted = {}
        for scope, name, run in self.score.effect_uses():
            effect = self.score.effects.get(name)
            if effect is None or scope[0] == "track" and scope[1] not in tracks:
                continue
            for a, z, values in run:
                if a < end and z > b:                   # this stretch of it sounds somewhere in [b, end)
                    wanted.setdefault((scope, name), []).append((effect, max(a, b), a, z, values))
        for key in [k for k in self.fx if k not in wanted]:     # its code has stopped playing, or was edited away
            node, _ = self.fx.pop(key)
            off, free = mix.closing(self.score.effects.get(key[1]) or self.score.gone[key[1]], node)
            self.put(when, off)
            if free:
                self.put(when + FX_TAIL, free)
        for key, stretches in wanted.items():
            for effect, at, a, z, values in stretches:
                if not mix.has_sound(values):           # still being made ready: it starts once it is
                    continue
                now = mix.settings(effect, values, (at - a) / (z - a), spb(a))
                before = None
                if key in self.fx and recording(self.fx[key][1]) != recording(now):     # it is read once, as the effect starts
                    node = before = self.fx.pop(key)[0]
                    off, free = mix.closing(effect, node)
                    self.put(clock(at), off)
                    if free:
                        self.put(clock(at) + FX_TAIL, free)
                if key not in self.fx:
                    try:
                        self.server.load(effect.path, effect.name)
                    except AudioError:
                        break
                    given = {k: v for k, v in values.items() if k == "sound"}       # which is read as it starts, and not after
                    node, msgs = mix.effect(key[0], effect, given, tracks, lambda t: strip_level(self.project, t), spb(a), before)
                    for t in tracks.values():
                        self.levels.setdefault(t.id, strip_level(self.project, t))
                    self.put(clock(at), msgs + [message("/n_set", node, *now)] if now else msgs)
                    self.fx[key] = (node, now)
                elif self.fx[key][1] != now:
                    self.put(clock(at), [message("/n_set", self.fx[key][0], *now)])
                    self.fx[key] = (self.fx[key][0], now)

    def where(self, v):
        b = self.origin + v
        if self.loop and b >= self.loop[1] - 1e-9:      # adding up many small stretches can fall a hair short of the end
            long = self.loop[1] - self.loop[0]
            over = (b - self.loop[1]) % long
            b = self.loop[0] + (over if 1e-9 < over < long - 1e-9 else 0.0)
        return b

    @property
    def position(self):
        if not self.playing:
            return None
        now, m = time.time(), self.score.tempo_map
        del self.chunks[:max(0, len(self.chunks) - 64)]
        for start, end, beat, *_ in reversed(self.chunks):
            if start <= now:
                return m.beat(m.seconds(beat) + min(now, end) - start)
        return self.chunks[0][2] if self.chunks else self.where(self.sent)

    def retime(self, loop="keep", within=False):
        """Carry on from where sending has reached, after the tempo, the form or the loop changes. If it is to stay within
        bars that it is not in, it goes straight there, to the same place in the beat."""
        if not self.playing:
            return
        self.origin, self.sent = self.where(self.sent), 0.0
        self.joined, self.turns = None, []      # what is asked for now is what holds, whatever was on its way
        if self.cue:            # a triggered section stays what is played, wherever in the song it now is
            part, was = self.part_of(self.cue), self.began
            if part:
                self.follow(self.cue, part)
                self.origin += self.began - was
                if not self.began - 1e-9 <= self.origin < float(part.end):
                    self.origin = self.began + (self.origin - self.began) % float(part.beats)
                return self.aim()
            waits = self.pending        # its section has gone, but one that waits still has its turn
            self.release()
            self.pending, loop = waits, None if loop == "keep" else loop
        self.aim()
        if loop != "keep":
            self.loop = loop if loop and loop[1] > loop[0] else None
            self.within = bool(self.loop and within)
            if self.within and not self.loop[0] - 1e-9 <= self.origin < self.loop[1]:
                self.origin = self.loop[0] + (self.origin - self.loop[0]) % (self.loop[1] - self.loop[0])

    # -- sections triggered while it plays ------------------------------------------
    def put(self, when, msgs, born=None, spare=(), off=False):
        """Send messages for a moment to come, and remember them until it has: a trigger may need to take them back."""
        self.server.send(bundle(when, msgs))
        self.log.append((when, msgs, born, spare, off))

    def part_of(self, cue):
        return next((p for p in self.score.parts if p.section.id == cue.section and p.visit == cue.visit), None)

    def trigger(self, cue):
        """Play a section, at the moment its cue says: False if the song never plays it. Another that is waiting gives way."""
        part = self.part_of(cue)
        if not part:
            return False
        if not self.playing:
            self.start(cue=cue)
            return True
        self.catch_up()
        at, beat = self.moment("now")
        if cue.again == "keep" and part.start <= beat < part.end:
            self.pending = None
            turned = next((gone for gone, _ in self.turns if gone > at + 1e-9), None)
            left = at + float(part.end) - beat if cue.then != "on" and not part.start <= self.where(self.sent) <= part.end else None
            if turned is not None or left is not None and cue.then != "back":
                self.rewind(left if turned is None else turned)     # what comes after it had been sent already
                self.jump(self.where(self.sent), cut=True)
            if cue.then != "back":          # which goes back to where it was before this section, if it was anywhere
                self.home = None
                self.follow(cue, part)
            return True
        self.pending, self.at = cue, self.moment(cue.start)[0]
        if self.at < self.gone - 1e-9:      # it is among what has been sent already
            self.rewind(self.at)
            self.land(cut=True)
        return True

    def release(self):
        """Let the song, or a loop chosen by hand, take over from a triggered section."""
        self.cue = self.pending = self.until = self.home = None
        self.turns = []

    def aim(self):
        """Find the moment that what is waiting waits for again, after an edit."""
        if self.pending:
            at = self.moment(self.pending.start)[0]
            self.at = at if at >= self.gone else max(self.at, self.gone)

    def moment(self, start):
        """When something that starts so would: (beats sent before then, the beat of the song that is playing now)."""
        now, m, score = time.time() + SWIFT, self.score.tempo_map, self.score
        gone, b = self.gone, self.where(self.sent)
        if now < self.t_sent and self.chunks:
            began, end, first, before = next((c for c in reversed(self.chunks) if c[0] <= now), self.chunks[0])
            b = m.beat(m.seconds(first) + min(max(now, began), end) - began)
            gone = before + b - first
        bar = next((bar for bar in score.bars() if bar[0] - 1e-6 <= b < bar[1] - 1e-6), None)
        if start == "now" or not bar:
            return gone, b
        if start == "end":
            to = float(bar[2].end)
        elif b - bar[0] < 1e-6:
            to = b
        elif start == "beat":
            to = min(bar[0] + math.ceil(b - bar[0] - 1e-6), bar[1])
        else:
            to = bar[1]
        for end in (self.until, self.loop and self.loop[1]):
            if end and b < end:
                to = min(to, end)
        return gone + to - b, b

    def follow(self, cue, part):
        """Play on as a cue says, now that its section has begun."""
        self.began, end = float(part.start), float(part.end)
        self.loop, self.within = ((self.began, end) if cue.then == "loop" else None), False
        self.until = end if cue.then in ("back", "stop") else None
        self.cue = cue if cue.then != "on" else None

    def land(self, cut=False):
        """The moment has come for the section that waits. cut: what was sent for later has been taken back."""
        cue, self.pending = self.pending, None
        part = self.part_of(cue)
        self.turn()
        if part:
            b = self.where(self.sent)
            inside = next((p for p in self.score.parts if p.start <= b < p.end), self.score.parts[-1])
            was = ((inside.section.id, inside.visit, b - float(inside.start)), self.loop, self.within, self.cue, self.until)
            if cue.then != "back":
                self.home = None
            elif not self.home:             # one that interrupts another goes back to where the first would have
                self.home = was
            self.jump(float(part.start), cut)
            self.follow(cue, part)
        elif cut:
            self.jump(self.where(self.sent), cut)

    def go_home(self):
        """Go back to where the song was before a section that plays once, wherever that now is."""
        ((ident, visit, inside), loop, within, cue, _), self.home = self.home, None
        part = next((p for p in self.score.parts if p.section.id == ident and p.visit == visit), None)
        if part:
            self.jump(float(part.start) + min(inside, float(part.beats)))
        self.loop, self.within, self.cue, self.until = loop, within, None, None
        if cue and self.part_of(cue):
            self.follow(cue, self.part_of(cue))

    def turn(self):
        """Remember how it was playing, before a change of section that a trigger may yet take back."""
        self.turns = self.turns[-7:] + [(self.gone, (self.loop, self.within, self.cue, self.until, self.home, self.began))]

    def jump(self, beat, cut=False):
        """Go to a beat of the song from where sending has reached. Notes that are held end there, unless it is where the
        song was going anyway."""
        if cut or abs(self.where(self.sent) - beat) > 1e-9:
            when, ending = self.t_sent, [x for x in self.log if x[4] and x[0] > self.t_sent]
            self.gone_early(decode(x[1][0])[1][0] for x in ending)
            self.log = [x for x in self.log if not (x[4] and x[0] > when)]
            for _, msgs, born, spare, off in ending:        # remembered too: another trigger may come before they are acted on
                self.put(when, msgs, born, spare, off)
            self.joined, self.cutting = None, True
            self.heard_to = self.rendered_to = -1.0
        self.origin, self.sent, self.ended = beat, 0.0, False

    def gone_early(self, nodes):
        """Nodes that end before they were to: what is said to them later finds nothing, which is no fault."""
        over = self.server.over
        over.update(dict.fromkeys(nodes))
        for node in list(over)[:max(0, len(over) - 4000)]:
            del over[node]

    def rewind(self, at):
        """Take back what has been sent from a moment on, in beats sent since the start. The server forgets all that it was
        to do later, and is told again of what still holds: how the effects and the levels were left, which is how they
        are remembered here, comes about at that moment at once. What was to begin sounding after it does not. The server
        acts a little ahead of the clock, so some of that may have begun: it is ended."""
        m, reached, now = self.score.tempo_map, self.t_sent, time.time()
        while len(self.chunks) > 1 and self.chunks[-1][3] > at + 1e-9:
            self.chunks.pop()
        began, _, first, before = self.chunks[-1]
        b = first + max(at - before, 0.0)
        when = began + m.seconds(b) - m.seconds(first)
        self.chunks[-1] = (began, when, first, before)
        self.t_sent, self.gone, self.origin, self.sent = when, at, b, 0.0
        undone = [how for gone, how in self.turns if gone > at + 1e-9]
        if undone:                          # a change of section that is taken back with the rest: it plays as it did before
            self.loop, self.within, self.cue, self.until, self.home, self.began = undone[0]
            del self.turns[-len(undone):]
        log, self.log = self.log, []
        self.coming = [x for x in self.coming if x[3] < when - 1e-6]
        heapq.heapify(self.coming)
        mix, lost, untaken = self.server.mix, [], set()     # the nodes that are not to sound after all, and buffers not recorded
        self.server.mended = now + 1.0
        self.server.send(message("/clearSched"))
        for due, msgs, born, spare, off in log:
            if due <= now - 0.005:          # done, without a doubt; what is said twice does no harm
                continue
            if born is None and due < when - 1e-6:
                self.put(due, msgs)
            elif born is None:              # a sound that was to start then does not; the rest is how things were left
                kept = []
                for msg in msgs:
                    args = decode(msg)[1] if msg.startswith(b"/s_new\0\0") else ()
                    if args and args[0] in (REPLAY, TAKE, STREAM, RECORD):
                        lost.append(args[1])
                        if args[0] == RECORD:
                            untaken.add(args[args.index("buf") + 1])
                    else:
                        kept.append(msg)
                if kept:
                    self.put(when if due <= reached + 1e-6 else due, kept)
            elif born >= when - 1e-6:       # a note that is not to be: only what its track needed is kept
                lost += [decode(msg)[1][1] for msg in msgs[len(spare):] if msg.startswith(b"/s_new\0\0")]
                if spare:
                    self.put(when, list(spare))
            elif off and due > when:
                self.log.append((due, msgs, born, spare, off))      # `jump` ends it sooner
            elif due <= when:
                self.put(due, msgs, born, spare, off)
        self.gone_early(lost)
        mix.ringing = [r for r in mix.ringing if r.node not in set(lost)]
        mix.takes = {name: [t for t in some if t[0] not in untaken or t[2] - t[1] < when - 1e-6] for name, some in mix.takes.items()}
        for some in range(0, len(lost), 100):
            self.put(when, [message("/n_set", node, "gate", 0) for node in lost[some:some + 100]])

    def held(self, b):
        """What is left of the notes that began earlier in the sections sounding at a beat and last beyond it."""
        left = []
        for beat, track, event, part in self.score.placed(min((float(p.start) for p in self.score.parts_at(b)), default=b), b):
            inst = self.library.get(track.instrument)
            if not event.sample and inst and inst.gated and beat + event.hold > b + 0.05:
                left.append((b, track, remains(event, b - beat), part))
        return left

    def sync_levels(self, force=False):
        msgs = []
        for t in self.project.tracks:
            level = strip_level(self.project, t)
            if force or self.levels.get(t.id) != level:
                self.levels[t.id] = level
                msgs += self.server.mix.level(t, level)
        mix = self.server.mix
        mix.bus_levels = self.project.buses         # what a bus that is yet to be made starts at
        for name in mix.shared:
            level = self.project.bus_level(name)
            if force or self.levels.setdefault(("bus", name), mix.made_at[name]) != level:
                self.levels["bus", name] = level
                msgs += mix.bus_level(name, level)
        if msgs:
            self.server.send(bundle(None, msgs))

    def send_trims(self, b, end, when, m):
        """Keep each strip's gain( ) trim on the curve the score gives for this stretch."""
        jumped = self.joined is None or abs(self.joined - b) > 1e-9    # a start, a loop back or a retime
        self.joined = end
        moving = self.score.gains_between(b, end)
        for track in self.project.tracks:
            if not jumped and track.id not in moving:
                continue
            segments = self.score.trims(track)
            if not segments and track.id not in self.trimmed:
                continue
            self.trimmed.add(track.id)
            msgs = []
            self.server.mix.ensure(track, strip_level(self.project, track), msgs)
            self.levels.setdefault(track.id, strip_level(self.project, track))
            if msgs:
                self.server.send(bundle(None, msgs))
            if jumped:
                now = self.score.trim_state(track, b) or (0.0, 0.0, 0.0)
                self.put(when, self.server.mix.trim(track, now[0], now[1], m.seconds(b + now[2]) - m.seconds(b)))
            for start, stop, a, to in segments:
                if b <= start < end and not (jumped and start == b):
                    self.put(when + m.seconds(start) - m.seconds(b),
                                            self.server.mix.trim(track, a, to, m.seconds(stop) - m.seconds(start)))

    def pump(self):
        if not self.playing:
            return
        self.server.drain()
        self.server.reap()
        self.sync_levels()
        with self.score.steady():       # nothing is edited while this goes on, so it is looked at for changes only once
            self.send_ahead()
        self.send_moves()
        now = time.time()
        if now > self.pruned + 0.5:
            self.pruned, self.log = now, [x for x in self.log if x[0] > now - 0.01]

    def load_used(self):
        """Have the server hold every instrument and effect of the song, so that none has to be waited for as it plays."""
        used = [self.library.get(t.instrument) for t in self.score.players()]
        used += [self.score.effects.get(name) for _, name, _ in self.score.effect_uses()]
        used = [d for d in used if d and self.asked.get(d.name) != d.path]
        if used:
            self.asked.update((d.name, d.path) for d in used)       # once each: what will not load is not asked for again
            self.server.load_all(used)

    def send_moves(self):
        """Send the small steps that notes move in, those of the next moment only. All of a dense bar's at once would be
        thousands of messages, more than the way to the server holds, and notes would be lost among them."""
        until = time.time() + LOOKAHEAD if self.playing else math.inf       # or, as the song is over, whatever is left
        while self.coming and self.coming[0][0] < until:
            when, _, msgs, born = heapq.heappop(self.coming)
            self.put(when, msgs, born)

    def limit(self, b):
        """The beat that the song stops at, or goes back from, if it plays on from this one."""
        return self.until if self.until is not None else self.loop[1] if self.loop and b < self.loop[1] else self.score.length

    def catch_up(self):
        """If the computer was busy for so long that the song fell behind, it goes on from where it was: what was missed is
        not sent all at once, and what sounded through the pause is put back in step."""
        b = self.where(self.sent)
        if self.ended and (self.pending or b < self.limit(b) - 1e-9):       # it had ended, and there is more of it after all
            self.ended = False
        if not self.ended and self.t_sent < time.time():
            self.t_sent = time.time() + 0.05
            if self.chunks:
                self.jump(self.where(self.sent), cut=True)

    def send_ahead(self):
        """Send everything that starts before LOOKAHEAD from now and has not been sent."""
        m = self.score.tempo_map
        if self.t_sent < time.time() + LOOKAHEAD:       # what takes longest to work out, before there is a time to keep to
            self.score.listening(), [self.score.bus_of(t) for t in self.project.tracks]
            self.load_used()
            self.catch_up()
        target = time.time() + LOOKAHEAD
        if self.pending and self.project.audio and self.part_of(self.pending):
            self.make_ready(float(self.part_of(self.pending).start))
        while self.t_sent < target - 1e-6:
            if self.pending and self.gone >= self.at - 1e-9:
                self.land()
            b = self.where(self.sent)
            limit = self.limit(b)
            if b >= limit - 1e-9 and self.home:
                self.turn()
                self.go_home()
                continue
            if b >= limit - 1e-9:   # past the end with no loop to return to
                if not self.ended:
                    self.ended = True
                    fading = self.server.mix.hush(self.server.mix.outlast(self.t_sent), self.t_sent, CLOSING)
                    if fading:
                        self.put(self.t_sent, fading)
                if time.time() >= self.t_sent:
                    self.playing = False
                break
            base = m.seconds(b)
            end = min(limit, max(b + 1e-4, m.beat(base + target - self.t_sent)))
            if self.pending:
                end = min(end, b + self.at - self.gone)
            self.send_trims(b, end, self.t_sent, m)
            self.send_effects(b, end, self.t_sent, m)
            if self.project.audio or self.rendered or self.joining:
                self.send_takes(b, end, self.t_sent, m)
            else:
                self.rendered_to = end
            self.hear_sounds()
            arrived = (self.within or self.cutting) and (self.heard_to is None or abs(self.heard_to - b) > 1e-9)
            self.send_replays(b, end, self.t_sent, m)
            self.cutting = False
            for beat, track, event, part in (self.held(b) if arrived else []) + self.score.placed(b, end):
                if event.sample:        # the song's own sound, recorded or played back
                    when = self.t_sent + m.seconds(beat) - base
                    level = strip_level(self.project, track)
                    ahead, on = self.server.mix.sample(track, event, level, when, m.seconds(beat + event.hold) - m.seconds(beat),
                                                       (part, self.round), beat)
                    self.levels.setdefault(track.id, level)
                    for msgs, at in ((ahead, None), (on, when)):
                        if msgs:
                            self.put(at, msgs) if at else self.server.send(bundle(None, msgs))
                    continue
                inst = self.library.get(track.instrument)
                if inst is None or not (inst.routed or self.project.audible(track)):
                    continue
                try:
                    self.server.load(inst.path, inst.name)
                except AudioError:
                    continue
                level = strip_level(self.project, track)
                on, off = self.server.mix.note(track, inst, event, level, 0)
                self.levels.setdefault(track.id, level)
                when = self.t_sent + m.seconds(beat) - base
                self.put(when, on, when, on[:-1])
                until = min(beat + event.hold, self.loop[1]) if self.within else beat + event.hold     # or it would pile up
                for after, msgs in self.server.mix.bends:
                    if beat + after <= until:
                        self.counted += 1
                        heapq.heappush(self.coming, (self.t_sent + m.seconds(beat + after) - base, self.counted, msgs, when))
                if self.server.mix.bends:       # a sound that dies away by itself may be gone before its last, which is no fault
                    self.gone_early(decode(self.server.mix.bends[0][1][0])[1][:1])
                if off:
                    self.put(self.t_sent + m.seconds(until) - base, off, when, off=True)
            length = m.seconds(end) - base
            self.chunks.append((self.t_sent, self.t_sent + length, b, self.gone))
            self.t_sent += length
            self.sent += end - b
            self.gone += end - b
