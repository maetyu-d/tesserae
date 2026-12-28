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


class EffectRows(unittest.TestCase):
    """Effects are drawn as bars: under a track's cells, on a row for each bus and on one for the song."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tesserae import ui
        self.ui = ui
        self.w = ui.Main(str(Path(__file__).resolve().parent.parent / "examples" / "09-rooms.tesserae"), sound=False)
        self.w.resize(1400, 1000)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.tick.stop()
        self.w.watch.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()

    def test_rows_bars_and_where_they_lead(self):
        from PySide6.QtCore import QPointF
        ui, w = self.ui, self.w
        g, p = w.grid, w.project
        by = {t.name: t for t in p.tracks}
        sec = {s.name: s for s in p.sections}
        lanes, bars, buses = g.fx()
        self.assertEqual(lanes["bus", "drums"], ["compress", "ping", "crush"])
        self.assertEqual(lanes["all",], ["reverb", "lowpass"])
        self.assertEqual(lanes["track", by["lead"].id], ["delay", "ring"])
        self.assertNotIn(("track", by["kick"].id), lanes)
        self.assertEqual([t.name for t in buses["drums"]], ["kick", "snare", "hat"])
        rows, below = g.layout()
        band, bus_rows, song = g.extra
        tops = {t.name: y for t, y, _ in rows}
        self.assertEqual(band[by["hat"].id], tops["hat"] + ui.ROW_H)               # under its cells
        self.assertEqual(bus_rows[0][:2], ("drums", band[by["hat"].id] + ui.LANE_H + 4))     # under the last of its tracks
        self.assertEqual(tops["bass"], bus_rows[0][1] + bus_rows[0][2])
        self.assertEqual(song[0] + song[1], below)                                 # the song's row is the last
        # a bar that carries on through sections is one bar; one that lasts a section stops with it
        spans = g.section_spans()
        end = spans[-1][1] + spans[-1][2]
        whole = g.fx_runs(("all",), "reverb", spans)
        self.assertEqual((len(whole), whole[0][0][0], whole[0][-1][1]), (1, ui.HEADER_W, end))
        x = {s.name: (sx, sx + sw) for s, sx, sw in spans}
        ping = g.fx_runs(("bus", "drums"), "ping", spans)
        self.assertEqual([(run[0][0], run[-1][1]) for run in ping], [x["Dub"]])
        delay = g.fx_runs(("track", by["lead"].id), "delay", spans)[0]
        turned = [q for q in delay if q[3].name == "Dub"]
        self.assertEqual([q[2]["feedback"] for q in turned], [0.45, 0.8])          # turned up half way through the cell
        self.assertAlmostEqual(turned[1][0], sum(x["Dub"]) / 2)
        self.assertEqual(g.fx_words(turned[1][2], turned[0][2]), "feedback 0.8 · mix 0.45")
        self.assertEqual(g.fx_words({"cutoff": (250.0, 600.0, 9000.0)}), "cutoff 250→9000")
        # a press goes to the code that asks
        def press(scope, name, section):
            top = next(t for s, t, _ in g.lane_tops() if s == scope) + lanes[scope].index(name) * ui.LANE_H + 8
            at = QPointF((sum(x[section]) / 2 + 20) * ui.Z, top * ui.Z)
            self.assertEqual(g.locate(at)[0], "fx")
            self.assertEqual(g.locate(at)[3], (scope, name))
            g.pick_fx(*g.locate(at)[3], g.locate(at)[2])
            return w.selection
        self.assertEqual(press(("all",), "reverb", "Dub"), ("setup",))
        self.assertEqual(press(("all",), "lowpass", "Open"), ("section", sec["Open"].id))
        self.assertEqual(press(("bus", "drums"), "crush", "Wear"), ("section", sec["Wear"].id))
        self.assertEqual(press(("track", by["keys"].id), "chorus", "Plain"), ("track", by["keys"].id))
        self.assertEqual(press(("track", by["bass"].id), "drive", "Dub"), ("cell", by["bass"].id, sec["Dub"].id))
        self.assertEqual(g.locate(QPointF((tops["bass"] and 400) * ui.Z, (tops["bass"] + 30) * ui.Z))[0], "cell")     # cells as before
        # what a screen reader meets
        said = []
        def walk(items):
            for it in items:
                said.append(it["name"])
                walk(it["kids"])
        walk(g.access_items())
        self.assertIn("Effects on the drums bus", said)
        self.assertIn("Bus drums: kick and snare and hat play into it", said)
        self.assertIn("lowpass on the whole song, Open: cutoff 250 to 9000, res 0.35", said)
        self.assertIn("highpass on hat, Plain: cutoff 5000", said)
        w.grab()                                                                   # and it draws
        # rows come and go with the code
        by["hat"].code = by["hat"].code.replace("fx(", "// fx(")
        w.changed(structure=True)
        self.assertNotIn(by["hat"].id, g.extra[0])
        self.assertEqual(g.layout()[1], below - ui.LANE_H - 4)


    def test_marks_in_the_code_and_the_path(self):
        w, p = self.w, self.w.project
        by = {t.name: t for t in p.tracks}
        sec = {s.name: s for s in p.sections}
        w.select(("section", sec["Dub"].id))
        self.assertEqual(w.editor.fx_marks, {1: ("ping", False)})          # the second line asks; nothing is playing
        self.assertEqual(w.route_said, "Sound path in Dub: each track, then drums bus: compress and ping (from kick, snare, hat), "
                                       "then song: reverb, then out")
        w.show_effects(50.0)                                               # Dub is playing
        self.assertEqual(w.editor.fx_marks, {1: ("ping", True)})
        w.show_effects(10.0)                                               # Plain is: the bus has no echo then
        self.assertEqual(w.editor.fx_marks, {1: ("ping", False)})
        w.select(("track", by["hat"].id))
        self.assertEqual(w.editor.fx_marks, {3: ("highpass", False)})      # the comment that mentions no fx( is not marked
        w.show_effects(10.0)
        self.assertEqual(w.editor.fx_marks, {3: ("highpass", True)})       # on for the whole song
        self.assertEqual(w.route_said, "Sound path anywhere in the song: hat: highpass, then fader, then drums bus: compress and ping "
                                       "and crush, then song: reverb and lowpass, then out")
        self.assertIn("drums bus", w.route.text())
        w.select(("cell", by["lead"].id, sec["Dub"].id))
        self.assertEqual(w.route_said, "Sound path in Dub: lead: delay, then fader, then song: reverb, then out")
        self.assertIn(w.route_said, w.describe())
        w.show_effects(96.0)                                               # the last Plain: this cell's code is not what is playing
        self.assertEqual(set(w.editor.fx_marks.values()), {("delay", False)})
        w.show_effects(70.0)
        self.assertEqual(set(w.editor.fx_marks.values()), {("delay", True)})
        w.select(("setup",))
        w.show_effects(20.0)
        self.assertEqual(sorted(w.editor.fx_marks.values()), [("compress", True), ("reverb", True)])
        w.select(("form",))
        self.assertEqual((w.editor.fx_marks, w.route.isVisible()), ({}, False))
        by["bass"].instrument = "pluck"                                    # a sound with no out
        w.changed()
        w.select(("track", by["bass"].id))
        self.assertIn("bass (its sound has no out, so it passes no track or bus effects), then song", w.route_said)
        w.editor.numbers.grab()


    def test_rows_keep_up_as_tracks_and_sections_go(self):
        w, p = self.w, self.w.project
        by = {t.name: t for t in p.tracks}
        for flow in (False, True):
            w.show_flow.setChecked(flow)
            w.flow_toggled()
            w.remove_track(by["snare"])                    # one of the bus's tracks
            self.assertEqual([t.name for t in w.grid.fx()[2]["drums"]], ["kick", "hat"])
            w.grab()
            w.undo()
            self.assertEqual([t.name for t in w.grid.fx()[2]["drums"]], ["kick", "snare", "hat"])
            by = {t.name: t for t in w.project.tracks}
            w.remove_track(by["hat"])                      # the last of them, which the bus's row sits under
            rows, _ = w.grid.layout()
            self.assertEqual(w.grid.extra[1][0][1], next(y for t, y, _ in rows if t.name == "snare") + self.ui.ROW_H)
            w.remove_section(next(s for s in w.project.sections if s.name == "Wear"))
            self.assertNotIn("crush", w.grid.fx()[0]["bus", "drums"])
            w.grab()
            w.undo()
            w.undo()
            by = {t.name: t for t in w.project.tracks}
        w.show_flow.setChecked(False)
        w.flow_toggled()

    def test_the_signal_flow_view(self):
        from PySide6.QtCore import QPointF
        ui, w, p = self.ui, self.w, self.w.project
        by = {t.name: t for t in p.tracks}
        sec = {s.name: s for s in p.sections}
        self.assertTrue(w.grid.scroll.isVisible() and not w.flow_scroll.isVisible())      # off unless asked for
        w.show_flow.setChecked(True)
        w.flow_toggled()
        self.assertTrue(w.flow_scroll.isVisible() and not w.grid.scroll.isVisible())
        f = w.flow
        boxes, wires, wide, tall = f.plan()
        kinds = [b["kind"] for b in boxes]
        self.assertEqual((kinds.count("track"), kinds.count("fader"), kinds.count("bus"), kinds.count("song"), kinds.count("out")),
                         (6, 6, 1, 1, 1))
        chips = [(w.grid.fx_label(b["scope"]), b["name"]) for b in boxes if b["kind"] == "fx"]
        self.assertEqual(chips, [("hat", "highpass"), ("bass", "drive"), ("keys", "chorus"), ("lead", "delay"), ("lead", "ring"),
                                 ("the drums bus", "compress"), ("the drums bus", "ping"), ("the drums bus", "crush"),
                                 ("the whole song", "reverb"), ("the whole song", "lowpass")])
        box = lambda kind, **want: next(b for b in boxes if b["kind"] == kind and all(b.get(k) == v for k, v in want.items()))
        bus, song = box("bus")["rect"], box("song")["rect"]
        ends = lambda t: [b for a, b, _, _ in wires if abs(a.y() - box("track", track=by[t])["rect"].center().y()) < 1][-1]
        self.assertEqual(ends("kick"), QPointF(bus.x(), bus.center().y()))          # the drums go to their bus
        self.assertEqual(ends("bass"), QPointF(song.x(), song.center().y()))        # the rest straight to the song
        # left to right: a track's effects, its fader, the bus, the song, out
        xs = [box("track", track=by["hat"])["rect"].x(), box("fx", name="highpass")["rect"].x(), box("fader", track=by["hat"])["rect"].x(),
              bus.x(), box("fx", name="ping")["rect"].x(), song.x(), box("fx", name="reverb")["rect"].x(), box("out")["rect"].x()]
        self.assertEqual(xs, sorted(xs))
        # what is lit: everything at rest; a section's own when one is chosen; what is running while playing
        w.select(("setup",))
        self.assertTrue(all(f.lit(b["scope"], b["name"]) for b in boxes if b["kind"] == "fx"))
        w.select(("section", sec["Dub"].id))
        on = lambda: sorted(b["name"] for b in boxes if b["kind"] == "fx" and f.lit(b["scope"], b["name"]))
        self.assertEqual(on(), ["chorus", "compress", "delay", "drive", "highpass", "ping", "reverb"])
        w.show_effects(20.0)                                                        # Open is playing
        self.assertEqual(on(), ["chorus", "compress", "delay", "highpass", "lowpass", "reverb"])
        w.show_effects(None)
        # presses go to the code
        def press(b):
            c = b["rect"].center()
            QTest.mouseClick(f, Qt.LeftButton, Qt.NoModifier, (QPointF(c.x() * ui.Z, c.y() * ui.Z)).toPoint())
            return w.selection
        self.assertEqual(press(box("track", track=by["keys"])), ("track", by["keys"].id))
        self.assertEqual(press(box("fx", name="chorus")), ("track", by["keys"].id))
        self.assertEqual(press(box("fx", name="compress")), ("setup",))
        self.assertEqual(press(box("bus")), ("track", by["kick"].id))
        self.assertEqual(press(box("song")), ("setup",))
        said = [i["name"] for i in f.access_items()]
        self.assertIn("Bus drums: kick and snare and hat play into it", said)
        self.assertIn("ping on the drums bus, on", said)
        self.assertIn("hat's fader, level 80 percent", said)
        by["bass"].instrument = "pluck"                                             # no out: straight to the song, no fader
        w.changed()
        boxes, wires, _, _ = f.plan()
        self.assertEqual([b["kind"] for b in boxes].count("fader"), 5)
        self.assertEqual(sum(1 for *_, direct in wires if direct), 1)
        w.grab()
        w.show_flow.setChecked(False)
        w.flow_toggled()
        self.assertTrue(w.grid.scroll.isVisible() and not w.flow_scroll.isVisible())


class Course(unittest.TestCase):
    """The examples are lessons in an order, and the menu offers them that way."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_every_lesson_is_listed_runs_and_leads_on(self):
        import json
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        folder = Path(__file__).resolve().parent.parent / "examples"
        course = json.loads((folder / "course.json").read_text())
        lessons = [l for part in course for l in part["lessons"]]
        self.assertEqual(sorted(l["file"] for l in lessons), sorted(p.stem for p in folder.glob("*.tesserae")))
        self.assertEqual([l["file"] for l in lessons], sorted(l["file"] for l in lessons))            # in the order of their numbers
        library = instruments.scan()
        for i, l in enumerate(lessons):
            p = Project.load(str(folder / (l["file"] + ".tesserae")))
            head = p.setup.split("\n")
            self.assertTrue(head[0].startswith(f"// {i + 1} · {l['title']}: "), head[0])
            said = [ln for ln in head if ln.startswith(("// New here: ", "// Try: ", "// Next: "))]
            self.assertEqual(len(said), 3, l["file"])
            if i + 1 < len(lessons):
                self.assertEqual(said[2], f"// Next: {i + 2} · {lessons[i + 1]['title']}")
            score = Score(p, library)
            self.assertIsNone(score.form_result.error, l["file"])
            for part in score.parts:
                for t in p.tracks:
                    self.assertIsNone(score.result(t, part.section, part).error, f"{l['file']}: {t.name}, {part.section.name}")

    def test_the_menu_and_the_next_lesson(self):
        from tesserae import ui
        w = ui.Main(None, sound=False)
        try:
            self.assertEqual(len(w.lessons), 21)
            menu = w.examples_menu
            texts = [a.text() for a in menu.actions() if not a.isSeparator()]
            self.assertEqual(texts[:3], ["Start here", "1   Start", "2   Patterns"])
            self.assertIn("Boards and rules", texts)
            self.assertFalse(next(a for a in menu.actions() if a.text() == "Start here").isEnabled())       # a heading
            w.next_lesson()
            self.assertEqual((w.lesson, w.selection), (0, ("setup",)))                  # opens on the lesson's own words
            self.assertTrue(w.editor.toPlainText().startswith("// 1 · Start: "))
            self.assertIsNone(w.path)                                                   # an example is not saved over
            w.next_lesson()
            self.assertTrue(w.editor.toPlainText().startswith("// 2 · Patterns: "))
            w.lesson = 20
            w.next_lesson()
            self.assertEqual(w.lesson, 20)                                              # the last has no next
        finally:
            w.tick.stop()
            w.watch.stop()
            w.saved = w.project.to_json()
            w.close()
            w.deleteLater()


class Menus(unittest.TestCase):
    """The menu bar: one menu for each thing worked on, nothing reachable by right-click alone, no key used twice."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tesserae import ui
        self.w = ui.Main(None, sound=False)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.tick.stop()
        self.w.watch.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()

    def menus(self):
        self.assertEqual([a.text() for a in self.w.menuBar().actions()], list(self.w.menus))
        return self.w.menus

    def items(self, menu):
        return {a.text(): a for a in menu.actions() if not a.isSeparator()}

    def test_titles_keys_and_reach(self):
        menus = self.menus()
        self.assertEqual(list(menus), ["File", "Edit", "View", "Go", "Track", "Section", "Cell", "Play", "Help"])
        keys, texts = {}, set()
        from PySide6.QtWidgets import QMenu
        for title, menu in menus.items():
            self.assertLessEqual(len([a for a in menu.actions() if not a.isSeparator()]), 15, title)
            for part in [menu, *menu.findChildren(QMenu)]:
                for a in part.actions():
                    texts.add(a.text())
                    if not a.shortcut().isEmpty():
                        keys.setdefault(a.shortcut().toString(), []).append(f"{title} > {a.text()}")
        self.assertEqual({k: v for k, v in keys.items() if len(v) > 1}, {})
        for text in ("Rename Track…", "Remove Track", "Add Track Below…", "Duplicate Section", "Rename Section…",
                     "Remove Section", "Split Section in Half", "Copy Cell", "Paste Cell", "Clear Cell", "Roll Again",
                     "Bake the Cell", "Next Lesson", "Language Reference", "Zoom In", "Describe the Selection"):
            self.assertIn(text, texts)

    def test_what_has_nothing_to_act_on_is_greyed_while_open(self):
        w, menus = self.w, self.menus()
        t, s = w.project.tracks[0], w.project.sections[0]
        cell, track = self.items(menus["Cell"]), self.items(menus["Track"])
        w.select(("setup",))
        menus["Cell"].aboutToShow.emit()
        self.assertEqual([a.isEnabled() for a in cell.values()], [False] * 11)
        menus["Cell"].aboutToHide.emit()
        self.assertTrue(all(a.isEnabled() for a in cell.values()))     # so that its keys work whatever was chosen
        menus["Track"].aboutToShow.emit()
        self.assertTrue(track["Add Track…"].isEnabled())
        self.assertFalse(track["Remove Track"].isEnabled())
        w.select(("cell", t.id, s.id))
        w.project.set_cell(t, s, "note(0)")
        menus["Cell"].aboutToShow.emit()
        self.assertEqual([k for k, a in cell.items() if not a.isEnabled()], ["Paste Cell", "Roll Back to the Take Before", "Back to Code", "Name This Audio…", "Render Everything Out of Date"])
        menus["Cell"].aboutToHide.emit()
        menus["Track"].aboutToHide.emit()
        cell["Copy Cell"].trigger()
        s2 = w.project.add_section()
        w.changed(structure=True)
        w.select(("cell", t.id, s2.id))
        cell["Paste Cell"].trigger()
        self.assertEqual(w.project.cell(t, s2), "note(0)")
        cell["Clear Cell"].trigger()
        self.assertEqual(w.project.cell(t, s2), "")
        track["Mute"].trigger()
        menus["Track"].aboutToShow.emit()
        self.assertTrue(t.mute and track["Mute"].isChecked() and not track["Solo"].isChecked())
        section = self.items(menus["Section"])
        section["Duplicate Section"].trigger()
        self.assertEqual(len(w.project.sections), 3)
        w.sound_menu.aboutToShow.emit()
        self.assertEqual(w.sound_menu.actions()[-1].text(), "Import SynthDefs…")

    def test_recent_projects(self):
        import tempfile
        w = self.w
        w.settings.setValue("recent", [])
        path = Path(tempfile.mkdtemp()) / "mine.tesserae"
        w.path = str(path)
        w.save()
        w.open(Path(__file__).resolve().parent.parent / "examples" / "01-start.tesserae", example=True, ask=False)
        w.fill_recent()
        self.assertEqual([a.text() for a in w.recent_menu.actions() if not a.isSeparator()], ["mine.tesserae", "Clear This List"])
        w.recent_menu.actions()[0].trigger()
        self.assertEqual(Path(w.path).name, "mine.tesserae")
        path.unlink()                       # one that has gone is not offered
        w.fill_recent()
        self.assertEqual([a.text() for a in w.recent_menu.actions()], ["None yet"])


if __name__ == "__main__":
    unittest.main()
