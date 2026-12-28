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
        real, stop = audio.write, threading.Event()

        def write(job, path, **k):
            real(job, path, **k)
            stop.set()                          # called off once a track is done
        audio.write = write
        try:
            with self.assertRaises(audio.Stopped):
                self.job(p).write_tracks(self.dir, stop=stop)
        finally:
            audio.write = real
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


if __name__ == "__main__":
    unittest.main()
