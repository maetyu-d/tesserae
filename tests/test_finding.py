"""Find and replace: every place a song keeps code, one undo step, and going from match to match."""

import os
import unittest

from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tesserae import finding  # noqa: E402
from tesserae.finding import Query  # noqa: E402
from tesserae.model import Project  # noqa: E402

try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


def song():
    """Something in every place there is: two sections, two tracks."""
    p = Project(setup="def root = 0\n", form="Verse | Chorus | @")
    a, b = p.add_section("Verse"), p.add_section("Chorus")
    t, u = p.add_track("boustroTone", "lead"), p.add_track("kick808", "kick")
    a.code, t.code = "set(amp: 0.1)", "set(amp: 0.2, step: 1)"
    p.set_cell(t, a, "note(root, amp: 0.3) | note(root)")
    p.set_cell(t, b, "from(\\kick)")
    p.set_cell(u, b, "note(0)  // Root")
    return p


class Finding(unittest.TestCase):
    def test_every_place_is_looked_in_and_in_order(self):
        p = song()
        a, b, t, u = *p.sections, *p.tracks
        self.assertEqual([place for place, _ in finding.places(p)],
                         [("setup",), ("form",), ("section", a.id), ("track", t.id), ("cell", t.id, a.id), ("cell", t.id, b.id), ("cell", u.id, b.id)])
        for place, code in finding.places(p):           # and each can be written to
            finding.put(p, place, code + " ")
        self.assertTrue(all(code.endswith(" ") for _, code in finding.places(p)))

    def test_case_and_whole_words(self):
        code = "amp ampl \\amp AMP clamp"
        self.assertEqual(len(Query("amp").spans(code)), 5)
        self.assertEqual(len(Query("amp", case=True).spans(code)), 4)
        self.assertEqual(len(Query("amp", words=True).spans(code)), 3)
        self.assertEqual(Query("\\amp", words=True).spans(code), [(9, 13)])
        self.assertEqual(Query("").spans(code), [])

    def test_nothing_typed_has_a_special_meaning(self):
        p = song()
        self.assertEqual(Query("(root").replace(p, "(\\1.*\\g<0>"), (2, 1))
        self.assertEqual(p.cell(p.tracks[0], p.sections[0]), "note(\\1.*\\g<0>, amp: 0.3) | note(\\1.*\\g<0>)")
        self.assertEqual(Query(".").spans("abc"), [])

    def test_replacing_in_one_place_or_all(self):
        p = song()
        self.assertEqual(Query("amp").replace(p, "pan", ("section", p.sections[0].id)), (1, 1))
        self.assertEqual((p.sections[0].code, p.tracks[0].code), ("set(pan: 0.1)", "set(amp: 0.2, step: 1)"))
        self.assertEqual(Query("root").replace(p, "tonic"), (4, 3))
        self.assertEqual(Query("root").replace(p, "tonic"), (0, 0))

    def test_a_cell_left_with_nothing_is_empty(self):
        p = song()
        Query("from(\\kick)").replace(p, "")
        self.assertNotIn((p.tracks[0].id, p.sections[1].id), p.cells)


@unittest.skipUnless(QApplication, "PySide6 is not installed")
class Bar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tesserae import ui
        self.w = ui.Main(None, sound=False)
        self.w.adopt(song(), None)
        self.w.show()
        self.app.processEvents()
        self.f = self.w.finder
        self.w.select(("setup",))

    def tearDown(self):
        self.w.tick.stop()
        self.w.watch.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def look(self, text):
        self.f.open_bar()
        self.f.text.setText(text)

    def chosen(self):
        return self.w.selection[0], self.w.editor.textCursor().selectedText()

    def test_going_round_the_whole_song(self):
        self.look("root")
        self.assertEqual((self.chosen(), self.f.count.text()), (("setup", "root"), "1 of 4, in 3 places"))
        seen = []
        for _ in range(4):
            QTest.keyClick(self.f.text, Qt.Key_Return)
            seen.append((*self.chosen(), self.f.current()))
        self.assertEqual(seen, [("cell", "root", 1), ("cell", "root", 2), ("cell", "Root", 3), ("setup", "root", 0)])
        QTest.keyClick(self.f.text, Qt.Key_Return, Qt.ShiftModifier)
        self.assertEqual((*self.chosen(), self.f.current()), ("cell", "Root", 3))

    def test_typing_does_not_open_other_code(self):
        self.look("kick")
        self.assertEqual((self.w.selection, self.f.count.text()), (("setup",), "1 found"))

    def test_from_a_place_with_no_code(self):
        t, u, a, b = *self.w.project.tracks, *self.w.project.sections
        self.look("note")
        self.w.select(("cell", u.id, a.id))         # empty: between the first track's cells and this one's second
        self.f.go(1)
        self.assertEqual(self.w.selection, ("cell", u.id, b.id))
        self.w.select(("cell", u.id, a.id))
        self.f.go(-1)
        self.assertEqual((self.w.selection, self.f.current()), (("cell", t.id, a.id), 1))

    def test_replacing_one_at_a_time(self):
        self.look("root")
        self.f.new.setText("rootroot")              # which holds what is looked for, and is not found in itself
        before = self.w.project.to_json()
        self.f.replace_one()
        self.assertEqual(self.w.project.setup, "def rootroot = 0\n")
        self.assertEqual((*self.chosen(), self.f.current()), ("cell", "root", 2))
        self.f.replace_one()
        self.f.replace_one()
        self.assertIn("note(rootroot, amp: 0.3) | note(rootroot)", self.w.project.cells.values())
        for _ in range(3):
            self.w.undo()
        self.assertEqual(self.w.project.to_json(), before)

    def test_replace_goes_to_one_before_it_changes_any(self):
        self.look("kick")
        self.f.new.setText("snare")
        before = self.w.project.to_json()
        self.f.replace_one()
        self.assertEqual((self.w.project.to_json(), self.chosen()), (before, ("cell", "kick")))

    def test_replace_all_is_one_step(self):
        self.look("root")
        self.f.new.setText("tonic")
        before, steps = self.w.project.to_json(), len(self.w.undo_stack)
        self.f.replace_all()
        self.assertEqual((len(self.w.undo_stack), self.w.editor.toPlainText()), (steps + 1, "def tonic = 0\n"))
        self.assertEqual(self.f.count.text(), "Not found")
        self.assertIn("Replaced 4, in 3 places", self.w.statusBar().currentMessage())
        self.w.undo()
        self.assertEqual(self.w.project.to_json(), before)
        self.assertEqual(len(self.f.found), 4)

    def test_only_the_code_shown(self):
        self.look("root")
        self.f.where.setCurrentIndex(1)
        self.assertEqual(self.f.count.text(), "1 of 1")
        self.f.new.setText("tonic")
        self.f.replace_all()
        self.assertEqual(self.w.project.setup, "def tonic = 0\n")
        self.assertIn("root", "".join(self.w.project.cells.values()))

    def test_it_follows_what_is_typed_in_the_code(self):
        self.look("zither")
        self.assertEqual((self.f.count.text(), self.f.on.isEnabled()), ("Not found", False))
        self.w.editor.insertPlainText("// zither zither\n")
        self.w.refresh()
        self.assertEqual((len(self.f.found), len(self.w.found_marks)), (2, 2))

    def test_after_an_emoji(self):
        self.w.project.setup = "// 🎹🎹 keys\nroot\n"
        self.w.select(("setup",))
        self.look("root")
        self.assertEqual(self.chosen(), ("setup", "root"))
        self.f.new.setText("tonic")
        self.f.replace_one()
        self.assertEqual(self.w.project.setup, "// 🎹🎹 keys\ntonic\n")

    def test_opening_and_shutting(self):
        self.assertFalse(self.w.find_strip.isVisible())
        self.look("root")
        self.assertTrue(self.w.find_strip.isVisible() and self.w.found_marks)
        QTest.keyClick(self.f.text, Qt.Key_Escape)
        self.assertFalse(self.w.find_strip.isVisible() or self.w.found_marks)
        names = [a.text() for a in self.w.menus["Edit"].actions()]
        self.assertTrue({"Find and Replace…", "Find Next", "Find Previous"} <= set(names))

    def test_the_arrangement_goes_there_too(self):
        p = self.w.project
        for _ in range(12):
            p.add_section(None, 8)
        p.set_cell(p.tracks[1], p.sections[-1], "note(far)")
        self.w.changed(structure=True)
        self.look("far")
        self.f.go(1)
        self.app.processEvents()
        port = self.w.grid.scroll
        self.assertGreater(port.horizontalScrollBar().value(), 0)
        self.assertTrue(port.viewport().rect().contains(self.w.grid.mapTo(port.viewport(), self.w.grid.centre())))


if __name__ == "__main__":
    unittest.main()
