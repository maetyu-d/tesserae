"""Sound: a private scsynth, spoken to in OSC, live or rendered to a file."""

import atexit
import shutil
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path

DEFS = Path(__file__).resolve().parent / "defs"
STRIP, LIMITER = "tesseraeStrip", "tesseraeLimiter"
RECORD, REPLAY = "tesseraeRecord", "tesseraeReplay"
OWN = (STRIP, LIMITER, RECORD, REPLAY)
TAPE = 1003           # the group the recorders run in: after everything else, before the limiter
# Between the notes and the limiter, in this order: each track's effects, the track strips, each bus's
# effects, the bus strips, and the effects on the whole song.
FXS, BUSFX, BUSSTRIPS, ALLFX = 1004, 1005, 1006, 1007
FIRST_SHARED = 512    # the first bus that tracks share
FX_TAIL = 8.0         # seconds an effect is left to ring after its code stops playing
BUFFERS = 64          # recordings kept at once; the oldest is written over
LONGEST = 60.0        # seconds in one recording
NTP = 2208988800
ROOT, SOURCES, STRIPS = 1000, 1001, 1002
FIRST_BUS = 32
LOOKAHEAD = 0.18      # seconds of notes sent ahead of the clock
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

class Mix:
    """Which bus and group each track plays into."""

    def __init__(self):
        self.tracks = {}   # track id -> (bus, group, strip node)
        self.next_node = 2000
        self.rate = 48000  # the server's frames a second, for the size of a recording
        self.takes = {}    # name -> [(buffer, seconds long, the clock time it is complete), ...], newest last
        self.taken = 0
        self.missed = set()     # names replayed before any recording of them was complete
        self.routes = {}   # track id -> the name of the bus it plays into, for tracks that share one
        self.sent_to = {}  # track id -> the bus name its strip was last pointed at
        self.shared = {}   # bus name -> (bus, effects group, strip node)
        self.chains = {}   # track id -> its effects group

    def node(self):
        self.next_node += 1
        return self.next_node

    def opening(self):
        return [message("/g_new", ROOT, 0, 0),
                *(message("/g_new", group, 1, ROOT) for group in (SOURCES, FXS, STRIPS, BUSFX, BUSSTRIPS, ALLFX, TAPE)),
                message("/s_new", LIMITER, self.node(), 1, ROOT, "out", 0)]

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
            msgs.append(message("/s_new", STRIP, strip, 1, STRIPS, "in", bus, "out", out, "amp", float(level)))
        return self.tracks[track.id]

    def share(self, name, msgs):
        """The bus several tracks play into: (bus, its effects group, its strip)."""
        if name not in self.shared:
            bus = FIRST_SHARED + 2 * len(self.shared)
            chain, strip = self.node(), self.node()
            self.shared[name] = (bus, chain, strip)
            msgs.append(message("/g_new", chain, 1, BUSFX))
            msgs.append(message("/s_new", STRIP, strip, 1, BUSSTRIPS, "in", bus, "out", 0, "amp", 1.0))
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

    def effect(self, scope, effect, values, tracks, level, seconds_a_beat):
        """Start an effect where `scope` says: (its node, the messages). `tracks` is {id: track}."""
        msgs = []
        if scope[0] == "track":
            bus = self.ensure(tracks[scope[1]], level(tracks[scope[1]]), msgs)[0]
            group = self.chains[scope[1]]
        elif scope[0] == "bus":
            bus, group, _ = self.share(scope[1], msgs)
        else:
            bus, group = 0, ALLFX
        node = self.node()
        msgs.append(message("/s_new", effect.name, node, 1, group, "in", bus, "out", bus,
                            *self.settings(effect, values, 0.0, seconds_a_beat)))
        return node, msgs

    @staticmethod
    def settings(effect, values, place, seconds_a_beat):
        """Control names and numbers for /s_new or /n_set. `place` is how far through its stretch the effect is,
        from 0 to 1, for a control with a shape; beats: is a time: in beats."""
        args = []
        for k, v in values.items():
            if isinstance(v, tuple):
                at = min(max(place, 0.0), 1.0) * (len(v) - 1)
                j = min(int(at), len(v) - 2) if len(v) > 1 else 0
                v = v[j] + (v[j + 1] - v[j]) * (at - j) if len(v) > 1 else v[0]
            if k == "beats" and "beats" not in effect.controls:
                k, v = "time", v * seconds_a_beat
            args += [k, float(v)]
        return args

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

    def trim(self, track, start, to, seconds):
        """Move a track's gain( ) trim from one decibel level to another."""
        return [message("/n_set", self.tracks[track.id][2], "trimFrom", float(start), "trimTo", float(to),
                        "trimTime", float(seconds), "t_trim", 1)]

    def sample(self, track, event, level, when, seconds):
        """A recording or a replay: (messages to send ahead, messages at the start). `when` is the clock time it
        starts and `seconds` how long it lasts. A replay of something not yet recorded sends nothing."""
        ahead, start = [], []
        name = event.sample[1]
        if event.sample[0] == "record":
            seconds = min(seconds, LONGEST)
            buffer = self.taken % BUFFERS
            self.taken += 1
            ahead.append(message("/b_alloc", buffer, max(int(seconds * self.rate + 0.5), 1), 2))
            start.append(message("/s_new", RECORD, self.node(), 1, TAPE, "buf", buffer, "in", 0))
            self.takes[name] = (self.takes.get(name, []) + [(buffer, seconds, when + seconds)])[-2:]
            return ahead, start
        ready = [t for t in self.takes.get(name, []) if t[2] <= when + 1e-6]
        if not ready:
            self.missed.add(name)
            return ahead, start
        buffer, length, _ = ready[-1]
        _, _, a, b, speed, backwards = event.sample
        span = (b - a) * length
        if speed == "fit":
            speed = span / max(seconds, 1e-4) * (-1 if backwards else 1)
        bus, group, _ = self.ensure(track, level, start)
        start.append(message("/s_new", REPLAY, self.node(), 0, group, "out", bus, "buf", buffer, "from", float(a), "to", float(b),
                             "rate", float(speed), "dur", float(min(seconds, span / abs(speed))),
                             "amp", float(event.controls.get("amp", 1.0)), "pan", float(event.controls.get("pan", 0.0))))
        return ahead, start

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


def definition_messages(paths):
    return [message("/d_recv", Path(p).read_bytes()) for p in paths]


def render(project, score, library, path, rate=48000):
    """Write the whole song to a stereo WAV with scsynth's offline mode."""
    m = score.tempo_map
    mix = Mix()
    mix.rate = rate
    used = {t.instrument for t in project.tracks if t.instrument in library}
    first = definition_messages([*(DEFS / f"{n}.scsyndef" for n in OWN),
                                 *(library[n].path for n in sorted(used))]) + mix.opening()
    loaded = set()
    timed = []
    for track in project.tracks:
        moves = score.trims(track)
        if moves:
            mix.ensure(track, strip_level(project, track), first)
            timed += [(m.seconds(start), mix.trim(track, a, b, m.seconds(end) - m.seconds(start))) for start, end, a, b in moves]
    mix.routes = {t.id: score.bus_of(t) for t in project.tracks if score.bus_of(t)}
    tracks = {t.id: t for t in project.tracks}
    render.unknown = []
    for scope, name, run in score.effect_uses():
        effect = score.effects.get(name)
        if effect is None or scope[0] == "track" and scope[1] not in tracks:
            continue
        if effect.name not in loaded:
            loaded.add(effect.name)
            first += definition_messages([effect.path])
        start, end = run[0][0], run[-1][1]
        spb = lambda beat: m.seconds(beat + 1) - m.seconds(beat)
        node, msgs = mix.effect(scope, effect, run[0][2], tracks, lambda t: strip_level(project, t), spb(start))
        timed.append((m.seconds(start), msgs))
        for a, b, values in run:
            if a > start:
                timed.append((m.seconds(a), [message("/n_set", node, *mix.settings(effect, values, 0.0, spb(a)))]))
            moving = {k: v for k, v in values.items() if isinstance(v, tuple)}
            if moving:                          # a control with a shape moves across its stretch, in small steps
                steps = max(2, min(960, round((b - a) * 24)))
                timed += [(m.seconds(a + (b - a) * i / steps),
                           [message("/n_set", node, *mix.settings(effect, moving, i / steps, spb(a)))]) for i in range(1, steps + 1)]
        if end < score.length - 1e-9:
            off, free = mix.closing(effect, node)
            timed.append((m.seconds(end), off))
            if free:
                timed.append((m.seconds(end) + FX_TAIL, free))
    for beat, track, event in score.between(0, score.length):
        if event.sample:
            when = m.seconds(beat)
            ahead, start = mix.sample(track, event, strip_level(project, track), when, m.seconds(beat + event.hold) - when)
            timed += [(when, msgs) for msgs in (ahead, start) if msgs]
            continue
        inst = library.get(track.instrument)
        if inst is None or not (inst.routed or project.audible(track)):
            continue
        start, end = mix.note(track, inst, event, strip_level(project, track), 0)
        timed.append((m.seconds(beat), start))
        timed += [(m.seconds(beat + after), msgs) for after, msgs in mix.bends]
        if end:
            timed.append((m.seconds(beat + event.hold), end))
    timed.sort(key=lambda x: x[0])
    render.missed = sorted(mix.missed)
    total = m.seconds(score.length) + TAIL
    with tempfile.TemporaryDirectory() as tmp:
        osc = Path(tmp) / "score.osc"
        with open(osc, "wb") as f:
            for when, msgs in [(0.0, first), *((w + 0.05, m) for w, m in timed), (total, [message("/c_set", 0, 0)])]:
                data = bundle(when, msgs, epoch=0)
                f.write(struct.pack(">i", len(data)) + data)
        binary = scsynth_binary()
        run = subprocess.run([binary, "-N", str(osc), "_", str(path), str(rate), "WAV", "int16",
                              "-o", "2", "-m", "262144", *plugin_args(binary)], capture_output=True, text=True)
    # scsynth can crash while unloading extension plug-ins after the file is complete,
    # so judge the render by the file and the server's own complaints.
    log = run.stdout + run.stderr
    problems = [line for line in log.splitlines() if "FAILURE" in line or "*** ERROR" in line]
    if not Path(path).is_file() or Path(path).stat().st_size < total * rate * 4 * 0.98:
        raise AudioError("scsynth could not render: " + " ".join(problems or log.splitlines()[-3:])[:400])
    return total


# -- live ----------------------------------------------------------------------

class Server:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.05)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        binary = scsynth_binary()
        self.process = subprocess.Popen(
            [binary, "-u", str(self.port), "-B", "127.0.0.1", "-i", "0", "-D", "0", "-R", "0",
             "-m", "131072", *plugin_args(binary)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        atexit.register(self.close)
        self.loaded = {}       # SynthDef name -> the file it was loaded from
        self.failures = []     # /fail replies, newest last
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
        except OSError:
            pass

    def wait(self, address, seconds=2.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                got, args = decode(self.sock.recv(65536))
            except socket.timeout:
                continue
            except (OSError, ValueError):
                return None
            if got == "/fail":
                self.failures.append(" ".join(str(a) for a in args))
            if got == address:
                return args
        return None

    def drain(self):
        self.sock.settimeout(0)
        try:
            while True:
                got, args = decode(self.sock.recv(65536))
                if got == "/fail":
                    self.failures.append(" ".join(str(a) for a in args))
        except (BlockingIOError, OSError, ValueError):
            pass
        finally:
            self.sock.settimeout(0.05)

    def load(self, path, name):
        if self.loaded.get(name) == str(path):
            return
        # Large definitions do not fit a UDP packet, so the server reads those itself.
        data = Path(path).read_bytes()
        self.send(message("/d_recv", data) if len(data) < 8000 else message("/d_load", str(path)))
        if self.wait("/done", 3.0) is None:
            raise AudioError(f"scsynth did not load {name}")
        self.loaded[name] = str(path)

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
        for group in (SOURCES, FXS, BUSFX, ALLFX):
            self.send(message("/g_deepFree", group))

    def close(self):
        # This scsynth build can crash in its own /quit, so end the process directly.
        if getattr(self, "process", None) and self.process.poll() is None:
            self.send(message("/g_freeAll", 0))
            self.process.kill()
            self.process.wait(2.0)
        self.sock.close()


class Player:
    """Sends the notes a little ahead of the clock; call pump() often."""

    def __init__(self, project, score, library, server):
        self.project, self.score, self.library, self.server = project, score, library, server
        self.playing = False
        self.loop = None       # (start beat, end beat) or None
        self.levels = {}
        self.joined, self.trimmed = None, set()
        self.fx = {}           # (scope, effect name) -> (node, the settings last sent), for effects now running

    # Beats run on a line that never wraps; `where` folds it into the song. The clock
    # time of each stretch sent comes from the score's tempo map.
    def start(self, beat=0.0, loop=None):
        self.loop = loop if loop and loop[1] > loop[0] else None
        self.origin = float(beat)
        self.sent = 0.0                    # beats sent since the origin
        self.t_sent = time.time() + 0.05   # the clock time those beats end at
        self.chunks = []                   # (clock start, clock end, first beat) of stretches sent
        self.joined = None     # the beat the last sent stretch ended on
        self.playing = True
        self.sync_levels(force=True)

    def stop(self):
        self.playing = False
        self.fx = {}
        self.server.silence()

    def send_effects(self, b, end, when, m):
        """Keep the effects running that the score asks for over this stretch: start those that begin, move those
        whose settings change, and close those whose code has stopped playing."""
        mix, tracks = self.server.mix, {t.id: t for t in self.project.tracks}
        mix.routes = {t.id: self.score.bus_of(t) for t in self.project.tracks if self.score.bus_of(t)}
        moved = mix.reroute()
        if moved:
            self.server.send(bundle(when, moved))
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
            self.server.send(bundle(when, off))
            if free:
                self.server.send(bundle(when + FX_TAIL, free))
        for key, stretches in wanted.items():
            for effect, at, a, z, values in stretches:
                now = mix.settings(effect, values, (at - a) / (z - a), spb(a))
                if key not in self.fx:
                    try:
                        self.server.load(effect.path, effect.name)
                    except AudioError:
                        break
                    node, msgs = mix.effect(key[0], effect, {}, tracks, lambda t: strip_level(self.project, t), spb(a))
                    for t in tracks.values():
                        self.levels.setdefault(t.id, strip_level(self.project, t))
                    self.server.send(bundle(clock(at), msgs + [message("/n_set", node, *now)] if now else msgs))
                    self.fx[key] = (node, now)
                elif self.fx[key][1] != now:
                    self.server.send(bundle(clock(at), [message("/n_set", self.fx[key][0], *now)]))
                    self.fx[key] = (self.fx[key][0], now)

    def where(self, v):
        b = self.origin + v
        if self.loop and b >= self.loop[1]:
            b = self.loop[0] + (b - self.loop[1]) % (self.loop[1] - self.loop[0])
        return b

    @property
    def position(self):
        if not self.playing:
            return None
        now, m = time.time(), self.score.tempo_map
        del self.chunks[:max(0, len(self.chunks) - 64)]
        for start, end, beat in reversed(self.chunks):
            if start <= now:
                return m.beat(m.seconds(beat) + min(now, end) - start)
        return self.chunks[0][2] if self.chunks else self.where(self.sent)

    def retime(self, loop="keep"):
        """Carry on from where sending has reached, after the tempo, the form or the loop changes."""
        if not self.playing:
            return
        self.origin, self.sent = self.where(self.sent), 0.0
        self.joined = None
        if loop != "keep":
            self.loop = loop if loop and loop[1] > loop[0] else None

    def sync_levels(self, force=False):
        msgs = []
        for t in self.project.tracks:
            level = strip_level(self.project, t)
            if force or self.levels.get(t.id) != level:
                self.levels[t.id] = level
                msgs += self.server.mix.level(t, level)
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
                self.server.send(bundle(when, self.server.mix.trim(track, now[0], now[1], m.seconds(b + now[2]) - m.seconds(b))))
            for start, stop, a, to in segments:
                if b <= start < end and not (jumped and start == b):
                    self.server.send(bundle(when + m.seconds(start) - m.seconds(b),
                                            self.server.mix.trim(track, a, to, m.seconds(stop) - m.seconds(start))))

    def pump(self):
        if not self.playing:
            return
        self.server.drain()
        self.sync_levels()
        m = self.score.tempo_map
        target = time.time() + LOOKAHEAD
        while self.t_sent < target - 1e-6:
            b = self.where(self.sent)
            limit = self.loop[1] if self.loop and b < self.loop[1] else self.score.length
            if b >= limit - 1e-9:   # past the end with no loop to return to
                if time.time() >= self.t_sent:
                    self.playing = False
                break
            base = m.seconds(b)
            end = min(limit, max(b + 1e-4, m.beat(base + target - self.t_sent)))
            self.send_trims(b, end, self.t_sent, m)
            self.send_effects(b, end, self.t_sent, m)
            for beat, track, event in self.score.between(b, end):
                if event.sample:        # the song's own sound, recorded or played back
                    when = self.t_sent + m.seconds(beat) - base
                    level = strip_level(self.project, track)
                    ahead, on = self.server.mix.sample(track, event, level, when, m.seconds(beat + event.hold) - m.seconds(beat))
                    self.levels.setdefault(track.id, level)
                    for msgs, at in ((ahead, None), (on, when)):
                        if msgs:
                            self.server.send(bundle(at, msgs))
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
                self.server.send(bundle(when, on))
                for after, msgs in self.server.mix.bends:
                    self.server.send(bundle(self.t_sent + m.seconds(beat + after) - base, msgs))
                if off:
                    self.server.send(bundle(self.t_sent + m.seconds(beat + event.hold) - base, off))
            length = m.seconds(end) - base
            self.chunks.append((self.t_sent, self.t_sent + length, b))
            self.t_sent += length
            self.sent += end - b
