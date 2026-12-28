"""Bringing SynthDefs into a project: from compiled files, SuperCollider code, folders and other projects."""

import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("TESSERAE_SETTINGS", os.path.join(tempfile.mkdtemp(), "tesserae.ini"))
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tesserae import audio, importing, instruments, synthdef
from tesserae.model import Project
from tesserae.score import Score

TONE = ROOT / "instruments" / "boustroTone.scsyndef"
DRIVE = ROOT / "effects" / "drive.scsyndef"
CODE = r"""
// SynthDef(\notme, { })
s.boot; "SynthDef(".postln;
(
SynthDef(\mine, { |out=0, freq=440, amp=0.1, gate=1, bright=0.5|
    var c = $); /* ) /* nested ) */ */
    Out.ar(out, Pan2.ar(Saw.ar(freq), 0, amp) * EnvGen.kr(Env.asr, gate, doneAction: 2));
}).add;
SynthDef("squash") { |in=0, out=0, amount=2| ReplaceOut.ar(out, (In.ar(in, 2) * amount).tanh) }.send(s);
)
SynthDef(\broken, { Out.ar(0, SinOsc.ar(~nope.foo)) }).add;
"""


def renamed(path, name):
    """A compiled SynthDef under another name."""
    data = path.read_bytes()
    return data[:10] + bytes([len(name)]) + name.encode() + data[11 + data[10]:]


class Reading(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_finding_synthdefs_in_code(self):
        self.assertEqual([(line, code[:16]) for line, code in importing.expressions(CODE)],
                         [(5, "SynthDef(\\mine, "), (9, 'SynthDef("squash'), (11, "SynthDef(\\broken")])
        self.assertTrue(importing.expressions(CODE)[1][1].endswith("tanh) }"))
        with self.assertRaises(importing.ImportProblem):
            importing.expressions("SynthDef(\\x, { ")

    def test_compiling_code(self):
        try:
            importing.sclang_binary()
        except importing.ImportProblem as e:
            self.skipTest(str(e))
        (self.tmp / "a.scd").write_text(CODE)
        found, wrong = importing.read([self.tmp / "a.scd"])
        self.assertEqual(sorted(found), ["mine", "squash"])
        self.assertIn("bright", synthdef.parse(found["mine"])[1])
        self.assertEqual(len(wrong), 1)
        self.assertIn("line 11", wrong[0][1])

    def test_folders_and_files_that_are_not_synthdefs(self):
        (self.tmp / "deep").mkdir()
        (self.tmp / "deep" / "one.scsyndef").write_bytes(renamed(TONE, "one"))
        (self.tmp / "code.scd").write_text("SynthDef(\\two, { })")          # left alone: there are compiled ones
        found, wrong = importing.read([self.tmp])
        self.assertEqual((list(found), wrong), (["one"], []))
        (self.tmp / "bad.scsyndef").write_bytes(b"nonsense")
        (self.tmp / "x.wav").write_bytes(b"")
        found, wrong = importing.read([self.tmp / "bad.scsyndef", self.tmp / "x.wav", self.tmp / "gone.scsyndef"])
        self.assertEqual((found, len(wrong)), ({}, 3))

    def test_a_project_carries_them(self):
        p = Project.blank()
        self.assertNotIn("synths", p.to_json())             # a project with none is written as it always was
        p.synths = {n: base64.b64encode(renamed(f, n)).decode() for n, f in (("mine", TONE), ("squash", DRIVE))}
        p.tracks[0].instrument = "mine"
        p.tracks[0].code = "fx(\\squash, gain: 9)"
        p.set_cell(p.tracks[0], p.sections[0], "note(0)")
        p.save(self.tmp / "song.tesserae")
        q = Project.load(self.tmp / "song.tesserae")
        library, effects = instruments.for_project(q)
        self.assertEqual((library["mine"].group, "mine" in effects, "squash" in effects, "squash" in library),
                         (instruments.OWN, False, True, False))
        self.assertNotIn("squash", instruments.effects())   # only this project's
        score = Score(q, library, effects)
        self.assertIsNone(score.result(q.tracks[0], q.sections[0]).error)
        self.assertEqual([n for _, n, _ in score.effect_uses()], ["squash"])
        try:
            self.assertGreater(audio.render(q, score, library, self.tmp / "x.wav"), 1)
        except audio.AudioError as e:
            self.skipTest(str(e))
        import wave
        with wave.open(str(self.tmp / "x.wav")) as w:
            self.assertTrue(any(w.readframes(48000)))
        found, wrong = importing.read([self.tmp / "song.tesserae"])        # and another project can take them
        self.assertEqual((sorted(found), wrong), (["mine", "squash"], []))
        q.synths["mine"] = "bm90IG9uZQ=="                   # damaged: not there, and nothing falls over
        self.assertNotIn("mine", instruments.for_project(q)[0])


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tesserae import ui
        self.ui, self.warned = ui, []
        self.tmp = Path(tempfile.mkdtemp())
        self.box = ui.QMessageBox.warning
        ui.QMessageBox.warning = lambda *a: self.warned.append(a[2])
        self.w = ui.Main(None, sound=False)
        self.w.resize(1200, 800)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.ui.QMessageBox.warning = self.box
        self.w.tick.stop()
        self.w.watch.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()

    def file(self, name, source=TONE):
        path = self.tmp / f"{name}.scsyndef"
        path.write_bytes(renamed(source, name))
        return path

    def test_importing_replacing_undoing_and_removing(self):
        w = self.w
        self.assertEqual(w.bring_in([self.file("mine"), self.file("squash", DRIVE)]), ["mine", "squash"])
        self.assertIn("mine", w.library)
        self.assertIs(w.score.library, w.library)
        self.assertIn("squash", w.score.effects)
        self.assertEqual(self.warned, [])
        first = w.library["mine"].path
        (self.tmp / "mine.scsyndef").write_bytes(renamed(ROOT / "instruments" / "sh101" / sorted(
            p.name for p in (ROOT / "instruments" / "sh101").glob("*.scsyndef"))[0], "mine"))
        w.bring_in([self.tmp / "mine.scsyndef"])
        self.assertNotEqual(w.library["mine"].path, first)      # a new file, so scsynth loads it again
        w.undo()
        self.assertEqual(w.library["mine"].path, first)
        w.bring_in([self.file("lead")], lambda n: w.set_instrument(w.project.tracks[0], n))
        self.assertEqual(w.project.tracks[0].instrument, "lead")
        self.assertTrue(w.synth_used("lead"))
        self.assertFalse(w.synth_used("mine"))
        w.remove_synth("mine")
        self.assertNotIn("mine", w.library)
        w.fill_own_menu()
        self.assertEqual([a.text() for a in w.own_menu.actions()], ["lead", "squash"])
        w.adopt(Project.blank(), None)                          # another project does not have them
        self.assertNotIn("lead", w.library)
        self.assertNotIn("squash", w.score.effects)

    def test_dropping_files(self):
        from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
        from PySide6.QtGui import QDropEvent
        w = self.w
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(self.file("dropped")))])
        self.assertFalse(w.editor.canInsertFromMimeData(data))  # it is not typed into the code
        def drop(widget, at):
            e = QDropEvent(QPointF(widget.mapTo(w, at)), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
            w.dropEvent(e)
            self.app.processEvents()
        drop(w.editor, QPoint(50, 20))
        self.assertIn("dropped", w.project.synths)
        self.assertEqual(w.project.tracks[0].instrument, "boustroTone")
        drop(w.grid.scroll.viewport(), QPoint(60, int((self.ui.HEADER_H + 30) * self.ui.Z)))     # on the first track
        self.assertEqual(w.project.tracks[0].instrument, "dropped")
        (self.tmp / "bad.scsyndef").write_bytes(b"no")
        w.bring_in([self.tmp / "bad.scsyndef"])
        self.assertIn("bad.scsyndef", self.warned[-1])


if __name__ == "__main__":
    unittest.main()
