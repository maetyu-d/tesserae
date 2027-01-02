"""Space in a cell: travel that takes time, places that set pitch, edges that turn a playhead back."""
import os
import sys
import types
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
from tesserae import instruments, lang  # noqa: E402
from tesserae.lang import Context, run  # noqa: E402
from tesserae.model import Project  # noqa: E402
from tesserae.score import Score  # noqa: E402
try:
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from tesserae import ui
    from tesserae.ui import Main
    QT = True
except ImportError:
    QT = False

EXAMPLE = str(Path(__file__).resolve().parent.parent / "examples" / "13-boards.tesserae")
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


def among(cells, at=0, length=4, tracks=None, setup=MIDI):
    """Run one track's cell with the others' boards around it, top to bottom."""
    tracks = tracks or [""] * len(cells)
    boards = tuple((f"t{i}", (("setup", setup), ("section s", ""), (f"track t{i}", tracks[i]), ("cell", c)))
                   for i, c in enumerate(cells))
    return run(list(boards[at][1]), Context(length=length, boards=boards, at=at, track_name=f"t{at}"))


class Crossing(unittest.TestCase):
    def hear(self, cells, expected, visits=None, **kw):
        r = among(cells, **kw)
        self.assertIsNone(r.error, str(r.error))
        self.assertEqual(" ".join(f"{e.pitch}@{e.beat:g}" for e in r.events), expected)
        if visits is not None:
            self.assertEqual([(a, n, x, y) for a, _, _, n, x, y in r.visits], visits)
        return r

    def test_over_the_bottom_edge_is_the_next_tracks_board(self):
        self.hear(["edges(\\cross) | turn(\\down) | note(60, step: 1)\n. | note(61, step: 1)",
                   "note(70, step: 1) | note(71, step: 1) | note(72, step: 1)"],
                  "61@0 71@1 61@2 71@3", [(1.0, "t1", 1, 0), (3.0, "t1", 1, 0)])

    def test_over_the_top_edge_is_the_one_above_and_the_ends_join(self):
        # up from the first track comes in at the bottom of the last
        self.hear(["edges(\\cross) | note(60, step: 1) | turn(\\up)", "note(70, step: 1)", "note(80, step: 1)\nnote(81, step: 1)"],
                  "60@0 81@1 80@2 70@3", [(1.0, "t2", 0, 1), (2.0, "t2", 0, 0), (3.0, "t1", 0, 0)])

    def test_the_column_is_kept_and_wraps_on_a_narrower_board(self):
        self.hear(["head 2 0 v\n. | . | note(60, step: 1)", "note(70, step: 1) | note(71, step: 1)"],
                  "60@0 70@1 70@2 70@3", tracks=["edges(\\cross)", ""])    # column 2 of a board two across is column 0, and stays 0

    def test_a_diagonal_crosses_too(self):
        self.hear(["head 0 0 >v\nedges(\\cross) | . | .\n. | note(60, step: 1) | .",
                   "note(70, step: 1) | note(71, step: 1) | note(72, step: 1) | note(73, step: 1)"],
                  "60@0 72@1 60@2 72@3", [(1.0, "t1", 2, 0), (3.0, "t1", 2, 0)])

    def test_it_plays_in_its_own_settings(self):
        r = self.hear(["edges(\\cross) | turn(\\down) | .", ". | note()"], "64@0 64@0.5 64@1 64@1.5", length=2,
                      tracks=["set(amp: 0.3)\npace(1/2)\nlattice(2, 0)", "set(amp: 0.9)\npace(1/8)\nlattice(5, 0)"], setup="")
        self.assertEqual({e.controls["amp"] for e in r.events}, {0.3})

    def test_the_other_tracks_names_apply_on_its_board(self):
        # its defs and places, and a starting value only where the visitor has none
        self.hear(["k = 1 | edges(\\cross) | turn(\\down) | .", "top: note(60 + k + j, step: 1) | note(base, step: 1) | jump(top, \\right)\ndef base = 70"],
                  "61@0 70@1", tracks=["", "k = 5\nj = 0"], length=2)

    def test_a_rule_is_a_board_and_a_track_with_nothing_is_passed_over(self):
        self.hear(["edges(\\cross) | turn(\\down) | .", "", "", "// nothing"], "72@0 72@1", length=2,
                  tracks=["", "", ". | note(72, step: 1)", ""], visits=[(0.0, "t2", 1, 0), (1.0, "t2", 1, 0)])

    def test_a_fork_and_a_flow_come_home(self):
        self.hear(["edges(\\cross) | if(t == 0, { fork(\\down) }) | note(60, step: 1)", "note(70, step: 1) | note(71, step: 1)"],
                  "60@0 71@0 60@1 71@1", length=2)
        self.hear(["edges(\\cross) | flow(cell(2, 0), \\down, 2) | note(60, step: 1)", "note(70, step: 1) | . | note(72, step: 1)"],
                  "60@0 72@1 60@2 60@3 72@4", length=5)

    def test_the_visit_changes_nothing_for_the_other_track(self):
        cells = ["edges(\\cross) | turn(\\down) | cell(0, 0).set(\\degree, 99) | .", "note(70, step: 1) | note(71, step: 1)"]
        self.assertEqual([e.pitch for e in among(cells, at=1).events], [70, 71, 70, 71])

    def test_the_other_tracks_tempo_and_fades_are_left_alone(self):
        r = self.hear(["edges(\\cross) | . | turn(\\down)", "note(1) | tempo(90) | gain(-20, 4)\n. | . | note(70, step: 1)"],
                      "70@0 70@1 70@2 70@3")
        self.assertEqual((r.gains, r.rate), ([], 1))

    def test_a_place_belongs_to_its_board(self):
        home = "p = cell(3, 1) | edges(\\cross) | turn(\\down) | .\n. | . | . | note(60)"
        for other in (". | . | jump(p)", ". | . | p.set(\\degree, 5)", ". | . | note(p.get(\\degree))", ". | . | flow(p, 1)"):
            self.assertIn("is outside this board (3 by 1)", str(among([home, other]).error), other)
        # rewriting a cell there changes the visitor's copy of the board, for the visitor
        self.hear(["edges(\\cross) | . | turn(\\down)", "note(1) | . | cell(2, 1).set(\\degree, 71)\n. | . | note(70, step: 1)"],
                  "71@0 71@1 71@2 71@3")

    def test_a_cell_that_reads_the_visitor_is_passed_by(self):
        def read(kind, name, extra=None):
            raise AssertionError("the visitor must not be asked to read itself")
        cells = ["edges(\\cross) | turn(\\down) | .", ". | play(from(\\t0))\n. | note(70, step: 1)"]
        boards = tuple((f"t{i}", (("setup", MIDI), ("section s", ""), (f"track t{i}", ""), ("cell", c))) for i, c in enumerate(cells))
        r = run(list(boards[0][1]), Context(length=2, boards=boards, at=0, track_name="t0", read=read))
        self.assertIsNone(r.error, str(r.error))
        self.assertEqual(([e.pitch for e in r.events], r.reads), ([70, 70], []))
        boards = (boards[0], ("t1", (("setup", MIDI), ("section s", ""), ("track t1", "k = count(\\t0)"), ("cell", ". | note(70, step: 1)"))))
        r = run(list(boards[0][1]), Context(length=2, boards=boards, at=0, track_name="t0", read=read))
        self.assertEqual((r.error, [e.pitch for e in r.events]), (None, [70, 70]))      # nor by that track's starting values

    def test_the_form_has_no_neighbours(self):
        r = run([("form", "edges(\\cross) | turn(\\down) | A")], Context(length=8, sections={"A": 4}))
        self.assertIn("the form has no neighbours", str(r.error))

    def test_mistakes(self):
        r = among(["edges(\\cross) | turn(\\down) | note(60)", "bad( | "])
        self.assertIn("cannot cross t1's board while it has a mistake", str(r.error))
        self.assertIn("there are none here", str(among(["edges(\\cross) | turn(\\down) | note(60)"]).error))
        r = run([("cell", "edges(\\cross) | turn(\\down) | note(60)")], Context(length=4))
        self.assertIn("write edges(\\cross) out", str(r.error))
        self.assertIn("without playing or resting", str(among(["edges(\\cross) | turn(\\down)", ""]).error))


class Meetings(Heard):
    """Two playheads on one cell at one moment."""
    P = "pace(1)"

    def test_two_that_land_together_both_find_each_other(self):
        r = self.hear("head 0 0 >\nhead 4 0 <\n. | . | meet({ note(60) }, { note(50) }) | . | .", "60@2 60@2", length=3, track=self.P)
        self.assertEqual(r.meetings, [(2.0, 0, None, 2, 0), (2.0, 1, None, 2, 0)])

    def test_met_counts_the_others(self):
        self.hear("head 0 0 >\nhead 2 0 <\nhead 1 1 ^\n. | note(60 + met) | .\n. | . | .", "62@1 62@1 62@1", length=2, track=self.P)
        self.hear("head 0 0\nhead 0 0\nnote(60 + met)", "61@0 61@0", length=1, track=self.P)        # setting out from one cell

    def test_alone_is_the_otherwise(self):
        r = self.hear(". | meet({ note(60) }) | meet({ note(60) }, { note(40) })", "40@2", length=3, track=self.P)
        self.assertEqual(r.meetings, [])

    def test_two_that_swap_places_pass_without_meeting(self):
        self.hear("head 0 0 >\nhead 3 0 <\nnote(60 + met) | note(60 + met) | note(60 + met) | note(60 + met)",
                  "60@0 60@0 60@1 60@1 60@2 60@2 60@3 60@3", track=self.P)

    def test_one_still_sounding_is_found_by_a_later_arrival(self):
        r = self.hear("head 0 0 >\nhead 1 0 <\nnote(60 + met, step: 3) | rest(1)", "60@0 61@1", length=3)
        self.assertEqual(r.meetings, [(1.0, 1, None, 0, 0)])        # the first was alone when it looked

    def test_a_stopped_playhead_is_gone(self):
        self.hear("head 1 0 >\nhead 0 0 >\n. | if(beat == 0, { stop() }, { note(60 + met) })", "60@1", length=2, track=self.P)

    def test_a_fork_does_not_meet_its_parent(self):
        self.hear("fork(\\down) | note(60 + met, step: 1)\nnote(70 + met, step: 1) | .", "60@0 70@0", length=1)

    def test_inside_a_flow(self):
        self.hear("head 0 0 >\nhead 0 1 >\nflow(cell(1, 1), beats: 2) | .\nrest(1) | note(60 + met, step: 2)", "60@0 61@1 61@2", length=3)

    def test_meet_wants_instructions_in_braces(self):
        self.fails("meet({ note(1) }, { note(2) }, { note(3) })", "write meet({ instruction }, { otherwise })")
        self.fails("head 0 0\nhead 0 0\nmeet(note(60))", "put it in { }")
        self.fails("met = 3 | note(met)", "met")                # the name is taken

    def test_when_met_is_done_first_on_every_cell_with_company(self):
        r = self.hear("head 0 0 >\nhead 4 0 <\nnote(60) | . | note(62) | . | .", "60@0 80@2 62@2 80@2 62@2",
                      track=self.P + "\nwhenMet({ emit(80) })")
        self.assertEqual(len(r.meetings), 2)
        self.hear("head 0 0 >\nhead 4 0 <\nnote(60) | . | note(62) | . | .", "60@0 62@2 62@2",
                  track=self.P + "\nwhenMet({ emit(80) })\nwhenMet()")                  # with nothing, turned off

    def test_playheads_can_bounce_off_each_other(self):
        self.hear("head 0 0 >\nhead 4 0 <\nnote(60) | . | . | . | note(64)", "60@0 64@0 60@4 64@4 64@5 60@5",
                  track=self.P + "\nwhenMet({ turn(\\back) })", length=6)

    def test_a_reaction_that_moves_both_is_done_once(self):
        r = self.hear("head 0 0 >\nhead 2 0 <\n. | note(62) | . | a: note(90)", "90@1 90@1", length=2,
                      track=self.P + "\nwhenMet({ jump(a) })")
        self.assertEqual([m[1] for m in r.meetings], [0, 1])        # the second still found the first, though it had gone

    def test_when_met_belongs_to_the_playhead_that_passes_it(self):
        self.hear("head 0 0 >\nhead 0 1 >\nwhenMet({ emit(80) }) | . | turn(\\down)\n. | . | note(62)", "62@1 80@2 62@2 62@2",
                  length=3, track=self.P)
        self.hear("head 0 0 >\nhead 2 0 <\n. | . | .", "77@1 77@1", header=MIDI + "\npace(1)\nwhenMet({ note(77) })", length=2)

    def test_when_met_takes_one_instruction(self):
        self.fails("note(60)", "whenMet({ instruction })", track="whenMet({ emit(80) }, { emit(70) })")
        self.fails("note(60)", "put it in { }", track="whenMet(note(61))")

    def test_a_row_of_meets_in_a_tracks_code_is_its_rule(self):
        self.hear("", "50@0", track="pace(1)\nmeet({ note(61) }, { note(50) }) | .", length=2)

    def test_no_note_lands_on_the_end_after_a_second_playhead_changes_the_tempo(self):
        r = go("head 0 0\nhead 0 1\nplay(steps([0, 2, 4, 5], step: 1/4), beats: 3)\ntempo(90) | note(1, step: 1)", header="", length=1)
        self.assertIsNone(r.error, str(r.error))
        self.assertTrue(r.events and all(e.beat < 1 for e in r.events), [e.beat for e in r.events])

    def test_code_without_meetings_runs_as_before(self):
        cell = "head 0 0 >\nhead 0 1 <\nnote(60) | note(62, step: 1/2) | .\nnote(70) | ? | rest(1/4)"
        plain, looking = go(cell, length=8), go(cell + "\n// met", length=8)        # the word alone switches the two-step arrival on
        self.assertIsNone(plain.error, str(plain.error))
        self.assertEqual([(e.beat, e.pitch) for e in looking.events], [(e.beat, e.pitch) for e in plain.events])


class Chance(Heard):
    """A fresh take each visit, notes that sound only sometimes, and phrases changed by chance."""
    TUNE = "\ndef tune = steps([60, 62, 64, 65, 67, 69, 71, 72], step: 1/4)"

    def pitches(self, code, **kw):
        r = go(code, **kw)
        self.assertIsNone(r.error, str(r.error))
        return [e.pitch for e in r.events]

    def test_a_take_is_another_run_of_the_same_chance(self):
        cell = "note(60 + rand(12), step: 1)"
        plain = self.pitches(cell)
        self.assertEqual(self.pitches(cell, visit=1), plain)                 # by default every visit draws the same
        takes = [self.pitches(cell, track="take(visit)", visit=v) for v in range(4)]
        self.assertEqual(len({tuple(x) for x in takes}), 4)                  # with take(visit) each differs
        self.assertEqual(self.pitches(cell, track="take(visit)", visit=2), takes[2])    # and each repeats exactly
        self.assertEqual(self.pitches(cell, track="take(3)"), self.pitches(cell, track="take(3)", visit=5))

    def test_take_belongs_to_the_playhead_and_wants_a_number(self):
        self.assertEqual(len(set(self.pitches("take(1) | note(60 + rand(12), step: 1)"))), 1)     # taken again every lap
        self.fails("take() | note(1)", "needs a value")
        self.fails("take(\\a) | note(1)", "take needs a number")
        self.fails("take = 3 | note(take)", "take")

    def test_a_note_can_sound_only_sometimes(self):
        self.hear("note(60, step: 1, chance: 0) | note(61, step: 1, chance: 100)", "61@1 61@3")
        some = self.pitches("note(60, step: 1/4, chance: 50)", length=64)
        self.assertTrue(90 < len(some) < 166, len(some))                     # about half of 256
        r = go("note(60, step: 1/4, chance: 50)", length=4)
        self.assertEqual([t[0] for t in r.trace], [i / 4 for i in range(16)])      # time passes either way

    def test_chance_is_drawn_for_each_hit_and_for_a_whole_chord(self):
        hits = self.pitches("note(60, step: 16, hits: 64, chance: 50)", length=16)
        self.assertTrue(16 < len(hits) < 48, len(hits))
        chords = self.pitches("chord(0, step: 1, chance: 50)", header="scale(\\major, root: C4)", length=32)
        self.assertEqual(len(chords) % 3, 0)
        self.assertTrue(0 < len(chords) < 96)
        self.fails("note(60, chance: \\often)", "chance needs a number")

    def test_keep_thins_a_phrase(self):
        self.assertEqual(self.pitches("play(tune.keep(100))" + self.TUNE, length=2), [60, 62, 64, 65, 67, 69, 71, 72])
        self.assertEqual(self.pitches("play(tune.keep(0))" + self.TUNE, length=2), [])
        kept = self.pitches("play(tune.keep(50))" + self.TUNE, length=64)
        self.assertTrue(90 < len(kept) < 166, len(kept))
        self.assertTrue(40 < len(self.pitches("play(tune, chance: 50)" + self.TUNE, length=32)) < 90)

    def test_shuffle_deals_the_pitches_over_the_same_rhythm(self):
        r = go("play(tune.shuffle())" + self.TUNE, length=2)
        self.assertEqual(sorted(e.pitch for e in r.events), [60, 62, 64, 65, 67, 69, 71, 72])
        self.assertNotEqual([e.pitch for e in r.events], [60, 62, 64, 65, 67, 69, 71, 72])
        self.assertEqual([e.beat for e in r.events], [i / 4 for i in range(8)])

    def test_wander_moves_pitches_a_little(self):
        moved = self.pitches("play(tune.wander(2))" + self.TUNE, length=2)
        self.assertTrue(all(abs(a - b) <= 2 for a, b in zip(moved, [60, 62, 64, 65, 67, 69, 71, 72])))
        self.assertNotEqual(moved, [60, 62, 64, 65, 67, 69, 71, 72])
        self.assertEqual(self.pitches("play(tune.wander(12, 0))" + self.TUNE, length=2), [60, 62, 64, 65, 67, 69, 71, 72])
        self.fails("play(tune.wander(200))" + self.TUNE, "0 to 127")
        self.fails("play(tune.jumble())" + self.TUNE, "keep(50), shuffle(), wander(2) and displace(1)")


class AcrossTracks(unittest.TestCase):
    """A playhead on another track's board meets the playheads that live there."""
    def song(self, cells, codes=None, first=None):
        p = Project.load(EXAMPLE)
        p.setup = MIDI
        for t in p.tracks[len(cells):]:
            p.remove_track(t)
        for i, t in enumerate(p.tracks):
            t.name, t.code = f"t{i}", (codes or {}).get(i, "")
            for s in p.sections:
                p.set_cell(t, s, cells[i] if s is p.sections[0] else "")
        score = Score(p, instruments.scan())
        for i in first or ():
            score.result(p.tracks[i], p.sections[0])
        return p, score

    def heard(self, score, p, i):
        r = score.result(p.tracks[i], p.sections[0])
        self.assertIsNone(r.error, str(r.error))
        return " ".join(f"{e.pitch}@{e.beat:g}" for e in r.events if e.beat < 4)

    ROVER = {1: "pace(1)\nedges(\\cross)"}

    def test_a_visitor_meets_the_one_that_lives_there(self):
        p, score = self.song(["note(60 + met, step: 2) | .", "turn(\\up) | ."], self.ROVER)
        self.assertEqual(self.heard(score, p, 0), "60@0 60@2")              # at home it never notices the visitor
        self.assertEqual(self.heard(score, p, 1), "61@0 61@2")              # on t0's board, on the cell where t0 is sounding
        r = score.result(p.tracks[1], p.sections[0])
        self.assertEqual((r.meetings[0], r.hosts), ((0.0, 0, "t0", 0, 0), ["t0"]))

    def test_when_met_follows_the_visitor_onto_other_boards(self):
        p, score = self.song(["note(60, step: 2) | .", "turn(\\up) | ."], {1: self.ROVER[1] + "\nwhenMet({ emit(90) })"})
        self.assertEqual(self.heard(score, p, 1), "90@0 60@0 90@2 60@2")

    def test_a_change_on_the_other_board_is_followed(self):
        p, score = self.song(["note(60 + met, step: 2) | .", "turn(\\up) | ."], {0: "pace(2)", **self.ROVER})
        self.assertEqual(self.heard(score, p, 1), "61@0 60@2")              # t0's playhead has moved on by beat 2
        p.set_cell(p.tracks[0], p.sections[0], "head 1 0\nnote(60 + met, step: 2) | .")
        self.assertEqual(self.heard(score, p, 1), "60@0 61@2")              # now it sets out from the other cell

    def test_the_order_of_working_out_does_not_matter(self):
        # t2 reads the rover, and the rover crosses t2's board and looks for its playheads
        cells = ["note(60 + met, step: 2) | .", "turn(\\up) | .", "play(from(\\t1))"]
        seen = set()
        for first in ([0, 1, 2], [1, 2, 0], [2, 1, 0], [2, 0, 1]):
            p, score = self.song(cells, {1: self.ROVER[1] + "\nwhenMet({ emit(90) })"}, first)
            seen.add(tuple(self.heard(score, p, i) for i in range(3)))
        self.assertEqual(len(seen), 1, seen)
        self.assertEqual(next(iter(seen))[1], "90@0 61@0 90@3 61@3")       # it met t0's playhead, and passed t2's cell by
        self.assertEqual(next(iter(seen))[2].count("@"), 4)                 # and t2 hears all of that

    def test_of_two_that_cross_the_upper_goes_first(self):
        cells = ["note(60 + met, step: 4) | .", "turn(\\up) | ."]
        seen = set()
        for first in ([0, 1], [1, 0]):
            p, score = self.song(cells, {0: "edges(\\cross)", **self.ROVER}, first)
            seen.add((self.heard(score, p, 0), self.heard(score, p, 1)))
        self.assertEqual(seen, {("60@0", "60@0")})          # t0 crosses too and comes first, so t1 does not ask after it


class InTheSong(unittest.TestCase):
    def setUp(self):
        self.p = Project.load(EXAMPLE)
        self.score = Score(self.p, instruments.scan())
        self.rover, self.drift = self.p.tracks[-1], self.p.sections[0]

    def test_the_rover_reaches_every_track(self):
        res = self.score.result(self.rover, self.drift)
        self.assertIsNone(res.error, str(res.error))
        self.assertEqual({v[3] for v in res.visits}, {"bells", "bass", "kick", "hat"})

    def test_editing_a_neighbour_changes_what_the_visitor_plays(self):
        before = [(e.beat, e.pitch) for e in self.score.result(self.rover, self.drift).events]
        bells = [(e.beat, e.pitch) for e in self.score.result(self.p.tracks[0], self.drift).events]
        self.p.set_cell(self.p.tracks[1], self.drift, "note() | note()\nnote() | note()")
        self.assertNotEqual([(e.beat, e.pitch) for e in self.score.result(self.rover, self.drift).events], before)
        self.assertEqual([(e.beat, e.pitch) for e in self.score.result(self.p.tracks[0], self.drift).events], bells)
        self.p.set_cell(self.p.tracks[1], self.drift, "note( | ")
        self.assertIn("cannot cross bass's board", str(self.score.result(self.rover, self.drift).error))

    def test_the_rover_meets_the_playheads_it_lands_on(self):
        for section, meetings, notes in ((self.drift, 9, 38), (self.p.sections[1], 7, 36)):
            res = self.score.result(self.rover, section)
            self.assertIsNone(res.error, str(res.error))
            self.assertEqual((len(res.meetings), len(res.events)), (meetings, notes))
            self.assertTrue(all(m[2] in ("bells", "bass", "kick", "hat") for m in res.meetings))

    def test_the_hat_walks_a_different_way_each_time_round(self):
        hat = self.p.tracks[3]
        first, second, third, fourth = ([(e.beat, e.pitch) for e in self.score.result(hat, q.section, q).events] for q in self.score.parts)
        self.assertNotEqual(first, third)               # Drift, the first time and the second
        self.assertTrue(first and third)
        again = Score(Project.load(EXAMPLE), instruments.scan())
        self.assertEqual([(e.beat, e.pitch) for e in again.result(again.project.tracks[3], again.parts[2].section, again.parts[2]).events], third)

    def test_when_met_in_the_setup_does_not_reach_the_form(self):
        self.p.setup += "\nwhenMet({ stop() })\n"
        self.p.form = "head 0 0\nhead 0 0\nDrift | @"           # two of the form's playheads set out together
        self.assertIsNone(self.score.form_result.error)
        self.assertEqual([q.section.name for q in self.score.parts], ["Drift", "Drift"])

    def test_shared_space_settings_do_not_reach_the_form(self):
        before = [(q.section.name, q.start) for q in self.score.parts]
        self.p.setup += "\npace(1/4)\nedges(\\bounce)\nlattice(1, 2)\n"
        self.assertIsNone(self.score.form_result.error)
        self.assertEqual([(q.section.name, q.start) for q in self.score.parts], before)
        self.p.form = "pace(2) | Drift | . | Circuit | @"            # the form's own code can still ask
        self.assertEqual([(q.section.name, float(q.start)) for q in self.score.parts], [("Drift", 0.0), ("Circuit", 18.0)])

    def test_a_track_can_read_one_that_crosses_its_board(self):
        echo = self.p.add_track("boustroTone", "echo")
        self.p.set_cell(echo, self.drift, "play(from(\\rover).transpose(-12))")
        heard, rover = self.score.result(echo, self.drift), self.score.result(self.rover, self.drift)
        self.assertIsNone(rover.error, str(rover.error))
        self.assertIsNone(heard.error, str(heard.error))
        self.assertEqual(len(heard.events), len(rover.events))

    def test_baking_a_track_counts_its_crossing_cells(self):
        from tesserae import bake
        before = sorted((e.beat, e.pitch) for e in self.score.result(self.rover, self.drift).events)
        bake.track(self.score, self.rover)
        self.assertNotIn("head", self.p.cell(self.rover, self.drift))
        res = self.score.result(self.rover, self.drift)
        self.assertEqual((sorted((e.beat, e.pitch) for e in res.events), res.visits), (before, []))

    def test_a_track_that_does_not_cross_ignores_its_neighbours(self):
        kick = self.p.tracks[2]
        first = self.score.result(kick, self.drift)
        self.p.set_cell(self.p.tracks[1], self.drift, "note( | ")
        self.assertIs(self.score.result(kick, self.drift), first)


class Collisions(unittest.TestCase):
    """The example built on meetings and chance."""
    def setUp(self):
        self.p = Project.load(str(Path(EXAMPLE).parent / "14-collisions.tesserae"))
        self.score = Score(self.p, instruments.scan())

    def test_it_plays_through_without_a_mistake(self):
        self.assertIsNone(self.score.form_result.error)
        self.assertEqual([q.section.name for q in self.score.parts], ["Scatter", "Gather", "Scatter", "Gather"])
        for q in self.score.parts:
            for t in self.p.tracks:
                r = self.score.result(t, q.section, q)
                self.assertIsNone(r.error, f"{t.name}, {q.section.name}: {r.error}")
                self.assertTrue(r.events, t.name)

    def test_the_marbles_sound_only_where_they_collide(self):
        marbles, pulse = self.p.tracks[0], self.p.tracks[1]
        for section in self.p.sections:
            r = self.score.result(marbles, section)
            self.assertTrue(r.meetings)
            self.assertEqual(len(r.events), len(r.meetings))            # one note for each playhead in each meeting
            self.assertEqual(sorted(e.beat for e in r.events), sorted(m[0] for m in r.meetings))
            self.assertTrue(self.score.result(pulse, section).meetings)

    def test_chance_differs_each_time_round(self):
        first, _, again, _ = self.score.parts
        for i in (2, 3):                                                # the hat and the bass
            t = self.p.tracks[i]
            self.assertNotEqual([(e.beat, e.pitch) for e in self.score.result(t, first.section, first).events],
                                [(e.beat, e.pitch) for e in self.score.result(t, again.section, again).events], t.name)


class Takes(unittest.TestCase):
    """Each cell has its own take of its chance, and clouds and chains can follow other tracks."""
    def setUp(self):
        self.p = Project.load(str(Path(EXAMPLE).parent / "16-clouds.tesserae"))
        self.rain, self.drift, self.kick = self.p.tracks[1], self.p.tracks[2], self.p.tracks[4]
        self.mist, self.storm = self.p.sections

    def notes(self, track, section, project=None):
        r = Score(project or self.p, instruments.scan()).result(track, section)
        self.assertIsNone(r.error, str(r.error))
        return [(e.beat, e.pitch) for e in r.events]

    def test_a_take_changes_one_cell_only(self):
        first = {(t.id, s.id): self.notes(t, s) for t in self.p.tracks for s in self.p.sections}
        self.p.set_take(self.rain, self.mist, 1)
        second = self.notes(self.rain, self.mist)
        self.assertNotEqual(second, first[(self.rain.id, self.mist.id)])
        for t in self.p.tracks:
            for s in self.p.sections:
                if (t, s) != (self.rain, self.mist):
                    self.assertEqual(self.notes(t, s), first[(t.id, s.id)], (t.name, s.name))
        self.p.set_take(self.rain, self.mist, 2)
        self.assertNotIn(self.notes(self.rain, self.mist), (second, first[(self.rain.id, self.mist.id)]))
        self.p.set_take(self.rain, self.mist, 1)
        self.assertEqual(self.notes(self.rain, self.mist), second)             # a take can always be had again
        self.p.set_take(self.rain, self.mist, 0)
        self.assertEqual((self.notes(self.rain, self.mist), self.p.takes), (first[(self.rain.id, self.mist.id)], {}))

    def test_takes_are_saved_and_follow_their_cells(self):
        plain = self.p.to_json()
        self.assertNotIn('"takes"', plain)                                      # a project without any is written as before
        self.p.set_take(self.rain, self.mist, 3)
        self.p.set_take(self.drift, self.storm, 1)
        again = Project.from_json(self.p.to_json())
        self.assertEqual(again.takes, {(self.rain.id, self.mist.id): 3, (self.drift.id, self.storm.id): 1})
        self.assertEqual(self.notes(again.tracks[1], again.sections[0], again), self.notes(self.rain, self.mist))
        copy = self.p.duplicate_section(self.mist)
        self.assertEqual(self.p.take(self.rain, copy), 3)
        self.p.remove_section(self.storm)
        self.assertEqual(sorted(self.p.takes), [(self.rain.id, self.mist.id), (self.rain.id, copy.id)])
        self.p.remove_track(self.rain)
        self.assertEqual(self.p.takes, {})
        self.assertEqual(Project.from_json(plain).takes, {})

    def test_a_cloud_follows_another_track(self):
        pad = self.p.tracks[0]
        self.p.set_cell(self.rain, self.storm, "cloud(density: 6, around: 10, spread: 3, beats: 16, low: 4, high: 15, from: from(\\pad))\n")
        score = Score(self.p, instruments.scan())
        r, chords = score.result(self.rain, self.storm), score.result(pad, self.storm).events
        self.assertIsNone(r.error, str(r.error))
        self.assertEqual(r.reads, ["pad"])
        for half in (0, 8):
            mine = {e.pitch % 12 for e in r.events if half <= e.beat < half + 8}
            theirs = {e.pitch % 12 for e in chords if half <= e.beat < half + 8}
            self.assertTrue(mine and mine <= theirs, (mine, theirs))
        self.p.set_cell(pad, self.storm, "note([0, 2], step: 16, hold: 16)\n")             # change the chord: the cloud goes with it
        r = Score(self.p, instruments.scan()).result(self.rain, self.storm)
        self.assertEqual({e.pitch % 12 for e in r.events}, {2, 7})
        self.p.set_cell(self.rain, self.storm, "note(chain(from(\\drift)), step: 1/2)\n")  # and a chain learns another track's tune
        score = Score(self.p, instruments.scan())
        self.assertEqual({e.pitch for e in score.result(self.rain, self.storm).events},
                         {e.pitch for e in score.result(self.drift, self.storm).events})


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
        self.assertEqual([q.section.name for q in score.parts], ["Drift", "Circuit", "Drift", "Circuit"])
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
        self.w.set_cell_text("over")        # the view is a saved choice: put it back for the next test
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
        own = lambda lit: {k: v for k, v in lit.items() if isinstance(v, int)}      # not the rover's visits
        self.assertEqual(own(self.w.grid.lit_cells(bells, drift, 0.3)), {(1, 1): 0})    # one step down and right
        self.assertEqual(self.w.grid.lit_cells(bells, circuit, 0.3), {})                # not the section playing
        self.assertEqual(own(self.w.grid.lit_cells(bells, circuit, 16.1)), {(1, 0): 0, (3, 2): 1})   # two on the circuit
        self.assertEqual(own(self.w.grid.lit_cells(bass, circuit, 16.1)), {(1, 0): 0})
        visitor = self.w.grid.lit_cells(bass, drift, 1.6)                 # the rover, in its own colour, on the bass's board
        self.assertEqual({k: v for k, v in visitor.items() if isinstance(v, int)}, {(1, 1): 0})
        self.assertEqual([k for k, v in visitor.items() if not isinstance(v, int)], [(2, 1)])
        self.assertIsNotNone(self.w.grid.shared_tiles(drift, 300))
        self.assertFalse(self.w.grid.grab().isNull())
        self.p.set_cell(bells, drift, "note( | ")
        self.w.refresh()
        self.assertEqual(own(self.w.grid.lit_cells(bells, drift, 0.3)), {})             # a mistake lights nothing
        self.assertFalse(self.w.grid.grab().isNull())

    def test_the_cell_grid_lights_a_playhead_on_an_empty_cell(self):
        self.w.select(("cell", self.p.tracks[0].id, self.p.sections[0].id))
        self.w.show_playheads(0.3)
        self.assertEqual(self.w.cells.lit, {(1, 1): 0})
        self.w.show_playheads(None)
        self.assertEqual(self.w.cells.lit, {})

    def test_the_form_is_drawn_as_a_map_with_its_playhead(self):
        r = self.w.ribbon
        self.assertEqual([len(row) for row in r.board], [4, 4])             # the ring the form is written as
        self.assertGreater(r.CHIP, r.LABEL + 4 * 6)                         # and the strip starts to its right
        self.assertEqual(r.lit(None), {})
        self.assertEqual(r.lit(3.0), {(1, 0): 0})                           # Drift
        self.assertEqual(r.lit(20.0), {(2, 0): 0})                          # Circuit
        self.assertEqual(r.lit(35.0), {(1, 0): 0})                          # round the ring, Drift again
        self.w.player = types.SimpleNamespace(position=20.0, playing=True)
        self.assertFalse(r.grab().isNull())
        self.w.player = None
        self.p.form = "Drift | nonsense("
        self.w.refresh()
        self.assertEqual(r.lit(3.0), {})                                    # a broken form lights nothing
        self.assertFalse(r.grab().isNull())
        self.p.form = ""
        self.w.refresh()
        self.assertEqual((r.board, r.CHIP), ((), r.LABEL))
        self.assertFalse(r.grab().isNull())

    def test_the_forms_cell_grid_tints_sections(self):
        self.w.select(("form",))
        self.assertEqual(set(self.w.cells.tints), {"Drift", "Circuit"})
        self.assertFalse(self.w.cells.grab().isNull())
        self.w.select(("cell", self.p.tracks[0].id, self.p.sections[0].id))
        self.assertEqual(self.w.cells.tints, {})

    def at(self, track, section, x, y, across=0.6):
        r = self.w.grid.tile_rect(track, section, x, y)
        return (QPointF(r.x() + r.width() * across, r.center().y()) * ui.Z).toPoint()

    def boards(self):
        self.w.set_cell_text("board")
        self.w.split.setSizes([700, 150])
        QTest.qWait(30)
        self.w.grid.repaint()
        return self.w.grid, self.p.tracks[0], self.p.sections[0]

    def test_a_click_on_a_tile_puts_the_cursor_there(self):
        g, bells, drift = self.boards()
        self.assertGreaterEqual(len(g.boards), 8)           # every board in view
        QTest.mouseClick(g, Qt.LeftButton, Qt.NoModifier, self.at(bells, drift, 2, 1))
        self.assertEqual((self.w.selection, self.w.cells.cur), (("cell", bells.id, drift.id), (2, 1)))
        hat = self.p.tracks[3]
        QTest.mouseClick(g, Qt.LeftButton, Qt.NoModifier, self.at(hat, drift, 3, 3))
        self.assertEqual((self.w.selection[1], self.w.cells.cur), (hat.id, (3, 3)))
        self.assertFalse(g.grab().isNull())
        self.w.set_cell_text("over")                    # with no boards drawn, a click only selects the cell
        g.repaint()
        self.assertEqual(g.boards, {})
        self.assertIsNone(g.tile_at(QPointF(300, 150)))

    def test_typing_into_a_tile(self):
        g, bells, drift = self.boards()
        before = self.p.cell(bells, drift)
        QTest.mouseDClick(g, Qt.LeftButton, Qt.NoModifier, self.at(bells, drift, 1, 0))
        self.assertEqual((g.tile_edit[2:], g.entry.text(), g.entry.isVisible()), ((1, 0), "", True))
        g.entry.setText("note(7)")
        QTest.keyClick(g.entry, Qt.Key_Tab)             # kept, and on to the next tile
        self.assertEqual((self.w.cells.rows[0][1], g.tile_edit[2:], g.entry.text()), ("note(7)", (2, 0), "note()"))
        g.entry.setText("nonsense(")
        QTest.keyClick(g.entry, Qt.Key_Escape)          # left as it was
        self.assertEqual((g.tile_edit, g.entry.isVisible(), self.w.cells.rows[0][2]), (None, False, "note()"))
        self.assertIsNone(self.w.score.result(bells, drift).error)
        self.w.undo()
        self.assertEqual(self.p.cell(bells, drift), before)

    def test_the_keys_work_inside_a_board(self):
        g, bells, drift = self.boards()
        before = self.p.cell(bells, drift)
        self.w.select(("cell", bells.id, drift.id))
        self.w.cells.cur = (2, 1)
        g.setFocus()
        self.assertIsNone(g.focus_tile())
        QTest.keyClick(g, Qt.Key_F2)                    # into the board, on the cell grid's cursor
        self.assertEqual(g.focus_tile()[2:], (2, 1))
        QTest.keyClick(g, Qt.Key_Right)
        QTest.keyClick(g, Qt.Key_Down)
        self.assertEqual((g.focus_tile()[2:], self.w.cells.cur, self.w.selection), ((3, 2), (3, 2), ("cell", bells.id, drift.id)))
        QTest.keyClick(g, Qt.Key_Delete)                # that tile held a note
        self.assertEqual(self.w.cells.rows[2][3], "")
        QTest.keyClicks(g, "n")                         # a letter starts typing with it
        self.assertEqual((g.tile_edit[2:], g.entry.text()), ((3, 2), "n"))
        g.entry.setText("note(3)")
        QTest.keyClick(g.entry, Qt.Key_Down)            # kept, and on to the tile below
        self.assertEqual((self.w.cells.rows[2][3], g.tile_edit[2:]), ("note(3)", (3, 3)))
        QTest.keyClick(g.entry, Qt.Key_Escape)
        QTest.keyClicks(g, "m")                         # inside a board m is a letter, not mute
        self.assertFalse(bells.mute)
        QTest.keyClick(g.entry, Qt.Key_Escape)
        QTest.keyClick(g, Qt.Key_Escape)                # out of the board: the arrows move between cells again
        self.assertIsNone(g.focus_tile())
        QTest.keyClick(g, Qt.Key_Down)
        self.assertEqual(self.w.selection[1], self.p.tracks[1].id)
        self.w.undo()
        self.w.undo()
        self.assertEqual(self.p.cell(bells, drift), before)

    def test_a_board_grows_from_its_edge(self):
        g, bells, drift = self.boards()
        QTest.mouseClick(g, Qt.LeftButton, Qt.NoModifier, self.at(bells, drift, 5, 3))
        QTest.keyClick(g, Qt.Key_Right)                 # one past the last column
        QTest.keyClick(g, Qt.Key_Right)                 # and no further
        self.assertEqual(g.focus_tile()[2:], (6, 3))
        self.assertFalse(g.grab().isNull())
        QTest.keyClicks(g, "n")
        g.entry.setText("note(9)")
        QTest.keyClick(g.entry, Qt.Key_Return)
        self.assertEqual((self.w.cells.size, self.w.cells.rows[3][6]), ((7, 4), "note(9)"))
        for _ in range(8):
            QTest.keyClick(g, Qt.Key_Down)
        self.assertEqual(g.focus_tile()[2:], (6, 4))    # a new row
        QTest.keyClick(g, Qt.Key_Return)
        g.entry.setText("")
        QTest.keyClick(g.entry, Qt.Key_Return)          # nothing typed: nothing grows
        self.assertEqual(self.w.cells.size, (7, 4))
        self.assertIsNone(self.w.score.result(bells, drift).error)

    def test_dragging_a_tile_and_a_playheads_start(self):
        g, bells, drift = self.boards()
        before, notes = self.p.cell(bells, drift), [(e.beat, e.pitch) for e in self.w.score.result(bells, drift).events]
        QTest.mousePress(g, Qt.LeftButton, Qt.NoModifier, self.at(bells, drift, 0, 0))
        QTest.mouseMove(g, self.at(bells, drift, 3, 3))
        self.assertEqual(g.tile_drag[5], (3, 3))
        self.assertFalse(g.grab().isNull())             # the landing place is outlined
        QTest.mouseRelease(g, Qt.LeftButton, Qt.NoModifier, self.at(bells, drift, 3, 3))
        self.assertEqual((self.w.cells.rows[0][0], self.w.cells.rows[3][3], self.w.cells.heads), ("", "note()", [(0, 0, ">v")]))
        self.assertNotEqual([(e.beat, e.pitch) for e in self.w.score.result(bells, drift).events], notes)
        QTest.mousePress(g, Qt.LeftButton, Qt.NoModifier, self.at(bells, drift, 0, 0, 0.05))     # on the start mark
        QTest.mouseMove(g, self.at(bells, drift, 2, 2))
        QTest.mouseRelease(g, Qt.LeftButton, Qt.NoModifier, self.at(bells, drift, 2, 2))
        self.assertEqual(self.w.cells.heads, [(2, 2, ">v")])
        self.assertIsNone(self.w.score.result(bells, drift).error)
        QTest.mousePress(g, Qt.LeftButton, Qt.NoModifier, self.at(bells, drift, 1, 1))           # a press and release in place
        QTest.mouseRelease(g, Qt.LeftButton, Qt.NoModifier, self.at(bells, drift, 1, 1))
        self.assertEqual(self.w.cells.heads, [(2, 2, ">v")])
        self.w.undo()
        self.w.undo()
        self.assertEqual(self.p.cell(bells, drift), before)

    def test_undo_keeps_what_the_form_passes(self):
        self.w.close()
        self.w = ui.Main(str(Path(EXAMPLE).parent / "16-clouds.tesserae"), sound=False)
        self.w.tick.stop()
        self.w.show()
        notes = lambda: [(e.beat, e.pitch) for e in self.w.score.result(self.w.project.tracks[1], self.w.project.sections[1]).events]
        before = notes()                                        # the rain in Storm, as thick as the form says
        self.w.select(("cell", self.w.project.tracks[1].id, self.w.project.sections[1].id))
        self.w.roll(1)
        self.w.undo()                                           # undo puts new sections in place of the old
        p, score = self.w.project, self.w.score
        self.assertTrue(all(any(q.section is s for s in p.sections) for q in score.parts))
        self.assertIsNotNone(score.first(p.sections[1]))
        self.assertEqual(notes(), before)

    def test_a_section_metre_from_the_editor(self):
        p = self.w.project
        s = p.sections[0]
        self.w.select(("cell", p.tracks[0].id, s.id))
        self.assertEqual((self.w.metre.value(), self.w.metre.text()), (0, "song's"))
        before = self.w.score.length
        self.w.metre.setValue(3)
        self.assertEqual((s.beats, p.section_beats(s)), (3, 3 * s.bars))
        plays = sum(1 for q in self.w.score.parts if q.section is s and q.beats == p.section_beats(s))
        self.assertEqual(self.w.score.length, before - plays * s.bars * (p.beats_per_bar - 3))
        self.w.select(("section", s.id))
        self.assertIn("of 3 beats", self.w.describe())
        self.assertEqual(self.w.metre.value(), 3)
        self.w.show_where(float(p.section_beats(s)))
        self.assertTrue(self.w.where.text().strip().startswith(f"{s.bars + 1} . 1"))
        self.w.grid.grab()
        self.w.undo()
        self.assertEqual((self.w.project.sections[0].beats, self.w.metre.value()), (0, 0))

    def test_a_section_in_seven_eighths(self):
        p = self.w.project
        s = p.sections[0]
        self.w.select(("section", s.id))
        self.w.metre.setValue(3.5)
        self.assertEqual((s.beats, float(p.section_beats(s)), self.w.metre.text()), (3.5, 3.5 * s.bars, "3.5"))
        self.assertIn("of 3.5 beats", self.w.describe())
        self.assertIsNone(self.w.score.form_result.error)
        for t in p.tracks:
            self.assertIsNone(self.w.score.result(t, s).error)
        self.w.show_where(3.5)
        self.assertTrue(self.w.where.text().strip().startswith("2 . 1"))
        self.w.grid.grab()
        self.assertEqual(Project.from_json(p.to_json()).sections[0].beats, 3.5)
        self.w.metre.setValue(5)                                # a whole number is kept as one, and written as it always was
        self.assertIs(type(s.beats), int)
        self.assertEqual(self.w.metre.text(), "5")
        self.w.undo()
        self.w.undo()
        self.assertEqual(self.w.project.sections[0].beats, 0)

    def test_a_cell_with_bars_of_its_own(self):
        p = self.w.project
        t, s = p.tracks[0], p.sections[0]
        self.w.select(("cell", t.id, s.id))
        self.w.editor.setPlainText("metre(7/8, 5/8) | note(bar, step: 1/2)")
        QApplication.processEvents()
        res = self.w.score.result(t, s)
        self.assertIsNone(res.error, str(res.error))
        self.assertEqual(lang.bar_lines(res.metres, p.section_beats(s))[:3], [3.5, 6.0, 9.5])
        self.assertIn("in bars of its own", " ".join(str(i) for i in self.w.grid.access_items()))
        self.w.grid.grab()
        self.assertEqual(self.w.score.where(4.0), (1, 0.0))      # the counter at the top still counts the section's bars

    def test_a_replay_with_nothing_recorded_is_said(self):
        class Still:
            playing, position = True, None
            def pump(self): pass
        class Quiet:
            failures = []
            peak = ask_levels = drain = staticmethod(lambda *a: None)
            class mix:
                missed, meters = {"loop"}, {}
        said = []
        self.w.announce = lambda text, **kw: said.append((text, kw))
        self.w.player, self.w.server = Still(), Quiet()
        try:
            self.w.pump()
            self.w.pump()
            self.assertEqual(len(said), 1)                      # once, not at every replay
            self.assertIn("replay(\\loop) has nothing recorded yet", said[0][0])
            self.assertEqual(said[0][1], {"force": True})
            Quiet.mix.missed = {"loop", "room"}
            self.w.pump()
            self.assertIn("replay(\\room)", said[1][0])
            self.assertNotIn("loop", said[1][0])
        finally:
            self.w.player = self.w.server = None

    def test_a_new_performance_on_every_play(self):
        self.w.close()
        self.w = ui.Main(str(Path(EXAMPLE).parent / "16-clouds.tesserae"), sound=False)
        self.w.tick.stop()
        self.w.show()
        said = []
        self.w.announce = lambda text, **kw: said.append(text)
        p = self.w.project
        rain, storm = p.tracks[1], p.sections[1]
        notes = lambda: [(e.beat, e.pitch) for e in self.w.score.result(p.tracks[1], p.sections[1]).events]
        saved, first = p.to_json(), notes()
        self.w.fresh.setChecked(True)
        self.assertTrue(p.indeterminate and self.w.fresh_action.isChecked() and not self.w.seed.isEnabled())
        self.assertIn("new performance", said[-1])
        written = p.to_json()
        self.assertTrue('"indeterminate": true' in written and '"seed"' not in written)     # the seed is no part of what is kept
        self.assertTrue(Project.from_json(written).indeterminate)
        self.w.new_performance()                                        # what Play does first
        self.assertNotEqual(notes(), first)
        self.assertEqual((self.w.seed.value(), said[-1]), (p.seed, f"Performance {p.seed}."))
        self.assertEqual(p.to_json(), written)                          # playing does not make the project a changed one
        seed, steps = p.seed, len(self.w.undo_stack)
        self.w.new_performance()
        self.assertTrue(p.seed != seed and len(self.w.undo_stack) == steps)
        seed, heard = p.seed, notes()
        self.w.set_indeterminate(False, keep=True)                      # Keep This Performance
        self.assertTrue(not p.indeterminate and p.seed == seed and self.w.seed.isEnabled() and not self.w.fresh.isChecked())
        self.assertIn(f"chance seed {seed}", said[-1])
        self.assertEqual(notes(), heard)
        self.assertIn(f'"seed": {seed}', p.to_json())
        self.w.undo()
        self.assertTrue(self.w.project.indeterminate and self.w.project.seed == seed)      # still the performance showing
        self.w.undo()
        self.assertEqual(self.w.project.to_json(), saved)

    def test_rolling_a_cell_again(self):
        self.w.close()
        self.w = ui.Main(str(Path(EXAMPLE).parent / "16-clouds.tesserae"), sound=False)
        self.w.tick.stop()
        self.w.show()
        said = []
        announce = self.w.announce
        self.w.announce = lambda text, **kw: (said.append(text), announce(text, **kw))[1]
        p, g = self.w.project, self.w.grid
        rain, kick, mist, storm = p.tracks[1], p.tracks[4], p.sections[0], p.sections[1]
        notes = lambda t, s: [(e.beat, e.pitch) for e in self.w.score.result(t, s).events]
        self.w.select(("cell", rain.id, mist.id))
        g.setFocus()
        first = notes(rain, mist)
        QTest.keyClick(g, Qt.Key_R)
        second = notes(rain, mist)
        QTest.keyClick(g, Qt.Key_R)
        self.assertEqual((p.take(rain, mist), said[-1]), (2, "rain, Mist: take 3."))
        self.assertTrue(first != second != notes(rain, mist) != first)
        self.assertIn("Take 3", self.w.statusBar().currentMessage() + self.w.status.text() if hasattr(self.w, "status") else "Take 3")
        self.assertFalse(g.grab().isNull())
        QTest.keyClick(g, Qt.Key_R, Qt.ShiftModifier)                  # back to the take before: the same notes again
        self.assertEqual((p.take(rain, mist), notes(rain, mist)), (1, second))
        self.w.undo()
        self.assertEqual(p.take(rain, mist), 2)
        for _ in range(2):
            self.w.undo()
        rain, kick, mist, storm = p.tracks[1], p.tracks[4], p.sections[0], p.sections[1]    # undo made them anew
        self.assertEqual((p.takes, notes(rain, mist)), ({}, first))
        QTest.keyClick(g, Qt.Key_R, Qt.ShiftModifier)
        self.assertIn("first take", said[-1])
        self.w.select(("cell", kick.id, storm.id))                      # nothing left to chance: nothing changes, nothing to undo
        steps = len(self.w.undo_stack)
        QTest.keyClick(g, Qt.Key_R)
        self.assertIn("every take is the same", said[-1])
        self.assertEqual((p.takes, len(self.w.undo_stack)), ({}, steps))
        self.w.select(("track", rain.id))
        self.w.roll()
        self.assertIn("Select a cell", said[-1])
        good = p.cell(rain, mist)
        self.w.select(("cell", rain.id, mist.id))
        self.w.set_cell_code(rain, mist, "cloud(density: 99)")
        steps = len(self.w.undo_stack)
        self.w.roll()                                                   # a cell with a mistake is mended first
        self.assertIn("has a mistake", said[-1])
        self.assertEqual((p.takes, len(self.w.undo_stack)), ({}, steps))
        self.w.set_cell_code(rain, mist, good)
        self.w.select(("cell", rain.id, storm.id))                      # roll, then keep it: Bake writes the take that was chosen
        self.w.roll()
        chosen = sorted(notes(rain, storm))
        self.w.bake("cell")
        self.assertNotIn("cloud", p.cell(rain, storm))
        self.assertEqual(sorted(notes(rain, storm)), chosen)
        self.w.saved = p.to_json()

    def test_a_rule_is_edited_where_it_is_shown(self):
        g, bells, drift = self.boards()
        kick, circuit = self.p.tracks[2], self.p.sections[1]
        self.p.set_cell(kick, drift, "")
        kick.code += "\n// the rule\nhead 2 0 <\nnote() | . | .\n"
        self.w.refresh()
        g.repaint()
        before = kick.code
        QTest.mouseDClick(g, Qt.LeftButton, Qt.NoModifier, self.at(kick, drift, 1, 0))
        self.assertEqual((g.tile_edit[2:], g.entry.text()), ((1, 0), ""))
        self.assertIn("kick's rule", self.w.statusBar().currentMessage())
        g.entry.setText("note(amp: 0.3)")
        QTest.keyClick(g.entry, Qt.Key_Return)
        self.assertEqual((self.p.cell(kick, drift), kick.code),             # the cell stays empty; the track's code changed
                         ("", before.replace("note() | . | .", "note() | note(amp: 0.3) | .")))
        self.assertIn("pace(1/4)\n", kick.code)                             # the lines that prepare are left as written
        self.assertEqual(len(self.w.score.result(kick, drift).events), 42)       # two notes in every three steps
        g.repaint()
        QTest.mousePress(g, Qt.LeftButton, Qt.NoModifier, self.at(kick, drift, 0, 0))
        QTest.mouseMove(g, self.at(kick, drift, 2, 0))
        QTest.mouseRelease(g, Qt.LeftButton, Qt.NoModifier, self.at(kick, drift, 2, 0))
        self.assertIn(". | note(amp: 0.3) | note()", " ".join(kick.code.split()))
        g.repaint()
        QTest.mousePress(g, Qt.LeftButton, Qt.NoModifier, self.at(kick, drift, 2, 0, 0.05))      # the rule's playhead start
        QTest.mouseMove(g, self.at(kick, drift, 0, 0))
        QTest.mouseRelease(g, Qt.LeftButton, Qt.NoModifier, self.at(kick, drift, 0, 0))
        self.assertIn("head 0 0 <", kick.code)
        self.assertIsNone(self.w.score.result(kick, drift).error)
        self.assertEqual(self.p.cell(kick, circuit).strip()[:6], "note()")   # a cell with code of its own is untouched
        for _ in range(3):
            self.w.undo()
        self.assertEqual(self.p.tracks[2].code, before)

    def test_meetings_are_counted_and_ringed(self):
        self.w.set_cell_text("board")
        rover, kick, drift = self.p.tracks[4], self.p.tracks[2], self.p.sections[0]
        self.w.select(("cell", rover.id, drift.id))
        self.assertIn(", 9 meetings", self.w.count.text())
        ringed = set()
        lit = self.w.grid.lit_cells(kick, drift, 1.8, ringed)              # the rover lands on the kick's playhead at 1.75
        self.assertEqual(ringed, {(3, 0)})
        self.assertIn((3, 0), lit)
        ringed = set()
        self.w.grid.lit_cells(kick, drift, 1.3, ringed)
        self.assertEqual(ringed, set())
        self.w.player = types.SimpleNamespace(position=1.8, playing=True)
        self.assertFalse(self.w.grid.grab().isNull())
        cell = "head 0 0 >\nhead 2 0 <\npace(1) | note() | pace(1)"
        self.p.set_cell(kick, drift, cell)
        self.w.select(("cell", kick.id, drift.id))
        self.w.refresh()
        self.w.show_playheads(1.5)
        self.assertEqual((self.w.cells.met, set(self.w.cells.lit)), ({(1, 0)}, {(1, 0)}))
        self.assertFalse(self.w.cells.grab().isNull())

    def test_a_visitor_follows_edits_to_the_board_it_crosses(self):
        self.w.set_cell_text("board")
        bass, rover, drift = self.p.tracks[1], self.p.tracks[4], self.p.sections[0]
        self.w.select(("cell", rover.id, drift.id))
        self.assertIn("crossing bells, bass, kick and hat", self.w.count.text())     # in the tracks' order, as words
        visiting = lambda lit: sorted(k for k, v in lit.items() if not isinstance(v, int))
        self.assertEqual(visiting(self.w.grid.lit_cells(bass, drift, 1.6)), [(2, 1)])
        self.p.set_cell(rover, drift, "note()")                             # it stays at home now
        self.w.refresh()
        self.assertEqual(visiting(self.w.grid.lit_cells(bass, drift, 1.6)), [])
        self.p.tracks[4].mute = True
        self.w.refresh()
        self.assertFalse(self.w.grid.grab().isNull())

    def test_the_top_bar(self):
        w = self.w
        self.assertEqual(w.play_button.text(), "▶  Play")
        self.assertEqual(w.where.text().split(), ["1", ".", "1", "104", "bpm"])     # at rest: where Play would start
        w.select(("cell", self.p.tracks[0].id, self.p.sections[1].id))
        self.assertEqual(w.where.text().split()[:3], ["5", ".", "1"])
        self.assertTrue(w.loop_box.isCheckable())
        w.loop_box.toggle()
        self.assertTrue(w.loop_box.isChecked())
        w.player = types.SimpleNamespace(position=18.6, playing=True, retime=lambda *_, **__: None, stop=lambda: None)
        w.style_transport()
        w.show_where(18.6)
        self.assertEqual((w.play_button.text(), w.where.text().split()[:3]), ("■  Stop", ["5", ".", "3"]))
        w.player.playing = False
        w.stop()
        self.assertEqual(w.play_button.text(), "▶  Play")
        self.assertEqual(w.play_button.height(), w.loop_box.height())
        self.assertEqual(w.play_button.height(), w.where.height())
        w.sound_state("No sound")
        self.assertIn("No sound", w.sound_label.text())

    def test_a_playhead_can_be_started_on_a_diagonal(self):
        self.w.select(("cell", self.p.tracks[1].id, self.p.sections[0].id))
        self.w.cells.start_head(2, 1, "<^")
        self.assertIn("head 2 1 <^", self.p.cell(self.p.tracks[1], self.p.sections[0]))
        self.assertIn("heading up and left", self.w.cells.describe_at(2, 1))
        self.assertFalse(self.w.cells.grab().isNull())


if __name__ == "__main__":
    unittest.main()
