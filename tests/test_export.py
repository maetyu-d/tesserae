"""Exports are measured against each other: the song, its sections and its tracks have to agree."""
import array
import math
import os
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tesserae import audio, exporting, frozen, instruments  # noqa: E402
from tesserae.model import Project  # noqa: E402

LIBRARY = instruments.scan()
try:
    SCSYNTH = audio.scsynth_binary()
except audio.AudioError:
    SCSYNTH = None


def song(tracks, sections=("",), form=""):
    """tracks: [(name, the track's code, its cell in each section)]."""
    p = Project()
    p.tracks.clear(), p.sections.clear(), p.cells.clear()
    p.form = form
    made = [p.add_section() for _ in sections]
    for s, code in zip(made, sections):
        s.bars, s.code = 1, code
    for name, code, cells in tracks:
        t = p.add_track("boustroTone")
        t.name, t.code = name, code
        for s, cell in zip(made, cells):
            p.set_cell(t, s, cell)
    return p


def rms(samples):
    return math.sqrt(sum(x * x for x in samples) / max(len(samples), 1))


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Exports(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)

    def job(self, p):
        x = exporting.Export(p, None, LIBRARY)
        self.assertEqual(x.mistakes(), [])          # a silent cell would prove nothing
        return x

    def whole(self, path):
        with wave.open(str(path)) as w:
            self.assertEqual((w.getframerate(), w.getnchannels(), w.getsampwidth()), (48000, 2, 2))
            return array.array("f", (x / 32768 for x in array.array("h", w.readframes(w.getnframes()))))

    def heard(self, p, section=None):
        x = self.job(p)
        x.write_song(self.dir / "x.wav", section)
        return self.whole(self.dir / "x.wav")

    def test_the_first_sample_of_the_song_is_the_first_of_the_file(self):
        for limited in (True, False):
            x = self.job(song([("a", "", ["note(0, amp: 0.3)"])]))
            job = audio.prepare(x.project, x.score, LIBRARY, limited=limited)
            audio.write(job, self.dir / "x.wav")
            at = next(i // 2 for i, v in enumerate(self.whole(self.dir / "x.wav")) if abs(v) > 2e-4)
            self.assertLess(at, 48)                 # a note's first millisecond, and not after a lead-in

    def test_a_track_is_heard_before_its_first_effect(self):
        note = "note(0, step: 1, amp: 0.2)"
        for code in ("fx(\\lowpass, cutoff: 8000)", "fx(\\lowpass, cutoff: 8000, to: \\g)"):
            p = song([("a", "bus(\\g)" if "to:" in code else "", [note, note])], ["", code])
            v = self.heard(p)
            self.assertGreater(rms(v[9600:170000]), 0.03, code)

    def test_a_group_has_a_level(self):
        note = "note(0, step: 1, amp: 0.2)"
        p = song([("a", "bus(\\g)", [note])])
        full = rms(self.heard(p))
        p.set_bus_level("g", 0.5)
        self.assertAlmostEqual(rms(self.heard(p)) / full, 0.5, delta=0.01)
        p.tracks[0].code = "bus(\\g)\ngain(-6)"         # one with gain( ) goes through its bus as well
        self.assertAlmostEqual(rms(self.heard(p)) / full, 0.25, delta=0.01)
        p.set_bus_level("g", 0)
        self.assertEqual(rms(self.heard(p)), 0)

    def test_a_groups_level_moves_while_it_plays(self):
        p = song([("a", "bus(\\g)", ["note(0, step: 1, amp: 0.2)"])])
        p.tracks[0].gain = 0.001                            # next to silent: this one is played out loud
        p.set_bus_level("g", 0.5)
        x = self.job(p)
        server = audio.Server()
        try:
            player = audio.Player(p, x.score, LIBRARY, server)

            def level():
                server.send(audio.message("/s_get", server.mix.shared["g"][2], "amp"))
                return server.wait("/n_set")[-1]
            player.start(0.0)
            end = time.time() + 0.4
            while time.time() < end:                        # until the first note has made the group's channel
                player.pump()
                time.sleep(0.01)
            self.assertAlmostEqual(level(), 0.5)
            self.assertEqual(server.failures, [])           # nothing was asked of it before it was there
            p.set_bus_level("g", 0.25)
            player.sync_levels()
            self.assertAlmostEqual(level(), 0.25)
            p.set_bus_level("g", 1.0)
            player.sync_levels()
            self.assertAlmostEqual(level(), 1.0)
            player.stop()
            server.drain()
            self.assertEqual(server.failures, [])
        finally:
            server.close()

    def test_tracks_add_up_to_the_song_before_its_limiter(self):
        p = song([("low / a", "bus(\\g)", ["note(0, step: 1, amp: 0.4)", "note(3, step: 1)"]),
                  ("low / a", "bus(\\g)\nfx(\\lowpass, cutoff: 900)", ["note(7, step: 1/2, amp: 0.3)", ""]),
                  ("lead", "gain(-3)", ["", "note(12, step: 1/2, amp: 0.4)"]),
                  ("quiet", "", ["", ""]), ("off", "", ["note(0)", "note(0)"])],
                 ["", "fx(\\delay, to: \\all, mix: 0.4)"])
        p.tracks[-1].mute = True
        p.set_bus_level("g", 0.7)
        x = self.job(p)
        done = x.write_tracks(self.dir, "song ")
        self.assertEqual([f.name for f in done.files], ["song 01 low a.wav", "song 02 low a.wav", "song 03 lead.wav"])
        self.assertEqual(done.left_out, [("quiet", "nothing plays on it"), ("off", "muted")])
        parts = [frozen.read(f)[1] for f in done.files]
        audio.mixdown(x.project, x.score, LIBRARY, self.dir / "raw.wav")
        audio.cut(self.dir / "raw.wav", self.dir / "mix.wav", round(audio.PREROLL * 48000), round(done.seconds * 48000))
        mix = frozen.read(self.dir / "mix.wav")[1]
        self.assertEqual({len(q) for q in parts}, {len(mix)})
        self.assertGreater(rms(mix), 0.02)
        self.assertLess(rms([a - sum(b) for a, *b in zip(mix, *parts)]), 1e-5)

    def test_a_track_replays_what_the_whole_mix_recorded(self):
        p = song([("a", "", ["note(0, step: 1, amp: 0.3)", ""]), ("rec", "", ["record(\\loop, beats: 4) | @", ""]), ("back", "", ["", "replay(\\loop, step: 4)"])],
                 ["", ""])
        x = self.job(p)
        done = x.write_tracks(self.dir)
        self.assertEqual([f.name for f in done.files], ["01 a.wav", "03 back.wav"])
        self.assertEqual(done.missed, [])
        one, back = (frozen.read(f)[1] for f in done.files)
        bar = 2 * round(x.score.tempo_map.seconds(4) * 48000)
        self.assertAlmostEqual(rms(back[bar + 9600:2 * bar - 9600]), 0.8 * rms(one[9600:bar - 9600]), delta=0.001)     # and its own fader
        self.assertLess(rms(back[:bar - 200]), 1e-6)

    def test_a_section_is_the_song_at_that_point(self):
        p = song([("a", "", ["gain(-9, beats: 4) | note(0, step: 4, hits: 4, hold: 1/2, amp: 0.3) | @", "note(4, step: 1, amp: 0.3)"]),
                  ("rec", "", ["record(\\loop, beats: 4) | @", "replay(\\loop, step: 4)"])], ["", "fx(\\lowpass, cutoff: 1200)"])
        whole, x = self.heard(p), self.job(p)
        self.assertAlmostEqual(x.score.trim_state(x.project.tracks[0], 4.0)[1], -9)     # faded by then
        done = x.write_song(self.dir / "s.wav", p.sections[1].id)
        self.assertEqual(done.missed, [])                   # recorded before the section, and there all the same
        part = self.whole(self.dir / "s.wav")
        bar = 2 * round(x.score.tempo_map.seconds(4) * 48000)
        self.assertAlmostEqual(len(part) / 2, bar / 2 + audio.TAIL * 48000, delta=1)
        a, b = whole[bar + 48000:2 * bar - 9600], part[48000:bar - 9600]
        self.assertGreater(rms(a), 0.03)
        self.assertLess(rms([i - j for i, j in zip(a, b)]), rms(a) / 50)
        self.assertLess(rms(part[-9600:]), rms(a) / 50)     # nothing of a section after it
        p.form = "A"
        with self.assertRaisesRegex(audio.AudioError, "never plays"):
            self.job(p).write_song(self.dir / "t.wav", p.sections[1].id)

    def test_it_is_of_the_project_as_it_was(self):
        p = song([("a", "", ["note(0, step: 1, amp: 0.3)"])])
        p.seed = 77
        x = self.job(p)
        p.set_cell(p.tracks[0], p.sections[0], "")
        p.tracks[0].mute = True
        self.assertEqual(x.project.seed, 77)
        x.write_song(self.dir / "x.wav")
        self.assertGreater(rms(self.whole(self.dir / "x.wav")), 0.02)

    def test_stopping_leaves_an_earlier_file_and_nothing_else(self):
        p = song([("a", "", ["note(0, step: 1/8)"] * 1)], form="A | A | A | A | A | A | A | A | A | A | A | A | A | A | A | A")
        there = self.dir / "x.wav"
        there.write_bytes(b"earlier")
        stop, told = threading.Event(), []

        def progress(part):
            told.append(part)
            stop.set()
        with self.assertRaises(audio.Stopped):
            self.job(p).write_song(there, progress=progress, stop=stop)
        self.assertTrue(told)
        self.assertEqual([f.name for f in self.dir.iterdir()], ["x.wav"])
        self.assertEqual(there.read_bytes(), b"earlier")

    def test_tracks_appear_together_or_not_at_all(self):
        p = song([("a", "", ["note(0, step: 1)"]), ("b", "", ["note(2, step: 1)"])])
        (self.dir / "01 a.wav").write_bytes(b"earlier")
        real, stop = audio.convert, threading.Event()

        def write(job, path, *a, **k):
            real(job, path, *a, **k)
            stop.set()                          # called off once a track is done
        audio.convert = write
        try:
            with self.assertRaises(audio.Stopped):
                self.job(p).write_tracks(self.dir, stop=stop)
        finally:
            audio.convert = real
        self.assertEqual([f.name for f in self.dir.iterdir()], ["01 a.wav"])
        self.assertEqual((self.dir / "01 a.wav").read_bytes(), b"earlier")
        self.job(p).write_tracks(self.dir)
        self.assertEqual(sorted(f.name for f in self.dir.iterdir()), ["01 a.wav", "02 b.wav"])
        self.assertGreater((self.dir / "01 a.wav").stat().st_size, 100000)

    def test_audio_that_saving_moves_is_still_found(self):
        class Files:
            at = self.dir / "one.wav"

            def find(self, name):
                return self.at if self.at.is_file() else None
        files, p = Files(), song([("a", "", ["note(0)"])])
        p.audio_files = lambda: ["one.wav"]
        files.at.write_bytes(b"x")
        kept = exporting.Kept(p, files)
        files.at = files.at.rename(self.dir / "moved.wav")
        self.assertEqual(kept.find("one.wav"), self.dir / "moved.wav")
        self.assertIsNone(kept.find("other.wav"))

    def test_names_that_files_can_have(self):
        for name, wanted in (("a/b: c?", "a b c"), ("  ..", "untitled"), ("x" * 200, "x" * 80), ("Kick 1", "Kick 1")):
            self.assertEqual(exporting.file_name(name), wanted)


def samples(path):
    """(rate, bytes a sample, the samples as floats, left and right in turn) of a WAV or AIFF of whole numbers or floats."""
    path = Path(path)
    if path.suffix == ".aiff":
        import aifc
        with aifc.open(str(path)) as f:
            rate, wide, data, order = f.getframerate(), f.getsampwidth(), f.readframes(f.getnframes()), "big"
    else:
        try:
            with wave.open(str(path)) as f:
                rate, wide, data, order = f.getframerate(), f.getsampwidth(), f.readframes(f.getnframes()), "little"
        except wave.Error:          # floats
            rate, got = frozen.read(path)
            return rate, 4, got
    if wide == 2:
        got = array.array("h", data)
        if order == "big":
            got.byteswap()
        return rate, wide, array.array("f", (x / 32768 for x in got))
    return rate, wide, array.array("f", (int.from_bytes(data[i:i + 3], order, signed=True) / 8388608 for i in range(0, len(data), 3)))


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Choices(unittest.TestCase):
    """What the Export window offers, each against the plain song."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)

    def job(self, p):
        x = exporting.Export(p, None, LIBRARY)
        self.assertEqual(x.mistakes(), [])
        return x

    def two(self):
        return song([("a", "bus(\\g)", ["note(0, step: 1, amp: 0.3)", "note(4, step: 1/2, amp: 0.3)"]),
                     ("b", "", ["note(7, step: 2, amp: 0.2)", "note(9, step: 1, amp: 0.2)"])], ["", ""])

    def test_kinds_of_file(self):
        x = self.job(self.two())
        bar = x.score.tempo_map.seconds(4)
        heard = {}
        for form, depth, rate in (("wav", "16", 48000), ("wav", "24", 44100), ("wav", "float", 96000), ("aiff", "24", 48000), ("aiff", "16", 44100)):
            o = exporting.Options(form=form, depth=depth, rate=rate, ending="tail", tail=1.0, level="open")
            name = x.names(o, "s")[0]
            self.assertEqual(name, "s." + form)
            done = x.write(o, self.dir / name)
            got_rate, wide, got = samples(done.files[0])
            self.assertEqual((got_rate, wide), (rate, {"16": 2, "24": 3, "float": 4}[depth]), name)
            self.assertEqual(len(got) // 2, round(2 * bar * rate) + rate, (form, depth, rate))      # to the frame
            at = next(i // 2 for i, v in enumerate(got) if abs(v) > 2e-3)
            self.assertLess(at, rate // 500, (form, depth, rate))           # the first note is whole, at any rate
            heard[form, depth, rate] = rms(got[:int(bar * rate) * 2])
            self.assertFalse(done.report[0]["clipped"])
        self.assertGreater(min(heard.values()), 0.05)
        self.assertLess(max(heard.values()) - min(heard.values()), 0.004, heard)

    def test_a_range_of_bars_and_each_section(self):
        x = self.job(self.two())
        cut = dict(ending="cut", depth="float", level="open")
        self.assertEqual(x.names(exporting.Options(what="bars", bars=(2, 2)), "s"), ["s bar 2.wav"])
        self.assertEqual(x.names(exporting.Options(what="bars", bars=(1, 2)), "s"), ["s bars 1-2.wav"])
        x.write(exporting.Options(what="bars", bars=(2, 2), **cut), self.dir / "bar.wav")
        done = x.write(exporting.Options(what="sections", **cut), self.dir, "s")
        self.assertEqual([f.name for f in done.files], ["s 01 A.wav", "s 02 B.wav"])
        bar, second = samples(self.dir / "bar.wav")[2], samples(done.files[1])[2]
        self.assertEqual(len(bar), 2 * round(x.score.tempo_map.seconds(4) * 48000))      # cut at the bar
        self.assertEqual(len(bar), len(second))
        self.assertGreater(rms(bar), 0.05)
        self.assertLess(rms([a - b for a, b in zip(bar, second)]), 1e-6)
        x.write(exporting.Options(**cut), self.dir / "all.wav")
        whole = samples(self.dir / "all.wav")[2]
        self.assertLess(rms([a - b for a, b in zip(whole[len(bar) + 9600:-600], bar[9600:-600])]), rms(bar) / 50)
        with self.assertRaisesRegex(audio.AudioError, "no such bars"):
            x.names(exporting.Options(what="bars", bars=(7, 9)))

    def test_buses_add_up(self):
        p = self.two()
        p.add_track("boustroTone")
        p.tracks[-1].name, p.tracks[-1].code = "c", "bus(\\g)"
        p.set_cell(p.tracks[-1], p.sections[0], "note(12, step: 1, amp: 0.2)")
        x = self.job(p)
        o = exporting.Options(parts="buses", depth="float", ending="tail", tail=1.0)
        self.assertEqual(o.sound().level, "open")           # not through the limiter: they are to add up
        done = x.write(o, self.dir, "s")
        self.assertEqual([f.name for f in done.files], ["s 01 g.wav", "s 02 no bus.wav"])
        x.write(exporting.Options(depth="float", level="open", ending="tail", tail=1.0), self.dir / "mix.wav")
        mix, parts = samples(self.dir / "mix.wav")[2], [samples(f)[2] for f in done.files]
        self.assertEqual({len(q) for q in parts}, {len(mix)})
        self.assertGreater(min(rms(q) for q in parts), 0.02)
        self.assertLess(rms([a - sum(b) for a, *b in zip(mix, *parts)]), 1e-5)
        both = x.write(exporting.Options(parts="buses", depth="16", level="peak", ending="tail", tail=1.0), self.dir, "p")
        tops = [max(abs(v) for v in samples(f)[2]) for f in both.files]
        self.assertAlmostEqual(max(tops), exporting.CEILING, delta=0.001)       # the loudest is at the top, the other as far under
        self.assertAlmostEqual(tops[1] / tops[0], max(map(abs, parts[1])) / max(map(abs, parts[0])), delta=0.01)

    def test_levels(self):
        x = self.job(self.two())
        done = x.write(exporting.Options(level="peak", depth="float", ending="cut"), self.dir / "p.wav")
        self.assertAlmostEqual(max(abs(v) for v in samples(self.dir / "p.wav")[2]), exporting.CEILING, places=4)
        self.assertAlmostEqual(done.report[0]["peak"], -1.0, places=2)
        done = x.write(exporting.Options(level="loud", depth="24", ending="cut"), self.dir / "l.wav")
        r = done.report[0]
        frames = len(samples(self.dir / "l.wav")[2]) // 2
        x.write(exporting.Options(level="loud", depth="float", ending="cut"), self.dir / "lf.wav")
        measured = audio.loudness(self.dir / "lf.wav", 48000, frames)
        self.assertAlmostEqual(measured, r["loud"], delta=0.05)
        if r["held"]:
            self.assertAlmostEqual(r["peak"], -1.0, places=2)
            self.assertLess(r["loud"], exporting.TARGET)
        else:
            self.assertAlmostEqual(r["loud"], exporting.TARGET, delta=0.05)
        loud = song([("a", "", ["note([0, 4, 7, 12], step: 1/4, amp: 3)"])])           # far over full scale before the limiter
        done = self.job(loud).write(exporting.Options(level="open", depth="16", ending="cut"), self.dir / "c.wav")
        self.assertTrue(done.report[0]["clipped"])
        self.assertLessEqual(max(abs(v) for v in samples(self.dir / "c.wav")[2]), 1.0)
        done = self.job(loud).write(exporting.Options(level="open", depth="float", ending="cut"), self.dir / "f.wav")
        self.assertFalse(done.report[0]["clipped"])
        self.assertGreater(max(abs(v) for v in samples(self.dir / "f.wav")[2]), 1.0)       # kept, in floats

    def test_loudness_is_measured_as_the_standard_says(self):
        for rate in (48000, 44100):
            n, a = rate * 4, 10 ** (-23 / 20)
            wave_ = array.array("f", (a * math.sin(2 * math.pi * 997 * (i // 2) / rate) for i in range(2 * n)))
            raw = self.dir / "raw.wav"
            with open(raw, "wb") as f:
                import struct
                fmt = struct.pack("<HHIIHH", 3, 2, rate, rate * 8, 8, 32)
                f.write(b"RIFF" + struct.pack("<I", 36 + n * 8) + b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", n * 8) + wave_.tobytes())
            self.assertAlmostEqual(audio.loudness(raw, rate, n), -23.0, delta=0.1)      # a full-scale sine on both sides is 0 LUFS
            self.assertEqual(exporting.stage(raw, self.dir / "half.wav", rate, rate, rate, rate=rate), max(wave_))
            self.assertAlmostEqual(audio.loudness(self.dir / "half.wav", rate, 2 * rate), -23.0, delta=0.1)
        silent = self.dir / "none.wav"
        silent.write_bytes(b"RIFF" + struct.pack("<I", 36 + 80000) + b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", 80000) + bytes(80000))
        self.assertIsNone(audio.loudness(silent, 44100, 10000))

    def test_endings(self):
        p = song([("a", "", ["note(0, step: 1, amp: 0.3)"])], ["fx(\\delay, to: \\all, time: 0.3, feedback: 0.5, mix: 0.5)"])
        x = self.job(p)
        bar = round(x.score.tempo_map.seconds(4) * 48000)
        wrote = lambda **k: samples(x.write(exporting.Options(depth="float", level="open", **k), self.dir / "e.wav").files[0])[2]
        cut, loop, rung, tail = wrote(ending="cut"), wrote(ending="loop"), wrote(ending="rung"), wrote(ending="tail", tail=2.5)
        self.assertEqual((len(cut) // 2, len(loop) // 2, len(tail) // 2), (bar, bar, bar + 120000))
        self.assertGreater(len(rung) // 2, bar + 24000)             # the echoes are in it
        self.assertLess(len(rung) // 2, bar + exporting.RING * 48000 - 48000)       # and not the silence after them
        self.assertLess(max(abs(v) for v in rung[-960:]), 2 * exporting.QUIET)
        self.assertGreater(rms(tail[2 * bar + 9600:2 * bar + 48000]), 0.001)
        # going round, the echoes of the end are over the start: the loop is the cut and what came after it
        after = wrote(ending="tail", tail=exporting.RING)[2 * bar:]
        self.assertGreater(rms([a - b for a, b in zip(loop[:48000], cut[:48000])]), 0.001)
        self.assertGreater(rms(after[:96000]), 0.01)
        self.assertLess(rms([l - c - a for l, c, a in zip(loop[:96000], cut[:96000], after[:96000])]), rms(after[:96000]) / 20)

    def test_what_rings_on_longer_than_the_loop_goes_round_more_than_once(self):
        import struct
        n, rate = 9, 48000
        ramp = array.array("f", (float(i // 2 + 1) for i in range(2 * n)))
        raw = self.dir / "raw.wav"
        fmt = struct.pack("<HHIIHH", 3, 2, rate, rate * 8, 8, 32)
        raw.write_bytes(b"RIFF" + struct.pack("<I", 36 + n * 8) + b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", n * 8) + ramp.tobytes())
        peak = exporting.stage(raw, self.dir / "o.wav", 1, 3, 5, fold=True)         # frames 2 3 4, then 5 6 7 and 8 9 over them
        self.assertEqual(list(samples(self.dir / "o.wav")[2][::2]), [2 + 5 + 8, 3 + 6 + 9, 4 + 7])
        self.assertEqual(peak, 18)
        exporting.stage(raw, self.dir / "o.wav", 0, 4, 4, fade=4)
        self.assertEqual(list(samples(self.dir / "o.wav")[2][::2]), [1, 2, 3, 4, 5, 6 * 0.75, 7 * 0.5, 8 * 0.25])
        self.assertEqual(exporting.rung(raw, 0, 4, 5), 5)
        self.assertEqual(exporting.rung(raw, 0, 9, 3), 0)

    def test_performances(self):
        p = song([("a", "", ["note(choose([0, 2, 4, 7, 9, 12]), step: 1/4, amp: 0.3)"])])
        x = self.job(p)
        o = exporting.Options(takes=3, depth="16", ending="cut")
        self.assertEqual(x.names(o, "s"), ["s take 1.wav", "s take 2.wav", "s take 3.wav"])
        done = x.write(o, self.dir, "s")
        got = [samples(f)[2] for f in done.files]
        self.assertEqual(len({len(g) for g in got}), 1)
        self.assertGreater(min(rms([a - b for a, b in zip(got[i], got[j])]) for i, j in ((0, 1), (0, 2), (1, 2))), 0.01)
        again = [samples(f)[2] for f in self.job(p).write(o, self.dir, "t").files]
        self.assertEqual(got, again)                # the same ones another time

    def test_performances_whose_form_falls_another_way(self):
        p = song([("a", "", ["note(0, step: 1, amp: 0.3)", "", "note(12, step: 1, amp: 0.3)"]), ("b", "", ["", "note(7)", ""])], ["", "", ""])
        a, b, c = (s.name for s in p.sections)
        p.form = f"a: play(chain([\\{a}, \\{b}, \\{c}], [[1, 2, 2], [2, 1, 2], [2, 2, 1]])) | if(n < 9, {{ jump(a) }}, {{ > }}) | {a}(bars: 1) | @"
        x = self.job(p)
        o = exporting.Options(what="sections", takes=6, ending="cut")
        found = set()
        for seed, project, score, spans in x.performances(o):
            self.assertEqual([name for name, _ in spans], [name for name, _ in x.spans(o)])
            for name, (start, end) in spans:
                part = score.parts_at(start)[0]
                self.assertEqual((name[3:], part.start, part.end), (part.section.name, start, end))
            found.add(tuple(span for _, span in spans))
        self.assertGreater(len(found), 1)           # or it would prove nothing
        self.assertEqual(len(x.write(exporting.Options(what="section", section=p.sections[1].id, takes=2, ending="cut"), self.dir, "s").files), 2)

    def test_a_track_that_may_play_in_another_performance_has_a_file(self):
        p = song([("a", "", ["note(0)"]), ("b", "", ["rest()"]), ("c", "", [""])])
        x = exporting.Export(p, None, LIBRARY)
        self.assertEqual([name for name, _ in x.groups(exporting.Options(parts="tracks"))[0]], ["01 a"])
        given, left = x.groups(exporting.Options(parts="tracks", takes=2))
        self.assertEqual(([name for name, _ in given], [name for name, _ in left]), (["01 a", "02 b"], ["c"]))

    def test_long_names_are_cut_to_what_a_disk_will_have(self):
        for letter in "t\u3042":
            p = song([(letter * 90, "", ["note(0)"]), (letter * 90, "", ["note(4)"])])
            p.sections[0].name = letter * 90
            x = self.job(p)
            o = exporting.Options(what="sections", parts="tracks", takes=2, ending="cut")
            names = x.names(o, letter * 80)
            self.assertEqual(len(set(names)), 4)
            self.assertLessEqual(max(len(n.encode()) for n in names), 255)
            self.assertTrue(all(f.exists() for f in x.write(o, self.dir, letter * 80).files))

    def test_a_disk_that_is_full_is_said_to_be(self):
        import errno
        import shutil
        from unittest import mock
        x = self.job(self.two())
        (self.dir / "x.wav").write_text("mine")
        with mock.patch.object(audio, "convert", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaisesRegex(audio.AudioError, "the disk is full"):
                x.write(exporting.Options(ending="cut"), self.dir / "x.wav")
        self.assertEqual([(f.name, f.read_text()) for f in self.dir.iterdir()], [("x.wav", "mine")])
        # and one that a file came out short on, by a tenth of a second
        job = audio.prepare(x.project, x.score, LIBRARY)
        real = Path.stat
        lack = lambda f, **k: mock.Mock(st_size=real(f, **k).st_size - 48000 * 4 // 5, st_mode=real(f, **k).st_mode)
        with mock.patch.object(Path, "stat", lack), mock.patch.object(shutil, "disk_usage", return_value=mock.Mock(free=0)):
            with self.assertRaisesRegex(audio.AudioError, "the disk is full"):
                audio.nrt(job.osc, self.dir / "y.wav", 48000, job.seconds + audio.preroll(48000))
        many = exporting.Options(parts="tracks", depth="float")
        self.assertGreater(x.room(many), x.room(exporting.Options()))
        self.assertEqual(x.room(exporting.Options(parts="tracks", rate=96000)), 2 * x.room(many))

    def test_how_long_files_of_different_lengths_are(self):
        p = self.two()
        self.assertTrue(self.job(p).write(exporting.Options(what="sections", ending="cut"), self.dir, "a").alike)
        p.sections[0].bars = 3
        done = self.job(p).write(exporting.Options(what="sections", ending="cut"), self.dir, "b")
        self.assertEqual((done.alike, done.seconds), (False, 6.0))

    def test_choices_that_were_kept(self):
        o = exporting.Options(what="bars", bars=(3, 9), form="aiff", depth="16", rate=44100, level="loud", ending="tail", tail=2.5, takes=2)
        self.assertEqual(exporting.Options.from_dict(o.to_dict()), o)
        import json
        self.assertEqual(exporting.Options.from_dict(json.loads(json.dumps(o.to_dict()))), o)
        self.assertEqual(exporting.Options.from_dict({"what": "nothing", "rate": 7, "depth": 24, "bars": "x", "tail": 900, "takes": 400, "more": 1}),
                         exporting.Options(tail=60.0, takes=16))
        self.assertEqual(exporting.Options.from_dict(None), exporting.Options())
        self.assertEqual(exporting.Options(parts="tracks", level="loud").sound().level, "open")
        self.assertEqual(exporting.Options(parts="tracks", level="peak").sound().level, "peak")


class Levels(unittest.TestCase):
    def test_a_groups_level_is_saved_only_when_it_is_not_nought(self):
        p = Project()
        self.assertNotIn("buses", p.to_json())          # a file older versions can open
        p.set_bus_level("drums", 0.5)
        self.assertEqual(Project.from_json(p.to_json()).bus_level("drums"), 0.5)
        p.set_bus_level("drums", 1.0)
        self.assertNotIn("buses", p.to_json())
        p.buses = {"a": 9, "b": float("nan"), "c": "loud", "d": -1}
        self.assertEqual(Project.from_json(p.to_json()).buses, {"a": 1.5, "d": 0.0})


try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFileDialog
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, "PySide6 is not installed")
class Window(unittest.TestCase):
    def setUp(self):
        from tesserae import ui
        self.ui = ui
        QApplication.instance() or QApplication([])
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)
        self.w = ui.Main(None, sound=False)
        self.w.resize(1200, 800)
        self.w.show()
        self.w.adopt(song([("a", "bus(\\g)", ["note(0, step: 1, amp: 0.2)", "note(2)"]), ("b", "", ["note(4)", "note(5)"])], ["", ""]), None)
        self.addCleanup(self.shut)
        warning, wrong = ui.QMessageBox.warning, []         # which would wait for an answer
        ui.QMessageBox.warning = staticmethod(lambda *a: wrong.append(a[2]))
        self.addCleanup(lambda: (setattr(ui.QMessageBox, "warning", warning), self.assertEqual(wrong, [])))

    def shut(self):
        self.w.confirm_discard = lambda *a, **k: True
        self.w.asked = lambda *a, **k: True
        self.w.close()

    def fader(self):
        return next(f for f in self.w.grid.faders() if f[0] == ("bus", "g"))

    def test_a_groups_fader_is_dragged_put_back_and_undone(self):
        w, g = self.w, self.w.grid
        QApplication.processEvents()
        key, groove, at, _ = self.fader()
        point = lambda x: QPoint(round(x * self.ui.Z), round((groove.y() + 2) * self.ui.Z))
        was, steps = w.selection, len(w.undo_stack)
        QTest.mousePress(g, Qt.LeftButton, pos=point(at))
        for x in (5, 15, 25):
            QTest.mouseMove(g, point(at - x))
        self.assertEqual(w.level_run, key)
        QTest.mouseRelease(g, Qt.LeftButton, pos=point(at - 25))
        self.assertLess(w.project.bus_level("g"), 0.75)
        self.assertEqual((w.selection, len(w.undo_stack)), (was, steps + 1))        # one step, and nothing else selected
        w.undo()
        self.assertEqual(w.project.buses, {})
        w.redo()
        self.assertLess(w.project.bus_level("g"), 0.75)
        QTest.mouseDClick(g, Qt.LeftButton, pos=point(self.fader()[2]))
        self.assertEqual(w.project.buses, {})

    def test_the_slider_is_there_for_a_track_on_a_bus(self):
        w = self.w
        a, b = w.project.tracks
        w.select(("track", a.id))
        self.assertFalse(w.bus_gain.isHidden())
        self.assertEqual((w.bus_label.text(), w.bus_gain.accessibleName()), ("g bus", "Level of the g bus"))
        w.bus_gain.setValue(40)
        self.assertEqual((w.project.buses, a.gain), ({"g": 0.4}, self.ui.Track.gain))
        w.select(("track", b.id))
        self.assertTrue(w.bus_gain.isHidden())
        self.assertEqual(w.project.buses, {"g": 0.4})

    def finish(self):
        end = time.time() + 30
        while self.w.exporting and time.time() < end:
            QApplication.processEvents()
            time.sleep(0.005)
        self.assertIsNone(self.w.exporting)

    @unittest.skipUnless(SCSYNTH, "scsynth is not installed")
    def test_exports_go_on_behind_the_window(self):
        w = self.w
        save, folder = QFileDialog.getSaveFileName, QFileDialog.getExistingDirectory
        QFileDialog.getSaveFileName = staticmethod(lambda *a: (str(self.dir / "song"), ""))
        QFileDialog.getExistingDirectory = staticmethod(lambda *a: str(self.dir))
        try:
            w.export()
            self.assertIsNotNone(w.exporting)               # it has come straight back
            self.assertFalse(w.export_box.isHidden())
            w.export("tracks")
            self.assertIn("under way", w.said)
            self.finish()
            self.assertTrue(w.export_box.isHidden())
            self.assertIn("Exported song.wav", w.said)
            w.select(("setup",))
            w.export("section")
            self.assertIn("Select a section", w.said)
            w.export("tracks")
            self.finish()
            self.assertIn("Exported 2 tracks", w.said)
            self.assertEqual(len(list(self.dir.glob("*.wav"))), 3)
            before, asked = (self.dir / "song.wav").stat().st_mtime_ns, []
            w.asked = lambda *a, **k: asked.append(a[0]) or False
            w.export("tracks")                              # they are there already, and are not to be replaced
            self.assertEqual((w.exporting, len(asked)), (None, 1))
            w.export()                                      # nor is a file whose .wav was left for it to add
            self.assertEqual((w.exporting, asked[-1]), (None, "Replace “song.wav”?"))
            self.assertEqual((self.dir / "song.wav").stat().st_mtime_ns, before)
            QFileDialog.getSaveFileName = staticmethod(lambda *a: (str(self.dir / "other.wav"), ""))
            w.export()
            w.project.seed += 1
            w.confirm_discard = lambda *a, **k: False       # Cancel, when asked about saving
            self.assertFalse(w.close())
            self.assertFalse(w.exporting["stop"].is_set())  # goes on, as the window does
            del w.confirm_discard
            w.saved = w.project.to_json()
            self.assertFalse(w.close())                     # not while it is being written
            self.assertIn("Stop exporting", asked[-1])
            w.stop_export()
            self.finish()
            self.assertEqual([f for f in self.dir.iterdir() if f.name.startswith(".")], [])
        finally:
            QFileDialog.getSaveFileName, QFileDialog.getExistingDirectory = save, folder


    def test_the_export_window(self):
        w, ui = self.w, self.ui
        work = exporting.Export(w.project, w.files, w.library, w.score.effects)
        d = ui.Exporting(w, work, exporting.Options(), {}, w.project.sections[1].id)
        self.addCleanup(d.close)
        self.assertEqual(d.options(), exporting.Options(section=w.project.sections[1].id, bars=(1, 2)))
        self.assertEqual(d.preset.currentText(), "Master")
        self.assertIn("1 file, 24-bit WAV at 48 kHz", d.summary.text())
        self.assertTrue(d.go.isEnabled())
        self.assertFalse(d.drop.isEnabled())
        d.show()
        QApplication.instance().processEvents()
        self.assertTrue(d.go.isDefault())                       # Return exports, and does not cancel
        d.put(d.ending, "tail")
        d.tail.setValue(60)
        self.assertIn(self.ui.lasting(work.seconds(d.options())[0] + 60), d.summary.text())
        d.put(d.ending, "rung")
        self.assertNotIn("is free", d.summary.text())
        usage, ui.shutil.disk_usage = ui.shutil.disk_usage, lambda *a: type("Usage", (), {"free": 1000000})
        try:
            d.changed()
        finally:
            ui.shutil.disk_usage = usage
        self.assertIn("and only 1.0 MB is free", d.summary.text())
        d.put(d.parts, "tracks")
        self.assertEqual([d.level.itemData(i) for i in range(d.level.count())], ["open", "peak"])      # tracks are to add up
        self.assertEqual((d.options().level, d.preset.currentText()), ("open", d.CUSTOM))
        self.assertIn("2 files", d.summary.text())
        d.put(d.depth, "float")
        self.assertEqual(d.preset.currentText(), "Stems for a DAW")
        d.put(d.parts, "buses")
        self.assertIn("2 files", d.summary.text())              # the bus, and what is on none
        d.put(d.what, "bars")
        d.first.setValue(2)
        self.assertEqual((d.options().what, d.options().bars), ("bars", (2, 2)))
        self.assertFalse(d.first.isHidden())
        self.assertTrue(d.section.isHidden())
        self.assertTrue(d.keep_as("  mine  "))
        self.assertFalse(d.keep_as("Master"))                   # not over one that comes with it
        self.assertEqual((d.preset.currentText(), d.drop.isEnabled()), ("mine", True))
        d.put(d.parts, "mix")
        self.assertEqual(d.options().level, "heard")            # as it was before it was in parts, and not without its limiter
        d.put(d.level, "loud")
        d.put(d.parts, "tracks")
        d.put(d.parts, "mix")
        self.assertEqual(d.options().level, "loud")
        d.preset.setCurrentText("Master")
        d.choose_preset()
        self.assertTrue(d.keep_as("twin"))                      # the same as Master, and still there to be chosen and removed
        d.preset.setCurrentText("twin")
        d.choose_preset()
        self.assertEqual((d.preset.currentText(), d.drop.isEnabled()), ("twin", True))
        d.remove("twin")
        d.preset.setCurrentText("Loop")
        d.choose_preset()
        o = d.options()
        self.assertEqual((o.what, o.ending, o.section, o.parts), ("section", "loop", w.project.sections[1].id, "mix"))
        self.assertEqual([d.level.itemData(i) for i in range(d.level.count())], ["heard", "open", "peak", "loud"])
        self.assertTrue(d.tail.isHidden())
        d.put(d.ending, "tail")
        self.assertFalse(d.tail.isHidden())
        d.preset.setCurrentText("mine")
        d.choose_preset()
        self.assertEqual((d.options().parts, d.options().depth), ("buses", "float"))
        d.remove("mine")
        self.assertEqual((d.kept, d.preset.currentText()), ({}, d.CUSTOM))
        w.project.form = "A"                                    # a section the form does not play is not offered
        e = ui.Exporting(w, exporting.Export(w.project, w.files, w.library, w.score.effects), exporting.Options(what="section", section="gone"), {})
        self.addCleanup(e.close)
        self.assertEqual((e.section.count(), e.options().section), (1, w.project.sections[0].id))

    def test_choosing_an_export_and_what_is_said_of_it(self):
        w, ui = self.w, self.ui
        w.settings.remove("export")
        save, folder, run = QFileDialog.getSaveFileName, QFileDialog.getExistingDirectory, ui.Exporting.exec
        QFileDialog.getSaveFileName = staticmethod(lambda *a: (str(self.dir / a[2]) if not Path(a[2]).is_absolute() else a[2], ""))
        QFileDialog.getExistingDirectory = staticmethod(lambda *a: str(self.dir))

        def answer(d):
            self.assertEqual(d.options().what, "song")
            d.put(d.what, "sections")
            d.put(d.form, "aiff")
            d.put(d.depth, "16")
            d.put(d.level, "peak")
            d.put(d.ending, "cut")
            d.keep_as("cut up")
            return 1
        try:
            ui.Exporting.exec = answer
            w.choose_export()
            self.finish()
            self.assertIn("Exported 2 files", w.said)
            self.assertEqual(sorted(f.name for f in self.dir.iterdir()), ["song 01 A.aiff", "song 02 B.aiff"])
            self.assertEqual(list(w.kept_exports()), ["cut up"])
            seen = []
            ui.Exporting.exec = lambda d: seen.append((d.options(), d.preset.currentText())) or 0
            w.choose_export()                                   # the same choices are there the next time
            self.assertEqual((seen[0][0].what, seen[0][0].form, seen[0][0].level, seen[0][1]), ("sections", "aiff", "peak", "cut up"))
            self.assertIsNone(w.exporting)
            w.export(options=exporting.Options(level="peak", ending="cut"))
            self.finish()
            self.assertIn("Exported song.wav", w.said)
            self.assertIn("peak \u22121.0 dB", w.said)
            self.assertIn("LUFS", w.said)
            w.export(options=exporting.Options(what="bars", bars=(8, 9)))
            self.assertIn("Nothing to export", w.said)
        finally:
            QFileDialog.getSaveFileName, QFileDialog.getExistingDirectory, ui.Exporting.exec = save, folder, run
            w.settings.remove("export")


if __name__ == "__main__":
    unittest.main()
