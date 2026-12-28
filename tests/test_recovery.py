"""Work that was not saved is there again after tesserae is killed, and nothing is ever written over or thrown away for it."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("TESSERAE_SETTINGS", os.path.join(tempfile.mkdtemp(), "tesserae.ini"))
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tesserae import audio, recovery  # noqa: E402
from tesserae.model import Project  # noqa: E402

try:
    audio.scsynth_binary()
    SCSYNTH = True
except audio.AudioError:
    SCSYNTH = False
START = str(ROOT / "examples" / "01-start.tesserae")

APP = """
import sys, time
from PySide6.QtWidgets import QApplication
from tesserae import ui
app = QApplication([])
w = ui.Main(sys.argv[1] or None, sound=False)
w.autosave.setInterval(100)
def wait(until):
    end = time.time() + 20
    while not until() and time.time() < end:
        app.processEvents(); time.sleep(0.01)
p = w.project
t, s = p.tracks[-1], p.sections[0]
p.set_cell(t, s, "note(0) | note(4) // unsaved")
w.changed()
if len(sys.argv) > 2:
    w.render_cell(t, s)
    wait(lambda: p.audio)
wait(lambda: w.recovery.kept and w.recovery.kept[0] == w.project.to_json())
print("kept", flush=True)
while True:
    app.processEvents(); time.sleep(0.01)
"""


class Recovery(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        shutil.rmtree(recovery.home(), ignore_errors=True)
        self.dir = Path(tempfile.mkdtemp())
        self.windows = []

    def tearDown(self):
        for w in self.windows:
            for timer in (w.tick, w.watch, w.autosave):
                timer.stop()
            w.saved = w.project.to_json()
            w.close()
            w.deleteLater()

    def window(self, path=None):
        from tesserae import ui
        w = ui.Main(path and str(path), sound=False)
        self.windows.append(w)
        w.autosave.stop()           # the tests say when
        return w

    def killed(self, path="", *more):
        """Run the app, change a cell, and kill it once it has kept that."""
        with subprocess.Popen([sys.executable, "-c", APP, str(path), *more], cwd=ROOT, stdout=subprocess.PIPE, text=True) as app:
            self.assertEqual(app.stdout.readline().strip(), "kept")
            self.assertEqual(recovery.left(), [])           # it is running, so it was not left behind
            app.send_signal(signal.SIGKILL)
        return recovery.left()

    def edit(self, w, code="note(7) // changed"):
        w.project.set_cell(w.project.tracks[0], w.project.sections[0], code)
        w.changed()

    def test_killed_before_saving(self):
        song = self.dir / "song.tesserae"
        Project.load(START).save(song)
        before = song.read_bytes()
        found = self.killed(song)
        self.assertEqual([x.name for x in found], ["song"])
        self.assertIn("today at", found[0].said)
        w = self.window()
        w.asked = lambda *a, **k: False
        w.offer_recovery()                                  # not now: it stays
        self.assertEqual(len(recovery.left()), 1)
        w.asked = lambda *a, **k: True
        w.offer_recovery()
        self.assertIn("// unsaved", w.project.cell(w.project.tracks[-1], w.project.sections[0]))
        self.assertEqual(Path(w.path), song.resolve())
        self.assertNotEqual(w.saved, w.project.to_json())   # so closing asks
        self.assertIn("•", w.windowTitle())
        self.assertEqual(song.read_bytes(), before)         # its file is as it was
        self.assertEqual(recovery.left(), [])
        self.assertTrue(w.recovery.kept)                    # and it is kept again, by this window
        w.save()
        self.assertIn("// unsaved", song.read_text())
        self.assertIsNone(w.recovery.folder)
        self.assertEqual(list(recovery.home().iterdir()), [])

    def test_never_saved_and_lessons(self):
        self.assertEqual(self.killed()[0].name, "Untitled")
        w = self.window()
        w.recover(recovery.left()[0])
        self.assertIsNone(w.path)
        self.assertIn("has not been saved", w.said)
        w.recovery.clear()
        self.assertEqual(self.killed(START)[0].name, "01-start")

    def test_a_newer_file_is_not_written_over(self):
        song = self.dir / "song.tesserae"
        Project.load(START).save(song)
        self.killed(song)
        newer = Project.load(START)
        newer.tempo = 77
        newer.save(song)
        w = self.window()
        w.recover(recovery.left()[0])
        self.assertIsNone(w.path)               # Save will ask where
        self.assertIn("separate copy", w.said)
        self.assertEqual(Project.load(song).tempo, 77)

    @unittest.skipUnless(SCSYNTH, "scsynth is not installed")
    def test_audio_comes_back(self):
        song = self.dir / "song.tesserae"
        Project.load(START).save(song)
        self.killed(song, "render")
        w = self.window()
        w.recover(recovery.left()[0])
        t, s = w.project.tracks[-1], w.project.sections[0]
        self.assertEqual(w.score.audio_state(t, s), "audio")
        w.save()
        self.assertEqual({f.name for f in (self.dir / "song.audio").iterdir()}, w.project.audio_files())

    def test_only_what_is_unsaved_is_kept(self):
        w = self.window(START)
        w.keep()
        self.assertIsNone(w.recovery.folder)
        self.edit(w)
        w.keep()
        folder = w.recovery.folder
        self.assertTrue((folder / "kept.json").is_file())
        written = (folder / "kept.json").stat().st_mtime_ns
        w.keep()                                # nothing new, nothing written
        self.assertEqual((folder / "kept.json").stat().st_mtime_ns, written)
        w.undo_stack and w.undo()
        w.project.__dict__.update(Project.from_json(w.saved).__dict__)
        w.keep()                                # back as it was saved
        self.assertFalse(folder.exists())
        self.edit(w)
        w.keep()
        w.confirm_discard = lambda *a: True
        w.new()                                 # discarded, because it was asked
        self.assertEqual(list(recovery.home().iterdir()), [])
        self.edit(w)
        w.keep()
        w.close()
        self.assertEqual(list(recovery.home().iterdir()), [])

    def test_trouble(self):
        w = self.window(START)
        self.edit(w)
        w.recovery.home = self.dir / "file"
        w.recovery.home.write_text("in the way")
        w.keep()
        self.assertIn("cannot be kept", w.said)
        w.said = ""
        w.keep()
        self.assertEqual(w.said, "")            # said once
        w.recovery.home = recovery.home()
        w.keep()
        shutil.rmtree(w.recovery.folder)        # taken away while it runs
        w.keep()
        self.assertTrue((w.recovery.folder / "kept.json").is_file())
        bad = recovery.home() / "bad"
        bad.mkdir()
        (bad / "kept.json").write_text('{"path": null, "source": null, "when": 1, "saved": "", "project": "{}"}')
        (recovery.home() / "half").mkdir()
        (recovery.home() / "half" / "kept.json").write_text('{"pa')
        found = recovery.left()
        self.assertEqual([x.folder.name for x in found], ["bad"])
        from tesserae import ui
        shown, warning = [], ui.QMessageBox.warning
        ui.QMessageBox.warning = lambda *a: shown.append(a[2])
        w.confirm_discard = lambda *a: True
        try:
            w.recover(found[0])
        finally:
            ui.QMessageBox.warning = warning
            del w.confirm_discard
        self.assertIn("could not be recovered", shown[0])
        self.assertTrue(bad.is_dir())           # still there
        self.assertIn("// changed", w.project.cell(w.project.tracks[0], w.project.sections[0]))
        w.fill_left()
        self.assertEqual(len(w.left_menu.actions()), 1)
        w.asked = lambda *a, **k: True
        w.discard_left(found[0])
        w.fill_left()
        self.assertEqual([a.text() for a in w.left_menu.actions()], ["Nothing to recover"])


if __name__ == "__main__":
    unittest.main()
