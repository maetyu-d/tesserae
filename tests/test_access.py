"""The accessibility choices: size, theme, colours, keys, announcements and what is remembered."""
import gc
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("TESSERAE_SETTINGS", os.path.join(tempfile.mkdtemp(), "tesserae.ini"))   # not the real ones
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from PySide6.QtCore import QEvent, QSettings, Qt, QPoint
    from PySide6.QtGui import QAccessible, QAccessibleActionInterface, QColor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from tesserae import ui
    from tesserae.ui import Access, Main
    QT = True
except ImportError:
    QT = False

EXAMPLE = str(Path(__file__).resolve().parent / "fixtures" / "first-light.tesserae")     # the song as it was before the examples became a course


def luminance(colour):
    parts = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
             for c in (QColor(colour).redF(), QColor(colour).greenF(), QColor(colour).blueF())]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@unittest.skipUnless(QT, "PySide6 is not installed")
class Accessibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Main(EXAMPLE, sound=False)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.reset_access()
        self.w.tick.stop()
        self.w.watch.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        gc.collect()                       # let go of any accessibility interfaces before their widgets are deleted
        self.w.deleteLater()               # or closed windows pile up and slow every restyle
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def test_size_scales_everything_and_clicks_still_land(self):
        w = self.w
        before, code, strip = w.grid.minimumSize(), w.editor.font().pointSizeF(), w.ribbon.height()
        w.set_access("scale", 1.5)
        self.app.processEvents()
        self.assertAlmostEqual(w.grid.minimumSize().width() / before.width(), 1.5, delta=0.02)
        self.assertAlmostEqual(w.editor.font().pointSizeF() / code, 1.5, delta=0.02)
        self.assertAlmostEqual(w.ribbon.height() / strip, 1.5, delta=0.05)
        self.assertAlmostEqual(w.track_name.font().pointSizeF(), ui.BASE_FONT.pointSizeF() * 1.5, delta=0.1)
        track, section = w.project.tracks[1], w.project.sections[1]
        x = [left + width / 2 for s, left, width in w.grid.section_spans() if s is section][0]
        y = ui.HEADER_H + 1 * ui.ROW_H + ui.ROW_H / 2
        QTest.mouseClick(w.grid, Qt.LeftButton, Qt.NoModifier, QPoint(int(x * 1.5), int(y * 1.5)))
        self.assertEqual(w.selection, ("cell", track.id, section.id))
        w.select(("cell", w.project.tracks[0].id, w.project.sections[0].id))      # the cell grid, scaled too
        self.app.processEvents()
        r = w.cells.rect(1, 1)
        QTest.mouseClick(w.cells, Qt.LeftButton, Qt.NoModifier, (r.center() * 1.5).toPoint())
        self.assertEqual(w.cells.cur, (1, 1))

    def test_larger_and_smaller_step_and_stop_at_the_ends(self):
        w = self.w
        w.step_scale(1)
        self.assertEqual(w.acc["scale"], ui.SCALES[1])
        for _ in range(10):
            w.step_scale(1)
        self.assertEqual(w.acc["scale"], ui.SCALES[-1])
        for _ in range(10):
            w.step_scale(-1)
        self.assertEqual(w.acc["scale"], 1.0)

    def test_high_contrast_meets_the_strictest_ratio(self):
        w = self.w
        w.set_access("theme", "contrast")
        self.assertEqual(ui.TEXT, "#ffffff")
        for name in ("TEXT", "DIM", "ACCENT", "BAD", "FAINT"):
            self.assertGreaterEqual(contrast(getattr(ui, name), ui.BG), 7.0, name)       # WCAG AAA for text
        for name, colour in ui.SYNTAX.items():
            self.assertGreaterEqual(contrast(colour, "#0e0f13"), 7.0, name)              # code on a cell's dark panel
        self.assertEqual(ui.coloured("note(0)")[0][1], ui.SYNTAX["call"])                # and the painted code follows
        w.set_access("theme", "standard")
        self.assertEqual(ui.TEXT, "#f0f0f3")
        for name in ("TEXT", "DIM"):
            self.assertGreaterEqual(contrast(getattr(ui, name), ui.PANEL), 7.0, name)

    def test_colour_blind_palette_is_used_and_undone(self):
        w = self.w
        vivid = list(ui.TRACK_COLOURS)
        w.set_access("palette", "safe")
        self.assertEqual(ui.TRACK_COLOURS[0].lower(), "#e69f00")
        self.assertEqual(len(set(c.lower() for c in ui.TRACK_COLOURS)), 8)
        w.set_access("palette", "vivid")
        self.assertEqual(ui.TRACK_COLOURS, vivid)

    def test_the_arrangement_works_from_the_keyboard(self):
        w, p = self.w, self.w.project
        w.select(("cell", p.tracks[0].id, p.sections[0].id))
        w.grid.setFocus()
        QTest.keyClick(w.grid, Qt.Key_Right)
        QTest.keyClick(w.grid, Qt.Key_Down)
        self.assertEqual(w.selection, ("cell", p.tracks[1].id, p.sections[1].id))
        self.assertIn(p.tracks[1].name, w.said)
        self.assertIn(p.sections[1].name, w.said)
        QTest.keyClick(w.grid, Qt.Key_M)
        self.assertTrue(p.tracks[1].mute)
        self.assertIn("muted", w.said)
        QTest.keyClick(w.grid, Qt.Key_S)
        self.assertTrue(p.tracks[1].solo)
        QTest.keyClick(w.grid, Qt.Key_Up)
        QTest.keyClick(w.grid, Qt.Key_Up)
        self.assertEqual(w.selection, ("section", p.sections[1].id))       # the header row
        QTest.keyClick(w.grid, Qt.Key_Left)
        QTest.keyClick(w.grid, Qt.Key_Left)
        self.assertEqual(w.selection, ("setup",))                         # the corner
        QTest.keyClick(w.grid, Qt.Key_Down)
        self.assertEqual(w.selection, ("track", p.tracks[0].id))           # the header column
        QTest.keyClick(w.grid, Qt.Key_F)
        self.assertEqual(w.selection, ("form",))

    def test_go_menu_reaches_every_kind_of_code_and_back(self):
        w, p = self.w, self.w.project
        cell = ("cell", p.tracks[2].id, p.sections[1].id)
        w.select(cell)
        w.go("track")
        self.assertEqual(w.selection, ("track", p.tracks[2].id))
        w.go("setup")
        w.go("form")
        self.assertEqual(w.selection, ("form",))
        w.go("cell")
        self.assertEqual(w.selection, cell)                                 # back where it was
        w.go("section")
        self.assertEqual(w.selection, ("section", p.sections[1].id))

    def test_panes_cycle_and_say_where_they_are(self):
        w = self.w
        w.activateWindow()
        QTest.qWaitForWindowActive(w)
        w.grid.setFocus()
        w.pane(1)
        self.assertTrue(w.editor.hasFocus())
        self.assertTrue(w.said.startswith("Code"))
        w.pane(1)
        self.assertTrue(w.cells.hasFocus())
        self.assertTrue(w.said.startswith("Cell grid"))
        w.pane(1)
        self.assertTrue(w.grid.hasFocus())
        w.pane(-1)
        self.assertTrue(w.cells.hasFocus())

    def test_mistakes_and_fixes_are_announced_once(self):
        w, p = self.w, self.w.project
        w.select(("cell", p.tracks[0].id, p.sections[0].id))
        good = w.editor.toPlainText()
        w.editor.setPlainText("nonsense(")
        QTest.qWait(400)                              # the code is read a moment after typing stops
        self.assertTrue(w.said.startswith("Mistake."), w.said)
        w.said = ""
        w.refresh()                                   # nothing new: nothing said again
        self.assertEqual(w.said, "")
        w.editor.setPlainText(good)
        QTest.qWait(400)
        self.assertTrue(w.said.startswith("Fixed."), w.said)

    def test_cell_grid_describes_cells_in_words(self):
        w, p = self.w, self.w.project
        w.select(("cell", p.tracks[0].id, p.sections[0].id))
        c = w.cells
        c.cur = (0, 0)
        self.assertIn("turn right", c.describe())
        self.assertIn("playhead starts here", c.describe())
        c.setFocus()
        QTest.keyClick(c, Qt.Key_Right)
        self.assertIn("Column 1, row 0: note(root)", w.said)

    def test_every_pane_and_control_has_a_name(self):
        w = self.w
        for widget in (w.grid, w.cells, w.ribbon, w.editor, w.play_button, w.tempo, w.gain, w.bars, w.track_name):
            self.assertTrue(widget.accessibleName(), widget)
        self.assertIn("Arrow keys", w.grid.accessibleDescription())
        self.assertIn("Cell: track", w.describe())

    def test_reduced_motion_redraws_once_a_beat(self):
        w = self.w
        seen = []
        w.show_playheads = lambda beat: seen.append(beat)

        class Stub:
            playing, position = True, 0.0

            def pump(self):
                pass

            def stop(self):
                self.playing = False

        class Quiet:
            failures = []
            peak = ask_levels = drain = staticmethod(lambda *a: None)

            class mix:
                missed, meters = set(), {}
        server = w.server
        w.player, w.server = Stub(), Quiet()
        w.set_access("motion", True)
        for beat in (0.1, 0.4, 0.9, 1.2, 1.7, 2.0):
            w.player.position = beat
            w.pump()
        self.assertEqual(seen, [0.1, 1.2, 2.0])
        del seen[:]
        w.set_access("motion", False)
        for beat in (2.1, 2.4, 2.9):
            w.player.position = beat
            w.pump()
        self.assertEqual(len(seen), 3)
        w.player, w.server = None, server

    def test_choices_are_remembered_and_can_be_restored(self):
        w = self.w
        w.set_access("scale", 1.3)
        w.set_access("theme", "contrast")
        w.set_access("palette", "safe")
        w.set_access("focus", True)
        w.settings.sync()
        other = Main(sound=False)
        try:
            self.assertEqual((other.acc["scale"], other.acc["theme"], other.acc["palette"], other.acc["focus"]),
                             (1.3, "contrast", "safe", True))
        finally:
            other.tick.stop()
            other.watch.stop()
            other.close()
            other.deleteLater()
        w.reset_access()
        self.assertEqual((w.acc["scale"], w.acc["theme"], w.acc["palette"], w.acc["focus"]), (1.0, "standard", "vivid", False))
        self.assertEqual(ui.Z, 1.0)

    def test_the_panel_changes_things_as_they_are_chosen(self):
        w = self.w
        panel = Access(w)
        panel.theme.setCurrentIndex(1)
        self.assertEqual(w.acc["theme"], "contrast")
        panel.scale.setCurrentIndex(3)
        self.assertEqual(ui.Z, 1.5)
        panel.restore()
        self.assertEqual((ui.Z, w.acc["theme"]), (1.0, "standard"))

    def test_large_text_never_makes_the_window_wider(self):
        w, p = self.w, self.w.project
        w.resize(1100, 700)
        w.set_access("scale", 2.0)
        for sel in (("cell", p.tracks[0].id, p.sections[0].id), ("form",), ("setup",), ("track", p.tracks[0].id)):
            w.select(sel)
            QTest.qWait(60)
            self.assertEqual(w.width(), 1100, sel)
            self.assertLessEqual(w.minimumSizeHint().width(), 1100, sel)
        w.select(("cell", p.tracks[0].id, p.sections[0].id))
        QTest.qWait(60)
        self.assertGreater(w.strip.horizontalScrollBar().maximum(), 0)        # the controls scroll instead
        self.assertTrue(w.gain.isVisibleTo(w))
        w.select(("setup",))
        self.assertGreater(w.strip.height(), 20)                              # and the strip is as tall as what it holds
        self.assertEqual(w.editor.viewport().font().family(), w.editor.font().family())
        self.assertAlmostEqual(w.editor.viewport().font().pointSizeF(), w.editor.font().pointSizeF())

    def test_removing_what_is_selected_moves_to_its_neighbour(self):
        w, p = self.w, self.w.project
        a, b, last = p.tracks[0], p.tracks[1], p.tracks[-1]
        s0, s1, s_last = p.sections[0], p.sections[1], p.sections[-1]
        w.select(("cell", a.id, s0.id))
        w.remove_track(a)
        self.assertEqual(w.selection, ("cell", b.id, s0.id))
        w.select(("track", last.id))
        w.remove_track(last)
        self.assertEqual(w.selection, ("track", p.tracks[-1].id))
        w.select(("cell", b.id, s_last.id))
        w.remove_section(s_last)
        self.assertEqual(w.selection, ("cell", b.id, p.sections[-1].id))
        w.select(("section", s0.id))
        w.remove_section(s0)
        self.assertEqual(w.selection, ("section", s1.id))
        w.select(("cell", b.id, s1.id))
        w.remove_track(p.tracks[-1])                                           # not the selected one: nothing moves
        self.assertEqual(w.selection, ("cell", b.id, s1.id))
        for t in list(p.tracks):
            w.remove_track(t)
        self.assertEqual(w.selection, ("setup",))                              # none left
        self.assertEqual(p.tracks, [])
        w.grid.setFocus()
        for key in (Qt.Key_Down, Qt.Key_Right, Qt.Key_M, Qt.Key_Left, Qt.Key_Up):
            QTest.keyClick(w.grid, key)                                         # and the keys still behave
        w.undo()
        self.assertEqual(len(w.project.tracks), 1)

    def test_focus_outline_follows_the_keyboard(self):
        w = self.w
        w.activateWindow()
        QTest.qWaitForWindowActive(w)
        w.set_access("focus", True)
        w.editor.setFocus()
        w.ring.follow(QApplication.focusWidget())
        self.assertTrue(w.ring.isVisible())
        self.assertTrue(w.ring.geometry().contains(w.editor.mapTo(w, QPoint(5, 5))))
        w.set_access("focus", False)
        QTest.qWait(200)
        self.assertFalse(w.ring.isVisible())


def tree(widget):
    """Everything a screen reader finds under a widget: (depth, role, name, description, interface)."""
    found = []

    def walk(iface, depth):
        for i in range(iface.childCount()):
            kid = iface.child(i)
            if kid and kid.isValid() and not kid.state().invisible:
                found.append((depth, kid.role(), kid.text(QAccessible.Name), kid.text(QAccessible.Description), kid))
                walk(kid, depth + 1)
    walk(QAccessible.queryAccessibleInterface(widget), 0)
    return found


def press(iface):
    """What a screen reader's "press" does. Qt presses a button a moment later, as if it had been clicked."""
    iface.actionInterface().doAction(QAccessibleActionInterface.pressAction())
    QTest.qWait(200)


@unittest.skipUnless(QT, "PySide6 is not installed")
class Explorable(unittest.TestCase):
    """The drawn panes, as a screen reader meets them: real elements, where the drawing is."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Main(EXAMPLE, sound=False)
        self.w.set_access("reader", True)
        self.w.resize(1280, 800)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.reset_access()
        self.w.tick.stop()
        self.w.watch.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        gc.collect()                       # let go of any accessibility interfaces before their widgets are deleted
        self.w.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def named(self, widget, start):
        """Elements whose name starts so, selected or not (unless asked for as selected)."""
        return [n for n in tree(widget) if n[2].startswith(start) or n[2].startswith("Selected. " + start)]

    def test_all_of_it_is_off_until_asked_for(self):
        w = self.w
        w.reset_access()
        self.app.processEvents()
        self.assertEqual([w.acc[k] for k in ("reader", "speak", "beep")], [False] * 3)
        panes = (w.grid, w.cells, w.ribbon)
        for pane in panes:
            self.assertEqual([k for k in pane.children() if isinstance(k, (ui.Handle, ui.Tick, ui.Group))], [])
        w.statusBar().clearMessage()
        w.select(("track", w.project.tracks[1].id))
        self.assertEqual(w.statusBar().currentMessage(), "")                    # nothing said, nothing shown
        for pane in panes:
            self.assertEqual(len(pane.handles.made), 0)
        w.reader_action.trigger()                                               # the menu turns it on, and off again
        self.assertTrue(w.acc["reader"] and w.reader_action.isChecked())
        self.assertTrue(all(tree(pane) for pane in (w.grid, w.ribbon)))
        w.select(("track", w.project.tracks[2].id))
        self.assertIn("Track kick", w.statusBar().currentMessage())
        w.reader_action.trigger()
        self.assertFalse(w.acc["reader"] or w.reader_action.isChecked())
        self.assertEqual([k for k in w.grid.children() if isinstance(k, (ui.Handle, ui.Tick, ui.Group))], [])

    def test_choices_from_the_earlier_name_carry_over_once(self):
        folder = tempfile.mkdtemp()
        old, new = (QSettings(os.path.join(folder, n), QSettings.IniFormat) for n in ("old.ini", "new.ini"))
        old.setValue("access/scale", 1.5)
        old.setValue("cells", "notes")
        new.setValue("cells", "over")
        ui.carry_over(old, new)
        self.assertEqual(new.value("access/scale", 1.0, type=float), 1.5)
        self.assertEqual(new.value("cells"), "over")                            # a newer choice is kept
        new.remove("access/scale")
        ui.carry_over(old, new)
        self.assertFalse(new.contains("access/scale"))                          # and it is not brought back

    def test_a_new_window_starts_with_it_off(self):
        self.w.reset_access()
        self.w.settings.remove("access")                                        # as on a first run
        other = Main(sound=False)
        try:
            self.assertEqual([other.acc[k] for k in ("reader", "speak", "beep")], [False] * 3)
            self.assertFalse(other.reader_action.isChecked() or ui.Handles.on)
        finally:
            other.saved = other.project.to_json()
            other.close()
            other.deleteLater()

    def test_arrangement_is_rows_of_named_cells(self):
        w, p = self.w, self.w.project
        nodes = tree(w.grid)
        groups = [n for n in nodes if n[0] == 0 and n[1] == QAccessible.Grouping]
        self.assertEqual([g[2] for g in groups], ["Setup and sections"] + [f"Track {t.name}" for t in p.tracks])
        self.assertEqual(nodes[-1][2], "Add a track")
        row = [n for n in tree(w.grid.handles.at("row", p.tracks[0].id))]
        self.assertEqual(len(row), 3 + len(p.sections))                       # header, mute, solo, then a cell a section
        self.assertEqual([n[1] for n in row[:3]], [QAccessible.Button, QAccessible.CheckBox, QAccessible.CheckBox])
        t, s = p.tracks[0], p.sections[0]
        cell = self.named(w.grid, f"{t.name}, {s.name}:")
        self.assertEqual(len(cell), 1)
        self.assertEqual(cell[0][1], QAccessible.Button)
        self.assertIn("64 notes", cell[0][2])
        self.assertIn("note(root)", cell[0][3])                               # its code is its description
        self.assertTrue(self.named(w.grid, "Section Verse, 2 of 3: 8 bars"))
        self.assertTrue(self.named(w.grid, "Setup: 118 beats a minute"))
        empty = [n for n in nodes if n[2].endswith(": empty")]
        self.assertTrue(all(n[3] == "Code: none" for n in empty) and empty)

    def test_every_handle_sits_on_what_it_names(self):
        w, p = self.w, self.w.project
        for scale in (1.0, 1.5):
            w.set_access("scale", scale)
            self.app.processEvents()
            w.grid.scroll.horizontalScrollBar().setValue(140)                  # headers stay put; their handles must follow
            QTest.qWait(120)
            for t in p.tracks:
                for s in p.sections:
                    r = self.named(w.grid, f"{t.name}, {s.name}:")[0][4].rect()
                    kind, track, section, _ = w.grid.locate(w.grid.mapFromGlobal(r.center()))
                    self.assertEqual((kind, track, section), ("cell", t, s), scale)
                r = self.named(w.grid, f"Track {t.name}, ")[0][4].rect()
                self.assertEqual(w.grid.locate(w.grid.mapFromGlobal(r.center()))[:2], ("track", t))
                self.assertLessEqual(abs(w.grid.scroll.viewport().mapFromGlobal(r.topLeft()).x()), 2)    # at the left edge, scrolled or not
                r = self.named(w.grid, f"Mute {t.name}")[0][4].rect()
                self.assertEqual(w.grid.locate(w.grid.mapFromGlobal(r.center()))[:2], ("mute", t))
                r = self.named(w.grid, f"Solo {t.name}")[0][4].rect()
                self.assertEqual(w.grid.locate(w.grid.mapFromGlobal(r.center()))[:2], ("solo", t))
            for s in p.sections[1:]:
                r = self.named(w.grid, f"Section {s.name}, ")[0][4].rect()
                self.assertEqual(w.grid.locate(w.grid.mapFromGlobal(r.center()))[:3:2], ("section", s))
            for x in range(w.cells.size[0] + 1):
                for y in range(w.cells.size[1] + 1):
                    r = QAccessible.queryAccessibleInterface(w.cells.handles.at("cell", x, y)).rect()
                    self.assertEqual(w.cells.cell_at(w.cells.mapFromGlobal(r.center())), (x, y))

    def test_pressing_selects_and_the_selection_is_said(self):
        w, p = self.w, self.w.project
        t, s = p.tracks[1], p.sections[2]
        press(self.named(w.grid, f"{t.name}, {s.name}:")[0][4])
        self.assertEqual(w.selection, ("cell", t.id, s.id))
        self.assertEqual([n[2] for n in tree(w.grid) if n[2].startswith("Selected. ")], [n[2] for n in self.named(w.grid, f"{t.name}, {s.name}:")])
        press(self.named(w.grid, f"Section {p.sections[0].name}")[0][4])
        self.assertEqual(w.selection, ("section", p.sections[0].id))
        self.assertTrue(self.named(w.grid, f"Selected. Section {p.sections[0].name}"))
        press(self.named(w.grid, f"Track {p.tracks[2].name}, ")[0][4])
        self.assertEqual(w.selection, ("track", p.tracks[2].id))
        press(self.named(w.grid, "Setup:")[0][4])
        self.assertEqual(w.selection, ("setup",))

    def test_mute_and_solo_are_tick_boxes_that_work(self):
        w, p = self.w, self.w.project
        t = p.tracks[1]
        box = self.named(w.grid, f"Mute {t.name}")[0][4]
        self.assertFalse(box.state().checked)
        w.grid.handles.at("mute", t.id).click()                                # what pressing it does
        self.assertTrue(t.mute)
        self.assertTrue(self.named(w.grid, f"Mute {t.name}")[0][4].state().checked)
        self.assertTrue(self.named(w.grid, f"Track {t.name}, 2 of {len(p.tracks)}: sound {t.instrument}, muted"))
        self.assertIn("muted", w.said)
        w.grid.handles.at("solo", t.id).click()
        self.assertTrue(t.solo)
        w.undo()
        self.assertFalse(t.solo if (t := w.project.tracks[1]) else True)
        self.assertFalse(self.named(w.grid, f"Solo {t.name}")[0][4].state().checked)

    def test_the_tree_follows_edits(self):
        w, p = self.w, self.w.project
        before = len(tree(w.grid))
        w.add_track("kick808")
        self.assertEqual(len(tree(w.grid)), before + 3 + len(p.sections) + 1)   # a group, its header, two boxes, its cells
        self.assertEqual([n[2] for n in tree(w.grid) if n[0] == 0][-2], f"Track {w.project.tracks[-1].name}")
        w.add_section()
        self.assertEqual(len(tree(w.grid)), before + 3 + len(w.project.sections) + 1 + 1 + (len(w.project.tracks) - 1))
        t, s = w.project.tracks[0], w.project.sections[0]
        w.select(("cell", t.id, s.id))
        w.editor.setPlainText("nonsense(")
        QTest.qWait(400)
        self.assertTrue(self.named(w.grid, f"Selected. {t.name}, {s.name}: mistake."))
        w.editor.setPlainText("note(0)")
        QTest.qWait(400)
        self.assertRegex(self.named(w.grid, f"{t.name}, {s.name}:")[0][2], r"^Selected\. .*: \d+ notes$")
        w.remove_track(w.project.tracks[-1])
        self.assertFalse(self.named(w.grid, "Track kick808 2"))
        names = [n[2] for n in tree(w.grid)]
        self.assertEqual(len(names), len(set(names)))                          # nothing left behind, nothing doubled

    def test_cell_grid_is_rows_of_cells(self):
        w, p = self.w, self.w.project
        w.select(("cell", p.tracks[0].id, p.sections[0].id))
        c = w.cells
        cw, ch = c.size
        nodes = tree(c)
        self.assertEqual([n[2] for n in nodes if n[0] == 0], [f"Row {y}" for y in range(ch)] + ["A new row"])
        self.assertEqual(len([n for n in nodes if n[0] == 1]), (cw + 1) * (ch + 1))
        self.assertTrue(self.named(c, "Selected. Column 0, row 0: turn right. A playhead starts here"))
        press(QAccessible.queryAccessibleInterface(c.handles.at("cell", 2, 1)))
        self.assertEqual(c.cur, (2, 1))
        self.assertTrue(self.named(c, "Selected. Column 2, row 1: note(fifth)"))
        self.assertEqual(len([n for n in tree(c) if n[2].startswith("Selected. ")]), 1)
        self.assertIn("Column 2, row 1", w.said)
        c.setFocus()
        QTest.keyClick(c, Qt.Key_Left)
        self.assertTrue(self.named(c, "Selected. Column 1, row 1: note(root + 7)"))
        c.put(1, 1, "rest(1)")
        self.assertTrue(self.named(c, "Selected. Column 1, row 1: rest(1)"))
        c.reshape("row", 0, 2)
        self.assertEqual(len([n for n in tree(c) if n[0] == 0]), ch + 2)

    def test_form_strip_is_a_list_of_parts(self):
        w = Main(str(Path(EXAMPLE).parent / "form.tesserae"), sound=False)
        try:
            w.resize(1280, 800)
            w.show()
            self.app.processEvents()
            nodes = tree(w.ribbon)
            parts = w.score.parts
            self.assertEqual(len(nodes), len(parts) + 1)
            self.assertTrue(nodes[0][2].startswith("Form: the order the sections play in"))
            self.assertIn("Intro", nodes[0][3])
            self.assertTrue(nodes[1][2].startswith(f"Part 1 of {len(parts)}: Intro, from bar 1, 4 bars, at 0:00, 118 beats a minute"))
            self.assertIn("[kick hat snare]", " ".join(n[2] for n in nodes))
            last = None
            for depth, role, name, about, iface in nodes[1:]:
                self.assertEqual(role, QAccessible.Button)
                if last is not None and iface.rect().y() == last.y():
                    self.assertGreaterEqual(iface.rect().x(), last.right() - 1)       # in playing order, left to right
                last = iface.rect()
            press(nodes[2][4])
            self.assertEqual(w.sel_section(), parts[1].section)
            press(nodes[0][4])
            self.assertEqual(w.selection, ("form",))
            self.assertTrue(tree(w.ribbon)[0][2].startswith("Selected. Form"))
        finally:
            w.tick.stop()
            w.watch.stop()
            w.saved = w.project.to_json()
            w.close()
            del nodes, iface, last
            gc.collect()
            w.deleteLater()

    def test_rules_and_passed_values_are_said(self):
        w = Main(str(Path(EXAMPLE).parent.parent.parent / "examples" / "14-rules.tesserae"), sound=False)
        try:
            w.resize(1280, 800)
            w.show()
            w.set_access("reader", True)
            self.app.processEvents()
            names = [n[2] for n in tree(w.grid)]
            # the arp's voice has a row of its own: read-only, and it leads back to the track
            from tesserae.ui import ROW_H, VOICE_H, HEADER_H, HEADER_W, Z
            from PySide6.QtCore import QPointF
            arp, bass, loop = w.project.tracks[0], w.project.tracks[1], w.project.sections[0]
            self.assertIn("Selected. arp, Loop: 54 notes, from the track's rule", names)
            self.assertIn("Voice high of arp", names)
            self.assertIn("high, voice of arp, Loop: 54 notes", names)
            self.assertIn("Show arp's voices on rows of their own: high", names)
            self.assertEqual(w.grid.track_y(bass), HEADER_H + ROW_H + VOICE_H)
            self.assertEqual(w.grid.bottom(), HEADER_H + 6 * ROW_H + VOICE_H)
            self.assertGreaterEqual(w.grid.minimumHeight(), int(w.grid.bottom() * Z))

            def at(x, y):
                return w.grid.locate(QPointF(x * Z, y * Z))[:3]
            voice_y = HEADER_H + ROW_H + VOICE_H / 2
            self.assertEqual(at(HEADER_W + 20, voice_y), ("cell", arp, loop))      # a click on the voice selects the track's cell
            self.assertEqual(at(20, voice_y), ("track", arp, None))
            self.assertEqual(at(20, voice_y + VOICE_H), ("track", bass, None))
            self.assertEqual(at(HEADER_W - 12, HEADER_H + 12), ("fold", arp, None))
            self.assertEqual(at(HEADER_W - 12, HEADER_H + ROW_H + VOICE_H + 12), ("track", bass, None))   # no voices, no fold
            self.assertEqual(at(20, w.grid.bottom() + 10)[0], "add track")
            w.select(("cell", arp.id, loop.id))
            w.grid.setFocus()
            QTest.keyClick(w.grid, Qt.Key_Down)                                  # the keys step over voice rows
            self.assertEqual(w.selection, ("cell", bass.id, loop.id))
            self.assertEqual(w.grid.centre().y(), int((w.grid.track_y(bass) + ROW_H / 2) * Z))
            QTest.keyClick(w.grid, Qt.Key_Up)
            QTest.keyClick(w.grid, Qt.Key_V)                                     # fold: the voice goes back inside the cells
            self.assertEqual(w.grid.bottom(), HEADER_H + 6 * ROW_H)
            names = [n[2] for n in tree(w.grid)]
            self.assertNotIn("Voice high of arp", names)
            self.assertIn("Selected. arp, Loop: 54 notes, from the track's rule, and 54 from its voice high", names)
            self.assertIn("inside its cells", w.said)
            w.grid.grab()
            w.grid.fold(arp)
            self.assertEqual(w.grid.bottom(), HEADER_H + 6 * ROW_H + VOICE_H)
            old = arp.code                                                       # rows follow the code as it is edited
            arp.code = old.replace("voice(\\high, lift: lift + 2,", "voice(\\high, lift: lift + 2,") + ""
            w.project.tracks[1].code = "voice(\\sub, lift: -7)\n" + bass.code
            w.refresh()
            self.assertEqual(w.grid.bottom(), HEADER_H + 6 * ROW_H + 2 * VOICE_H)
            self.assertIn("sub, voice of bass, Loop: 11 notes", [n[2] for n in tree(w.grid)])
            arp.code = old.replace("voice(\\high, lift: lift + 2,", "voice(\\high, lift: 900,")
            w.refresh()
            self.assertTrue(any(n.startswith("high, voice of arp, Loop: mistake.") for n in [n[2] for n in tree(w.grid)]))
            w.grid.grab()
            arp.code, w.project.tracks[1].code = old, bass.code.replace("voice(\\sub, lift: -7)\n", "")
            w.refresh()
            self.assertEqual(w.grid.bottom(), HEADER_H + 6 * ROW_H + VOICE_H)
            names = [n[2] for n in tree(w.grid)]
            self.assertIn("kick, Break: 0 notes", names)
            self.assertIn("echo, Loop: 54 notes, from the track's rule, reading arp", names)
            w.select(("cell", w.project.tracks[4].id, w.project.sections[1].id))
            self.assertEqual(w.count.text(), "22 notes, reading hat")
            w.select(("cell", w.project.tracks[0].id, w.project.sections[0].id))                       # written by hand, so not the rule
            self.assertTrue(tree(w.ribbon)[1][2].startswith("Part 1 of 7: Loop energy: 0.1, from bar 1"))
            self.assertEqual(w.count.text(), "54 notes, from arp's rule + 54 from high")
            self.assertIn("rule plays here", w.editor.placeholderText())
            w.grid.grab()                                                       # and the ghosted cells draw
            # Bake: the cell becomes plain code, in one step that undo takes back
            arp, loop = w.project.tracks[0], w.project.sections[0]
            steps = len(w.undo_stack)
            w.bake("cell")
            self.assertTrue(w.project.cell(arp, loop).startswith("// baked from the track's rule"))
            self.assertIn("play(phrase(", w.editor.toPlainText())
            self.assertIn("Baked arp, Loop: 54 notes", w.said)
            self.assertEqual(len(w.undo_stack), steps + 1)
            w.undo()
            self.assertEqual(w.project.cell(arp, loop), "")
            w.select(("setup",))
            w.bake("cell")
            self.assertEqual(w.said, "Select a cell to bake.")
            w.select(("cell", arp.id, loop.id))
            w.project.set_cell(arp, loop, "note(")
            steps = len(w.undo_stack)
            w.bake("cell")
            self.assertTrue(w.said.startswith("Not baked: this cell has a mistake"))
            self.assertEqual(len(w.undo_stack), steps)                          # a refusal leaves no undo step
            w.project.set_cell(arp, loop, "")
            w.bake("track")
            self.assertIn("Baked 2 cells on arp", w.said)
            w.bake("form")
            self.assertIn("Baked the form: 7 parts", w.said)
            self.assertEqual(len(w.ribbon.access_items()), 8)                   # the Form button and seven parts
            w.undo()
            w.undo()
            self.assertEqual(w.project.cell(arp, loop), "")
        finally:
            w.tick.stop()
            w.watch.stop()
            w.saved = w.project.to_json()
            w.close()
            gc.collect()
            w.deleteLater()

    def test_handles_draw_nothing_and_let_the_mouse_through(self):
        w, p = self.w, self.w.project
        shown = w.grid.grab().toImage()
        kids = [k for k in w.grid.children() if isinstance(k, (ui.Handle, ui.Tick, ui.Group))]
        self.assertTrue(kids)
        for k in kids:
            k.hide()
        self.assertEqual(shown, w.grid.grab().toImage())
        for k in kids:
            k.show()
        self.app.processEvents()
        spot = w.grid.handles.at("cell", p.tracks[2].id, p.sections[1].id)
        at = spot.mapTo(w.grid, spot.rect().center())
        self.assertIsNone(w.grid.childAt(at))                                   # the pane itself is what a click meets
        QTest.mouseClick(w.grid, Qt.LeftButton, Qt.NoModifier, at)
        self.assertEqual(w.selection, ("cell", p.tracks[2].id, p.sections[1].id))
        self.assertFalse(any(k.focusPolicy() != Qt.NoFocus for k in kids))      # and Tab does not stop on them


if __name__ == "__main__":
    unittest.main()
