"""Cells rendered to audio: that they sound as their code did, know when they are out of date, and are kept with the project."""

import math
import os
import struct
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
from tesserae import audio, frozen, instruments  # noqa: E402
from tesserae.model import Project  # noqa: E402
from tesserae.score import Score  # noqa: E402

LIBRARY = instruments.scan()
try:
    audio.scsynth_binary()
    SCSYNTH = True
except audio.AudioError:
    SCSYNTH = False


def song(cell, form="", bars=2, instrument="boustroTone", code=""):
    p = Project()
    p.tempo, p.form = 120, form
    t, s = p.add_track(instrument), p.add_section("A", bars)
    t.code = code
    p.set_cell(t, s, cell)
    return p, t, s


def scored(p):
    score = Score(p, LIBRARY)
    score.files = frozen.Store()
    return score


def freeze(score, t, s):
    entry = frozen.run(frozen.plan(score, t, s), score.files.work)
    score.project.set_audio(t, s, entry)
    return entry


def levels(score, step=0.25):
    """RMS of the whole song's render, a quarter of a second at a time."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "x.wav"
        audio.render(score.project, score, LIBRARY, path)
        with wave.open(str(path)) as w:
            data = struct.unpack(f"<{w.getnframes() * 2}h", w.readframes(w.getnframes()))
    n = int(step * 48000) * 2
    return [math.sqrt(sum(x * x for x in data[i:i + n]) / n) for i in range(0, len(data) - n, n)]


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Sound(unittest.TestCase):
    def same(self, a, b, decibels=0.5):
        self.assertEqual(len(a), len(b))
        self.assertGreater(max(a), 100)
        for i, (x, y) in enumerate(zip(a, b)):
            if max(x, y) > 40:
                self.assertLess(abs(20 * math.log10(max(x, 1) / max(y, 1))), decibels, f"at {i / 4} s: {x:.0f}, {y:.0f}")

    def test_audio_sounds_as_the_code_did(self):
        # a voice, a glide, a fade, an effect, a tempo that glides, and notes that ring past the end of the section
        p, t, s = song("gain(-12, beats: 6) | note(0, step: 1/2, amp: 0.2) | note(4, step: 3/2, hold: 3, glide: 1/2) | note(7, step: 2, hold: 4)",
                       "tempo(90, beats: 8) | A | A(transpose: 2) | A | @", code="voice(\\high, up: 12)\nfx(\\drive, gain: 6)")
        score = scored(p)
        before = levels(score)
        entry = freeze(score, t, s)
        self.assertEqual(entry["plays"][0:2], [0, 1])
        self.assertEqual(score.audio_state(t, s), "audio")
        self.assertEqual(score.between(0, score.length), [])            # none of its notes are played as well
        self.assertEqual(len(score.takes_between(0, score.length)), 3)
        self.assertTrue(score.effect_uses() and score.trims(t))         # what its code does besides goes on
        self.same(before, levels(score))
        t.gain = 0.0
        self.assertLess(max(levels(score)), 2)                          # and its track's level works on it

    def test_loud_sound_is_not_clipped_and_silence_is_cut(self):
        p, t, s = song("note(0, hold: 1, step: 1, amp: 4) | rest(7)")
        score = scored(p)
        take = freeze(score, t, s)["takes"][0]
        rate, samples = frozen.read(score.files.find(take["file"]))
        self.assertGreater(max(samples), 1.2)
        self.assertLess(take["seconds"], 3.0)
        self.assertAlmostEqual(len(samples) / 2 / rate, take["seconds"], places=3)
        self.assertEqual(frozen.read(score.files.find(take["file"]))[1], samples)
        self.assertGreater(len(score.files.shape(take["file"])), 50)

    def test_recording_goes_on_and_replays_are_refused(self):
        p, t, s = song("record(\\loop, beats: 2) | note(0, step: 1)")
        score = scored(p)
        freeze(score, t, s)
        self.assertEqual({e.sample[0] for _, _, e in score.between(0, score.length)}, {"record"})
        for cell, why in (("replay(\\loop)", "recording"), ("note(", "mistake"), ("rest(4)", "nothing"), ("", "nothing")):
            p.set_cell(t, s, cell)
            with self.assertRaisesRegex(frozen.Refused, why):
                frozen.plan(score, t, s)
        p.set_cell(t, s, "note(0)")
        p.add_section("B")
        p.form = "B | @"
        with self.assertRaisesRegex(frozen.Refused, "never plays A"):
            frozen.plan(score, t, s)
        p.form = ""
        t.instrument = "pluck"          # has no out
        with self.assertRaisesRegex(frozen.Refused, "out"):
            frozen.plan(score, t, s)

    def test_cells_alike_rendered_at_once(self):
        from concurrent.futures import ThreadPoolExecutor
        p, t, s = song("note(0, step: 1)")
        score = scored(p)
        job = frozen.plan(score, t, s)
        with ThreadPoolExecutor(4) as pool:
            made = list(pool.map(lambda _: frozen.run(job, score.files.work), range(8)))
        self.assertTrue(all(m == made[0] for m in made))
        self.assertEqual([f.name for f in score.files.work.iterdir()], [made[0]["takes"][0]["file"]])

    def test_with_the_tracks_effects(self):
        for code in ("fx(\\lowpass, cutoff: over([300, 6000])) | fx(\\delay, beats: 3/4)", "fx(\\drive, gain: 6)\nfx(\\reverb, mix: 0.4)"):
            p, t, s = song("note(0, step: 1/2, amp: 0.2) | note(4, step: 3/2) | note(7, step: 2)", "A | A(transpose: 2) | @", code=code)
            score = scored(p)
            before = levels(score)
            entry = frozen.run(frozen.plan(score, t, s, wet=True), score.files.work)
            p.set_audio(t, s, entry)
            self.assertEqual(score.audio_state(t, s), "audio")
            self.assertTrue(all(wet for *_, wet in score.takes_between(0, 1)))
            self.same(before, levels(score))                # treated once, not twice
            self.assertEqual(Project.from_json(p.to_json()).audio, p.audio)
            t.code = code.replace("300", "500").replace("6)", "9)")
            self.assertEqual(score.audio_state(t, s), "old")
        t.code = "fx(\\reverb, to: \\all)"
        with self.assertRaisesRegex(frozen.Refused, "no effects of its own"):
            frozen.plan(score, t, s, wet=True)

    def test_a_ring_too_long_is_faded(self):
        p, t, s = song("note(0, step: 1/4)", "A | @", code="fx(\\delay, beats: 1/2, feedback: 0.97)")
        score = scored(p)
        take = frozen.run(frozen.plan(score, t, s, wet=True), score.files.work)["takes"][0]
        got = frozen.read(score.files.find(take["file"]))[1]
        peak = lambda a, b: max(map(abs, got[int(a * 96000):int(b * 96000)]))
        end = len(got) / 96000
        self.assertGreater(peak(end - 3, end - 2), 0.05)        # still sounding
        self.assertLess(peak(end - 0.01, end), 0.002)           # and brought down to nothing, not cut

    def test_a_kept_name_cannot_be_recorded(self):
        p, t, s = song("record(\\one) | note(0)")
        score = scored(p)
        self.assertIsNone(score.result(t, s).error)
        p.sounds["one"] = {"file": "0" * 24 + ".wav", "seconds": 4.0}
        self.assertIn("kept in this project", str(score.result(t, s).error))
        del p.sounds["one"]
        self.assertIsNone(score.result(t, s).error)

    def test_named_sounds(self):
        p, t, s = song("note(0, step: 1, hold: 1/2, amp: 0.2) | rest(3) | note(7, step: 4, hold: 8)")
        score = scored(p)
        whole = levels(score)
        p.sounds["one"] = frozen.named(freeze(score, t, s), score.files)
        self.assertAlmostEqual(p.sounds["one"]["seconds"], 4.0)         # as long as its section: what rang on is cut
        p.set_audio(t, s, None)
        t.mute = True
        u = p.add_track("pluck")                                        # an instrument that cannot itself be caught
        p.set_cell(u, s, "replay(\\one, step: 8)")
        got = levels(score)
        self.same(whole[:15], got[:15])
        self.assertLess(max(got[17:]), 5)
        p.set_cell(u, s, "replay(\\one, slices: 2, order: [1, 0], step: 4)")
        turned = levels(score)
        self.same(turned[1:7], got[9:15])
        self.assertEqual(audio.render.missed, [])
        freeze(score, u, s)                                             # and what is made of it can be rendered in its turn
        self.same(turned, levels(score))
        self.assertEqual(score.audio_state(u, s), "audio")
        p.sounds["one"] = dict(p.sounds["one"], file="0" * 24 + ".wav")
        self.assertEqual(score.audio_state(u, s), "old")
        q = Project.from_json(p.to_json())
        self.assertEqual(q.sounds, p.sounds)
        self.assertEqual(Project.from_json(p.to_json().replace("0" * 24 + ".wav", "../x.wav")).sounds, {})

    def test_out_of_date(self):
        p, t, s = song("note(0, step: 1, chance: 1/2) | note(2)")
        score = scored(p)
        freeze(score, t, s)
        state = lambda: score.audio_state(t, s)
        self.assertEqual(state(), "audio")
        p.set_cell(t, s, "// only a comment\n" + p.cell(t, s))
        self.assertEqual(state(), "audio")                              # it sounds the same
        for change, back in ((lambda: setattr(p, "tempo", 90), lambda: setattr(p, "tempo", 120)),
                             (lambda: setattr(t, "code", "set(amp: 0.3)"), lambda: setattr(t, "code", "")),
                             (lambda: setattr(p, "form", "A(transpose: 2) | @"), lambda: setattr(p, "form", "")),
                             (lambda: setattr(p, "form", "A | A | @"), lambda: setattr(p, "form", ""))):
            change()
            self.assertEqual(state(), "old")
            self.assertTrue(score.takes_between(0, 1))                  # and its audio goes on playing
            back()
            self.assertEqual(state(), "audio")
        p.form = "A | A | @"                                            # a playing it was not rendered for is played from code
        self.assertTrue(all(b >= 8 for b, _, _ in score.between(0, 16)) and score.between(8, 16))
        p.form = ""
        p.indeterminate = True                                          # new notes on every play are not a change
        p.seed += 5
        self.assertEqual(state(), "audio")
        p.set_cell(t, s, "note(5)")
        self.assertEqual(state(), "old")

    def test_kept_with_the_project(self):
        tmp = Path(tempfile.mkdtemp())
        p, t, s = song("note(0, step: 1)")
        self.assertNotIn('"audio"', p.to_json())
        score = scored(p)
        name = freeze(score, t, s)["takes"][0]["file"]
        path = tmp / "song.tesserae"
        store = score.files
        self.assertEqual(store.save(path, p.audio_files()), [])
        p.save(path)
        store.saved(path, p.audio_files())
        self.assertEqual([f.name for f in (tmp / "song.audio").iterdir()], [name])
        q = Project.load(path)
        self.assertEqual(q.audio, p.audio)
        again = Score(q, LIBRARY)
        again.files = frozen.Store(path)
        self.assertEqual(again.audio_state(q.tracks[0], q.sections[0]), "audio")
        (tmp / "song.audio" / name).rename(tmp / "elsewhere.wav")       # lost: its code plays, and it says so
        self.assertEqual(again.audio_state(q.tracks[0], q.sections[0]), "lost")
        self.assertTrue(again.between(0, 8))
        (tmp / "elsewhere.wav").rename(tmp / "song.audio" / name)
        (tmp / "song.audio" / "mine.wav").write_bytes(b"keep")
        p.set_audio(t, s, None)                                         # back to code, and saved: its file goes, no other does
        store.save(path, p.audio_files())
        store.saved(path, p.audio_files())
        self.assertEqual([f.name for f in (tmp / "song.audio").iterdir()], ["mine.wav"])
        self.assertIsNotNone(store.find(name))                          # though undo can still find it
        text = path.read_text().replace(name, "../../../etc/passwd")
        self.assertEqual(Project.from_json(text).audio, {})
        new = p.duplicate_section(s)
        self.assertNotIn((t.id, new.id), p.audio)
        p.remove_track(t)
        self.assertEqual(p.audio, {})

    def test_falling_behind(self):
        """A rendered cell sounds on while the computer is busy, and is then joined again where the song has got to."""
        p, t, s = song("note(0, step: 1)", bars=8)
        t.gain = 0.0
        score = scored(p)
        freeze(score, t, s)
        try:
            server = audio.Server()
        except audio.AudioError as e:
            self.skipTest(str(e))
        try:
            player = audio.Player(p, score, LIBRARY, server)

            def play(seconds):
                end = time.time() + seconds
                while time.time() < end:
                    player.pump()
                    time.sleep(0.01)
            player.start(0.0)
            play(0.5)
            node, _, ends, _ = next(iter(player.rendered.values()))
            time.sleep(1.0)
            play(0.6)
            (again, _, later, _), = player.rendered.values()
            self.assertNotEqual(node, again)
            self.assertAlmostEqual(later - ends, 0.85, delta=0.15)      # as long as it stood still
            server.send(audio.message("/g_queryTree", 0, 0))
            tree = server.wait("/g_queryTree.reply")
            self.assertEqual(tree.count(audio.TAKE) + tree.count(audio.STREAM), 1)
            self.assertEqual(server.failures, [])
            player.stop()
        finally:
            server.close()

    def test_triggered(self):
        """A section whose cell is rendered, triggered while it plays: one of it at a time, and none once another has begun."""
        from tesserae import triggers
        p, t, s = song("note(0, step: 1)", bars=2)
        other = p.add_section("Other", 2)
        t.gain = 0.0
        score = scored(p)
        freeze(score, t, s)
        try:
            server = audio.Server()
        except audio.AudioError as e:
            self.skipTest(str(e))
        try:
            player = audio.Player(p, score, LIBRARY, server)

            def takes(seconds):
                end = time.time() + seconds
                while time.time() < end:
                    player.pump()
                    time.sleep(0.01)
                server.send(audio.message("/g_queryTree", 0, 0))
                return server.wait("/g_queryTree.reply").count(audio.TAKE)
            player.start(0.0)
            self.assertEqual(takes(0.6), 1)
            for start in ("now", "beat", "now"):
                player.trigger(triggers.cue_for(p, other, start=start))
                self.assertEqual(takes(0.9), 0)
                player.trigger(triggers.cue_for(p, s, start=start))
                self.assertEqual(takes(0.9), 1)
            for _ in range(6):                          # again and again, each before the last has been heard
                player.trigger(triggers.cue_for(p, s, start="now"))
                player.pump()
                time.sleep(0.01)
            self.assertEqual(takes(0.6), 1)
            player.trigger(triggers.cue_for(p, other, start="now", then="back"))
            self.assertEqual(takes(0.5), 0)
            self.assertEqual(takes(float(p.section_beats(other)) * 60 / p.tempo), 1)        # and it is joined where it was left
            self.assertEqual(server.failures, [])
            player.stop()
        finally:
            server.close()

    def test_live(self):
        """On a real server, unheard: begun with the section, joined part-way, faded out, and all gone at the end."""
        p, t, s = song("note(0, step: 1)", bars=4)
        t.gain = 0.0
        score = scored(p)
        try:
            server = audio.Server()
        except audio.AudioError as e:
            self.skipTest(str(e))
        try:
            player = audio.Player(p, score, LIBRARY, server)

            def play(seconds):
                end = time.time() + seconds
                while time.time() < end:
                    player.pump()
                    time.sleep(0.01)

            def takes():
                server.send(audio.message("/g_queryTree", 0, 0))
                return server.wait("/g_queryTree.reply").count(audio.TAKE)
            player.start(0.0, (0.0, 16.0))
            play(0.6)
            self.assertEqual(takes(), 0)
            entry = freeze(score, t, s)                 # rendered while it plays: joined where the song has got to
            play(0.6)
            self.assertEqual(takes(), 1)
            node = next(iter(player.rendered.values()))[0]
            play(0.3)
            self.assertEqual(next(iter(player.rendered.values()))[0], node)
            player.retime((0.0, 16.0))                  # an edit elsewhere does not start it again
            play(0.3)
            self.assertEqual(next(iter(player.rendered.values()))[0], node)
            p.set_audio(t, s, None)
            play(0.5)
            self.assertEqual((takes(), player.rendered), (0, {}))
            p.set_audio(t, s, entry)
            player.stop()
            self.assertEqual(takes(), 0)
            p.tempo = 960                               # one second round the loop: begun afresh each time
            player.start(0.0, (0.0, 16.0))
            play(0.5)
            first = next(iter(player.rendered.values()))[0]
            play(1.0)
            self.assertNotEqual(next(iter(player.rendered.values()))[0], first)
            player.stop()
            p.tempo = 120
            t.code = "fx(\\drive)"
            p.sounds["one"] = frozen.named(entry, score.files)
            u = p.add_track("boustroTone")
            u.gain = 0.0
            p.set_cell(u, s, "replay(\\one, step: 1/2, slices: 16)")
            p.set_audio(t, s, frozen.run(frozen.plan(score, t, s, wet=True), score.files.work))
            player.start(0.0)
            play(0.5)
            server.send(audio.message("/g_queryTree", audio.WET, 0))
            self.assertIn(audio.TAKE, server.wait("/g_queryTree.reply"))        # past the track's effects
            server.send(audio.message("/g_queryTree", audio.SOURCES, 0))
            self.assertIn(audio.REPLAY, server.wait("/g_queryTree.reply"))
            self.assertEqual(server.mix.missed, set())                          # from the very first
            player.stop()
            self.assertEqual(takes(), 0)
            server.drain()
            self.assertEqual(server.failures, [])
        finally:
            server.close()

    def test_long_audio_is_read_from_disk(self):
        p, t, s = song("note(0, step: 1/2, amp: 0.2) | note(4, step: 3/2) | note(7, step: 2)", "A | A | @", bars=6)
        score = scored(p)
        path = score.files.find(freeze(score, t, s)["takes"][0]["file"])
        self.assertTrue(audio.is_long(path))
        streamed, usual = levels(score), audio.LONG
        audio.LONG = 1000
        try:
            self.same(streamed, levels(score), 0.03)        # they differ by one sample in when they begin
        finally:
            audio.LONG = usual
        t.gain = 0.0
        try:
            server = audio.Server()
        except audio.AudioError as e:
            self.skipTest(str(e))
        try:
            player = audio.Player(p, score, LIBRARY, server)

            def play(seconds):
                end = time.time() + seconds
                while time.time() < end:
                    player.pump()
                    time.sleep(0.01)

            def streams():
                server.send(audio.message("/g_queryTree", 0, 0))
                return server.wait("/g_queryTree.reply").count(audio.STREAM)
            player.start(0.0)
            play(0.4)
            self.assertEqual(streams(), 1)
            node, _, _, _ = next(iter(player.rendered.values()))
            began = min(c["frame"] for c in server.streams.values())
            self.assertEqual(began, 0)                          # from its very beginning
            self.assertTrue(server.held == {})                  # and none of it held in memory
            entry = p.audio.pop((t.id, s.id))
            play(0.4)
            self.assertEqual(streams(), 0)
            p.audio[(t.id, s.id)] = entry                       # joined part-way
            play(0.8)
            self.assertEqual(streams(), 1)
            self.assertTrue(any(c["frame"] > 40000 for c in server.streams.values()))
            player.stop()
            self.assertEqual(streams(), 0)
            self.assertTrue(all(c["until"] is None and c["frame"] == 0 for c in server.streams.values()))
            p.tempo = 2880                                      # half a second to a playing, each overlapping the last
            p.audio[(t.id, s.id)] = dict(entry, plays=[0, 0])
            player.start(0.0, (0.0, 48.0))
            play(2.6)
            self.assertGreaterEqual(streams(), 2)
            self.assertLess(len(server.streams), 40)
            player.stop()
            server.drain()
            self.assertEqual(server.failures, [])
        finally:
            server.close()


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Window(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from tesserae import ui
        self.app = QApplication.instance() or QApplication([])
        self.ui, self.w = ui, ui.Main(str(ROOT / "examples" / "01-start.tesserae"), sound=False)
        self.w.resize(1400, 900)
        self.w.show()
        self.app.processEvents()
        p = self.w.project
        self.t, self.s = p.tracks[2], p.sections[0]
        self.w.select(("cell", self.t.id, self.s.id))

    def tearDown(self):
        self.w.tick.stop()
        self.w.watch.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()

    def settle(self):
        end = time.time() + 20
        while self.w.rendering and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()

    def test_there_and_back(self):
        w, key = self.w, (self.t.id, self.s.id)
        self.assertFalse(w.audio_box.isVisible())
        w.render_cell()
        self.assertEqual(w.audio_words(self.t, self.s)[0], "rendering…")
        self.assertTrue(w.audio_box.isVisible() and not w.audio_back.isVisible())
        self.settle()
        self.assertIn(key, w.project.audio)
        self.assertTrue(w.audio_back.isVisible())
        self.assertIn("playing as audio", w.describe().lower())
        for look in ("over", "notes", "caption", "board"):
            w.set_cell_text(look)
            w.grab()
        code = w.editor.toPlainText()
        w.editor.setPlainText(code.replace("note(0", "note(2"))
        w.refresh()
        self.assertEqual(w.score.audio_state(self.t, self.s), "old")
        self.assertIn("changed since", w.audio_label.text())
        w.render_cell()
        self.settle()
        self.assertEqual(w.score.audio_state(self.t, self.s), "audio")
        w.undo()                                    # each is one step
        self.assertEqual(w.score.audio_state(self.t, self.s), "old")
        w.back_to_code()
        self.assertNotIn(key, w.project.audio)
        self.assertFalse(w.audio_box.isVisible())
        w.undo()
        self.assertIn(key, w.project.audio)
        w.set_cell_code(self.t, self.s, "")         # cleared: nothing is left to play
        self.assertNotIn(key, w.project.audio)
        w.render_cell()
        self.assertIn("nothing plays here", w.said)

    def test_a_rendering_that_is_no_longer_wanted(self):
        w = self.w
        w.render_cell()
        w.back_to_code()                            # changed their mind before it was done
        self.assertEqual(w.rendering, {})
        w.render_cell()
        w.adopt(Project.blank(), None)              # or opened something else
        w.workers.submit(lambda: None).result(20)
        time.sleep(0.5)
        self.app.processEvents()
        self.assertEqual(w.project.audio, {})

    def test_many_at_once(self):
        w, p = self.w, self.w.project
        second = p.sections[1]
        w.render_track()
        self.assertEqual(len(w.rendering), 2)
        self.settle()
        self.assertEqual(sorted(p.audio), [(self.t.id, self.s.id), (self.t.id, second.id)])
        self.assertIn("2 cells", w.said)
        w.undo()                                    # one step for them all
        self.assertEqual(p.audio, {})
        w.redo()
        self.t, kick = p.tracks[2], p.tracks[0]
        self.s, second = p.sections
        p.set_cell(p.tracks[1], self.s, "replay(\\x)")
        p.set_cell(p.tracks[3], self.s, "")
        kept = p.audio[(self.t.id, self.s.id)]
        w.render_section(self.s)
        self.assertNotIn((self.t.id, self.s.id), w.rendering)       # already right
        self.settle()
        self.assertIs(p.audio[(self.t.id, self.s.id)], kept)
        self.assertEqual({t for t, s in p.audio if s == self.s.id}, {p.tracks[i].id for i in (0, 2, 4)})
        self.assertIn("hat, First (it replays", w.said)             # said why, and the empty one is not remarked on
        self.assertNotIn("keys", w.said)
        self.assertEqual(w.out_of_date(), [])
        w.render_old()
        self.assertIn("No audio is out of date", w.said)
        p.tempo = 140
        w.changed()
        self.assertEqual(len(w.out_of_date()), 4)
        w.render_old()
        w.back_to_code(kick, self.s)                # called off for one of them
        self.settle()
        self.assertEqual((len(p.audio), w.out_of_date(), w.batches), (3, [], {}))
        self.assertTrue(w.has_audio(track=self.t) and not w.has_audio(track=kick))
        w.section_to_code(self.s)
        self.assertEqual(sorted(p.audio), [(self.t.id, second.id)])
        w.track_to_code(self.t)
        self.assertEqual(p.audio, {})
        w.undo()
        self.assertEqual(len(w.project.audio), 1)

    def test_undo_after_save_as(self):
        w = self.w
        w.render_cell()
        self.settle()
        folder = Path(tempfile.mkdtemp())
        w.path = str(folder / "a.tesserae")
        w.save()
        w.open(folder / "a.tesserae", ask=False)
        for f in w.files.work.iterdir():        # as if it had been opened another day
            f.unlink()
        w.cells_to_code([(t, s) for t in w.project.tracks for s in w.project.sections], "All")
        self.assertEqual(w.project.audio, {})
        w.path = str(folder / "b.tesserae")
        w.save()
        w.undo()
        self.assertTrue(w.project.audio)
        self.assertEqual(w.out_of_date(), [])           # its file is still to be found
        w.save()
        self.assertEqual(len(list((folder / "b.audio").iterdir())), len(w.project.audio_files()))
        self.assertTrue((folder / "a.audio").is_dir())

    def test_effects_and_names(self):
        w, p = self.w, self.w.project
        w.render_cell(wet=True)
        self.assertIn("no effects of its own", w.said)
        self.t.code += "\nfx(\\drive, gain: 3)"
        w.changed()
        w.render_cell(wet=True)
        self.settle()
        self.assertEqual(w.audio_words(self.t, self.s)[0], "audio + fx")
        self.assertIn("effects included", w.audio_label.text())
        p.tempo = 90
        w.changed()
        w.render_cell()                             # again keeps to how it was
        self.settle()
        self.assertTrue(p.audio[(self.t.id, self.s.id)]["wet"])
        self.assertTrue(w.audio_name.isVisible())
        w.name_audio(name="two words")
        self.assertEqual(p.sounds, {})
        p.set_cell(p.tracks[0], self.s, "record(\\taken) | note(0)")
        w.name_audio(name="taken")
        self.assertIn("already records", w.said)
        w.name_audio(name="\\low")
        self.assertIn("low", p.sounds)
        p.set_cell(p.tracks[1], self.s, "replay(\\low, slices: 4, order: [3, 2, 1, 0])")
        w.changed()
        self.assertTrue(w.sound_used("low"))
        w.fill_sounds_menu()
        self.assertEqual([a.text() for a in w.sounds_menu.actions()], ["low"])
        w.back_to_code()                            # the name keeps its sound
        self.assertIn("low", w.score.sounds())
        w.render_cell(p.tracks[1], self.s)
        self.settle()
        self.assertEqual(w.score.audio_state(p.tracks[1], self.s), "audio")
        path = Path(tempfile.mkdtemp()) / "x.tesserae"
        w.path = str(path)
        w.save()
        w.open(path, ask=False)
        self.assertIn("low", w.score.sounds())
        w.remove_sound("low")
        self.assertEqual(w.project.sounds, {})
        w.undo()
        self.assertIn("low", w.project.sounds)

    def test_saving_and_opening(self):
        w, tmp = self.w, Path(tempfile.mkdtemp())
        w.render_cell()
        self.settle()
        for name in ("one", "two"):                 # and saved under another name, both have their audio
            w.path = str(tmp / f"{name}.tesserae")
            w.save()
        self.assertEqual(len(list(tmp.glob("*.audio/*.wav"))), 2)
        w.open(tmp / "one.tesserae", ask=False)
        t, s = w.project.tracks[2], w.project.sections[0]
        self.assertEqual(w.score.audio_state(t, s), "audio")
        w.back_to_code(t, s)
        w.save()
        self.assertEqual([f.parent.name for f in tmp.glob("*.audio/*.wav")], ["two.audio"])
        w.undo()
        self.assertEqual(w.score.audio_state(t, s), "audio")
        w.save()
        self.assertEqual(len(list(tmp.glob("*.audio/*.wav"))), 2)


if __name__ == "__main__":
    unittest.main()
