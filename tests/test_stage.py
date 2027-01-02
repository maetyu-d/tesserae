"""The stage: the window for an audience. It is off until asked for, shows the code and the notes as they play, and
changes nothing."""
import dataclasses
import os
import sys
import time
import types
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
from tesserae import stage  # noqa: E402
try:
    from PySide6.QtCore import QEvent, QSettings, Qt
    from PySide6.QtGui import QKeyEvent, QTextCursor
    from PySide6.QtWidgets import QApplication
    from tesserae import ui
    QT = True
except ImportError:
    QT = False


class Parts(unittest.TestCase):
    """What the picture is worked out from, with no window."""

    def test_long_lines_carry_on_underneath_and_lose_nothing(self):
        code = "// a\nplay(line, beats: 8) | rest(8) | fx(\\delay, beats: 3/4) | play(line.first(3))\n\nnote(0)"
        lines = stage.wrapped(code, 30)
        self.assertEqual([text for i, _, text, _ in lines if i == 1],
                         ["play(line, beats: 8) | ", "rest(8) | ", "fx(\\delay, beats: 3/4) | ", "play(line.first(3))"])
        self.assertEqual([indent for i, _, _, indent in lines if i == 1], [0, 2, 2, 2])
        for i, start, text, _ in lines:                 # each piece is where it says it is in the code
            self.assertEqual(code[start:start + len(text)], text)
        self.assertEqual("".join(text for i, _, text, _ in lines if i == 1), code.split("\n")[1])
        self.assertEqual([i for i, *_ in stage.wrapped(code, 200)], [0, 1, 2, 3])
        for wide in (1, 2, 3, 9):                       # however narrow, every letter is there once
            self.assertEqual("".join(text for *_, text, _ in stage.wrapped("abc def|ghi  jklmnopqrstuvwxyz", wide)),
                             "abc def|ghi  jklmnopqrstuvwxyz")

    def test_a_block_stands_while_its_note_sounds_and_then_sinks(self):
        row = stage.Row("a", "#ffffff", notes=((0.0, 1.0), (2.0, 0.25), (-0.5, 0.25)))

        def up(at, still=False):
            found = stage.heights(row, stage.Scene(rows=(row,), beats=4.0, steps=16, at=at, still=still))
            return {column: high for column, (high, _) in found.items()}
        self.assertEqual(up(None), {0: 0.0, 8: 0.0})                   # at rest every note of the bar lies flat
        self.assertEqual(up(0.5)[0], 1.0)                              # held
        self.assertEqual(up(0.5)[8], 0.0)                              # still to come
        self.assertTrue(0 < up(1.5)[0] < up(1.2)[0] < 1)               # sinking
        self.assertGreater(up(3.9)[0], 0.05)                           # and still in sight as the bar ends
        self.assertTrue(0 < up(0.2)[14] < 1)                           # the end of the bar before is still sinking
        self.assertNotIn(14, up(3.9))                                  # and then it is gone
        self.assertEqual(up(2.1)[8], 1.0)
        self.assertEqual(up(0.9, still=True), {0: 1.0, 8: 0.0})        # reduced motion: lit for its beat, no sinking
        self.assertEqual(up(1.1, still=True), {0: 0.0, 8: 0.0})
        scene = stage.Scene(rows=(row,), beats=4.0, steps=16, at=0.5)
        self.assertEqual({c: beat for c, (_, beat) in stage.heights(row, scene).items()}, {0: 0.0, 8: 2.0, 14: -0.5})

    def test_a_louder_note_stands_taller(self):
        place = lambda db: (db + 48.0) / 54.0                           # where a meter puts it along its bar
        self.assertAlmostEqual(stage.loudness(place(0)), 1.0)
        self.assertAlmostEqual(stage.loudness(place(-36)), 0.2)
        self.assertAlmostEqual(stage.loudness(place(-18)), 0.6)
        self.assertEqual(stage.loudness(0.0), stage.loudness(place(-36)))       # under that, as low as it goes
        self.assertEqual(stage.loudness(1.0), 1.0)                      # and over full scale no taller

    def test_code_shares_the_window(self):
        self.assertEqual(stage.shares([1, 1, 2], 10), [1, 1, 2])        # room for all of it
        self.assertEqual(stage.shares([1, 9, 9], 9), [1, 4, 4])         # the short whole, the long sharing the rest
        self.assertEqual(stage.shares([20, 1, 2, 1], 8), [4, 1, 2, 1])
        self.assertEqual(stage.shares([5, 5, 5], 2), [1, 1, 1])         # never none
        self.assertEqual(stage.shares([], 4), [])


@unittest.skipUnless(QT, "PySide6 is not installed")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        QSettings(os.environ["TESSERAE_SETTINGS"], QSettings.IniFormat).clear()
        self.w = ui.Main(str(ROOT / "examples" / "10-rooms.tesserae"), sound=False)
        self.w.tick.stop()
        self.w.show()
        p = self.w.project
        self.lead = next(t for t in p.tracks if t.name == "lead")
        self.dub = next(s for s in p.sections if s.name == "Dub")
        self.w.select(("cell", self.lead.id, self.dub.id))
        self.app.processEvents()

    def tearDown(self):
        self.w.player = None
        self.w.watch.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def open(self, wide=1280, high=720):
        self.w.show_stage.trigger()
        self.w.stage.resize(wide, high)
        self.app.processEvents()
        return self.w.stage

    def play(self, beat, section=None):
        """Stand the song at a beat of a section, the Dub section unless another is given, as if it were playing."""
        w, at = self.w, float(self.w.score.first(section or self.dub).start) + beat
        w.player = types.SimpleNamespace(position=at, playing=True, retime=lambda *_, **__: None, stop=lambda: None, pump=lambda: None)
        w.show_playheads(at)
        w.show_effects(at)
        w.show_where(at)
        if w.stage:
            w.stage.drawn_at = 0.0
            w.stage.frame()
            self.app.processEvents()

    def test_it_is_off_until_asked_for_and_never_opens_by_itself(self):
        w = self.w
        self.assertIsNone(w.stage)
        self.assertFalse(w.show_stage.isChecked())
        self.assertEqual(w.show_stage.shortcut().toString(), "Ctrl+Shift+P")
        before = w.project.to_json()
        st = self.open()
        self.assertTrue(st.isVisible() and w.show_stage.isChecked())
        self.assertEqual(st.windowTitle(), "tesserae — Stage")
        self.play(18.6)
        self.assertEqual(w.project.to_json(), before)          # it only shows
        w.show_stage.trigger()
        self.app.processEvents()
        self.assertIsNone(w.stage)
        self.open().close()                                    # shut from its own window: the menu follows
        self.app.processEvents()
        self.assertIsNone(w.stage)
        self.assertFalse(w.show_stage.isChecked())
        self.open()
        other = ui.Main(None, sound=False)                     # a window opened later does not come with a stage
        self.assertIsNone(other.stage)
        self.assertFalse(other.show_stage.isChecked())
        other.tick.stop()
        other.watch.stop()
        other.close()
        other.deleteLater()

    def test_closing_the_main_window_closes_it(self):
        st = self.open()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.app.processEvents()
        self.assertIsNone(self.w.stage)
        try:
            self.assertFalse(st.isVisible())
        except RuntimeError:            # already cleared away
            pass

    def test_what_it_shows_while_the_song_plays(self):
        w = self.w
        self.open()
        self.play(18.6)
        s = w.stage.scene
        code = w.project.cell(self.lead, self.dub)
        self.assertEqual(s.title, "tesserae · 10-rooms · Dub")
        colours = {r.name: r.colour for r in s.rows}
        self.assertEqual([r.name for r in s.rows], [t.name for t in w.project.tracks])
        self.assertEqual([q.name for q in s.panels], [t.name for t in w.project.tracks if w.project.cell(t, self.dub).strip()])
        self.assertGreater(len(s.panels), 3)                   # every track's code, each under its name
        for q in s.panels:
            self.assertEqual(q.code, w.project.cell(next(t for t in w.project.tracks if t.name == q.name), self.dub).rstrip("\n"))
            self.assertEqual(q.colour, colours[q.name])
            self.assertIsNone(q.cursor)
            self.assertTrue(all(0 <= a < b <= len(q.code) and q.code[a:b].strip() for a, b, _ in q.lit))
        lead = next(q for q in s.panels if q.name == "lead")
        self.assertEqual(lead.code, code.rstrip("\n"))
        self.assertEqual([code[a:b] for a, b, _ in lead.lit], ["rest(29/2)"])
        self.assertEqual(lead.lit[0][2], colours["lead"])      # lit in its own track's colour
        self.assertEqual([line for line, _ in lead.effects], [1])      # the echo is running
        kicks = next(q for q in s.panels if q.name == "kick")
        self.assertEqual([kicks.code[a:b] for a, b, _ in kicks.lit], ["play(kicks)"])
        self.assertEqual(kicks.lit[0][2], colours["kick"])
        self.assertAlmostEqual(s.origin, float(w.score.first(self.dub).start) + 16.0)
        says = {r.name: r.says for r in s.rows}
        self.assertEqual(says["kick"], "play(kicks)")
        self.assertEqual(says["lead"], "rest(29/2)")
        self.assertEqual((s.beats, s.steps), (4.0, 16))
        self.assertAlmostEqual(s.at, 2.6, places=2)            # beat 18.6 is 2.6 into its bar
        self.assertEqual([name for name, lit in s.form if lit], ["Dub"])
        self.assertIn("bpm", s.where)
        self.assertFalse(s.still)
        kick = next(r for r in s.rows if r.name == "kick")
        self.assertTrue(kick.notes and all(-4 <= b < 4 for b, *_ in kick.notes))
        self.assertTrue(any(up > 0 for up, _ in stage.heights(kick, s).values()))
        self.assertTrue(w.stage.standing())
        self.assertFalse(w.stage.moving().isEmpty())

    def test_while_it_plays_the_code_follows_the_song(self):
        w, p = self.w, self.w.project
        st = self.open()
        self.assertTrue(w.stage_follow.isChecked())                    # unless turned off
        st.frame()
        only, = st.scene.panels                                        # at rest: the editor's code, and its cursor
        self.assertEqual((only.name, only.code), ("", w.editor.toPlainText()))
        self.assertIsNotNone(only.cursor)
        lit = 0
        for section in p.sections:
            if not w.score.first(section):
                continue
            self.play(0.5, section)
            s = st.scene
            self.assertEqual([(q.name, q.code) for q in s.panels],
                             [(t.name, p.cell(t, section).rstrip("\n")) for t in p.tracks if p.cell(t, section).strip()],
                             section.name)
            self.assertEqual(s.title, f"tesserae · 10-rooms · {section.name}")
            self.assertTrue(all(q.cursor is None for q in s.panels))
            self.assertEqual([name for name, on in s.form if on], [section.name])
            for q in s.panels:
                self.assertTrue(all(0 <= a < b <= len(q.code) and q.code[a:b].strip() for a, b, _ in q.lit))
                lit += len(q.lit)
            st.grab()
        self.assertGreater(lit, 0)
        self.assertEqual(w.selection, ("cell", self.lead.id, self.dub.id))       # the selection is left alone
        self.assertEqual(w.editor.toPlainText(), p.cell(self.lead, self.dub))
        wear = next(x for x in p.sections if x.name == "Wear")
        w.stage_follow.trigger()                                       # turned off: it stays on the editor's code
        self.play(0.5, wear)
        only, = st.scene.panels
        self.assertEqual((only.name, only.code), ("", p.cell(self.lead, self.dub)))
        self.assertEqual(st.scene.title, "tesserae · 10-rooms · lead × Dub")
        self.assertIsNotNone(only.cursor)
        self.assertEqual(only.lit, ())
        self.assertFalse(w.settings.value("stage/follow", True, type=bool))
        other = ui.Main(None, sound=False)                             # and that is remembered
        self.assertFalse(other.stage_follow.isChecked())
        other.tick.stop()
        other.watch.stop()
        other.close()
        other.deleteLater()
        w.stage_follow.trigger()
        self.play(0.5, wear)
        self.assertIn(("lead", p.cell(self.lead, wear).rstrip("\n")), [(q.name, q.code) for q in st.scene.panels])

    def test_following_leaves_out_empty_cells_and_stays_on_the_form(self):
        w, p = self.w, self.w.project
        st = self.open()
        p.set_cell(self.lead, self.dub, "")
        w.changed()
        self.play(18.6)
        self.assertNotIn("lead", [q.name for q in st.scene.panels])    # nothing written: nothing shown
        self.assertIn("lead", [r.name for r in st.scene.rows])         # though it keeps its row
        w.select(("setup",))                                           # whatever is selected, it is the song's
        p.set_cell(self.lead, self.dub, "note(0, step: 1)")
        w.changed()
        self.play(18.6)
        lead = next(q for q in st.scene.panels if q.name == "lead")
        self.assertEqual([lead.code[a:b] for a, b, _ in lead.lit], ["note(0, step: 1)"])
        self.assertEqual(st.scene.title, "tesserae · 10-rooms · Dub")
        w.select(("form",))                                            # but the form is the form: it is lit as it goes
        self.play(18.6)
        only, = st.scene.panels
        self.assertEqual((only.name, only.code), ("", p.form))
        self.assertEqual(st.scene.title, "tesserae · 10-rooms · form")
        self.assertTrue(only.lit)
        self.assertIsNone(only.cursor)

    def test_following_shows_a_rule_where_the_cell_is_empty(self):
        w = ui.Main(str(ROOT / "examples" / "15-rules.tesserae"), sound=False)
        w.tick.stop()
        w.show()
        p = w.project
        arp = next(t for t in p.tracks if t.name == "arp")
        part = next(q for q in w.score.parts if w.score.result(arp, q.section, q).rule)
        w.select(("track", arp.id))
        w.show_stage.trigger()
        self.app.processEvents()
        w.player = types.SimpleNamespace(position=float(part.start) + 0.1, playing=True, retime=lambda *_, **__: None, stop=lambda: None, pump=lambda: None)
        w.stage.frame()
        s = w.stage.scene
        mine = next(q for q in s.panels if q.name == "arp")
        self.assertEqual(mine.code, arp.code.rstrip("\n"))
        self.assertEqual(s.title, f"tesserae · 15-rules · {part.section.name}")
        self.assertTrue(mine.lit and all(arp.code[a:b].strip() for a, b, _ in mine.lit))
        w.stage.grab()
        w.player = None
        w.watch.stop()
        w.saved = p.to_json()
        w.close()
        w.deleteLater()

    def test_at_rest_the_notes_lie_flat(self):
        st = self.open()
        st.frame()
        s = st.scene
        self.assertIsNone(s.at)
        self.assertIsNone(s.origin)
        self.assertEqual(s.panels[0].lit, ())
        self.assertEqual((st.cycles, len(st.marks)), ([], 0))
        self.assertFalse(any(name for name, lit in s.form if lit))
        self.assertEqual(st.standing(), [])
        self.assertTrue(st.moving().isEmpty())
        self.assertTrue(all(r.says == "" for r in s.rows))
        self.assertTrue(any(r.notes for r in s.rows))

    def test_typing_shows_at_once_and_a_mistake_is_shown(self):
        w = self.w
        st = self.open()
        w.editor.setFocus()
        c = w.editor.textCursor()
        c.movePosition(QTextCursor.End)
        w.editor.setTextCursor(c)
        w.editor.insertPlainText(" | note(0)")
        st.frame()                                             # no waiting for the field's pace
        self.assertTrue(st.scene.panels[0].code.endswith(" | note(0)"))
        self.assertEqual(st.scene.panels[0].cursor, len(st.scene.panels[0].code))
        self.assertEqual(st.scene.panels[0].problem, "")
        w.editor.insertPlainText(" | nope(")
        w.debounce.timeout.emit()                              # the pause after typing, over
        st.frame()
        self.assertTrue(st.scene.panels[0].problem)
        self.assertEqual(st.scene.panels[0].problem, w.status.text())
        st.grab()
        w.select(("form",))
        st.frame()
        self.assertEqual(st.scene.title, "tesserae · 10-rooms · form")
        self.assertEqual(st.scene.panels[0].code, w.project.form)

    def test_a_muted_track_has_no_notes(self):
        w = self.w
        st = self.open()
        st.frame()
        self.assertTrue(next(r for r in st.scene.rows if r.name == "kick").notes)
        next(t for t in w.project.tracks if t.name == "kick").mute = True
        w.changed()
        st.frame()
        self.assertEqual(next(r for r in st.scene.rows if r.name == "kick").notes, ())

    def test_nothing_is_drawn_again_while_nothing_changes(self):
        st = self.open()
        self.play(18.6)
        drawn = st.frames
        for _ in range(5):
            st.drawn_at = 0.0
            st.frame()
            self.app.processEvents()
        self.assertEqual(st.frames, drawn)
        self.play(18.7)
        self.assertEqual(st.frames, drawn + 1)
        self.w.player.position += 0.05
        st.drawn_at = time.monotonic() + 60                    # drawn a moment ago: the field keeps to its pace
        st.frame()
        self.app.processEvents()
        self.assertEqual(st.frames, drawn + 1)

    def test_the_looks_are_kept_and_each_draws(self):
        w = self.w
        st = self.open(640, 360)
        self.play(18.6)
        items = {a.text(): a for a in w.findChildren(type(w.show_stage)) if a.text()}
        for text in ("Code and Blocks", "Code Only", "Blocks Only", "Light Cycles Only", "Lines Only",
                     "Trails That Fade", "Trails That Stay", "No Light Cycles", "Colour", "White on Black", "Small Text", "Medium Text",
                     "Large Text", "Full Screen"):
            self.assertIn(text, items)
        self.assertTrue(items["Code and Blocks"].isChecked() and items["Colour"].isChecked() and items["Medium Text"].isChecked())

        def picture():
            self.app.processEvents()
            return st.grab().toImage()

        def coloured(image):
            return any(len({image.pixelColor(x, y).red(), image.pixelColor(x, y).green(), image.pixelColor(x, y).blue()}) > 1
                       for x in range(0, image.width(), 3) for y in range(0, image.height(), 3))
        both = picture()
        self.assertTrue(coloured(both))
        items["White on Black"].trigger()
        mono = picture()
        self.assertFalse(coloured(mono))                       # nothing but white, greys and black
        self.assertLessEqual(mono.pixelColor(2, 2).lightness(), 0x16)          # on black, but for the floor's faint lines
        items["Code Only"].trigger()
        self.assertIsNone(st.geometry_of())
        code = picture()
        items["Blocks Only"].trigger()
        blocks = picture()
        self.assertNotEqual(code, blocks)
        self.assertNotEqual(code, mono)
        items["Large Text"].trigger()
        self.assertEqual((st.shows, st.colours, st.text), ("blocks", "mono", "large"))
        self.assertEqual({k: w.settings.value("stage/" + k) for k in ("shows", "colours", "text")},
                         {"shows": "blocks", "colours": "mono", "text": "large"})
        for wide, high in ((480, 270), (1920, 1080), (900, 1400)):         # any shape of screen
            st.resize(wide, high)
            for shows in stage.SHOWS:
                w.set_stage("shows", shows)
                self.assertEqual(picture().width(), wide)
        w.set_stage("shows", "blocks")
        w.show_stage.trigger()
        self.app.processEvents()
        self.assertEqual(self.open().shows, "blocks")          # the next time it is opened, it looks the same

    def test_reduced_motion_holds_the_blocks_still(self):
        w = self.w
        w.set_access("motion", True)
        st = self.open()
        self.play(18.6)
        s = st.scene
        self.assertTrue(s.still)
        self.play(18.9)
        self.assertEqual(st.scene.at, s.at)                    # the playhead moves once a beat
        self.play(19.1)
        self.assertNotEqual(st.scene.at, s.at)
        s = st.scene
        self.assertTrue(all(up in (0.0, 1.0) for r in s.rows for up, _ in stage.heights(r, s).values()))
        self.assertEqual({st.rise(up, loud)[0] for up in (0.0, 0.5, 1.0) for loud in (0.2, 1.0)}, {0.28})  # one height, whatever sounds
        for beat in (19.3, 19.6, 20.1, 20.6):                  # and no light cycles set out
            self.play(beat)
        self.assertEqual((st.cycles, len(st.marks)), ([], 0))
        w.set_access("motion", False)

    def test_its_own_keys(self):
        w = self.w
        st = self.open()
        played = []
        w.toggle_play = lambda: played.append(1)

        def press(key):
            QApplication.sendEvent(st, QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier))
            self.app.processEvents()
        press(Qt.Key_Space)
        self.assertEqual(played, [1])
        press(Qt.Key_F)
        self.assertTrue(st.isFullScreen())
        press(Qt.Key_Escape)                                   # first out of full screen
        self.assertTrue(st.isVisible() and not st.isFullScreen())
        press(Qt.Key_Escape)                                   # and then shut
        self.assertIsNone(w.stage)
        self.assertFalse(w.show_stage.isChecked())
        st = self.open()                                       # the menus' keys are its keys too
        self.assertIn(w.show_stage, st.actions())
        self.assertTrue(all(a in st.actions() for a in w.findChildren(type(w.show_stage)) if not a.shortcut().isEmpty()))

    def test_a_long_cell_keeps_the_typing_on_show(self):
        w = self.w
        st = self.open(640, 360)
        w.editor.setPlainText("\n".join(f"note({i})" for i in range(60)))
        c = w.editor.textCursor()
        c.movePosition(QTextCursor.End)
        w.editor.setTextCursor(c)
        st.frame()
        self.app.processEvents()
        st.grab()
        first = lambda: next(iter(st.firsts.values()))
        self.assertGreater(first(), 30)
        self.assertTrue(any(line[7] for line in st.lay()["lines"]) is False)        # the end is on show: no more below
        c.movePosition(QTextCursor.Start)
        w.editor.setTextCursor(c)
        st.frame()
        self.app.processEvents()
        st.grab()
        self.assertEqual(first(), 0)
        self.assertTrue(st.lay()["lines"][-1][7])                # and now there is more below, and it says so

    def test_the_field_takes_the_room_the_code_leaves(self):
        w = self.w
        st = self.open()
        w.select(("cell", next(t for t in w.project.tracks if t.name == "kick").id, self.dub.id))
        st.frame()
        short = st.geometry_of()[0]                            # a line of code: the field has most of the window
        self.assertGreater((st.scene.steps + len(st.scene.rows)) * short, 1280 * 0.6)
        w.editor.setPlainText("\n".join("note(0, step: 1/2, accent: [1, 0.5]) | rest(4)" for _ in range(12)))
        st.frame()
        self.assertLess(st.geometry_of()[0], short)            # a page of it: less
        for wide, high in ((1280, 720), (640, 360), (1920, 1080), (1000, 1300)):
            st.resize(wide, high)
            for beat in (None, 18.6):                          # one piece of code, and every track's
                if beat is None:
                    w.player = None
                    st.frame()
                else:
                    self.play(beat)
                a, b, ox, oy = st.geometry_of()
                n, r = st.scene.steps, len(st.scene.rows)
                self.assertGreater(ox, 0)
                self.assertLessEqual(ox + (n + r) * a, wide + 1)            # all of it is in the window
                self.assertGreaterEqual(oy - n * b - stage.TALL * a, 0)
                self.assertLessEqual(oy + r * b, high)
                if (n + r) * a > wide * 0.37:                               # and unless it is at its smallest, clear of the code
                    for x, y in st.lay()["ends"]:
                        self.assertFalse(x > ox and y > oy - (min(x, ox + n * a) - ox) / 2.0 - stage.TALL * a * 0.85 + 1,
                                         (wide, high, beat, x, y))
                st.grab()

    def test_the_field_keeps_its_size_while_the_code_scrolls(self):
        st = self.open(1000, 560)
        shapes, firsts = set(), set()
        for i in range(int(self.w.score.first(self.dub).beats)):
            self.play(i + 0.1)
            shapes.add(st.geometry_of())
            firsts.add(tuple(line[4] for line in st.lay()["lines"]))
        self.assertGreater(len(firsts), 1)                     # it did scroll
        self.assertEqual(len(shapes), 1)

    def test_many_tracks_of_code_share_the_height(self):
        st = self.open(640, 360)
        self.play(18.6)
        lay = st.lay()
        self.assertEqual(sorted({line[0] for line in lay["lines"]}), list(range(len(st.scene.panels))))     # each has a line
        self.assertLess(max(y for _, y, *_ in lay["lines"]) + lay["pitch"], 360)
        self.assertEqual(sum(1 for line in lay["lines"] if line[6]), len(st.scene.panels))                  # and its name
        for k, q in enumerate(st.scene.panels):                # what is lit is among the lines shown
            if q.lit:
                starts = [(line[4], line[4] + len(line[5])) for line in lay["lines"] if line[0] == k]
                self.assertTrue(any(a <= q.lit[0][0] < b for a, b in starts), q.name)

    def test_a_block_is_as_tall_as_its_note_was_loud(self):
        w = self.w
        st = self.open()
        levels = {}
        w.server, w.read_levels = object(), lambda: None       # a sound with nothing behind it but these levels
        w.level = lambda key: (levels.get(key[1], -60.0), 0.0)
        kick = next(t for t in w.project.tracks if t.name == "kick")
        y = w.project.tracks.index(kick)
        levels[kick.id] = -3.0
        self.play(16.02)                                       # the kick sounds, loud
        levels[kick.id] = -40.0
        self.play(16.6)                                        # and has died away: its block has not shrunk with it
        loud = {(x, row): loud for x, row, _, loud in st.standing()}
        self.assertAlmostEqual(loud[0, y], stage.loudness((48 - 3) / 54.0), places=1)
        self.assertGreater(st.rise(1.0, loud[0, y])[0], st.rise(1.0, stage.loudness(0.0))[0] * 2)
        self.assertTrue(st.hits)
        self.play(0.1)                                         # played again from the start: nothing is remembered
        self.assertFalse(any(beat > float(w.score.first(self.dub).start) + 1 for _, beat in st.hits))
        w.player = None
        st.frame()
        self.assertEqual(st.hits, {})
        w.server = None

    def run_song(self, start=16.0, to=20.0, step=1 / 16, section=None):
        beat, most = start, 0
        while beat < to:
            self.play(beat, section)
            most = max(most, len(self.w.stage.cycles))
            beat += step
        return most

    def test_each_note_sends_out_a_light_cycle(self):
        w = self.w
        st = self.open()
        st.frame()
        self.assertEqual((st.cycles, len(st.marks)), ([], 0))  # at rest, none
        self.assertGreater(self.run_song(), 2)                 # several at once
        self.assertGreater(len(st.marks), 60)                  # and they leave walls
        free = st.free_tiles()
        seen = {}
        for step, a, b, row in st.marks:
            self.assertEqual(abs(a[0] - b[0]) + abs(a[1] - b[1]), 1)        # a tile at a time, never aslant
            self.assertIn(b, free)                                           # never under the code or off the window
            self.assertLess(row, len(st.scene.rows))
            if b in seen:                                                    # never across a wall still alight
                self.assertGreater(step - seen[b], stage.FADES["fade"][2])
            seen[b] = step
        g = st.geometry_of()
        for x, y in st.lay()["ends"]:                          # the code is not run over
            for tile in seen:
                at = st.place(g, tile[0] + .5, tile[1] + .5)
                self.assertFalse(at.x() < x and y - st.lay()["pitch"] < at.y() < y, tile)
        marks = list(st.marks)
        self.play(16.0)                                        # gone back: the floor is clear again
        self.assertEqual(len(st.marks), 0)
        self.assertTrue(st.old)                                # what was there goes over a beat, not at a blow
        self.run_song()
        self.assertIsNone(st.old)
        self.assertEqual(list(st.marks), marks)                # and the song paints the same picture again
        w.player = None                                        # stopped: gone
        st.frame()
        self.assertEqual((st.cycles, len(st.marks), st.old), ([], 0, None))
        self.run_song(to=19.9, step=1 / 5)                              # however seldom the screen is drawn, the same
        self.play(20 - 1 / 16)
        self.assertEqual([m[1:] for m in st.marks], [m[1:] for m in marks])
        w.set_stage("shows", "code")                           # with no field, none
        self.run_song(20.0, 21.0)
        self.assertEqual((st.cycles, len(st.marks)), ([], 0))
        w.set_stage("shows", "cycles")                         # and they are drawn again when the window changes shape
        self.run_song()
        st.resize(900, 600)
        self.app.processEvents()
        self.assertTrue(st.marks)
        st.grab()

    def test_walls_put_out_branches_that_branch(self):
        import math
        w = self.w
        st = self.open()
        w.set_stage("shows", "cycles")
        self.run_song()
        self.assertTrue(st.grown)
        free, most = st.free_tiles(), max(stage.TWIG)
        for mark, twigs in st.grown.items():
            self.assertIn(mark, st.marks)
            first = [t for t in twigs if t[0] == 0]
            self.assertEqual(len(first), 1)                    # one from the wall
            for depth, a, b in twigs:
                self.assertTrue(a[0] == b[0] or a[1] == b[1])  # never aslant
                self.assertLessEqual(abs(a[0] - b[0]) + abs(a[1] - b[1]), most / 2 ** depth + 1e-9)    # each half the last
                self.assertIn((math.floor((a[0] + b[0]) / 2), math.floor((a[1] + b[1]) / 2)), free)    # and none over the code
            wall = (mark[1][0] != mark[2][0], mark[1][1] != mark[2][1])
            for _, a, b in first:                              # they leave the wall square to it
                self.assertEqual((a[0] != b[0], a[1] != b[1]), wall[::-1])
        self.assertEqual({t[0] for twigs in st.grown.values() for t in twigs}, set(range(stage.TWIGS)))
        self.assertLess(len(st.grown), len(st.marks) / 2)      # most walls have none
        for c in st.cycles:                                    # one coming up is drawn again as it does
            if c.get("twigs"):
                self.assertTrue(st.moving().contains(st.twig_rect(st.geometry_of(), c["twigs"]).center()))
        grown = dict(st.grown)
        self.play(16.0)                                        # gone back: they go with their walls
        self.assertEqual(st.grown, {})
        self.run_song()
        self.assertEqual(st.grown, grown)                      # and the same ones come again
        a, b = next((a, b) for x in range(40) for a, b in (((x, 0), (x + 1, 0)), ((0, x), (0, x + 1)))
                    if st.twigs(a, b, 0, lambda tile: True))
        full = st.twigs(a, b, 0, lambda tile: True)
        self.assertEqual(full, st.twigs(a, b, 0, lambda tile: True))
        self.assertNotEqual(full, st.twigs(a, b, 1, lambda tile: True) or None)        # each track's are its own
        shut = st.twigs(a, b, 0, lambda tile: False)           # with a wall on every side they keep to their own tiles
        self.assertTrue(shut)
        for _, c, d in shut:
            self.assertIn((math.floor((c[0] + d[0]) / 2), math.floor((c[1] + d[1]) / 2)), (a, b))
        self.assertLess(len(shut), len(full))
        lit = lambda: (lambda im: sum(im.pixelColor(x, y).alpha() > 0 for x in range(0, im.width(), 3) for y in range(0, im.height(), 3)))(
            st.walls().toImage())
        with_them = lit()
        st.grown, st.trail = {}, None
        self.assertGreater(with_them, lit() * 1.02)            # there is more to see for them
        w.player = None
        st.frame()
        self.assertEqual(st.grown, {})

    def test_how_a_cycle_runs_is_what_its_note_was(self):
        st = self.open()
        rows = lambda level: (stage.Row("a", "#ffffff", level=level),)

        def one(level, hold=0.1, pitch=60.0):
            """How far a cycle goes with the floor to itself, and how many times it turns."""
            st.forget()
            st.scene = stage.Scene(rows=rows(level), beats=4.0, steps=16, at=0.0, origin=0.0)
            st.spawn(0, 0.0, hold, pitch)
            for i in range(1, 700):
                st.heard_at = i / 16
                st.taken = {}                                  # nothing in its way
                st.run(i / 16)
                if not st.cycles:
                    break
            ways = [(b[0] - a[0], b[1] - a[1]) for _, a, b, _ in st.marks]
            return i, sum(1 for a, b in zip(ways, ways[1:]) if a != b) / max(1, len(ways))
        w = self.w
        w.set_stage("shows", "cycles")
        self.assertGreater(one(1.0)[0], one(0.6)[0])           # louder: further
        self.assertGreater(one(0.6)[0], one(0.0)[0])
        self.assertGreater(one(0.0, hold=5.0)[0], one(0.0)[0] * 2)     # and at least as long as it is held
        self.assertGreater(one(1.0, pitch=96.0)[1], one(1.0, pitch=36.0)[1])   # high: turns more often
        st.forget()
        st.scene = stage.Scene(rows=rows(0.8), beats=4.0, steps=16, at=0.0, origin=0.0)
        for pitch in (48.0, 52.0, 55.0, 60.0):                 # a chord's go four ways
            st.spawn(0, 0.0, 1.0, pitch)
        st.run(0.01)
        self.assertEqual(len({c["to"] for c in st.cycles}), 4)

    def test_a_cycle_with_nowhere_to_go_crashes(self):
        st = self.open()
        self.w.set_stage("shows", "cycles")
        st.scene = stage.Scene(rows=(stage.Row("a", "#ffffff"),), beats=4.0, steps=16, at=0.0, origin=0.0)
        st.taken = {tile: 0 for tile in st.free_tiles()}
        st.spawn(0, 0.0, 0.5, 60.0)
        st.heard_at = 0.1
        st.run(0.1)
        self.assertEqual((st.cycles, len(st.marks)), ([], 0))
        self.assertEqual([crashed for *_, crashed in st.bursts], [True])
        self.assertFalse(st.moving().isEmpty())
        st.grab()
        st.heard_at = 1.0
        st.run(1.0)
        self.assertEqual(st.bursts, [])                        # and the flash is over
        st.taken = {to: 0 for to in ((1, 0), (-1, 0), (0, 1), (0, -1), (0, 0))}
        st.spawn(0, 1.0 - 1.0, 1.0, 60.0)                      # only walled in: it sets out from the nearest open floor
        st.run(1.0)
        self.assertEqual(len(st.cycles), 1)
        self.assertTrue(st.marks)

    def test_a_held_note_sets_out_again_when_its_cycle_crashes(self):
        st = self.open()
        self.w.set_stage("shows", "cycles")

        def crash(hold):
            """A note whose cycle is shut in a small yard: the beats at which it was moving."""
            st.forget()
            st.scene = stage.Scene(rows=(stage.Row("a", "#ffffff", level=0.0),), beats=4.0, steps=16, at=0.0, origin=0.0)
            yard = {(x, y) for x in range(-1, 3) for y in range(-1, 2)}
            st.free_tiles = lambda: yard
            st.spawn(0, 0.0, hold, 60.0)
            moving, bursts = [], set()
            for i in range(1, 16 * 24):
                now = st.heard_at = i / 16
                st.run(now)
                if any(c["to"] for c in st.cycles):
                    moving.append(now)
                bursts |= {b[0] for b in st.bursts}
                if i % 40 == 0:
                    st.grab()
            return moving, bursts
        moving, bursts = crash(0.25)                           # a short one crashes and is done with
        self.assertEqual(len(bursts), 1)
        self.assertLess(max(moving), 2)
        moving, bursts = crash(20.0)                           # a long one tries again once the walls have faded
        self.assertGreater(max(moving), 16)
        self.assertGreater(len(bursts), 1)
        self.assertLess(max(moving), 20.5)                     # until the note is over
        self.assertEqual(st.cycles, [])
        del st.free_tiles

    def test_walls_that_have_faded_leave_nothing_behind(self):
        st = self.open(640, 360)
        self.w.set_stage("shows", "cycles")
        st.scene = stage.Scene(rows=(stage.Row("a", "#ffffff"),), beats=4.0, steps=16, at=0.0, origin=0.0)
        st.spawn(0, 0.0, 1.0, 60.0)
        lit = lambda: (lambda im: sum(im.pixelColor(x, y).alpha() > 0 for x in range(0, im.width(), 2) for y in range(0, im.height(), 2)))(
            st.walls().toImage())
        for i in range(1, 8 * 24):
            st.heard_at = i / 8
            st.run(i / 8)
            shown = lit() if i in (24, 8 * 24 - 1) else st.walls() and None
            if i == 24:
                self.assertGreater(shown, 50)
        self.assertEqual((len(st.marks), shown), (0, 0))

    def test_walls_drawn_afresh_look_as_they_did(self):
        st = self.open(640, 360)
        self.w.set_stage("shows", "cycles")
        self.run_song(16.0, 19.5)
        def settled():
            st.walls()
            for _ in range(200):
                if not st.fresh:
                    break
                st.run(st.heard_at)                            # a few at each frame
            self.assertIsNone(st.fresh)
            return st.walls().toImage()
        before = settled()
        st.trail = None
        after = settled()
        apart = [abs(before.pixelColor(x, y).alpha() - after.pixelColor(x, y).alpha())
                 for x in range(0, before.width(), 2) for y in range(0, before.height(), 2)]
        self.assertGreater(sum(before.pixelColor(x, y).alpha() > 20 for x in range(0, 640, 2) for y in range(0, 360, 2)), 200)
        # but for the seams between tiles, and the points where a branch crosses a wall's bright edge
        self.assertLess(sum(d > 40 for d in apart), len(apart) * 0.01)

    def test_trails_can_stay_or_be_turned_off(self):
        w, p = self.w, self.w.project
        st = self.open()
        w.set_stage("trails", "stay")
        w.set_stage("shows", "cycles")
        self.run_song(0.0, 12.0, 1 / 8)
        tiles = [b for _, _, b, _ in st.marks]
        self.assertEqual(len(tiles), len(set(tiles)))          # never across a wall at all
        self.assertLess(st.marks[0][0], st.marks[-1][0] - 70)  # those of three bars ago are still there
        self.assertLessEqual(len(st.marks), max(40, stage.FULL * len(st.free_tiles())))         # but never the whole floor
        wear = next(x for x in p.sections if x.name == "Wear")
        self.assertGreater(float(w.score.first(wear).start), float(w.score.first(self.dub).start))
        self.play(0.0, wear)                                   # a new section has a clean floor
        self.assertLess(len(st.marks), 5)
        self.assertTrue(st.old)
        st.resize(500, 300)                                    # a small floor is soon full: the oldest go, and it carries on
        self.run_song(0.0, 24.0, 1 / 4)
        self.assertTrue(st.marks)
        self.assertLessEqual(len(st.marks), max(40, stage.FULL * len(st.free_tiles())))
        st.grab()
        w.set_stage("shows", "both")
        w.set_stage("trails", "off")
        self.assertEqual((st.cycles, len(st.marks)), ([], 0))
        self.run_song(16.0, 17.0)
        self.assertEqual((st.cycles, len(st.marks)), ([], 0))
        w.set_stage("shows", "cycles")                         # unless they are all there is to show
        self.run_song(17.0, 18.0)
        self.assertTrue(st.marks)
        self.assertEqual(w.settings.value("stage/trails"), "off")

    def test_lines_only_has_no_words_and_nothing_to_say_whose_it_is(self):
        w = self.w
        st = self.open()
        self.assertIn("tesserae", st.windowTitle())
        w.set_stage("shows", "lines")
        self.assertEqual(st.windowTitle(), "Stage")

        def picture():
            image = st.grab().toImage()
            return image.convertToFormat(type(image).Format.Format_RGB32)

        def dark(image):
            return not any(bytes(image.constBits())[i::4].strip(b"\0") for i in (0, 1, 2))
        wrote = []
        for name in ("draw_code", "draw_lines", "block", "box"):
            setattr(st, name, lambda *_, name=name, **__: wrote.append(name))
        self.run_song()
        self.assertGreater(len(st.marks), 60)                  # the trails are there
        self.assertFalse(dark(picture()))
        self.assertEqual(wrote, [])                            # and no code, names or standing blocks
        g, s = st.geometry_of(), st.scene
        image, notes = picture(), {(st.column(b), y) for y, r in enumerate(s.rows) for b, *_ in r.notes if b >= 0}
        self.assertTrue(notes)
        for x, y in notes:                                     # each note is a flat tile where its line sets out
            at = st.place(g, x + .5, y + .5).toPoint()
            self.assertGreater(image.pixelColor(at).lightness(), 10)
        st.cycles, st.bursts = [], []
        st.marks.clear()
        st.trail = st.old = st.fresh = None
        st.scene = dataclasses.replace(s, rows=tuple(dataclasses.replace(r, notes=()) for r in s.rows))
        self.assertTrue(dark(picture()))                       # without them there is nothing else, the playhead included
        w.set_stage("trails", "off")                           # they are all there is to show
        self.run_song(17.0, 18.0)
        self.assertTrue(st.marks)
        for name in ("draw_code", "draw_lines", "block", "box"):
            delattr(st, name)
        w.set_stage("shows", "both")
        self.assertIn("tesserae", st.windowTitle())

    def test_an_empty_project_and_other_metres(self):
        w = ui.Main(None, sound=False)
        w.tick.stop()
        w.show()
        w.show_stage.trigger()
        self.app.processEvents()
        w.stage.frame()
        w.stage.grab()
        for beats in (3, 7, 9, 13):
            w.project.beats_per_bar = beats
            w.changed(structure=True)
            w.stage.drawn_at = 0.0
            w.stage.frame()
            self.assertEqual(w.stage.scene.beats, float(beats))
            self.assertEqual(w.stage.scene.steps, beats * 4 if beats * 4 <= 32 else beats * 2)
            w.stage.grab()
        w.watch.stop()
        w.saved = w.project.to_json()
        w.close()
        w.deleteLater()


if __name__ == "__main__":
    unittest.main()
