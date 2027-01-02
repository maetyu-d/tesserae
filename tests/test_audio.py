"""Renders short projects with scsynth and measures what comes out."""
import math
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
from tesserae import audio, instruments, lang  # noqa: E402
from tesserae.model import Project  # noqa: E402
from tesserae.score import Score  # noqa: E402

try:
    audio.scsynth_binary()
    SCSYNTH = True
except audio.AudioError:
    SCSYNTH = False
LIBRARY = instruments.scan()
TONE = "note(C4, step: 16, amp: 0.2)"


def project(cells, bars=4, section_code=""):
    """One tone track at 120 bpm; a cell per section."""
    p = Project()
    p.tempo = 120
    track = p.add_track("boustroTone")
    for code in cells:
        s = p.add_section(bars=bars)
        s.code = section_code
        p.set_cell(track, s, code)
    return p


def loudness(p, seconds):
    """RMS in a 0.3 s window centred on each time."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "out.wav"
        audio.render(p, Score(p, LIBRARY), LIBRARY, path)
        with wave.open(str(path)) as w:
            rate = w.getframerate()
            data = struct.unpack(f"<{w.getnframes() * 2}h", w.readframes(w.getnframes()))
    out = []
    for t in seconds:
        part = data[int((t - 0.15) * rate) * 2:int((t + 0.15) * rate) * 2]
        out.append(math.sqrt(sum(x * x for x in part) / len(part)))
    return out


def db(a, b):
    return 20 * math.log10(max(a, 1e-9) / b)


def running(pid):
    """Whether a process is running, and not only waiting to be cleared away."""
    state = subprocess.run(["ps", "-p", str(pid), "-o", "state="], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def ends(pid, seconds=5):
    end = time.monotonic() + seconds
    while running(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not running(pid)


class Leaving(unittest.TestCase):
    """The sound server goes when the program does, however that ends."""

    @unittest.skipUnless(SCSYNTH, "scsynth is not installed")
    def test_killed(self):
        code = ("import time\nfrom tesserae import audio\ns = audio.Server()\n"
                "print(s.process.pid, s.watcher.pid, flush=True)\ntime.sleep(60)")
        for how in (signal.SIGKILL, signal.SIGTERM):
            with subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True) as app:
                server, watcher = map(int, app.stdout.readline().split())
                self.assertTrue(running(server) and running(watcher))
                app.send_signal(how)
                app.wait()
            self.assertTrue(ends(server), "scsynth was left running")
            self.assertTrue(ends(watcher), "the watcher was left running")

    @unittest.skipUnless(SCSYNTH, "scsynth is not installed")
    def test_closed(self):
        for crashed in (False, True):
            server = audio.Server()
            pid, watcher = server.process.pid, server.watcher.pid
            if crashed:
                server.process.kill()
                server.process.wait()
            server.close()
            server.close()              # as at exit, after the window has closed it
            self.assertFalse(running(pid) or running(watcher))

    def test_leaves_other_programs_alone(self):
        other = subprocess.Popen(["sleep", "30"])       # has the number a server had
        try:
            watcher = audio.watch(other.pid, 57110)
            watcher.stdin.close()
            watcher.wait(5)
            self.assertTrue(running(other.pid))
        finally:
            other.kill()
            other.wait()


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Meters(unittest.TestCase):
    """What the sound says of its levels, on the real server, with the faders 60 dB down so that nothing is heard."""

    def test_a_song_of_many_tracks_is_set_up_in_one_long_message(self):
        bundle, message = audio.bundle, audio.message
        server = audio.Server()
        try:
            long = bundle(None, [message("/g_new", 5000 + i, 1, 0) for i in range(600)])
            self.assertGreater(len(long), 9216)             # the most that macOS sends, if it is not asked for more
            server.send(long)
            server.send(message("/n_run", 5599, 1))         # which fails if the last of them is not there
            server.send(message("/sync", 1))
            self.assertIsNotNone(server.wait("/synced"))
            self.assertEqual(server.failures, [])
            server.send(b"x" * 70000)                       # longer than any can be: it says so
            self.assertIn("too long", server.failures[-1])
        finally:
            server.close()

    def test_levels(self):
        p = Project()
        p.tempo = 120
        s = p.add_section(bars=2)
        a, b = p.add_track("boustroTone"), p.add_track("boustroTone")
        p.set_cell(a, s, "note(0, step: 8, hold: 8, amp: 0.5)")
        p.set_cell(b, s, "note(7, step: 8, hold: 8, amp: 0.25)")
        b.code = "bus(\\b)"
        a.gain = b.gain = 0.001
        score = Score(p, LIBRARY)
        server = audio.Server()
        try:
            player = audio.Player(p, score, LIBRARY, server)
            self.assertIsNone(server.peak("song"))

            def play(seconds):
                end = time.time() + seconds
                while time.time() < end:
                    player.pump()
                    server.drain()
                    server.ask_levels()
                    time.sleep(0.02)
            level = lambda key: 20 * math.log10(max(server.peak(key), 1e-9))        # noqa: E731
            self.assertIsNone(server.peak(("track", a.id)))     # it has not sounded
            player.start(0.0)
            play(0.8)
            self.assertAlmostEqual(level(("track", a.id)), -66, delta=1)        # 0.5 at -60 dB
            self.assertAlmostEqual(level(("track", b.id)), -72, delta=1)
            self.assertAlmostEqual(level(("bus", "b")), -72, delta=1)           # all that is on it
            left, right = server.peak("song")
            self.assertAlmostEqual(left, right, delta=left / 10)
            self.assertTrue(-66 < 20 * math.log10(left) < -61)                  # the two together
            a.gain = 0.002
            play(0.5)
            self.assertAlmostEqual(level(("track", a.id)), -60, delta=1)
            a.mute = True
            play(1.5)
            self.assertLess(level(("track", a.id)), -85)                        # falls about 24 dB a second
            self.assertAlmostEqual(level(("track", b.id)), -72, delta=1)
            player.stop()
            play(1.0)
            self.assertLess(level(("track", b.id)), -88)                        # and goes on being read after Stop
            server.drain()
            self.assertEqual(server.failures, [])
        finally:
            server.close()


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Looping(unittest.TestCase):
    """Going round bars chosen anywhere in the song."""

    def song(self, code="note(0, step: 16, hold: 16, amp: 0.5)"):
        p = Project()
        p.tempo = 240
        s = p.add_section(bars=4)
        t = p.add_track("boustroTone")
        p.set_cell(t, s, code)
        t.gain = 0.001
        return p, t, Score(p, LIBRARY)

    def test_a_long_note_is_heard_in_bars_it_only_passes_through(self):
        p, t, score = self.song()
        server = audio.Server()
        try:
            player, level = audio.Player(p, score, LIBRARY, server), []
            notes, whole = [], server.mix.note
            server.mix.note = lambda track, inst, event, *rest: (notes.append(event.hold), whole(track, inst, event, *rest))[1]
            player.start(4.0, (4.0, 8.0), within=True)
            end, places = time.time() + 2.6, []
            while time.time() < end:
                player.pump()
                server.drain()
                server.ask_levels()
                places.append(player.position)
                level.append(server.peak(("track", t.id)) or 0)
                time.sleep(0.02)
            self.assertGreaterEqual(min(places), 4.0)
            self.assertLess(max(places), 8.0)
            self.assertGreaterEqual(len(notes), 2)                              # once to begin with, and once more each time round
            self.assertEqual({round(x, 3) for x in notes}, {12.0})              # with what is left of it
            self.assertAlmostEqual(db(max(level), 1.0), -66, delta=1.5)         # one of it at a time: none is left sounding
            self.assertAlmostEqual(db(level[-1], 1.0), -66, delta=1.5)
            player.stop()
            self.assertEqual(server.failures, [])
        finally:
            server.close()

    def test_moving_the_loop_while_it_plays(self):
        p, _, score = self.song("note(0, step: 1)")
        player = audio.Player(p, score, LIBRARY, None)
        player.playing, player.origin, player.sent = True, 0.0, 13.5
        player.retime((4.0, 8.0), within=True)                          # bars it is not in: it goes straight to them, in time
        self.assertEqual((player.origin, player.sent), (5.5, 0.0))
        player.sent = 1.0
        player.retime((0.0, 8.0), within=True)                          # bars it is in: it carries on
        self.assertEqual(player.origin, 6.5)
        player.retime((8.0, 12.0))                                      # a section's own loop is played up to, as before
        self.assertEqual((player.origin, player.within), (6.5, False))
        player.retime(None)
        self.assertEqual((player.loop, player.within), (None, False))

    def test_a_loop_comes_back_to_exactly_its_first_beat(self):
        p, _, score = self.song("note(0, step: 1)")
        player = audio.Player(p, score, LIBRARY, None)
        player.loop, player.origin = (4.0, 8.0), 4.0
        for at, want in ((3.999, 7.999), (4.0 - 1e-12, 4.0), (4.0, 4.0), (8.0 - 1e-12, 4.0), (9.0, 5.0)):
            self.assertAlmostEqual(player.where(at), want, places=9)

    def test_what_is_left_of_a_note(self):
        event = lang.Event(0, 8, 60, {}, (48, 4), (("cutoff", (0.0, 800.0)),))
        left = audio.remains(event, 2)
        self.assertEqual((left.hold, left.glide), (6, (54.0, 2)))
        self.assertEqual((left.moves[0][1][0], left.moves[0][1][-1]), (200.0, 800.0))
        self.assertIsNone(audio.remains(event, 5).glide)


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Gain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full = loudness(project([TONE]), [2])[0]

    def test_score_curve(self):
        p = project(["gain(-20) | gain(-60, beats: 8) | " + TONE, TONE, "gain(0, beats: 4) | " + TONE])
        score = Score(p, LIBRARY)
        segments = score.trims(p.tracks[0])
        self.assertEqual(segments, [(0.0, 0.0, 0.0, -20.0), (0.0, 8.0, -20.0, -60.0), (32.0, 36.0, -60.0, 0.0)])
        self.assertAlmostEqual(score.trim_at(segments, 4), -40)
        self.assertEqual(score.trim_state(p.tracks[0], 20), (-60.0, -60.0, 0.0))    # held through the middle section
        self.assertEqual(score.trim_state(p.tracks[0], 33), (-45.0, 0.0, 3.0))

    def test_step(self):
        got = loudness(project(["gain(-20) | " + TONE]), [2])[0]
        self.assertAlmostEqual(db(got, self.full), -20, delta=0.5)

    def test_fade_is_linear_in_decibels_and_holds(self):
        at = loudness(project(["gain(-40, beats: 8) | " + TONE]), [1, 3, 6])     # beats 2, 6 and 12
        for got, want in zip(at, (-10, -30, -40)):
            self.assertAlmostEqual(db(got, self.full), want, delta=1.5)

    def test_gain_carries_into_the_next_section(self):
        p = project(["gain(-20) | note(C4, step: 8, amp: 0.2)", "note(C4, step: 8, amp: 0.2)"], bars=2)
        self.assertAlmostEqual(db(loudness(p, [6])[0], self.full), -20, delta=0.5)

    def test_section_code_fades_the_track(self):
        p = project([TONE], section_code="gain(-30)")
        self.assertAlmostEqual(db(loudness(p, [2])[0], self.full), -30, delta=0.5)


class Sampling(unittest.TestCase):
    """The song records its own sound and plays it back."""
    def messages(self, mix, event, when=0.0, seconds=1.0):
        from tesserae.model import Project
        self.track = getattr(self, "track", None) or Project.blank().tracks[0]
        ahead, start = mix.sample(self.track, event, 0.8, when, seconds)
        return [audio.decode(m) for m in ahead], [audio.decode(m) for m in start]

    def test_the_messages(self):
        from tesserae import lang
        mix = audio.Mix()
        replay = lambda *rest, **controls: lang.Event(0.0, 2.0, None, controls, sample=("replay", "loop", *rest))
        self.assertEqual(self.messages(mix, replay(0.0, 1.0, 1.0, False)), ([], []))        # nothing recorded yet
        self.assertEqual(mix.missed, {"loop"})
        ahead, start = self.messages(mix, lang.Event(0.0, 2.0, None, {}, sample=("record", "loop")), when=10.0, seconds=1.5)
        self.assertEqual(ahead, [("/b_alloc", [0, 72000, 2])])
        self.assertEqual((start[0][0], start[0][1][0], start[0][1][2:4], start[0][1][4:]),
                         ("/s_new", audio.RECORD, [1, audio.TAPE], ["buf", 0, "in", 0]))
        self.assertEqual(self.messages(mix, replay(0.0, 1.0, 1.0, False), when=11.0), ([], []))     # still recording
        said = lambda e, **kw: dict(zip(*[iter(self.messages(mix, e, **kw)[1][-1][1][4:])] * 2))
        plain = said(replay(0.0, 1.0, 1.0, False), when=11.5, seconds=4.0)
        self.assertEqual((plain["buf"], plain["rate"], plain["dur"], plain["amp"], plain["out"]), (0, 1.0, 1.5, 1.0, audio.FIRST_BUS))
        self.assertEqual(said(replay(0.0, 1.0, 1.0, False), when=12, seconds=0.5)["dur"], 0.5)      # cut off, as a note is
        half = said(replay(0.5, 1.0, -2.0, False, amp=0.5, pan=-1.0), when=12, seconds=4.0)
        self.assertEqual((half["from"], half["to"], half["rate"], half["dur"], half["amp"], half["pan"]), (0.5, 1.0, -2.0, 0.375, 0.5, -1.0))
        self.assertEqual(said(replay(0.0, 0.5, "fit", True), when=12, seconds=3.0)["rate"], -0.25)  # 0.75 s of sound over 3
        self.messages(mix, lang.Event(0.0, 2.0, None, {}, sample=("record", "loop")), when=20.0, seconds=1.0)
        self.assertEqual(said(replay(0.0, 1.0, 1.0, False), when=20.5)["buf"], 0)           # the old one, until the new is whole
        self.assertEqual(said(replay(0.0, 1.0, 1.0, False), when=21.0)["buf"], 1)

    def test_a_rendered_replay_is_the_sound_that_was_recorded(self):
        import math, struct, tempfile, wave
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.blank()
        for t in list(p.tracks):
            p.remove_track(t)
        p.tempo = 120
        tone, tape = p.add_track("boustroTone", "tone"), p.add_track("boustroTone", "tape")
        tape.gain = 0.5
        p.sections[0].bars = 2
        p.set_cell(tone, p.sections[0], "scale(\\midi) | set(amp: 0.2) | note(57, step: 1) | note(64, step: 1) | rest(6)")
        p.set_cell(tape, p.sections[0], "record(\\x, beats: 2) | rest(4) | replay(\\x, step: 2) | replay(\\x, step: 1, slice: 1, slices: 2) | rest(1)")
        library = instruments.scan()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                audio.render(p, Score(p, library), library, Path(tmp) / "x.wav")
            except audio.AudioError as e:
                self.skipTest(str(e))
            w = wave.open(str(Path(tmp) / "x.wav"))
            rate, data = w.getframerate(), w.readframes(w.getnframes())
        left = struct.unpack(f"<{len(data) // 2}h", data)[::2]
        rms = lambda at, length=0.4: math.sqrt(sum(v * v for v in left[int((at + 0.06) * rate):int((at + 0.06 + length) * rate)]) / (length * rate))
        self.assertEqual(audio.render.missed, [])
        self.assertAlmostEqual(rms(2.0) / rms(0.0), 0.5, places=2)      # the first note again, at the tape track's level
        self.assertAlmostEqual(rms(2.5) / rms(0.5), 0.5, places=2)
        self.assertAlmostEqual(rms(3.0) / rms(0.5), 0.5, places=2)      # the second half of it alone
        self.assertLess(rms(1.2), 2)                                    # and silence between


class Effects(unittest.TestCase):
    """SynthDefs the sound passes through: on a track, on a bus of tracks, on the whole song, for a while or throughout."""
    NOTE = "scale(\\midi) | set(amp: 0.2) | note(57, step: 1, hold: 1/4) | rest(7)"

    def song(self, codes=("", ""), cells=None, bars=2, sections=1):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.blank()
        for t in list(p.tracks):
            p.remove_track(t)
        p.tempo = 120
        one, two = p.add_track("boustroTone", "one"), p.add_track("boustroTone", "two")
        one.gain = two.gain = 1.0
        one.code, two.code = codes
        p.sections[0].bars = bars
        for _ in range(sections - 1):
            p.add_section(bars=bars)
        for (ti, si), code in (cells or {(0, 0): self.NOTE}).items():
            p.set_cell(p.tracks[ti], p.sections[si], code)
        library = instruments.scan()
        return p, Score(p, library), library

    def heard(self, *a, **kw):
        """The level of each half second, left and right."""
        import math, struct, tempfile, wave
        p, score, library = self.song(*a, **kw)
        with tempfile.TemporaryDirectory() as tmp:
            try:
                audio.render(p, score, library, Path(tmp) / "x.wav")
            except audio.AudioError as e:
                self.skipTest(str(e))
            w = wave.open(str(Path(tmp) / "x.wav"))
            rate, data = w.getframerate(), w.readframes(w.getnframes())
        v = struct.unpack(f"<{len(data) // 2}h", data)
        rms = lambda x: math.sqrt(sum(q * q for q in x) / max(len(x), 1))
        return [(rms(v[0::2][int(rate * k / 2):int(rate * (k + 1) / 2)]), rms(v[1::2][int(rate * k / 2):int(rate * (k + 1) / 2)]))
                for k in range(int(len(v) / 2 / rate * 2))]

    def test_the_plan(self):
        cells = {(0, 0): "scale(\\midi) | fx(\\lowpass, cutoff: 400) | note(57, step: 4) | fx(\\lowpass, cutoff: 900) | note(57, step: 4)",
                 (0, 1): self.NOTE, (1, 0): self.NOTE, (1, 1): "fx(\\delay) | " + self.NOTE}
        p, score, _ = self.song(("fx(\\reverb, mix: 0.2)", "bus(\\pair)\nfx(\\tremolo, to: \\pair)\nfx(\\compress, to: \\all)"), cells, sections=2)
        one, two = p.tracks
        self.assertEqual((score.bus_of(one), score.bus_of(two)), ("", "pair"))
        uses = {(scope, name): run for scope, name, run in score.effect_uses()}
        self.assertEqual(uses[("track", one.id), "reverb"], [(0, 8, {"mix": 0.2}), (8, 16, {"mix": 0.2})])    # carries on across the sections
        self.assertEqual(uses[("track", one.id), "lowpass"], [(0, 4, {"cutoff": 400.0}), (4, 8, {"cutoff": 900.0})])   # one cell, changed half way
        self.assertEqual(uses[("track", two.id), "delay"], [(8, 16, {})])
        self.assertEqual([len(uses[k]) for k in ((("bus", "pair"), "tremolo"), (("all",), "compress"))], [2, 2])
        self.assertEqual(list(uses)[0], (("track", one.id), "reverb"))          # in the order asked for
        p.set_cell(one, p.sections[1], "")                                 # a silent cell keeps its track's effect going
        self.assertEqual([x[:2] for x in next(run for scope, name, run in score.effect_uses() if name == "reverb")], [(0, 8), (8, 16)])
        p.set_cell(one, p.sections[0], self.NOTE)
        self.assertNotIn((("track", one.id), "lowpass"), {(s, n) for s, n, _ in score.effect_uses()})

    def test_the_messages(self):
        from tesserae import instruments
        from tesserae.model import Project
        fx, mix, p = instruments.effects(), audio.Mix(), Project.blank()
        track = p.tracks[0]
        mix.routes = {track.id: "drums"}
        said = lambda msgs: [audio.decode(m) for m in msgs]
        node, msgs = mix.effect(("track", track.id), fx["delay"], {"beats": 0.5, "mix": 0.2}, {track.id: track}, lambda t: 0.8, 0.5)
        got = said(msgs)
        strip = next(a for name, a in got if name == "/s_new" and a[0] == audio.STRIP and a[3] == audio.STRIPS)
        self.assertEqual(strip[strip.index("out") + 1], audio.FIRST_SHARED)                 # the track plays into its bus
        self.assertIn(("/s_new", [audio.STRIP, mix.shared["drums"][2], 1, audio.BUSSTRIPS, "in", audio.FIRST_SHARED, "out", 0, "amp", 1.0,
                                 "meter", mix.meters["bus", "drums"]]), got)
        self.assertEqual(strip[strip.index("meter") + 1], mix.meters["track", track.id])   # each strip's level has a place of its own
        self.assertEqual(len(set(mix.meters.values())), 2)
        self.assertGreaterEqual(min(mix.meters.values()), audio.FIRST_METER)
        self.assertEqual(got[-1][1][:4] + got[-1][1][4:8], ["delay", node, 1, mix.chains[track.id], "in", audio.FIRST_BUS, "out", audio.FIRST_BUS])
        self.assertEqual({k: round(v, 4) for k, v in zip(*[iter(got[-1][1][8:])] * 2)}, {"time": 0.25, "mix": 0.2})     # half a beat, in seconds
        _, msgs = mix.effect(("bus", "drums"), fx["reverb"], {}, {}, None, 0.5)
        self.assertEqual(said(msgs)[-1][1][2:8], [1, mix.shared["drums"][1], "in", audio.FIRST_SHARED, "out", audio.FIRST_SHARED])
        _, msgs = mix.effect(("all",), fx["compress"], {}, {}, None, 0.5)
        self.assertEqual(said(msgs)[-1][1][2:8], [1, audio.ALLFX, "in", 0, "out", 0])
        self.assertEqual(mix.settings(fx["lowpass"], {"cutoff": (200.0, 1000.0, 600.0)}, 0.25, 0.5), ["cutoff", 600.0])
        off, free = mix.closing(fx["reverb"], 7)
        self.assertEqual((said(off), said(free)), ([("/n_set", [7, "on", 0])], [("/n_free", [7])]))
        mix.routes = {}
        self.assertEqual(said(mix.reroute()), [("/n_set", [mix.tracks[track.id][2], "out", 0])])
        self.assertEqual(mix.reroute(), [])

    def response(self, freqs, **values):
        """How many decibels the equaliser turns each frequency up by, from what it makes of a single click."""
        import array
        import cmath
        fx, m = instruments.effects()["eq"], audio.message
        with tempfile.TemporaryDirectory() as tmp:
            click, out = Path(tmp) / "click.wav", Path(tmp) / "out.wav"
            data = array.array("f", bytes(48000 * 8))
            data[9600] = data[9601] = 0.25
            click.write_bytes(b"RIFF" + struct.pack("<I", 36 + 48000 * 8) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 2, 48000, 384000, 8, 32) +
                              b"data" + struct.pack("<I", 48000 * 8) + data.tobytes())
            first = audio.definition_messages([audio.DEFS / f"{audio.TAKE}.scsyndef", fx.path])
            settings = [x for k, v in values.items() for x in (k, float(v))]
            audio.nrt(audio.osc_score(first, [(-0.05, [m("/b_allocRead", 70, str(click))]),
                                              (0, [m("/s_new", audio.TAKE, 2001, 0, 0, "out", 0, "buf", 70, "dur", 1.0),
                                                   m("/s_new", fx.name, 2002, 1, 0, "in", 0, "out", 0, *settings)])], 1.0), out, 48000, 1.0, "float")
            got = array.array("f")
            got.frombytes(out.read_bytes()[audio.data_start(out):][:47000 * 8])
        self.assertEqual(got[0::2], got[1::2])
        left = got[0::2]
        start = next(i for i, x in enumerate(left) if abs(x) > 1e-6)
        part = left[start:start + 24000]
        return [20 * math.log10(abs(sum(x * cmath.exp(-2j * math.pi * f * i / 48000) for i, x in enumerate(part) if x)) / 0.25) for f in freqs]

    @unittest.skipUnless(SCSYNTH, "scsynth is not installed")
    def test_the_equaliser_does_what_it_is_asked(self):
        def near(got, want, by=0.1):
            for g, w in zip(got, want):
                self.assertAlmostEqual(g, w, delta=by, msg=str((got, want)))
        near(self.response((30, 120, 500, 3000, 12000)), (0,) * 5, 0.01)                       # nothing asked for, nothing done
        near(self.response((20, 120, 2000), low=6), (6, 3, 0))                                 # a shelf: half way at its frequency
        near(self.response((500, 8000, 18000), high=-12), (0, -6, -12), 0.2)
        near(self.response((60, 500 / 2 ** 0.5, 500, 500 * 2 ** 0.5, 8000), mid=-12), (0, -6, -12, -6, 0), 0.2)     # an octave wide
        near(self.response((1000, 2000, 2000 * 2 ** (1 / 6), 4000), upper=9, upperfreq=2000, upperwidth=1 / 3), (0, 9, 4.5, 0), 0.4)
        near(self.response((500,), mid=99), (24,))                                              # and no further than it goes
        near(self.response((500,), mid=-99), (-36,))
        self.assertTrue(all(map(math.isfinite, self.response((500,), mid=6, midfreq=1e6, midwidth=0, low=3, lowfreq=-5))))

    def test_the_equaliser_in_a_song(self):
        tone = "scale(\\midi) | note(57, step: 4, hold: 4) | "         # 220 Hz, and little else
        level = lambda codes, cell: [l for l, _ in self.heard((codes, ""), {(0, 0): cell})]
        plain = level("", tone + tone.rstrip("| "))
        cut = level("fx(\\eq, mid: -12, midfreq: 220)", tone + tone.rstrip("| "))
        self.assertLess(cut[2] / plain[2], 0.5)
        flat = level("fx(\\eq)", tone + tone.rstrip("| "))
        self.assertAlmostEqual(flat[2] / plain[2], 1, delta=0.01)
        moved = level("", "fx(\\eq, mid: over([0, -24]), midfreq: 220) | " + tone + tone.rstrip("| "))
        self.assertGreater(moved[0] / plain[0], 0.8)
        self.assertLess(moved[6] / plain[6], moved[3] / plain[3] * 0.8)            # it goes further down as it goes along

    SHAPED = ("fx(\\vocode, by: \\two)", "")
    HITS = "scale(\\midi) | set(amp: 0.4) | note(45, step: 2, hold: 1/4)"
    LONG = "scale(\\midi) | set(amp: 0.1) | note([57, 64, 69], step: 8, hold: 8)"

    def samples(self, codes=SHAPED, swap=False, change=None, **kw):
        """A song of a long chord on one and short hits on two, which is muted, rendered: its left samples."""
        import struct, tempfile, wave
        p, score, library = self.song(codes, {(0, 0): self.LONG, (1, 0): self.HITS})
        p.tracks[1].mute = True
        if swap:
            p.tracks.reverse()
        if change:
            change(p, score)
        if "only" in kw:
            kw["only"] = next(t for t in p.tracks if t.name == kw["only"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.wav"
            try:
                audio.write(audio.prepare(p, score, library, limited=False, **kw), path)
            except audio.AudioError as e:
                self.skipTest(str(e))
            w = wave.open(str(path))
            data = w.readframes(w.getnframes())
        return struct.unpack(f"<{len(data) // 2}h", data)[::2]

    def level(self, x, a, b):
        """The level of a stretch, in seconds."""
        part = [v / 32768 for v in x[int(a * 48000):int(b * 48000)]]
        return (sum(v * v for v in part) / len(part)) ** 0.5

    def test_one_track_shapes_another(self):
        for name in ("vocode", "transfer"):
            x = self.samples((f"fx(\\{name}, by: \\two)", ""), change=lambda p, s: setattr(p.tracks[0], "gain", 0.3))
            for hit in (0, 1, 2, 3):                # two is silent, and one is heard only as two is struck
                self.assertGreater(self.level(x, hit, hit + 0.2), 0.01, (name, hit))
                self.assertLess(self.level(x, hit + 0.6, hit + 0.95), 0.001, (name, hit))
            first, later = (max(map(abs, x[int(a * 48000):int((a + 0.5) * 48000)])) for a in (0, 2))
            self.assertLess(first, later * 1.3, name)       # a chord that is only just starting is not thrown up
        self.assertGreater(self.level(self.samples(("", "")), 0.6, 0.95), 0.01)

    def test_what_vocode_can_do_with_the_other_sound(self):
        fx = lambda more: ("fx(\\vocode, by: \\two)" + more, "")
        plain = self.samples(fx(""))
        code = "scale(\\midi) | set(amp: 0.1) | note([57, 64, 69], step: 1/8, hold: 8) | fx(\\vocode, by: \\two, hold: 1) | rest(63/8)"
        kept = self.samples(fx(""), change=lambda p, s: p.set_cell(p.tracks[0], p.sections[0], code))       # taken while two sounds
        self.assertLess(self.level(plain, 0.6, 0.95), 0.001)
        early, late = self.level(kept, 0.6, 0.95), self.level(kept, 3.0, 3.4)
        self.assertGreater(early, 0.05)
        self.assertAlmostEqual(late / early, 1, delta=0.1)
        self.assertEqual(max(map(abs, self.samples(fx("\nfx(\\vocode, by: \\two, hold: 1)")))), 0)       # held before two is heard

        def height(shift):
            """How high what comes out lies: how fast it moves for how loud it is."""
            def change(p, score):
                p.tracks[0].instrument = "superSaw"
                p.set_cell(p.tracks[0], p.sections[0], "scale(\\midi) | set(amp: 0.2, att: 0.01, fAtt: 0.01) | note([33, 40, 45], step: 8, hold: 8)")
                p.set_cell(p.tracks[1], p.sections[0], "scale(\\midi) | set(amp: 0.4) | note(69, step: 2, hold: 1)")
            x = self.samples((f"fx(\\vocode, by: \\two, shift: {shift})", ""), change=change)[4800:19200]
            return (sum((a - b) ** 2 for a, b in zip(x, x[1:])) / sum(a * a for a in x)) ** 0.5
        low, middle, high = height(-12), height(0), height(12)
        self.assertGreater(middle, low * 1.4)           # an octave each way, and the notes are the same
        self.assertGreater(high, middle * 1.4)

    def test_breath_is_noise_where_the_other_is_noise(self):
        def heard(more, hit, chord=self.LONG):
            def change(p, score):
                p.tracks[1].instrument = hit
                p.set_cell(p.tracks[0], p.sections[0], chord)
            x = self.samples((f"fx(\\vocode, by: \\two{more})", ""), change=change)[:9600]
            return (sum((a - 2 * b + c) ** 2 for a, b, c in zip(x, x[1:], x[2:])) / len(x)) ** 0.5      # how much of it is high
        self.assertGreater(heard(", breath: 1", "hihatElectro"), heard("", "hihatElectro") * 4)
        self.assertLess(heard(", breath: 1", "boustroTone"), heard("", "boustroTone") * 1.1 + 1)            # a tone has none
        self.assertLess(heard(", breath: 1", "hihatElectro", "rest(8)"), 1)                                 # nor does a silent track

    def test_duck_dips_by_what_it_is_asked_and_comes_back(self):
        plain = self.samples(("", ""))

        def dip(code, change=None, **kw):
            """How many decibels down it is at some times after the hit at one second, which lasts an eighth of one."""
            got = self.samples((code, ""), change=change, **kw)
            return [20 * math.log10(self.level(got, 1 + t - 0.005, 1 + t + 0.005) / self.level(plain, 1 + t - 0.005, 1 + t + 0.005))
                    for t in (0.05, 0.12, 0.6, 0.9)], got
        soft = lambda p, s: p.set_cell(p.tracks[1], p.sections[0], self.HITS.replace("0.4", "0.08"))
        for change in (None, soft):                     # as far for a soft one as for a loud one
            for got, want in zip(dip("fx(\\duck, by: \\two)", change)[0], (-12, -12, 0, 0)):
                self.assertAlmostEqual(got, want, delta=0.1)
        slow, _ = dip("fx(\\duck, by: \\two, depth: 24, release: 0.7)")
        self.assertAlmostEqual(slow[0], -24, delta=0.1)
        self.assertTrue(-24 < slow[2] < -4 and slow[2] + 5 < slow[3] < 0.1, slow)          # on its way back
        self.assertAlmostEqual(slow[3] - slow[2], 24 * 0.3 / 0.7, delta=2.5)                # and steadily
        self.assertEqual(dip("fx(\\duck, by: \\two, thresh: 0.9)")[1], plain)
        silent = lambda p, s: p.set_cell(p.tracks[1], p.sections[0], "rest(8)")
        self.assertEqual(dip("fx(\\duck, by: \\two)", silent)[1], plain)                  # untouched, to the sample
        bus = dip("bus(\\pads)\nfx(\\duck, by: \\two, to: \\pads)")[0]
        for got, want in zip(bus, (-12, -12, 0, 0)):
            self.assertAlmostEqual(got, want, delta=0.1)

    def test_carve_makes_room_and_no_more(self):
        plain, carved = self.samples(("", "")), self.samples(("fx(\\carve, by: \\two, depth: 30)", ""), change=lambda p, s: p.set_cell(
            p.tracks[1], p.sections[0], "scale(\\midi) | set(amp: 0.4) | rest(2) | note(57, step: 6, hold: 1)"))
        self.assertEqual(plain[:47000], carved[:47000])             # untouched, to the sample, until two sounds
        self.assertLess(self.level(carved, 1.1, 1.4), self.level(plain, 1.1, 1.4) * 0.9)
        self.assertAlmostEqual(self.level(carved, 3, 3.5) / self.level(plain, 3, 3.5), 1, delta=0.02)

    def test_morph_goes_from_one_to_the_other(self):
        both = lambda p, s: p.set_cell(p.tracks[1], p.sections[0], "scale(\\midi) | set(amp: 0.2) | note(93, step: 8, hold: 8)")
        def turns(x):
            """How often it crosses the middle: how high it is."""
            x = x[24000:72000]
            return sum(a < 0 <= b for a, b in zip(x, x[1:]))
        start, half, end = (self.samples((f"fx(\\morph, by: \\two, amount: {a})", ""), change=both) for a in (0, 0.5, 1))
        self.assertEqual(start[1000:], self.samples(("", ""), change=both)[1000:])
        self.assertAlmostEqual(turns(end), 1760, delta=3)
        self.assertTrue(turns(start) < turns(half) <= turns(end), (turns(start), turns(half), turns(end)))
        levels = [self.level(x, 0.5, 1.5) for x in (start, half, end)]
        self.assertGreater(levels[1], min(levels) * 0.5)

    def test_smear_and_freeze(self):
        note = lambda more, cell: self.samples((more, ""), change=lambda p, s: p.set_cell(p.tracks[0], p.sections[0], "scale(\\midi) | set(amp: 0.2) | " + cell))
        once = "note(57, step: 8, hold: 1)"
        self.assertLess(self.level(note("", once), 1.2, 1.4), 0.0001)
        cloud = note("fx(\\smear, time: 2)", once)
        self.assertGreater(self.level(cloud, 0.8, 1.0), 0.01)
        self.assertGreater(self.level(cloud, 0.8, 1.0), self.level(cloud, 3.0, 3.4) * 10)       # and it clears
        kept = note("", "note(57, step: 1/2, hold: 1) | fx(\\freeze) | rest(7/2) | fx(\\freeze, hold: 0) | rest(4)")
        self.assertAlmostEqual(self.level(kept, 0.8, 1.2) / self.level(kept, 1.4, 1.8), 1, delta=0.25)
        self.assertGreater(self.level(kept, 1.4, 1.8), 0.03)
        self.assertLess(self.level(kept, 2.6, 3.0), 0.001)                                      # until it lets go
        steady = "note(57, step: 8, hold: 8)"
        self.assertLess(max(abs(a - b) for a, b in zip(note("fx(\\freeze, hold: 0)", steady), note("", steady))), 3)

    def sound(self, name, samples):
        """Give a project one of its own sounds, for `change`."""
        import array
        from tesserae import frozen
        def change(p, score):
            score.files = score.files or frozen.Store()
            both = array.array("f", (v for x in samples for v in (x, x)))
            p.sounds[name] = {"file": frozen.keep(both, score.files.work), "seconds": len(samples) / 48000}
        return change

    def test_played_through_a_recording(self):
        click, later = self.sound("click", [1.0] + [0.0] * 999), self.sound("later", [0.0] * 24000 + [1.0] + [0.0] * 999)
        def both(p, score):
            click(p, score), later(p, score)
        hit = "scale(\\midi) | set(amp: 0.2) | "
        def play(code, **kw):
            def change(p, score):
                both(p, score)
                p.set_cell(p.tracks[0], p.sections[0], hit + code)
            return self.samples(("", ""), change=change, **kw)
        dry = play("note(57, step: 4, hold: 1/4)")
        through = play("fx(\\imprint, sound: \\click, mix: 1) | note(57, step: 4, hold: 1/4)")
        self.assertLess(max(abs(a - b) for a, b in zip(dry, through[960:])), 3)                 # a click for a room leaves it as it was
        changed = play("fx(\\imprint, sound: \\click, mix: 1) | note(57, step: 4, hold: 1/4) | fx(\\imprint, sound: \\later) | note(57, step: 4, hold: 1/4)")
        self.assertGreater(self.level(changed, 0.03, 0.1), 0.05)
        self.assertLess(self.level(changed, 2.1, 2.45), 0.001)      # the second is heard half a second on, and still not dry
        self.assertGreater(self.level(changed, 2.53, 2.6), 0.05)
        self.assertEqual(changed, play("fx(\\imprint, sound: \\click, mix: 1) | note(57, step: 4, hold: 1/4) | fx(\\imprint, sound: \\later) | note(57, step: 4, hold: 1/4)", only="one"))

    def test_played_through_a_recording_live(self):
        """The server reads and prepares on two threads: asked for all at once, it prepares silence and says nothing."""
        import time
        p, score, library = self.song(("bus(\\q)\nfx(\\imprint, sound: \\click, mix: 1)", ""))
        self.sound("click", [1.0] + [0.0] * 999)(p, score)
        p.set_bus_level("q", 0.0)               # nothing reaches the speakers
        try:
            server = audio.Server()
        except audio.AudioError as e:
            self.skipTest(str(e))
        self.addCleanup(server.close)
        player, most = audio.Player(p, score, library, server), 0.0
        player.start(0.0)
        end = time.time() + 4
        while time.time() < end and most < 0.05:
            player.pump()
            server.ask_levels()
            time.sleep(0.01)
            server.drain()
            most = max(most, server.peak(("track", p.tracks[0].id)) or 0.0)
        player.stop()
        self.assertGreater(most, 0.05)

    def test_shaping_does_not_depend_on_the_order_of_the_tracks(self):
        codes = (self.SHAPED[0], "fx(\\lowpass, cutoff: 200)")
        self.assertEqual(self.samples(codes), self.samples(codes, swap=True))
        self.assertNotEqual(self.samples(codes), self.samples())            # the shaping track's own effects count

    def test_a_shaped_track_exported_alone(self):
        whole = self.samples()
        self.assertEqual(self.samples(only="one"), whole)       # two is played for it, and not heard
        self.assertEqual(max(map(abs, self.samples(only="one", change=lambda p, s: setattr(p.tracks[1], "mute", False)))), max(map(abs, whole)))
        to_all = ("", "fx(\\transfer, by: \\two, to: \\all)")
        self.assertEqual(self.samples(to_all, only="one"), self.samples(to_all))

    def test_shaped_by_a_cell_rendered_to_audio(self):
        from tesserae import frozen
        codes = (self.SHAPED[0], "fx(\\lowpass, cutoff: 200)")
        plain = self.samples(codes)
        for wet in (False, True):
            def render(p, score):
                score.files = frozen.Store()
                t, s = p.tracks[1], p.sections[0]
                p.audio[t.id, s.id] = frozen.run(frozen.plan(score, t, s, wet=wet), score.files.work)
            got = self.samples(codes, change=render)
            self.assertLess(max(abs(a - b) for a, b in zip(plain, got)), 40, wet)       # rounding, and no more
        p, score, _ = self.song(self.SHAPED, {(0, 0): self.LONG, (1, 0): self.HITS})
        with self.assertRaisesRegex(frozen.Refused, "two shapes its sound"):
            frozen.plan(score, p.tracks[0], p.sections[0], wet=True)

    def test_what_shapes_what(self):
        p, score, _ = self.song(("fx(\\vocode, by: \\two)", "fx(\\delay)"), {(0, 0): self.LONG, (1, 0): self.HITS})
        one, two = p.tracks
        self.assertEqual((score.listening(), score.needed_for(one), score.needed_for(two)), ([two.id, one.id], {two.id}, set()))
        two.code = "fx(\\transfer, by: \\one)"                              # each shapes the other
        for t in (one, two):
            res = score.result(t, p.sections[0])
            self.assertIn("one and two shape each other" if t is one else "two and one shape each other", str(res.error))
            self.assertEqual((res.error.source, res.error.line, res.effects), ("track " + t.name, 1, []))
            self.assertTrue(res.events)                                     # its notes still play
        one.code = two.code = ""
        self.assertEqual(score.listening(), [])
        p.sections[0].code = "fx(\\vocode, by: \\two)"                       # asked of every track: two cannot shape itself
        self.assertEqual([[e[2] for e in score.result(t, p.sections[0]).effects] for t in p.tracks], [["vocode"], []])
        self.assertIsNone(score.result(two, p.sections[0]).error)
        p.sections[0].code, one.code = "", "fx(\\vocode, by: \\two)"
        for t, words in ((two, "two's sound, pluck, has no out"), (one, "one's sound, pluck, has no out")):
            one.instrument = two.instrument = "boustroTone"
            t.instrument = "pluck"
            self.assertIn(words, str(score.result(one, p.sections[0]).error))

    def test_the_server_can_play_the_effects_that_ship(self):
        from tesserae import instruments
        try:
            server = audio.Server()
        except audio.AudioError as e:
            self.skipTest(str(e))
        self.addCleanup(server.close)
        self.assertEqual({n: why for n, e in instruments.effects().items() for why in [server.plays(e)] if why}, {})

    def test_the_live_order(self):
        """The track that is listened to is worked out first, with what it was rendered with after its own effects."""
        p, score, _ = self.song(self.SHAPED, {(0, 0): self.LONG, (1, 0): self.HITS})
        mix, msgs = audio.Mix(), []
        mix.named, mix.order = {t.name: t.id for t in p.tracks}, score.listening()
        one, two = p.tracks
        for t in (one, two):
            mix.ensure(t, 1.0, msgs)
        wet = mix.wet_group(two, msgs)
        self.assertEqual([audio.decode(m) for m in msgs if audio.decode(m)[0] == "/n_order"][-1],
                         ("/n_order", [0, audio.FXS, mix.chains[two.id], wet, mix.chains[one.id]]))
        self.assertEqual(mix.settings(score.effects["vocode"], {"by": "two", "gain": 2.0}, 0.0, 0.5), ["by", mix.tracks[two.id][0], "gain", 2.0])
        self.assertEqual(mix.settings(score.effects["vocode"], {"by": "gone"}, 0.0, 0.5), ["by", audio.NOWHERE])
        self.assertEqual(audio.Mix().wet_group(two, []), audio.WET)         # where none listens, all as it was

    def test_effects_are_heard_where_they_are_asked_for(self):
        dry = self.heard()
        self.assertTrue(dry[0][0] > 2000 and dry[1][0] < 1)
        echo = self.heard(("fx(\\delay, beats: 1, feedback: 0.5, mix: 0.5)", ""))
        self.assertAlmostEqual(echo[0][0] / dry[0][0], 0.5, places=2)
        self.assertAlmostEqual(echo[1][0] / dry[0][0], 0.5, places=2)       # the note again a beat later
        self.assertAlmostEqual(echo[2][0] / dry[0][0], 0.25, places=2)      # and again, at half the level
        ring = self.heard(cells={(0, 0): "fx(\\ring, freq: 300) | " + self.NOTE})
        self.assertTrue(0.5 < ring[0][0] / dry[0][0] < 0.9 and ring[1][0] < 1)
        # one track's effect leaves the other alone; a bus's effect works on both
        both = {(0, 0): self.NOTE, (1, 0): "rest(1) | " + self.NOTE}
        one = self.heard(("fx(\\drive, gain: 20)", ""), both)
        self.assertNotAlmostEqual(one[0][0] / dry[0][0], 1, places=1)
        self.assertAlmostEqual(one[1][0] / dry[0][0], 1, places=2)
        bus = self.heard(("bus(\\b)", "bus(\\b)\nfx(\\drive, to: \\b, gain: 20)"), both)
        self.assertAlmostEqual(bus[1][0] / one[0][0], 1, places=2)
        wide = self.heard(("fx(\\width, to: \\all, amount: 0)\nfx(\\pan, to: \\all, rate: 0.25)", ""),
                          {(0, 0): self.NOTE.replace("hold: 1/4", "hold: 4")})
        self.assertGreater(wide[1][1] / max(wide[1][0], 1), 3)              # the whole song, moved to one side

    def test_an_effect_stops_with_its_code_and_rings_out(self):
        cells = {(0, 0): "fx(\\delay, beats: 1, feedback: 0.6, mix: 0.5) | " + self.NOTE, (0, 1): "rest(1) | " + self.NOTE}
        got = [left for left, _ in self.heard(cells=cells, bars=1, sections=2)]
        dry = self.heard()[0][0]
        self.assertAlmostEqual(got[1] / dry, 0.5, places=2)                 # an echo in the first bar
        self.assertGreater(got[4], dry * 0.02)                              # still ringing in the second
        self.assertAlmostEqual(got[5] / dry, 1.0, places=1)                 # where the note is clean, and has no echo of its own
        self.assertLess(got[7], dry * 0.03)


if __name__ == "__main__":
    unittest.main()
