"""The form: code that decides which sections play, and when."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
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

    def test_a_section_can_be_chosen_by_value(self):
        p, score = song("play(\\B) | play(\\A, bars: 2, transpose: 12) | @")
        self.assertEqual([(q.section.name, float(q.start), float(q.beats)) for q in score.parts], [("B", 0, 8), ("A", 8, 8)])
        self.assertEqual(score.parts[1].transpose, 12)
        p, score = song("play(choose([\\A, \\B], weights: [1, 0])) | if(n >= 3, { @ })")
        self.assertEqual([q.section.name for q in score.parts], ["A", "A", "A"])
        for form, words in (("play(\\C) | @", "no section called C; there are A, B"), ("play(3) | @", "with a backslash"),
                            ("play() | @", "needs a section's name")):
            self.assertIn(words, str(song(form)[1].form_result.error), form)

    def test_weights_can_depend_on_the_section_before(self):
        # after A always B, after B always A; the first is A because nothing was played yet
        table = "w = [[0, 1], [1, 0]] | a: play(choose([\\A, \\B], weights: w[was == \\B])) | if(n < 6, { jump(a) }, { @ })"
        self.assertEqual("".join(q.section.name for q in song(table.replace("[[0, 1], [1, 0]]", "[[1, 0], [1, 0]]"))[1].parts), "AAAAAA")
        p, score = song(table.replace("w[was == \\B]", "w[was != \\A]"))
        self.assertEqual("".join(q.section.name for q in score.parts), "ABABAB")        # nothing played yet is not A, so the second row comes first
        p, score = song("if(was == \\none, { A }, { B }) | if(n > 2, { @ })")
        self.assertEqual("".join(q.section.name for q in score.parts), "ABB")
        leaning = "w = [[1, 4], [4, 1]] | a: play(choose([\\A, \\B], weights: w[was == \\B])) | if(n < 40, { jump(a) }, { @ })"
        names = "".join(q.section.name for q in song(leaning)[1].parts)
        changes = sum(a != b for a, b in zip(names, names[1:]))
        self.assertTrue(len(names) == 40 and 22 <= changes <= 38, (names, changes))     # mostly the other one next
        self.assertEqual(names, "".join(q.section.name for q in song(leaning)[1].parts))    # and the same every time
        p.set_cell(p.tracks[0], p.sections[0], "note(60 + (was == \\A))")
        self.assertIn("belongs in the form", str(score.result(p.tracks[0], p.sections[0]).error))

    def test_a_chain_chooses_the_next_section(self):
        p, score = song("a: play(chain([\\A, \\B], [[0, 1], [1, 0]], start: \\B)) | if(n < 6, { jump(a) }, { @ })")
        self.assertEqual("".join(q.section.name for q in score.parts), "BABABA")
        leaning = "a: play(chain([\\A, \\B], [[1, 4], [4, 1]]), transpose: 12) | if(n < 40, { jump(a) }, { @ })"
        names = "".join(q.section.name for q in song(leaning)[1].parts)
        changes = sum(a != b for a, b in zip(names, names[1:]))
        self.assertTrue(len(names) == 40 and names[0] == "A" and 22 <= changes <= 38, (names, changes))
        self.assertEqual(names, "".join(q.section.name for q in song(leaning)[1].parts))
        self.assertIn("\\C is not one", str(song("play(chain([\\A, \\B], [[0, 1], [1, 0]], start: \\C)) | @")[1].form_result.error))
        self.assertIn("play needs a section's name", str(song("play(chain([1, 2], [[0, 1], [1, 0]])) | @")[1].form_result.error))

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


class Notes(unittest.TestCase):
    def test_the_form_says_when_it_is_given_notes(self):
        for code in ("note(60) | A | @", "A | cloud(density: 4) | @", "chord(0) | A | @", "emit(3) | A | @"):
            _, score = song(code)
            self.assertIn("the form plays sections, not notes", str(score.form_result.error), code)
        _, score = song("rest(4) | A | B | @")                      # a silence is the form's to make
        self.assertIsNone(score.form_result.error)
        self.assertEqual([(part.section.name, float(part.start)) for part in score.parts], [("A", 4), ("B", 8)])


class Proportion(unittest.TestCase):
    def test_one_series_sets_the_whole(self):
        p, score = song("proportion([2, 1], [\\A, \\B]) | @")
        self.assertIsNone(score.form_result.error)                  # three units of three bars: two of A, one of B
        self.assertEqual([(q.section.name, float(q.start)) for q in score.parts], [("A", 0), ("A", 12), ("B", 24)])
        self.assertEqual(float(score.length), 36)
        p.setup += "\nseries = [2, 1]\nunit = 0"
        p.form = "proportion(series, [\\A, \\B]) | @"
        p.set_cell(p.tracks[0], p.sections[0], "note(60 + unit, step: 1) | note(72 + group(bar, series), step: 1) | note(84 + within(bar, series), step: 2)")
        score = Score(p, instruments.scan())
        heard = [[e.pitch for e in score.result(p.tracks[0], q.section, q).events] for q in score.parts[:2]]
        self.assertEqual(heard, [[60, 72, 84, 60, 72, 85, 60, 73, 84], [61, 72, 84, 61, 72, 85, 61, 73, 84]])   # unit, and the bars phrased 2 + 1
        _, score = song("proportion([2, 1], \\A, bars: 1) | @")
        self.assertEqual([(q.section.name, float(q.start)) for q in score.parts], [("A", 0), ("A", 4), ("A", 8)])
        for code, words in (("proportion([2, 1], [\\A, \\Z]) | @", "there is no section"), ("proportion([0, 1], [\\A]) | @", "1 or more"),
                            ("proportion(3, \\A) | @", "a series of numbers and the sections")):
            _, score = song(code)
            self.assertIn(words, str(score.form_result.error), code)

    def test_sections_are_dealt(self):
        _, score = song("a: play(deal([\\A, \\B])) | if(n < 6, { jump(a) }, { @ })")
        self.assertIsNone(score.form_result.error)
        names = [q.section.name for q in score.parts]
        self.assertTrue(len(names) == 6 and all(a != b for a, b in zip(names, names[1:])), names)


class Moments(unittest.TestCase):
    def test_the_form_counts_how_often_a_section_has_played(self):
        _, score = song("a: play(deal([\\A, \\B])) | if(times(was) < 3, { jump(a) }, { @ })")
        self.assertIsNone(score.form_result.error)
        names = [q.section.name for q in score.parts]
        self.assertEqual(max(names.count("A"), names.count("B")), 3)        # it ends when one has come a third time
        self.assertEqual(names.count(names[-1]), 3)
        _, score = song("A | if(times(\\Q) > 0, { @ })")
        self.assertIn("times needs a section's name", str(score.form_result.error))

    def test_a_section_hands_values_to_the_next(self):
        p, score = song("after(\\A, loud: 3) | A | B | B | A | A(loud: 9) | B | @")
        p.setup += "\nloud = 0"
        for section in p.sections:
            p.set_cell(p.tracks[0], section, "note(60 + loud, step: 16)")
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        heard = [(q.section.name, score.result(p.tracks[0], q.section, q).events[0].pitch) for q in score.parts]
        self.assertEqual(heard, [("A", 60), ("B", 63), ("B", 60), ("A", 60), ("A", 69), ("B", 63)])     # only the one straight after A
        for code, words in (("after(\\Z, x: 1) | @", "a section's name"), ("after(\\A, bar: 1) | @", "already means something"),
                            ("after(loud: 1) | @", "a section and the values")):
            _, score = song(code)
            self.assertIn(words, str(score.form_result.error), code)


class Formula(unittest.TestCase):
    def test_one_tune_sets_the_whole(self):
        p, _ = song("formula(tune, [\\A, \\B]) | @")
        p.setup += "\ndef tune = phrase([0, 60], [1, 62], [3/2, 67], [2, 60], beats: 4)\ncentre = 0\nunit = 0"
        p.set_cell(p.tracks[0], p.sections[0], "note(centre, step: 16)")
        p.set_cell(p.tracks[0], p.sections[1], "note(centre + unit, step: 16)")
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([(q.section.name, float(q.start)) for q in score.parts], [("A", 0), ("B", 4), ("A", 6), ("B", 8)])
        self.assertEqual(float(score.length), 16)                   # a bar for each beat of the tune
        self.assertEqual([score.result(p.tracks[0], q.section, q).events[0].pitch for q in score.parts], [60, 63, 67, 63])
        p.form = "formula(tune, \\A, bars: 2) | @"
        score = Score(p, instruments.scan())
        self.assertEqual([(q.section.name, float(q.start)) for q in score.parts], [("A", 0), ("A", 8), ("A", 12), ("A", 16)])
        for code, words in (("formula(3, \\A) | @", "a tune and the sections"), ("formula(tune, \\Z) | @", "there is no section")):
            p.form = code
            self.assertIn(words, str(Score(p, instruments.scan()).form_result.error), code)


class Wander(unittest.TestCase):
    """The example whose form chooses its next section by weighted chance."""
    def setUp(self):
        self.p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "16-wander.tesserae"))
        self.score = Score(self.p, LIBRARY)

    def test_it_wanders_and_ends(self):
        self.assertIsNone(self.score.form_result.error)
        names = [q.section.name for q in self.score.parts]
        self.assertEqual((len(names), names[0], names[-1], float(self.score.parts[-1].beats)), (13, "Still", "Still", 4))
        self.assertEqual(set(names), {"Still", "Rise", "Peak"})
        for before, after in zip(names, names[1:-1]):
            self.assertFalse(before == "Still" and after == "Peak", names)      # that weight is 0
        self.assertEqual(names, [q.section.name for q in Score(self.p, LIBRARY).parts])
        for q in self.score.parts:
            for t in self.p.tracks:
                r = self.score.result(t, q.section, q)
                self.assertIsNone(r.error, f"{t.name}, {q.section.name}: {r.error}")


class Metre(unittest.TestCase):
    """A section may have beats to the bar of its own."""
    def test_a_section_in_its_own_metre(self):
        p, _ = song("A | B | B(bars: 1) | A | @")
        a, b = p.sections
        b.beats = 3
        lead = p.tracks[0]
        p.set_cell(lead, b, "note(60 + beatsPerBar, step: beatsPerBar) | note(70 + bar, step: beatsPerBar)")
        sc = Score(p, LIBRARY)
        self.assertIsNone(sc.form_result.error)
        self.assertEqual((p.bar_beats(a), p.bar_beats(b), p.section_beats(b)), (4, 3, 6))
        self.assertEqual([(float(q.start), float(q.beats)) for q in sc.parts], [(0, 4), (4, 6), (10, 3), (13, 4)])
        self.assertEqual([(e.beat, e.pitch) for e in sc.result(lead, b).events], [(0, 63), (3, 71)])
        self.assertEqual([sc.where(x) for x in (0, 4, 7, 9.5, 10, 13, 16, 17)],
                         [(0, 0), (1, 0), (2, 0), (2, 2.5), (3, 0), (4, 0), (4, 3), (5, 0)])
        p.set_cell(p.tracks[1], b, "accent([1, 0.5, 0.5]) | set(amp: 0.2) | note(40, step: 1)")
        self.assertEqual([round(e.controls["amp"], 2) for e in sc.result(p.tracks[1], b).events], [0.2, 0.1, 0.1] * 2)   # accents follow the metre
        b.beats = 5                                             # and the song follows a change
        self.assertEqual([float(q.beats) for q in sc.parts], [4, 10, 5, 4])
        self.assertEqual([(e.beat, e.pitch) for e in sc.result(lead, b).events], [(0, 65), (5, 71)])

    def test_it_is_kept_split_and_copied(self):
        p, _ = song()
        a, b = p.sections
        self.assertNotIn('"beats"', p.to_json().replace('"beats_per_bar"', ""))    # the song's own metre is not written
        b.beats = 7
        again = Project.from_json(p.to_json())
        self.assertEqual([s.beats for s in again.sections], [0, 7])
        self.assertEqual(again.length, 4 + 14)
        self.assertEqual((p.split_section(b, 1).beats, p.duplicate_section(b).beats), (7, 7))


if __name__ == "__main__":
    unittest.main()
