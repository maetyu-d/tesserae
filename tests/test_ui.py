"""Drives the window offscreen: the cell grid and the text must stay one thing."""
import os
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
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
        self.w = ui.Main(str(Path(__file__).resolve().parent.parent / "examples" / "10-rooms.tesserae"), sound=False)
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
                                       "and crush, then fader, then song: reverb and lowpass, then out")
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
                         (6, 7, 1, 1, 1))        # a fader for each track, and the bus's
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
        self.assertEqual([b["kind"] for b in boxes].count("fader"), 6)
        self.assertEqual(sum(1 for *_, direct in wires if direct), 1)
        w.grab()
        w.show_flow.setChecked(False)
        w.flow_toggled()
        self.assertTrue(w.grid.scroll.isVisible() and not w.flow_scroll.isVisible())


class Shaping(unittest.TestCase):
    """An effect that listens to another track, as the window shows it."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tesserae import ui
        self.w = ui.Main(str(Path(__file__).resolve().parent.parent / "examples" / "24-speaking-chords.tesserae"), sound=False)

    def tearDown(self):
        w = self.w
        w.tick.stop()
        w.watch.stop()
        w.saved = w.project.to_json()
        w.close()
        w.deleteLater()

    def test_it_says_which_track(self):
        w, p = self.w, self.w.project
        chords, voice = (next(t for t in p.tracks if t.name == n) for n in ("chords", "voice"))
        both = next(s for s in p.sections if s.name == "Both")
        scope = ("track", chords.id)
        self.assertEqual(w.grid.shapers(scope, "vocode"), ["beat", "voice"])
        self.assertEqual(w.grid.shapers(scope, "transfer"), ["voice"])
        self.assertEqual(w.grid.fx_words({"by": "voice", "gain": 3.0}), "by voice · gain 3")
        w.select(("cell", chords.id, both.id))
        self.assertIn("chords: vocode by beat and voice", w.route_said)
        w.grid.grab()
        w.show_flow.setChecked(True)
        w.flow_toggled()
        w.flow.grab()                                   # it draws
        self.assertEqual(len(w.flow.heard), 3)          # beat to vocode, voice to vocode, voice to transfer
        box = next(b for b in w.flow.plan()[0] if b["kind"] == "fx" and b["name"] == "transfer")
        self.assertIn("shaped by voice", w.flow.words(box))
        w.show_flow.setChecked(False)
        w.flow_toggled()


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
            score = Score(p, *instruments.for_project(p, library))       # a lesson can bring SynthDefs of its own
            self.assertIsNone(score.form_result.error, l["file"])
            for part in score.parts:
                for t in p.tracks:
                    self.assertIsNone(score.result(t, part.section, part).error, f"{l['file']}: {t.name}, {part.section.name}")

    def test_the_menu_and_the_next_lesson(self):
        from tesserae import ui
        w = ui.Main(None, sound=False)
        try:
            self.assertEqual(len(w.lessons), 29)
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
            w.lesson = 28
            w.next_lesson()
            self.assertEqual(w.lesson, 28)                                              # the last has no next
        finally:
            w.tick.stop()
            w.watch.stop()
            w.saved = w.project.to_json()
            w.close()
            w.deleteLater()


@unittest.skipUnless(QT, "PySide6 is not installed")
class Meters(unittest.TestCase):
    def setUp(self):
        from tesserae import ui
        self.ui = ui
        QApplication.instance() or QApplication([])
        self.w = ui.Main(str(Path(__file__).resolve().parent.parent / "examples" / "10-rooms.tesserae"), sound=False)
        self.w.resize(1400, 900)
        self.w.show()
        QApplication.processEvents()

    def tearDown(self):
        self.w.tick.stop()
        self.w.frames.stop()
        self.w.watch.stop()
        self.w.autosave.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()

    @staticmethod
    def amp(db):
        return 10 ** (db / 20)

    def test_what_is_kept_and_said(self):
        w, t = self.w, self.w.project.tracks[0]
        key = ("track", t.id)
        self.assertIsNone(w.level(key))
        self.assertEqual(w.output.words(), ("", False))
        w.take_levels({key: self.amp(-6), "left": self.amp(-9), "right": self.amp(-12), ("bus", "x"): None}, 100.0)
        self.assertAlmostEqual(w.level(key)[0], -6, places=3)
        w.take_levels({key: self.amp(-20), "left": self.amp(-30), "right": self.amp(-30)}, 100.5)
        now, held = w.level(key)
        self.assertAlmostEqual(now, -20, places=3)
        self.assertAlmostEqual(held, -6, places=3)              # the highest of late is kept a while
        self.assertEqual(w.output.words(), ("−9.0 dB", False))
        w.select(("track", t.id))
        self.assertIn("Its track peaks at −6 decibels. The song peaks at −9 decibels.", w.describe())
        w.take_levels({key: self.amp(-20)}, 102.1)
        self.assertAlmostEqual(w.level(key)[1], -20, places=3)  # and then let go
        w.take_levels({"left": self.amp(3), "right": 0.0}, 103.0)
        text, limiting = w.output.words()
        self.assertTrue(limiting)
        self.assertEqual(text, "limiting 3.4 dB")               # the limit is a little under full scale
        self.assertIn("turning the song down by 3.4 decibels", w.output.words(spoken=True)[0])
        self.assertIn("turning the song down", w.output.accessibleDescription())
        w.acc["motion"] = True                                  # reduced motion: the bar is the highest of late
        w.take_levels({key: self.amp(-40)}, 103.2)
        self.assertEqual(w.level(key), (w.level(key)[1], w.level(key)[1]))
        self.assertAlmostEqual(w.level(key)[0], -20, places=3)
        w.acc["motion"] = False
        self.assertFalse(w.server)
        w.read_levels()                                         # with no sound there is nothing to ask
        w.start_sound = lambda: None

    def test_how_they_are_drawn(self):
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtCore import QRectF

        ui = self.ui

        def lit(level, **more):         # how far along a bar 108 wide the pale fill reaches
            image = QImage(120, 12, QImage.Format_RGB32)
            image.fill(0)
            p = QPainter(image)
            ui.draw_meter(p, QRectF(6, 3, 108, 6), level, **more)
            p.end()
            pale = [x for x in range(120) if image.pixelColor(x, 6).lightness() > 150 and image.pixelColor(x, 6).saturation() < 60]
            return (max(pale) - 5) if pale else 0
        self.assertEqual(lit(None), 0)
        self.assertEqual(lit((-48.0, -48.0)), 0)
        self.assertAlmostEqual(lit((-21.0, -21.0)), 54, delta=2)        # half way along
        self.assertAlmostEqual(lit((6.0, 6.0)), 108, delta=2)
        self.assertAlmostEqual(lit((-180.0, -12.0)), 72, delta=2)       # nothing now, and the tick where it was
        self.assertAlmostEqual(lit((3.0, 3.0), mark=self.ui.LIMIT_DB, over=self.ui.BAD), 95, delta=2)   # past the limit is not pale
        w = self.w
        self.assertLess(w.output.width(), 330)
        self.assertEqual(w.output.height(), w.play_button.height())
        before = w.grab().toImage()
        w.take_levels({("track", t.id): self.amp(-6) for t in w.project.tracks}, 5.0)
        QApplication.processEvents()
        after, y = w.grab().toImage(), w.grid.mapTo(w, self.ui.QPoint(0, 0)).y()
        rows = {t.id: top for t, top, _ in w.grid.layout()[0]}
        self.assertEqual(set(rows), {key[1] for key in w.grid.meters() if key[0] == "track"})
        for t in w.project.tracks[:3]:
            bar = w.grid.meters()[("track", t.id)]
            self.assertLess(bar.height(), 4)                    # slim, so it is not taken for the fader above it
            self.assertGreater(bar.y(), w.grid.fader(t, rows[t.id])[0].bottom() + 4)
            at = self.ui.QPoint(self.ui.METER_X + 20, y + int(bar.center().y()))
            self.assertNotEqual(before.pixelColor(at), after.pixelColor(at), t.name)    # a bar has filled in its header
            self.assertGreater(after.pixelColor(at).lightness(), 150)

    def test_the_limit_is_red_only_once_reached(self):
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtCore import QRectF
        ui = self.ui

        def end(level):                 # the colour at the far end of the song's bar, past the limit
            image = QImage(120, 12, QImage.Format_RGB32)
            image.fill(0)
            p = QPainter(image)
            ui.draw_meter(p, QRectF(6, 3, 108, 6), level, ui.LIMIT_DB, ui.BAD)
            p.end()
            return image.pixelColor(111, 6)
        for level in (None, (-9.6, -9.6), (-40.0, -1.0)):
            self.assertLess(end(level).saturation(), 40, level)         # all is well: grey
        for level in ((2.0, 2.0), (-40.0, 2.0)):                        # there now, or there of late: red
            self.assertGreater(end(level).saturation(), 90, level)
            self.assertGreater(end(level).red(), end(level).blue() + 40, level)
        w = self.w
        w.take_levels({"left": self.amp(-9.6), "right": self.amp(-12)}, 50.0)
        QApplication.processEvents()
        picture = w.output.grab().toImage()
        fine = picture.devicePixelRatio()
        red = [1 for x in range(picture.width()) for y in range(picture.height())
               if picture.pixelColor(x, y).red() > picture.pixelColor(x, y).blue() + 60]
        self.assertEqual(red, [])                                       # and nothing red in the top bar at −9.6 dB
        text = [1 for x in range(int((w.output.LEFT + w.output.BAR + 10) * fine), picture.width()) for y in range(picture.height())
                if picture.pixelColor(x, y).lightness() > 200]
        self.assertTrue(text)                                           # the figure is in the brightest text colour
        w.take_levels({"left": self.amp(3), "right": self.amp(-12)}, 51.0)
        QApplication.processEvents()
        picture = w.output.grab().toImage()
        edge = [picture.pixelColor(x, 0) for x in range(int(20 * fine), picture.width() - int(20 * fine))]
        self.assertTrue(all(c.red() > c.blue() + 60 for c in edge))     # once it is limiting, its frame is red too
        inside = [1 for x in range(int((w.output.LEFT + w.output.BAR + 10) * fine), picture.width()) for y in range(picture.height())
                  if picture.pixelColor(x, y).red() > picture.pixelColor(x, y).blue() + 60]
        self.assertGreater(len(inside), 40)                             # and the figure says so, in two lines that fit

    def test_the_end_of_the_top_bar(self):
        """The meter is the last thing on the bar, at its edge, and the word on the sound is before it. In a window too
        narrow for both it is the word that gives way, whole."""
        w = self.w
        w.sound_state("ready")
        QApplication.processEvents()
        bar, label, aside = w.output, w.sound_label, w.sound_aside
        right = bar.mapTo(w, self.ui.QPoint(bar.width(), 0)).x()
        self.assertTrue(bar.isVisible() and label.isVisible())
        self.assertLess(w.width() - right, 20)
        self.assertLess(label.mapTo(w, self.ui.QPoint(label.width(), 0)).x(), bar.mapTo(w, self.ui.QPoint(0, 0)).x())
        at = right
        for state in ("starting", "No sound", "ready"):                 # whatever it says, the meter stays where it is
            w.sound_state(state)
            QApplication.processEvents()
            self.assertEqual(bar.mapTo(w, self.ui.QPoint(bar.width(), 0)).x(), at)
            self.assertTrue(label.isVisible())
        aside.resize(label.sizeHint().width() - 4, aside.height())
        self.assertFalse(label.isVisible())
        aside.resize(label.sizeHint().width() + 60, aside.height())
        self.assertTrue(label.isVisible())
        self.assertEqual(label.geometry().right() + 1, aside.width() - int(aside.GAP * self.ui.Z))

    def test_boxes_bars_and_sliders_take_the_theme(self):
        import os
        ui, w = self.ui, self.w
        sheet = QApplication.instance().styleSheet()
        for part in ("QScrollBar::handle", "QAbstractSpinBox::up-arrow", "QSlider::handle:horizontal", ui.FAINT, ui.BASE):
            self.assertIn(part, sheet)
        for name in ("up", "down"):
            self.assertIn(f"-{name}.png", sheet)
        for path in [word[4:-1] for word in sheet.replace(";", " ").split() if word.startswith("url(")]:
            self.assertTrue(os.path.getsize(path) > 0, path)
        self.assertLess(w.grid.scroll.verticalScrollBar().sizeHint().width(), 14 * ui.Z)
        self.assertEqual(w.bars.height(), w.section_name.height())      # the row of boxes is of one height
        self.assertEqual(w.inst_button.height(), w.track_name.height())
        w.set_access("theme", "contrast")
        self.assertIn(ui.THEMES["contrast"]["FAINT"], QApplication.instance().styleSheet())
        w.set_access("theme", "standard")

    def test_dragging_the_fader_by_its_handle(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        w, grid = self.w, self.w.grid
        t, other = w.project.tracks[1], w.project.tracks[0]
        w.select(("track", other.id))
        top = next(y for track, y, _ in grid.layout()[0] if track is t)
        groove, at = grid.fader(t, top)
        was, others = t.gain, other.gain

        def mouse(kind, x, y, held=Qt.LeftButton):
            where = QPointF(x, y)
            e = QMouseEvent(kind, where, grid.mapToGlobal(where), Qt.LeftButton if kind != QEvent.MouseMove else Qt.NoButton,
                            held, Qt.NoModifier)
            {QEvent.MouseButtonPress: grid.mousePressEvent, QEvent.MouseMove: grid.mouseMoveEvent,
             QEvent.MouseButtonRelease: grid.mouseReleaseEvent}[kind](e)
        y = groove.center().y()
        mouse(QEvent.MouseButtonPress, groove.x() + 2 if at - groove.x() > 20 else groove.right() - 2, y)
        mouse(QEvent.MouseMove, at + 30, y)
        mouse(QEvent.MouseButtonRelease, at + 30, y, Qt.NoButton)
        self.assertEqual(w.selection, ("track", t.id))                  # pressing the bar away from the handle selects,
        self.assertEqual(t.gain, was)                                   # and leaves the level alone
        self.assertTrue(grid.on_handle(t, QPointF(at, y)))
        undo = len(w.undo_stack)
        mouse(QEvent.MouseButtonPress, at, y)
        mouse(QEvent.MouseMove, at - groove.width() / 3, y)             # a third of the bar is half of full level
        self.assertAlmostEqual(t.gain, max(0.0, was - 0.5), places=2)
        self.assertEqual(w.gain.value(), round(t.gain * 100))           # the Level slider below went with it
        mouse(QEvent.MouseMove, at - 5000, y)
        self.assertEqual(t.gain, 0.0)
        mouse(QEvent.MouseMove, at + 5000, y)
        self.assertEqual(t.gain, 1.5)
        mouse(QEvent.MouseButtonRelease, at + 5000, y, Qt.NoButton)
        self.assertIsNone(grid.level_drag)
        self.assertIsNone(w.level_run)                                  # let go of, so the window has caught up
        self.assertIn("•", w.windowTitle())
        self.assertEqual(len(w.undo_stack), undo + 1)                   # the whole drag is one step
        self.assertEqual(other.gain, others)
        w.undo()
        self.assertAlmostEqual(w.project.tracks[1].gain, was, places=6)
        # a press on the handle that does not move it changes nothing, and is no step to undo
        redo, undo = len(w.redo_stack), len(w.undo_stack)
        mouse(QEvent.MouseButtonPress, at, y)
        mouse(QEvent.MouseButtonRelease, at, y, Qt.NoButton)
        self.assertEqual((len(w.redo_stack), len(w.undo_stack)), (redo, undo))
        # double-clicking the handle puts the level back, and does not ask for a name
        t = w.project.tracks[1]
        w.gain.setValue(25)
        w.level_set()
        w.rename = lambda *_: self.fail("asked for a name")
        handle = QPointF(grid.fader(t, top)[1], y)
        grid.mouseDoubleClickEvent(QMouseEvent(QEvent.MouseButtonDblClick, handle, grid.mapToGlobal(handle), Qt.LeftButton,
                                               Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(t.gain, 0.8)

    def test_the_level_slider(self):
        """Below, for the selected track: undone in one step, and drawn without all the rest being drawn again."""
        w, t = self.w, self.w.project.tracks[0]
        w.frames.stop()
        w.select(("track", t.id))
        until = time.monotonic() + 5
        while w.grid.still is None and time.monotonic() < until:        # the first picture of it, which can take a moment
            QApplication.processEvents()
            time.sleep(0.01)
        drawn, still, undo = [], w.grid.draw_still, len(w.undo_stack)
        w.grid.draw_still = lambda *a: (drawn.append(time.monotonic()), still(*a))
        calm = time.monotonic()
        while time.monotonic() < until and time.monotonic() - max([calm, *drawn]) < 0.25:      # on a busy computer a second follows it
            QApplication.processEvents()
            time.sleep(0.01)
        del drawn[:]
        w.gain.setSliderDown(True)
        for value in range(79, 40, -1):
            w.gain.setValue(value)
            QApplication.processEvents()
        self.assertEqual(drawn, [])
        self.assertEqual(w.level_run, t.id)                 # its level is written over the fader meanwhile
        shown = w.screen().grabWindow(w.winId()).toImage()
        w.grid.update()
        QApplication.processEvents()
        self.assertTrue(shown == w.screen().grabWindow(w.winId()).toImage())        # and what is drawn is all there is to draw
        w.level_rested()
        self.assertEqual(w.level_run, t.id)                 # held still is not let go of
        w.gain.setSliderDown(False)
        w.level_set()
        self.assertIsNone(w.level_run)
        w.gain.setValue(60)                                 # another move is another step
        w.level_set()
        self.assertEqual(len(w.undo_stack), undo + 2)
        w.undo()
        self.assertAlmostEqual(w.project.tracks[0].gain, 0.41)
        w.undo()
        self.assertAlmostEqual(w.project.tracks[0].gain, 0.8)
        self.assertEqual(w.gain.value(), 80)
        self.assertEqual(self.ui.fader_words(1.0), "0.0 dB")
        self.assertEqual(self.ui.fader_words(0.5), "−6.0 dB")
        self.assertEqual(self.ui.fader_words(0.0), "silent")

    def test_a_frame_draws_what_a_fresh_painting_would(self):
        """Frames redraw only what moved, over a kept picture. What is then on screen must be exactly what drawing all of
        it again gives: at each beat, scrolled, looped, with a cell changed, and in the board view."""
        import random
        import types
        w = self.w
        for timer in (w.tick, w.watch, w.frames, w.autosave):
            timer.stop()
        w.player = types.SimpleNamespace(position=0.0, playing=True, retime=lambda *_, **__: None, stop=lambda: None, pump=lambda: None)
        chance, fresh = random.Random(1), []
        still = w.grid.draw_still
        w.grid.draw_still = lambda *a: (fresh.append(1), still(*a))
        screen = lambda: w.screen().grabWindow(w.winId()).toImage()         # noqa: E731 -- what is shown, not painted anew
        t, s = w.project.tracks[1], w.project.sections[0]
        QApplication.processEvents()
        spared = 0
        for step in range(36):
            if step == 8:
                w.grid.scroll.horizontalScrollBar().setValue(170)
                w.grid.scroll.verticalScrollBar().setValue(60)
            if step == 14:
                w.loop_box.setChecked(True)
            if step == 20:
                w.project.set_cell(t, s, "note(0) | note(7)")
                w.changed()
            if step == 26:
                w.cell_text = "board"
                w.grid.update()
            w.player.position = (w.player.position + chance.choice((0.02, 0.3, 1.1, 5))) % float(w.score.length)
            now = 10.0 + step * 0.1
            w.take_levels({**{("track", x.id): chance.random() for x in w.project.tracks}, ("bus", "drums"): chance.random(),
                           "left": chance.random(), "right": chance.random() * 1.4}, now)
            del fresh[:]
            w.ribbon.frame()                        # the form, above, is drawn by the slower tick
            w.next_frame()
            QApplication.processEvents()
            spared += not fresh
            shown = screen()
            w.grid.update()
            w.output.update()
            w.ribbon.update()
            QApplication.processEvents()
            self.assertTrue(shown == screen(), f"step {step}")
        self.assertGreater(spared, 18)              # and most frames were drawn from the picture
        del fresh[:]
        w.next_frame()
        w.grid.frame()
        QApplication.processEvents()
        self.assertEqual(fresh, [])                 # nothing has moved, so nothing is drawn
        w.player = None

    def test_looping_any_bars(self):
        import types
        from PySide6.QtCore import QPoint
        w, ui, g, r = self.w, self.ui, self.w.grid, self.w.ribbon
        p = w.project
        while len(p.sections) < 3:
            w.add_section()
        one, two, three = p.sections[:3]
        p.form = ""
        w.changed(structure=True)
        w.select(("section", one.id))
        beats = [float(part.start) for part in w.score.parts]
        y = int((ui.HEADER_H - 6) * ui.Z)

        def drag(box, a, b, end=QTest.mouseRelease):
            QTest.mousePress(box, Qt.LeftButton, Qt.NoModifier, a)
            QTest.mouseMove(box, (a + b) / 2)
            QTest.mouseMove(box, b)
            end(box, Qt.LeftButton, Qt.NoModifier, b)

        def on_grid(section, bar):
            x = next(x for s, x, _ in g.section_spans() if s is section)
            return QPoint(int((x + bar * g.ppb) * ui.Z), y)

        def on_strip(beat):
            left, k, m = r.span()
            return QPoint(int((left + m.seconds(beat) * k) * ui.Z), int(18 * ui.Z))
        metre = float(p.bar_beats(one))
        undo = len(w.undo_stack)
        drag(g, on_grid(one, 1.5), on_grid(one, 2.5))                       # along the bar numbers
        self.assertTrue(w.loop_box.isChecked())
        self.assertEqual(w.loop_range(), (metre, 3 * metre))
        self.assertIn("Loop bars 2–3", w.loop_box.text())
        self.assertEqual(w.where.text().split()[0], "2")                    # where Play starts from
        self.assertEqual(w.starts_at(), metre)
        self.assertEqual(w.selection, ("section", one.id))                  # what is selected stays
        self.assertEqual(len(w.undo_stack), undo)                           # and it is no edit of the song
        width = w.loop_box.width()
        drag(g, on_grid(one, one.bars - 0.5), on_grid(two, 0.5))            # across a join
        self.assertEqual(w.loop_range(), (beats[1] - metre, beats[1] + float(p.bar_beats(two))))
        self.assertIn(two.name, w.loop_words())
        self.assertEqual(w.loop_box.width(), width)
        self.assertEqual(len(g.loop_spans()), 1)
        drag(g, on_grid(two, 0.5), on_grid(one, one.bars - 1.5))            # and backwards
        self.assertEqual(w.loop_range()[0], beats[1] - 2 * metre)
        # a click on the numbers is still a click, and one end can be pulled
        QTest.mouseClick(g, Qt.LeftButton, Qt.NoModifier, on_grid(two, 1.5))
        self.assertEqual(w.selection, ("section", two.id))
        self.assertEqual(w.loop_range()[0], beats[1] - 2 * metre)
        drag(g, on_grid(one, one.bars - 2), on_grid(one, one.bars - 0.5))
        self.assertEqual(w.loop_range(), (beats[1] - metre, beats[1] + float(p.bar_beats(two))))
        # they keep their music when the song changes around them, and the player follows
        calls = []
        w.player = types.SimpleNamespace(position=beats[1], playing=True, loop=w.loop_range(), stop=lambda: None, pump=lambda: None,
                                         retime=lambda loop="keep", within=False: calls.append((loop, within)))
        was = w.loop_range()
        w.select(("section", three.id))
        self.assertEqual(calls, [])                                         # selecting does not move them
        one.bars += 2
        w.changed(structure=True)
        self.assertEqual(w.loop_range()[1], was[1] + 2 * metre)
        self.assertEqual(calls[-1], (w.loop_range(), True))
        w.player = None
        # the same by number, for the keyboard
        dialog = ui.LoopBars(w)
        dialog.ends[0].setValue(3)
        dialog.ends[1].setValue(1)
        dialog.accept()
        self.assertEqual(w.loop_range(), (0.0, 3 * metre))
        # the strip, where a section that comes back can be looped at either playing
        p.form = f"{one.name} | {two.name} | {one.name} | @"
        w.changed(structure=True)
        self.assertIsNone(w.score.form_result.error)
        last = w.score.parts[-1]
        drag(r, on_strip(float(last.start) + 0.5), on_strip(float(last.start) + metre * 1.5))
        self.assertEqual(w.loop_range(), (float(last.start), float(last.start) + 2 * metre))
        self.assertEqual(len(g.loop_spans()), 1)
        QTest.mouseClick(r, Qt.RightButton, Qt.NoModifier, on_strip(float(w.score.parts[1].start) + 0.5))      # any button chooses
        self.assertIs(w.sel_section(), two)
        w.rename = lambda *_: None          # which a double-click elsewhere on a header asks for
        QTest.mouseDClick(g, Qt.LeftButton, Qt.NoModifier, on_grid(two, 0.5))      # not on the looped bars: they stay
        self.assertIsNotNone(w.chosen_bars())
        drag(r, on_strip(float(last.start) - 0.5), on_strip(float(last.start) + 0.5))      # two columns that are not in this order
        self.assertEqual([part.section for part in w.score.parts[1:]], [two, one])
        self.assertEqual(w.loop_range(), (float(last.start) - float(p.bar_beats(two)), float(last.start) + metre))
        self.assertEqual(len(g.loop_spans()), 2)
        self.assertFalse(w.grab().isNull())
        # a section that the form does not go on to ends the drag at the bar before it
        drag(g, on_grid(two, 0.5), on_grid(three, 0.5))
        self.assertEqual(w.loop_range()[1], float(w.score.parts[1].end))
        drag(g, on_grid(three, 0.2), on_grid(three, 1.5))                   # one never played has nothing to loop
        self.assertIn("never plays", w.statusBar().currentMessage())
        # back to the section: by the numbers, or because the bars have gone
        QTest.mouseDClick(g, Qt.LeftButton, Qt.NoModifier, on_grid(two, 1.5))
        self.assertIsNone(w.chosen_bars())
        self.assertIn("Loop section", w.loop_box.text())
        drag(g, on_grid(two, 0.5), on_grid(two, 1.5))
        w.remove_section(two)
        self.assertIsNone(w.chosen_bars())
        self.assertIn("Loop section", w.loop_box.text())

    def test_the_pace(self):
        w = self.w
        w.keep_pace()
        hz = w.screen().refreshRate()
        self.assertLessEqual(w.frames.interval() * 2, 1000 / hz)        # two chances at each redraw of the screen
        w.screen = lambda: type("Fast", (), {"refreshRate": lambda self: 120.0})()
        w.keep_pace()
        self.assertEqual(w.frames.interval(), 4)
        del w.screen
        w.close()
        self.assertFalse(w.frames.isActive())

    def test_from_the_sound_to_the_window(self):
        """The real server, with the faders 60 dB down so that nothing is heard."""
        import time
        from tesserae import audio
        try:
            audio.scsynth_binary()
        except audio.AudioError:
            self.skipTest("scsynth is not installed")
        w, p = self.w, self.w.project
        for t in p.tracks:
            t.gain = 0.001
        w.start_sound()
        self.assertTrue(w.server, w.sound_label.text())

        def run(seconds):
            end = time.time() + seconds
            while time.time() < end:
                w.pump()
                w.next_frame()
                time.sleep(0.005)
        try:
            w.toggle_play()
            run(1.5)
            kick = w.level(("track", p.tracks[0].id))
            self.assertTrue(-110 < kick[1] < -50, kick)             # it is heard from, far down
            self.assertEqual(w.output.words(), ("", False))         # and too quiet to show
            self.assertIn(("bus", "drums"), w.levels)
            self.assertGreater(w.levels["left"][1], kick[1] - 12)
            cost = time.perf_counter()
            for _ in range(200):
                w.metered = 0
                w.read_levels()
            self.assertLess((time.perf_counter() - cost) / 200, 0.002)     # asked 25 times a second, so it must be slight
            w.toggle_play()
            run(2.5)
            self.assertLess(w.level(("track", p.tracks[0].id))[0], kick[1] - 20)    # still read after Stop, and falling
        finally:
            w.server.close()
            w.server = w.player = None


@unittest.skipUnless(QT, "PySide6 is not installed")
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

    def test_about(self):
        from PySide6.QtGui import QAction
        from tesserae import ui
        last = self.menus()["Help"].actions()[-1]
        self.assertEqual((last.text(), last.menuRole()), ("About tesserae", QAction.AboutRole))
        with unittest.mock.patch.object(ui.About, "exec") as shown:
            last.trigger()
        shown.assert_called_once()
        said = " ".join(x.text() for x in ui.About(self.w).words)
        for words in ("For Matt, Aglaia, and Richard", "Part music programming, part DAW"):
            self.assertIn(words, said)
        with unittest.mock.patch.object(ui.mac, "version", lambda: "1.2.3"):
            self.assertIn("Version 1.2.3", ui.About(self.w).words[0].text())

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


class Unsaved(unittest.TestCase):
    """The question put before a changed project is closed or replaced."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from tesserae import ui
        cls.ui, cls.app = ui, QApplication.instance() or QApplication([])

    def setUp(self):
        import tempfile
        self.kept = tempfile.TemporaryDirectory()
        self.dir = Path(self.kept.name)
        self.w = self.ui.Main(None, sound=False)
        self.w.show()
        self.cell = self.w.project.tracks[0], self.w.project.sections[0]
        self.files = self.ui.QFileDialog.getSaveFileName, self.ui.QMessageBox.warning
        self.named, self.warned = "", []
        self.ui.QFileDialog.getSaveFileName = lambda *a: (self.named, "")
        self.ui.QMessageBox.warning = lambda *a: self.warned.append(a[2])

    def tearDown(self):
        self.ui.QFileDialog.getSaveFileName, self.ui.QMessageBox.warning = self.files
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()
        self.kept.cleanup()

    def edit(self, code="note(0)"):
        self.w.select(("cell", self.cell[0].id, self.cell[1].id))
        self.w.editor.setPlainText(code)
        self.assertNotEqual(self.w.project.to_json(), self.w.saved)

    def answer(self, act, does):
        """What act( ) gives, with does(the question) done while it is up."""
        from PySide6.QtCore import QTimer
        self.box = None
        def go():
            self.box = box = self.app.activeModalWidget()
            box.activateWindow()
            self.assertTrue(QTest.qWaitForWindowActive(box))        # its keys work once it is in front
            self.words = [x.text() for x in box.said]
            self.buttons = {k: b.text() for k, b in box.buttons.items()}
            try:
                does(box)
            finally:
                if box.isVisible():
                    box.reject()
        QTimer.singleShot(0, go)
        got = act()
        self.assertIsNotNone(self.box, "nothing was asked")
        return got

    def test_answers(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        w = self.w
        key = lambda k, m=Qt.NoModifier: lambda box: QTest.keyClick(box, k, m)
        press = lambda name: lambda box: box.buttons[name].click()
        self.assertTrue(w.confirm_discard())                # nothing has changed, so nothing is asked
        self.edit()
        for does in (press("stay"), key(Qt.Key_Escape), lambda box: box.close()):
            self.assertFalse(self.answer(w.confirm_discard, does))
        self.assertEqual(self.words, ["Save this project before closing it?", "It has not been saved, and will be lost if you don’t."])
        self.assertEqual(self.buttons, {"save": "Save…", "lose": "Don’t Save", "stay": "Cancel"})
        self.assertFalse(self.answer(w.confirm_discard, key(Qt.Key_Return)))        # no name was given, so it is not closed
        self.assertIsNone(w.path)
        split = [a for a in w.findChildren(self.ui.QAction) if a.shortcut() == self.ui.Question.APART]
        self.assertEqual(len(split), 1)
        def lose(box):
            self.assertTrue(split[0].shortcut().isEmpty())  # or on a Mac the menu would take it
            key(Qt.Key_D, Qt.ControlModifier)(box)
            for _ in range(100):                            # it is seen to be pressed first
                if box.isVisible():
                    QTest.qWait(20)
        self.assertTrue(self.answer(w.confirm_discard, lose))
        self.assertEqual(split[0].shortcut(), self.ui.Question.APART)
        self.named = str(self.dir / "song")
        self.assertTrue(self.answer(w.confirm_discard, key(Qt.Key_Return)))
        self.assertEqual(w.path, self.named + ".tesserae")
        self.assertIn("note(0)", Path(w.path).read_text())
        self.edit("note(5)")
        self.assertTrue(self.answer(w.confirm_discard, press("save")))
        self.assertEqual((self.words[0], self.buttons["save"]), ("Save “song” before closing it?", "Save"))
        self.assertIn("note(5)", Path(w.path).read_text())

    def test_the_window_opens_to_fit_the_screen(self):
        room = self.w.screen().availableGeometry()
        self.w.open_to_fit()
        self.app.processEvents()
        self.assertTrue(self.w.isMaximized())
        self.assertTrue(room.contains(self.w.geometry()))
        self.assertTrue(room.contains(self.w.normalGeometry()), "and so does the size it goes back to")

    def test_a_question_brings_it_back_from_the_dock_as_large_as_it_was(self):
        self.w.open_to_fit()
        self.w.showMinimized()
        shown = []
        self.ui.QTimer.singleShot(100, lambda: (shown.append((self.w.isMinimized(), self.w.isMaximized())), self.app.activeModalWidget().reject()))
        self.w.ask("Well?", "", {"yes": "Yes", "no": "No"}, "yes")
        self.assertEqual(shown, [(False, True)])

    def test_a_failed_save_closes_nothing(self):
        w = self.w
        self.edit()
        self.named = str(self.dir / "nowhere" / "song")
        self.assertFalse(self.answer(w.close, lambda box: box.buttons["save"].click()))
        self.assertIn("could not be saved", self.warned[0])
        self.assertTrue(w.isVisible())
        self.assertIsNone(w.path)                           # there is no such file, so it is not this project's
        self.assertEqual(w.project.cell(*self.cell), "note(0)")

    def test_what_is_about_to_happen(self):
        w = self.w
        stay = lambda box: box.buttons["stay"].click()
        self.edit()
        self.answer(w.new, stay)
        self.assertEqual(self.words[0], "Save this project before starting a new one?")
        self.answer(w.open_dialog, stay)
        self.assertEqual(self.words[0], "Save this project before opening another?")
        self.answer(lambda: w.open(str(self.dir / "tune.tesserae")), stay)
        self.assertEqual(self.words[0], "Save this project before opening “tune”?")
        self.answer(lambda: w.open_lesson(2), stay)
        self.assertEqual(self.words[0], "Save this project before opening a lesson?")
        self.assertIsNone(w.lesson)                         # it stayed where it was
        self.assertEqual(w.project.cell(*self.cell), "note(0)")
        self.answer(lambda: w.open_lesson(2), lambda box: box.buttons["lose"].click())
        self.assertEqual(w.lesson, 2)
        w.project.tempo += 1
        def again(box):
            self.assertFalse(w.close())                     # asked to quit meanwhile: no second question
            stay(box)
        self.answer(w.next_lesson, again)
        self.assertEqual(self.words[0], "Save your version of this lesson before opening a lesson?")
        self.assertEqual(w.lesson, 2)

    def test_balanced(self):
        """The same on the left as on the right, with buttons of one size and even gaps, however long the words."""
        for more in ("Short.", "Long enough that it has to go over more than one line of the question, whatever its size. " * 2):
            for choices in ({"a": "Save", "b": "Don’t Save", "c": "Cancel"}, {"a": "Recover", "c": "Not Now"}):
                def look(box):
                    self.app.processEvents()
                    row = sorted((b.geometry() for b in box.buttons.values()), key=lambda r: r.x())
                    self.assertLessEqual(max(r.width() for r in row) - min(r.width() for r in row), 1)
                    gaps = [b.x() - a.x() - a.width() for a, b in zip(row, row[1:])]
                    self.assertLessEqual(max(gaps) - min(gaps), 1)
                    left, right = row[0].x(), box.width() - row[-1].x() - row[-1].width()
                    self.assertEqual((left, left), (right, box.height() - row[0].y() - row[0].height()))
                    one, two = (x.geometry() for x in box.said)
                    self.assertEqual((one.x(), two.x(), one.width()), (left, left, box.width() - 2 * left))
                    self.assertEqual(two.height(), box.said[1].heightForWidth(two.width()))
                self.answer(lambda: self.w.ask("Something to be sure of?", more, choices, "a", apart="b" if "b" in choices else None), look)

    def test_yes_or_no(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        for sure in (True, False):
            got = self.answer(lambda: self.w.asked("Really?", "It cannot be undone.", "Delete", "Cancel", sure=sure),
                              lambda box: QTest.keyClick(box, Qt.Key_Return))
            self.assertEqual(got, sure)
        self.assertFalse(self.answer(lambda: self.w.asked("Really?", "", "Yes", "No"), lambda box: QTest.keyClick(box, Qt.Key_Escape)))


if __name__ == "__main__":
    unittest.main()
