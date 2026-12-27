"""Space in a cell: travel that takes time, places that set pitch, edges that turn a playhead back."""
import os
import sys
import types
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("TESSERAE_SETTINGS", os.path.join(__import__("tempfile").mkdtemp(), "tesserae.ini"))   # not the real ones
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tesserae import instruments, lang  # noqa: E402
from tesserae.lang import Context, run  # noqa: E402
from tesserae.model import Project  # noqa: E402
from tesserae.score import Score  # noqa: E402
try:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from tesserae.ui import Main
    QT = True
except ImportError:
    QT = False

EXAMPLE = str(Path(__file__).resolve().parent.parent / "examples" / "boards.tesserae")
MIDI = "scale(\\midi)"     # most tests write piano-key numbers


def go(code, header=MIDI, length=4, track="", **kw):
    return run([("setup", header), ("track t", track), ("cell", code)], Context(length=length, **kw))


class Heard(unittest.TestCase):
    def hear(self, code, expected, **kw):
        r = go(code, **kw)
        self.assertIsNone(r.error, str(r.error))
        self.assertEqual(" ".join(f"{e.pitch}@{e.beat:g}" for e in r.events), expected)
        return r

    def fails(self, code, words, **kw):
        r = go(code, **kw)
        self.assertIsNotNone(r.error)
        self.assertIn(words, str(r.error))


class Pace(Heard):
    def test_every_cell_is_a_step(self):
        # an empty cell and `.` are rests; a note with no length of its own lasts one step
        self.hear("pace(1/2) | note(60) | . | note(64) | | >", "60@0 64@1 60@2 64@3")

    def test_without_a_pace_travel_is_free(self):
        self.hear("note(60) | . | | note(64)", "60@0 64@0.25 60@0.5 64@0.75", length=1)

    def test_cells_with_a_length_keep_it(self):
        self.hear("pace(1/4) | note(60, step: 1) | . | rest(1/2)", "60@0 60@1.75 60@3.5")
        self.hear("pace(1/4) | set(step: 1/2) | note(60) | .", "60@0 60@0.75 60@1.5 60@2.25", length=3)

    def test_steering_and_setting_take_no_time(self):
        self.hear("pace(1/2) | k = 1 | set(amp: 0.2) | scale(\\midi) | > | note(60)", "60@0 60@0.5 60@1", length=1.5)
        self.hear("pace(1/2) | > | note(60) | v\n^ | U | note(62) | <", "60@0 62@0.5 62@1 62@1.5", length=2)
        self.hear("pace(1/2) | note(60) | \\\n. | note(62) | /", "60@0 62@0.5 60@1.5 62@2", length=2.5)

    def test_a_cell_that_might_play_is_a_step_when_it_does_not(self):
        self.hear("pace(1/2) | if(n == 0, { note(60) }) | note(67)", "60@0 67@0.5 67@1.5 67@2.5 67@3.5")

    def test_it_can_be_turned_off(self):
        self.hear("pace(1/4) | pace(0) | note(60, step: 1) | .", "60@0 60@1 60@2 60@3")

    def test_a_forked_playhead_keeps_the_pace(self):
        self.hear("pace(1/2) | if(t == 0, { fork(\\down) }) | note(60) | .\n"
                  ".         | >                          | .        | note(72)", "60@0.5 72@0.5 60@2 72@2", length=3)

    def test_a_track_sets_it_for_every_cell_and_its_rule(self):
        self.hear("note(60) | . | .", "60@0 60@1.5", track="pace(1/2)", length=3)
        self.hear("", "60@0 60@1.5", track="pace(1/2)\nnote(60) | . | .", length=3)

    def test_silent_travel_is_traced_so_it_can_be_shown(self):
        r = go("pace(1/4) | . | note(60)\n. | .", length=1)
        self.assertEqual([(a, b, x, y) for a, b, _, _, _, x, y in r.trace],
                         [(0.0, 0.25, 1, 0), (0.25, 0.5, 2, 0), (0.5, 0.75, 1, 0), (0.75, 1.0, 2, 0)])
        r = go("pace(1/4) | v\n.", length=0.5)             # a row shorter than the grid is still a place
        self.assertEqual([(x, y) for *_, x, y in r.trace], [(1, 1), (1, 1)])

    def test_mistakes(self):
        self.fails("pace(-1) | note(60)", "pace must be longer than zero")
        self.fails("pace() | note(60)", "needs a value")
        self.fails("pace = 1 | note(60)", "already means something")
        self.fails("pace(1/1000) | .", "try a longer pace", length=64)
        self.fails("pace(0) | .", "without playing or resting")


class Lattice(Heard):
    def test_a_place_gives_its_pitch(self):
        # a step higher each column right, two lower each row down; the top-left cell is the root
        self.hear("lattice(1, 2) | note(step: 1) | v\nnote(step: 1) | note(step: 1) | <", "61@0 59@1 58@2 59@3",
                  header="scale(\\midi, root: 60)")
        self.hear("lattice(1, 2) | note(step: 1) | note(step: 1)", "62@0 64@1", header="", length=2)

    def test_a_pitch_given_wins_and_tone_names_the_place(self):
        self.hear("lattice(1, 2) | note(7, step: 1) | note(tone + 7, step: 1) | chord(tone, step: 1)", "72@0 76@1 65@2 69@2 72@2",
                  header="", length=3)
        self.hear("note(tone, step: 1) | note(tone + 2, step: 1)", "60@0 64@1", header="", length=2)    # no lattice: 0

    def test_it_can_be_turned_off(self):
        self.hear("lattice(2, 0) | note(step: 1) | lattice() | note(step: 1)", "64@0 None@1", header="", length=2)

    def test_sounds_without_pitch_ignore_it(self):
        self.hear("lattice(1, 2) | note(step: 1) | note(step: 1)", "None@0 None@1", header="", length=2, pitched=False)

    def test_mistakes(self):
        self.fails("lattice(1.5, 2) | note()", "whole number")
        self.fails("lattice(1, 2, 3) | note()", "too many")
        self.fails("tone = 2 | note()", "already means something")


class Edges(Heard):
    def test_bounce_turns_back_without_repeating_the_edge(self):
        self.hear("edges(\\bounce) | note(60, step: 1/2) | note(62, step: 1/2) | note(64, step: 1/2)",
                  "60@0 62@0.5 64@1 62@1.5 60@2 60@2.5 62@3 64@3.5")
        self.hear("edges(\\bounce) | turn(\\down)\n. | note(60, step: 1/2)\n. | note(62, step: 1/2)\n. | note(64, step: 1/2)",
                  "60@0 62@0.5 64@1 62@1.5 60@2 60@2.5", length=3)

    def test_wrap_is_the_default_and_can_be_asked_for(self):
        self.hear("edges(\\bounce) | edges(\\wrap) | note(60, step: 1) | note(62, step: 1)", "60@0 62@1 60@2 62@3")

    def test_a_skip_bounces_too(self):
        self.hear("edges(\\bounce) | note(60, step: 1) | # | note(62, step: 1) | note(64, step: 1)", "60@0 64@1 62@2 60@3 64@4", length=5)

    def test_a_fork_bounces_and_inherits(self):
        self.hear("edges(\\bounce) | if(t == 0, { fork(\\up) }) | note(60, step: 1) | note(61, step: 1)\n"
                  ".              | note(70, step: 1)         | note(71, step: 1) | note(72, step: 1)",
                  "60@0 70@0 61@1 70@1 60@2 70@2", length=3)      # the fork turns back at the top edge at once

    def test_one_cell_across_stays_put(self):
        self.hear("head 0 0 >v\nedges(\\bounce) | note(60, step: 1)", "60@0 60@1 60@2", length=3)

    def test_mistakes(self):
        self.fails("edges(\\sticky) | note(60)", "edges are \\wrap")
        self.fails("edges() | note(60)", "needs a value")


class Diagonals(Heard):
    def test_a_playhead_can_start_on_a_diagonal(self):
        self.hear("head 0 0 >v\nnote(0, step: 1) | note(1, step: 1) | note(2, step: 1)\n"
                  "note(3, step: 1) | note(4, step: 1) | note(5, step: 1)", "0@0 4@1 2@2 3@3 1@4 5@5", length=6)
        self.hear("head 0 0 <^\nnote(60, step: 1) | note(61, step: 1)\nnote(62, step: 1) | note(63, step: 1)", "60@0 63@1", length=2)

    def test_turn_and_fork_take_them(self):
        self.hear("turn(\\downRight) | note(60)\nnote(62) | note(64, step: 1)", "64@0 64@1", length=2)
        self.hear("if(t == 0, { fork(\\downLeft) }) | note(60, step: 1) | note(61, step: 1)\n"
                  "note(70, step: 1) | note(71, step: 1) | note(72, step: 1)", "60@0 72@0 61@1 60@1 60@2 70@2", length=3)

    def test_turns_and_mirrors_work_from_a_diagonal(self):
        self.hear("head 0 0 >v\nnote(60, step: 1) | . | note(61, step: 1)\n. | R | .\nnote(62, step: 1) | . | note(63, step: 1)",
                  "60@0 62@1 61@2", length=3)
        self.hear("head 0 0 >v\nnote(60, step: 1) | . | note(61, step: 1)\n. | / | .\nnote(62, step: 1) | . | note(63, step: 1)",
                  "60@0 60@1 63@2", length=3)      # met head on, it sends the playhead back the way it came

    def test_a_billiard_path(self):
        # down and right from the corner of a 4 by 3 board, bouncing: the pitch of each place, a quarter-beat each
        self.hear("head 0 0 >v\nnote() | note() | note() | note()\nnote() | note() | note() | note()\nnote() | note() | note() | note()",
                  "60@0 59@0.25 57@0.5 62@0.75 64@1 59@1.25 53@1.5 59@1.75 64@2 62@2.25 57@2.5 59@2.75",
                  header="", track="pace(1/4)\nedges(\\bounce)\nlattice(1, 2)", length=3)

    def test_head_lines_round_trip(self):
        rows, heads = lang.layout("head 1 0 >v\nhead 0 1 <^\nhead 0 0 ^\na | b\nc | d")
        self.assertEqual(heads, [(1, 0, ">v"), (0, 1, "<^"), (0, 0, "^")])
        self.assertEqual(lang.with_heads("a | b\nc | d", heads), "head 1 0 >v\nhead 0 1 <^\nhead 0 0 ^\na | b\nc | d")
        self.assertEqual(lang.heading(""), (1, 0))
        self.assertEqual(lang.heading("<v"), (-1, 1))

    def test_mistakes(self):
        self.fails("head 0 0 v>\nnote(60)", "left over")
        self.fails("turn(\\upways) | note(60)", "a diagonal such as \\downRight")


class Board(unittest.TestCase):
    def test_a_cell_shows_its_own_grid(self):
        self.assertEqual(lang.board("set(step: 1)", "// two\nhead 1 1 >v\na | b\nc | d"),
                         ((("a", "b"), ("c", "d")), ((1, 1, ">v"),)))

    def test_an_empty_cell_shows_the_tracks_rule(self):
        track = "set(step: 1)\npace(1/4)\n> | note() | v\n^ | . | <"
        self.assertEqual(lang.board(track, ""), (((">", "note()", "v"), ("^", "", "<")), ((0, 0, ">"),)))
        self.assertEqual(lang.board("set(step: 1)", ""), ((), ()))
        self.assertEqual(lang.board("note( | ", ""), ((), ()))

    def test_the_example_plays(self):
        score = Score(Project.load(EXAMPLE), instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual(len(score.parts), 4)
        for part in score.parts:
            for track in score.project.tracks:
                res = score.result(track, part.section, part)
                self.assertIsNone(res.error, f"{track.name} in {part.section.name}: {res.error}")
                self.assertTrue(res.events)
        bells, drift = score.project.tracks[0], score.project.sections[0]
        res = score.result(bells, drift, score.parts[0])
        self.assertEqual(len({(x, y) for *_, x, y in res.trace}), 12)       # the billiard path meets half the board


@unittest.skipUnless(QT, "PySide6 is not installed")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Main(EXAMPLE, sound=False)
        self.w.resize(1300, 900)
        self.w.show()
        self.p = self.w.project

    def tearDown(self):
        self.w.player = None
        self.w.tick.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_board_view_is_a_choice_that_is_kept(self):
        self.assertEqual(self.w.cell_text, "over")          # the default has not changed
        self.w.set_cell_text("board")
        self.assertEqual(self.w.settings.value("cells"), "board")
        self.assertFalse(self.w.grid.grab().isNull())

    def test_playheads_show_on_the_board_while_it_plays(self):
        self.w.set_cell_text("board")
        bells, bass = self.p.tracks[0], self.p.tracks[1]
        drift, circuit = self.p.sections
        self.assertEqual(self.w.grid.lit_cells(bells, drift, None), {})
        self.w.player = types.SimpleNamespace(position=0.3, playing=True)
        self.assertEqual(self.w.grid.lit_cells(bells, drift, 0.3), {(1, 1): 0})         # one step down and right
        self.assertEqual(self.w.grid.lit_cells(bells, circuit, 0.3), {})                # not the section playing
        self.assertEqual(self.w.grid.lit_cells(bells, circuit, 16.1), {(1, 0): 0, (3, 2): 1})   # two on the circuit
        self.assertEqual(self.w.grid.lit_cells(bass, circuit, 16.1), {(1, 0): 0})
        self.assertFalse(self.w.grid.grab().isNull())
        self.p.set_cell(bells, drift, "note( | ")
        self.w.refresh()
        self.assertEqual(self.w.grid.lit_cells(bells, drift, 0.3), {})                  # a mistake lights nothing
        self.assertFalse(self.w.grid.grab().isNull())

    def test_the_cell_grid_lights_a_playhead_on_an_empty_cell(self):
        self.w.select(("cell", self.p.tracks[0].id, self.p.sections[0].id))
        self.w.show_playheads(0.3)
        self.assertEqual(self.w.cells.lit, {(1, 1): 0})
        self.w.show_playheads(None)
        self.assertEqual(self.w.cells.lit, {})

    def test_a_playhead_can_be_started_on_a_diagonal(self):
        self.w.select(("cell", self.p.tracks[1].id, self.p.sections[0].id))
        self.w.cells.start_head(2, 1, "<^")
        self.assertIn("head 2 1 <^", self.p.cell(self.p.tracks[1], self.p.sections[0]))
        self.assertIn("heading up and left", self.w.cells.describe_at(2, 1))
        self.assertFalse(self.w.cells.grab().isNull())


if __name__ == "__main__":
    unittest.main()
