"""Drives the window offscreen: the cell grid and the text must stay one thing."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("TESSERAE_SETTINGS", os.path.join(__import__("tempfile").mkdtemp(), "tesserae.ini"))   # not the real ones
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from tesserae.ui import Main
    QT = True
except ImportError:
    QT = False


@unittest.skipUnless(QT, "PySide6 is not installed")
class CellGrid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Main(sound=False)
        self.w.show()
        self.c = self.w.cells
        self.t, self.s = self.w.project.tracks[0], self.w.project.sections[0]

    def tearDown(self):
        self.w.tick.stop()
        self.w.saved = self.w.project.to_json()     # nothing to ask about on the way out
        self.w.close()
        self.w.deleteLater()               # or closed windows pile up and slow every restyle
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def code(self):
        return self.w.project.cell(self.t, self.s)

    def enter(self, at, text, key=Qt.Key_Return):
        self.c.cur = at
        self.c.begin()
        self.c.entry.setText(text)
        QTest.keyClick(self.c.entry, key)

    def test_typing_builds_the_text(self):
        self.c.setFocus()
        QTest.keyClicks(self.c, "n")
        QTest.keyClicks(self.c.entry, "ote(0, step: 1)")
        QTest.keyClick(self.c.entry, Qt.Key_Tab)
        self.assertEqual((self.code(), self.c.cur), ("note(0, step: 1)", (1, 0)))
        self.enter((1, 0), "v")
        self.enter((1, 1), "note(4, step: 1)")
        self.enter((0, 1), "U")
        self.assertEqual(self.code(), "note(0, step: 1) | v\nU                | note(4, step: 1)")
        self.assertEqual(self.w.editor.toPlainText(), self.code())
        self.w.refresh()
        self.assertEqual(self.w.status.text(), "16 notes")
        self.enter((0, 0), "nothing", Qt.Key_Escape)
        self.assertTrue(self.code().startswith("note(0"))

    def test_each_grid_edit_is_one_undo_step(self):
        self.enter((0, 0), "note(1)")
        self.enter((1, 0), "note(2)")
        self.w.undo()
        self.assertEqual(self.code(), "note(1)")
        self.w.undo()
        self.assertEqual(self.code(), "")
        self.w.redo()
        self.assertEqual((self.code(), self.c.rows), ("note(1)", [["note(1)"]]))

    def test_text_edits_show_in_the_grid(self):
        self.w.editor.setPlainText("// tune\ndef k = 2\nnote(k) | @\n. | note(nope)")
        self.assertEqual(self.c.rows, [["note(k)", "@"], ["", "note(nope)"]])
        self.c.put(1, 1, "rest(1)")
        self.assertEqual(self.code(), "// tune\ndef k = 2\nnote(k) | @\n.       | rest(1)")

    def test_mistakes_are_marked_in_their_cell(self):
        self.w.editor.setPlainText("rest(1) | v\n. | note(nope)")
        self.w.refresh()
        self.assertEqual(self.c.bad, (1, 1))
        self.c.put(1, 1, "note(1)")
        self.w.refresh()
        self.assertIsNone(self.c.bad)

    def test_rows_columns_and_playhead_starts(self):
        self.w.editor.setPlainText("note(1) | v\nU | note(2)")
        self.c.start_head(1, 1, "<")
        self.assertEqual(self.c.heads, [(0, 0, ">"), (1, 1, "<")])
        self.c.reshape("column", 1, 0)
        self.assertEqual((self.c.rows[0], self.c.heads[1]), (["note(1)", "", "v"], (2, 1, "<")))
        self.c.reshape("no row", 0, 0)
        self.assertEqual((self.c.rows, self.c.heads), ([["U", "", "note(2)"]], [(2, 0, "<")]))
        self.c.start_head(0, 0, ">")
        self.c.start_head(2, 0, None)
        self.assertNotIn("head", self.code())

    def test_playing_cells_light_up(self):
        self.w.editor.setPlainText("note(1, step: 1) | if(beat == 1, { fork(\\down) }) | note(2, step: 1)\n. | > | note(3, step: 1)")
        self.w.refresh()
        self.w.show_playheads(0.5)
        self.assertEqual(self.c.lit, {(0, 0): 0})
        self.w.show_playheads(1.5)
        self.assertEqual(self.c.lit, {(2, 0): 0, (2, 1): 1})
        self.w.show_playheads(None)
        self.assertEqual(self.c.lit, {})

    def test_grid_only_for_cells_and_can_be_hidden(self):
        self.assertTrue(self.w.cell_scroll.isVisible())
        self.w.select(("setup",))
        self.assertFalse(self.w.cell_scroll.isVisible())
        self.w.select(("cell", self.t.id, self.s.id))
        self.w.show_cells.trigger()
        self.assertFalse(self.w.cell_scroll.isVisible())

    def test_clicking_away_keeps_what_was_typed_and_the_new_focus(self):
        self.w.activateWindow()
        QTest.qWaitForWindowActive(self.w)
        self.c.cur = (0, 0)
        self.c.begin()
        self.c.entry.setText("note(5)")
        self.assertTrue(self.c.entry.hasFocus())
        self.w.editor.setFocus()
        self.app.processEvents()
        self.assertEqual(self.code(), "note(5)")
        self.assertFalse(self.c.hasFocus())


if __name__ == "__main__":
    unittest.main()
