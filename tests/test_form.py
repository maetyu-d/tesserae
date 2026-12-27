"""The form: code that decides which sections play, and when."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tesserae import instruments  # noqa: E402
from tesserae.model import Project  # noqa: E402
from tesserae.score import FORM_BARS, Score  # noqa: E402

LIBRARY = instruments.scan()


def song(form=""):
    """Two tracks, sections A (1 bar) and B (2 bars); each cell plays one note a bar."""
    p = Project()
    p.setup = "scale(\\midi)"
    lead, drum = p.add_track("boustroTone"), p.add_track("boustroTone")
    lead.name, drum.name = "lead", "drum"
    a, b = p.add_section(bars=1), p.add_section(bars=2)
    a.name, b.name = "A", "B"
    p.set_cell(lead, a, "note(60, step: 4)")
    p.set_cell(lead, b, "note(62 + visit, step: 4)")
    p.set_cell(drum, a, "note(36, step: 4)")
    p.set_cell(drum, b, "note(38, step: 4)")
    p.form = form
    return p, Score(p, LIBRARY)


def heard(score):
    return " ".join(f"{t.name[0]}{e.pitch}@{beat:g}" for beat, t, e in
                    sorted(score.between(0, score.length), key=lambda x: (x[0], -ord(x[1].name[0]), x[2].pitch)))


class Form(unittest.TestCase):
    def test_no_form_plays_left_to_right(self):
        p, score = song()
        self.assertEqual([(part.section.name, float(part.start)) for part in score.parts], [("A", 0), ("B", 4)])
        self.assertEqual((score.length, heard(score)), (12, "l60@0 d36@0 l62@4 d38@4 l62@8 d38@8"))

    def test_order_repeats_and_visits(self):
        p, score = song("B | A | B | @")
        self.assertEqual([(part.section.name, float(part.start), part.visit) for part in score.parts],
                         [("B", 0, 0), ("A", 8, 0), ("B", 12, 1)])
        self.assertEqual(score.length, 20)
        self.assertIn("l63@12", heard(score))        # the cell reads `visit`

    def test_bars_tracks_and_transpose(self):
        p, score = song("B(bars: 1, only: \\lead) | A(mute: [\\lead], transpose: 12) | @")
        self.assertEqual(heard(score), "l62@0 d48@4")
        self.assertEqual(score.length, 8)

    def test_two_playheads_layer_sections(self):
        p, score = song("if(beat == 0, { fork(\\down) }) | A | A | @\n> | B(only: \\drum) | @")
        self.assertEqual([(part.section.name, float(part.start)) for part in score.parts], [("A", 0), ("B", 0), ("A", 4)])
        self.assertEqual(heard(score), "l60@0 d36@0 d38@0 l60@4 d36@4 d38@4")

    def test_paths_choices_and_loops(self):
        p, score = song("A | again: B | if(n < 4, { jump(again) }) | A | @")
        self.assertEqual("".join(part.section.name for part in score.parts), "ABBBA")
        p, score = song("A | B")                    # never stops
        self.assertEqual(score.length, FORM_BARS * 4)
        p, score = song("A | B | v\n@ | . | <")
        self.assertEqual("".join(part.section.name for part in score.parts), "AB")

    def test_a_broken_form_falls_back_to_the_order(self):
        p, score = song("A | Chorus | @")
        self.assertIn("Chorus", str(score.form_result.error))
        self.assertEqual((score.form_result.error.source, score.form_result.error.cell), ("form", (1, 0)))
        self.assertEqual("".join(part.section.name for part in score.parts), "AB")
        p, score = song("A(bars: 0)")
        self.assertIn("longer than zero", str(score.form_result.error))
        p, score = song("A(only: 3)")
        self.assertIn("track names", str(score.form_result.error))
        p, score = song("> | <")
        self.assertIn("goes round", str(score.form_result.error))

    def test_section_names_do_nothing_in_cells(self):
        p, score = song()
        p.set_cell(p.tracks[0], p.sections[0], "B")
        self.assertIn("nothing is called 'B'", str(score.result(p.tracks[0], p.sections[0]).error))

    def test_saved_with_the_project(self):
        p, _ = song("B | A | @")
        self.assertEqual(Project.from_json(p.to_json()).form, "B | A | @")
        old = p.to_json().replace('"form": "B | A | @",', "")
        self.assertEqual(Project.from_json(old).form, "")

    def test_gain_follows_the_form(self):
        p, score = song("A | B | A | @")
        p.set_cell(p.tracks[0], p.sections[1], "gain(-12) | note(62, step: 4)")
        self.assertEqual(score.trims(p.tracks[0]), [(4.0, 4.0, 0.0, -12.0), (8.0, 8.0, -12.0, -12.0)])
        self.assertEqual(score.trim_state(p.tracks[0], 13), (-12.0, -12.0, 0.0))


if __name__ == "__main__":
    unittest.main()
