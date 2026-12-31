"""What is suggested while code is typed, and the list that shows it."""
import ast
import inspect
import os
import re
import sys
import textwrap
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401
from tesserae import completing, instruments, lang  # noqa: E402
from tesserae.model import Project, Track  # noqa: E402
from tesserae.score import Score  # noqa: E402
try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from tesserae import ui
    QT = True
except ImportError:
    QT = False

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def scene(**more):
    code = "def tune = steps([0, 4])\ndef ping(k, loud) { note(k) }\nfill: note(0) | speedy = 3"
    return completing.Scene(**{**dict(tracks=("kick", "bass"), sections=("Verse", "Chorus"), buses=("drums",), sounds=("piano",),
                                      recordings=("loop",), controls={"amp": 0.1, "cutoff": 800.0}, own=completing.names_in(code),
                                      effects={"reverb": {"mix": 0.3, "room": 0.7}, "duck": {"mix": 1.0, "by": 0.0}, "delay": {"time": 0.4}}), **more})


def words(code, asked=False, after="", **more):
    return [c.name for c in completing.suggest(code, scene(**more), asked, after)[1]]


class What(unittest.TestCase):
    def test_every_name_is_known_and_explained(self):
        self.assertEqual((lang.INSTRUCTIONS | set(lang.FUNCTIONS)) - set(completing.CALLS), set())
        self.assertEqual(set(completing.CALLS) - lang.INSTRUCTIONS - set(lang.FUNCTIONS) - lang.RESERVED, set())
        self.assertEqual((lang.VALUES | {"last"}) ^ set(completing.GIVEN), set())
        self.assertEqual(set(instruments.effects()) - set(completing.EFFECTS), set())
        for name, (_, keys, about) in completing.CALLS.items():
            self.assertTrue(about, name)
            for k in keys.split():
                self.assertIn(k, completing.KEYS, name)

    def test_the_settings_are_the_ones_the_language_reads(self):
        """Read out of the language's own source: the list each instruction hands to take( ) or only( )."""
        checked = 0
        for name, (order, keys, _) in completing.CALLS.items():
            f = getattr(lang.Machine, "do_" + name, None) or getattr(lang.Machine, "make_" + name, None)
            if not f or name in ("echo", "phrase", "bracket", "cloud", "emit", "wait"):
                continue
            tree = ast.parse(textwrap.dedent(inspect.getsource(f)))
            for call in ast.walk(tree):
                if isinstance(call, ast.Call) and getattr(call.func, "attr", "") in ("take", "only") and len(call.args) > 4:
                    self.assertEqual({e.value for e in call.args[4].elts} - set(order.split()) - set(keys.split()), set(), name)
                    self.assertEqual(set(order.split()) - {e.value for e in call.args[4].elts}, set(), name)
                    checked += 1
        self.assertGreater(checked, 20)
        order, keys, _ = completing.CALLS["cloud"]
        self.assertEqual(set(keys.split()), set(lang.Machine.CLOUD) | {"hold"})

    def test_every_phrase_method_is_real(self):
        said = inspect.getsource(lang.Machine.vary)
        for name in completing.PHRASES:
            self.assertIn(f'"{name}"', said)

    def test_where_a_cell_begins(self):
        self.assertEqual(words("re"), ["record", "replay", "rest"])
        self.assertEqual(words("note(0) | > | re"), words("re"))
        self.assertEqual(words("if(chance(30), { no"), ["note"])
        self.assertEqual(words("here: re"), ["record", "replay", "rest"])
        self.assertEqual(words("de"), ["def"])
        self.assertEqual(words("note(0) | de"), [])
        self.assertEqual(words("pi"), ["ping"])
        self.assertEqual(words("a || no"), [])

    def test_settings(self):
        self.assertEqual(words("note(0, st"), ["step:", "steps"])
        self.assertEqual(words("note(0, step: 1, st"), ["steps"])           # given already
        self.assertEqual(words("note(pick(0, 1), cu"), ["cutoff:", "curve"])
        self.assertEqual(words("note(0, amp: cu"), ["curve"])               # after a setting's name comes a value
        self.assertEqual(words("fx(\\duck, b"), ["by:"])                     # one letter is enough for a setting
        self.assertEqual(words("fx(\\reverb, ro"), ["room:", "rot", "round"])
        self.assertEqual(words("fx(\\delay, be")[0], "beats:")
        self.assertEqual(words("ping(lo"), ["loud:"])
        self.assertEqual(words("note(0,\n  st"), ["step:", "steps"])        # open brackets join lines
        self.assertEqual(words("note([0, st"), ["steps"])

    def test_names_after_a_backslash(self):
        self.assertEqual(words("fx(\\"), ["\\delay", "\\duck", "\\reverb"])
        self.assertEqual(words("fx(\\reverb, to: \\"), ["\\all", "\\drums"])
        self.assertEqual(words("fx(\\duck, by: \\"), ["\\kick", "\\bass"])
        self.assertEqual(words("fx(\\imprint, sound: \\"), ["\\piano"])
        self.assertEqual(words("scale(\\mi"), ["\\midi", "\\minor", "\\mixolydian", "\\minorPentatonic"])
        self.assertEqual(words("turn(pick(\\do"), ["\\down", "\\downRight", "\\downLeft"])
        self.assertEqual(words("branch(t == 0, \\le"), ["\\left"])
        self.assertEqual(words("replay(\\"), ["\\loop", "\\piano"])
        self.assertEqual(words("play(from(\\"), ["\\kick", "\\bass"])
        self.assertEqual(words("cell(1, 0).set(\\de"), ["\\degree"])
        self.assertEqual(words("\\"), [])                                     # a mirror
        self.assertEqual(words("note(\\"), [])

    def test_what_a_def_does_with_a_name_says_what_it_may_be(self):
        own = completing.names_in("def cut(tape, list) { replay(tape, slices: 8, order: list) }\ndef dip(who) { fx(\\duck, by: who) }\ndef go(d) = turn(d)")
        self.assertEqual(words("cut(\\", own=own), ["\\loop", "\\piano"])
        self.assertEqual(words("cut(\\loop, \\", own=own), [])
        self.assertEqual(words("dip(\\", own=own), ["\\kick", "\\bass"])
        self.assertIn("\\left", words("go(\\", own=own))

    def test_what_belongs_only_in_some_places(self):
        self.assertEqual((words("vo"), words("vo", place="track")), ([], ["voice"]))
        self.assertEqual((words("tempo(90, be"), words("tempo(90, be", place="section")[0]), (["beat", "beating", "beatsPerBar"], "beats:"))
        self.assertEqual(words("fx(\\duck, by: \\", track="bass"), ["\\kick"])    # a track cannot shape itself

    def test_the_notes_of_a_phrase(self):
        self.assertEqual(words("play(tune.with([5/4, 49, ho"), ["hold:"])
        self.assertEqual(words("phrase([0, 1, cu"), ["cutoff:", "curve"])
        self.assertEqual(words("note([0, cu"), ["curve"])
        self.assertEqual(words("mask([1], { note(0) }, ro"), ["rotate:", "rot", "round"])

    def test_a_short_name_does_not_hide_a_setting(self):
        own = completing.names_in("def mi = 2")
        self.assertEqual(words("fx(\\reverb, mi", own=own), ["mix:"])
        self.assertEqual(words("note(mi", own=own), [])

    def test_every_setting_offered_is_one_the_language_takes(self):
        heads = {"note": "note(0, ", "chord": "chord(0, ", "cloud": "cloud(1, ", "echo": "echo(2, 1/2, { note(0) }, ", "mask": "mask([1], { note(0) }, ",
                 "bracket": "bracket({ note(0) }, ", "record": "record(\\loop, ", "replay": "replay(\\loop, ", "play": "play(steps([0]), ",
                 "steps": "play(steps([0], ", "phrase": "play(phrase([0, 1], ", "arp": "play(arp([0], ", "set": "set(", "scale": "scale([0, 3], ",
                 "gain": "gain(0, ", "accent": "accent([1], ", "swing": "swing(60, ", "walk": "note(walk(", "choose": "note(choose([0], ",
                 "chain": "note(chain(steps([0]), ", "flow": "a: note(0) | flow(a, ", "jump": "a: note(0) | jump(a, "}
        for name, head in heads.items():
            offered = [c for c in completing.suggest(head, scene(), True)[1] if c.kind == "key"]
            self.assertTrue(offered, name)
            for c in offered:
                code = head + c.text + "1"
                r = lang.run([("cell", code + ")" * (code.count("(") - code.count(")")))], lang.Context(length=4, params={"amp": 0.1, "cutoff": 800.0}))
                self.assertNotRegex(str(r.error), "no setting|no control|write mask|echo takes how many", code)

    def test_the_lessons_could_have_been_written_with_it(self):
        """Nearly every word in them is offered at some point while it is typed. What is not is new there, such as a def's blanks."""
        found = many = 0
        library, fx = instruments.scan(), {k: instruments.effect_params(e) for k, e in instruments.effects().items()}
        for path in sorted(EXAMPLES.glob("*.tesserae"))[1::3]:
            p = Project.from_json(path.read_text())
            names = Score(p, library).section_names()
            for place, code in completing.finding.places(p):
                s = completing.scene(p, place, fx, library, names)
                for m in re.finditer(r"(?<![\w\\])\\?[A-Za-z_]\w*", code):
                    line, w = code[code.rfind("\n", 0, m.start()) + 1:m.start()], m.group()
                    if "//" in line or len(w) < 3 or lang.note_name(w) or line.strip() == "def":
                        continue
                    many += 1
                    found += any(w in [c.name.rstrip(":") for c in completing.suggest(code[:m.start() + n], s)[1]]
                                 for n in range(1 if w[0] == "\\" else 2, len(w)))
        self.assertGreater(many, 1000)
        self.assertGreater(found / many, 0.98)

    def test_after_a_dot(self):
        self.assertEqual(words("play(tune.tr"), ["transpose"])
        self.assertIn("mirror", words("play(tune."))
        self.assertEqual(words("cell(1, 0)."), ["get", "replace", "set", "transpose"])
        self.assertEqual(words("fill."), words("cell(1, 0)."))
        self.assertEqual(words("cell(here."), ["offset"])
        self.assertIn("rotate", words("play(tune.mirror()."))
        for code in ("note(0.", "0 | .", "note(0, amp: 0."):
            self.assertEqual(words(code), [])

    def test_where_there_is_nothing_to_say(self):
        for code in ("", "n", "// no", "note(0) // st", "note(0, bar", "note(0", "def tu", "def ping(st", "head 0 1 st", "note(0) st", "3st", "note(0, step: 1/2"):
            self.assertEqual(words(code), [], code)
        self.assertEqual(words("no", after="t"), [])                         # inside a word
        self.assertIn("note", words("", asked=True))
        self.assertEqual(words("note"), ["note"])                            # it still needs its bracket
        self.assertEqual(words("note", after="("), [])

    def test_the_form(self):
        self.assertEqual(words("Intro | ve", form=True), ["Verse"])
        self.assertEqual(words("Verse(on", form=True), ["only:"])
        self.assertEqual(words("Verse(mute: [\\kick, \\", form=True), ["\\kick", "\\bass"])
        self.assertEqual(words("play(choose([\\", form=True), ["\\Verse", "\\Chorus"])
        self.assertEqual(words("no", form=True), [])                          # notes have no place there
        self.assertEqual(words("ti"), [])
        self.assertEqual(words("tempo(ti", form=True), ["times"])

    def test_own_names(self):
        self.assertEqual(words("play(tu"), ["tune"])
        self.assertEqual(words("note(sp"), ["speedy"])
        self.assertEqual(words("def pong(alpha) { note(al"), ["alpha"])
        self.assertEqual(completing.names_in("note(0, step: 1) | if(a == b, { k = 1 })"), {"k": (None, "set in this code")})
        self.assertEqual(completing.handed("Verse(loud: 0.2, bars: 2) // no: 1"), {"loud"})

    def test_what_goes_in(self):
        text = lambda code, after="": completing.suggest(code, scene(), False, after)[1][0].text
        self.assertEqual((text("no"), text("no", "(")), ("note(", "note"))
        self.assertEqual((text("note(0, st"), text("note(0, st", ":")), ("step: ", "step"))

    def test_the_songs_never_trip_it(self):
        """From every place in the lessons' code, whole or not."""
        n = 0
        for path in sorted(EXAMPLES.glob("*.tesserae"))[::4]:
            p = Project.from_json(path.read_text())
            fx = {k: instruments.effect_params(e) for k, e in instruments.effects().items()}
            for place, code in completing.finding.places(p):
                s = completing.scene(p, place, fx, {}, [x.name for x in p.sections])
                for at in range(0, min(len(code), 900), 7):
                    completing.suggest(code[:at], s, True)
                    n += 1
        self.assertGreater(n, 1000)


@unittest.skipUnless(QT, "PySide6 is not installed")
class List(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = ui.Main(sound=False)
        self.w.show()
        self.e, self.s = self.w.editor, self.w.suggestions
        self.w.suggestions.on = True
        t, s = self.w.project.tracks[0], self.w.project.sections[0]
        self.w.project.set_cell(t, s, "")
        self.w.select(("cell", t.id, s.id))
        self.w.load_editor()
        self.e.setFocus()
        self.pause()

    def tearDown(self):
        self.w.tick.stop()
        self.w.settings.remove("suggest")
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def pause(self):
        for _ in range(3):
            self.app.processEvents()

    def type(self, text, box=None):
        QTest.keyClicks(box or self.e, text)
        self.pause()

    def press(self, key, box=None, mods=Qt.NoModifier):
        QTest.keyClick(box or self.e, key, mods)
        self.pause()

    def listed(self):
        return [c.name for c in self.s.choices] if self.s.isVisible() else []

    def test_tab_puts_it_in(self):
        self.type("no")
        self.assertEqual(self.listed(), ["note"])
        self.press(Qt.Key_Tab)
        self.assertEqual((self.e.toPlainText(), self.listed()), ("note(", []))
        self.type("0, st")
        self.press(Qt.Key_Tab)
        self.type("1/2)")
        self.assertEqual(self.w.current_code(), "note(0, step: 1/2)")
        self.press(Qt.Key_Tab)                              # with no list it is four spaces, as before
        self.assertTrue(self.e.toPlainText().endswith(")    "))

    def test_return_is_a_new_line_until_the_arrows_choose(self):
        self.type("re")
        self.press(Qt.Key_Return)
        self.assertEqual((self.e.toPlainText(), self.listed()), ("re\n", []))
        self.type("re")
        self.press(Qt.Key_Down)
        self.press(Qt.Key_Return)
        self.assertEqual(self.e.toPlainText(), "re\nreplay(")

    def test_escape_and_moving_shut_it(self):
        for key in (Qt.Key_Escape, Qt.Key_Left, Qt.Key_Home):
            self.e.setPlainText("")
            self.type("re")
            self.assertTrue(self.listed())
            self.press(key)
            self.assertEqual((self.listed(), self.e.toPlainText()), ([], "re"))
        self.e.moveCursor(ui.QTextCursor.End)
        self.press(Qt.Key_Backspace)
        self.type("e")
        self.assertTrue(self.listed())
        self.w.grid.setFocus()
        self.pause()
        self.assertEqual(self.listed(), [])

    def test_choosing_another_cell_shuts_it(self):
        self.type("re")
        self.w.select(("setup",))
        self.pause()
        self.assertEqual(self.listed(), [])

    def test_it_can_be_turned_off_and_stays_off(self):
        self.w.suggesting.trigger()
        self.type("re")
        self.assertEqual(self.listed(), [])
        self.s.ask()                                        # but it still answers
        self.assertEqual(self.listed(), ["record", "replay", "rest"])
        self.press(Qt.Key_Tab)
        self.assertEqual(self.e.toPlainText(), "record(")
        self.assertFalse(self.w.settings.value("suggest", True, type=bool))
        other = ui.Main(sound=False)
        try:
            self.assertFalse(other.suggesting.isChecked() or other.suggestions.on)
        finally:
            other.tick.stop()
            other.close()
            other.deleteLater()
        self.w.suggesting.trigger()
        self.type("st")
        self.assertTrue(self.w.suggestions.on)

    def test_in_the_cell_grid(self):
        c = self.w.cells
        c.setFocus()
        self.type("n", c)
        self.type("o", c.entry)
        self.assertEqual(self.listed(), ["note"])
        self.press(Qt.Key_Tab, c.entry)
        self.assertEqual(c.entry.text(), "note(")
        self.type("4)", c.entry)
        self.press(Qt.Key_Tab, c.entry)                     # with no list it goes to the next cell, as before
        self.assertEqual((self.w.current_code(), c.cur), ("note(4)", (1, 0)))
        self.type("r", c)
        self.type("e", c.entry)
        self.assertTrue(self.listed())
        self.press(Qt.Key_Escape, c.entry)                  # the first shuts the list, the second leaves the cell
        self.assertTrue(c.entry.isVisible())
        self.press(Qt.Key_Escape, c.entry)
        self.assertFalse(c.entry.isVisible())

    def test_in_a_board_of_the_arrangement(self):
        w, (t, s) = self.w, (self.w.project.tracks[0], self.w.project.sections[0])
        w.project.set_cell(t, s, "note(0) | .")
        w.set_cell_text("board")
        w.load_editor()
        w.refresh()
        self.pause()
        w.grid.repaint()
        w.grid.begin_tile(t, s, 0, 0, "n")
        box = w.grid.entry
        self.assertTrue(box.isVisible())
        self.type("o", box)
        self.assertEqual(self.listed(), ["note"])
        self.assertTrue(w.rect().contains(self.s.geometry()))
        self.press(Qt.Key_Tab, box)
        self.assertEqual(box.text(), "note(")
        self.type("7)", box)
        self.press(Qt.Key_Return, box)
        self.assertEqual(w.project.cell(t, s), "note(7) | .")

    def test_a_whole_word_still_gets_its_bracket(self):
        self.type("note")
        self.assertEqual(self.listed(), ["note"])
        self.press(Qt.Key_Tab)
        self.type("0)")
        self.assertEqual((self.e.toPlainText(), self.listed()), ("note(0)", []))
        self.w.refresh()
        self.assertEqual(self.w.status.isVisible() and self.w.status.text(), False)

    def test_one_undo_takes_it_out(self):
        self.type("no")
        self.press(Qt.Key_Tab)
        self.w.undo()
        self.assertEqual(self.w.current_code(), "")

    def test_it_stays_inside_the_window(self):
        self.e.setPlainText("\n" * 60)
        self.e.moveCursor(ui.QTextCursor.End)
        self.type("note(0, s")
        self.type("e")
        self.assertTrue(self.listed())
        self.assertTrue(self.w.rect().contains(self.s.geometry()), self.s.geometry())

    def test_an_emoji_before_it_does_no_harm(self):
        self.e.setPlainText("// 🥁\n")
        self.e.moveCursor(ui.QTextCursor.End)
        self.type("no")
        self.press(Qt.Key_Tab)
        self.assertEqual(self.e.toPlainText(), "// 🥁\nnote(")

    def test_a_click_puts_it_in(self):
        self.type("re")
        QTest.mouseClick(self.s, Qt.LeftButton, pos=ui.QPoint(20, 3 + self.s.row * 2 + 4))
        self.assertEqual(self.e.toPlainText(), "rest(")

    def test_the_song_names(self):
        self.w.project.tracks.append(Track(99, "kick", "kick808"))
        self.type("fx(\\duck, by: \\")
        self.assertEqual(self.listed(), ["\\kick"])


if __name__ == "__main__":
    unittest.main()
