"""Bake: generated music written back out as plain code that plays the same."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
from tesserae import bake, instruments                     # noqa: E402
from tesserae.model import Project                         # noqa: E402
from tesserae.score import Score                           # noqa: E402

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def song(score):
    return [(round(b, 6), t.id, e.pitch, round(e.hold, 6), sorted(e.controls.items())) for b, t, e in score.between(0, score.length)]


def notes(score, track, section, part=None):
    r = score.result(track, section, part)
    assert r.error is None, r.error
    return sorted((round(e.beat, 6), e.pitch, round(e.hold, 6), tuple(sorted(e.controls.items()))) for e in r.events)


class Bake(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = instruments.scan()

    def load(self, name="15-rules"):
        self.p = Project.load(str(EXAMPLES / f"{name}.tesserae"))
        self.score = Score(self.p, self.library)
        self.tracks = {t.name: t for t in self.p.tracks}
        return self.score

    def test_a_rule_cell_becomes_its_notes(self):
        sc = self.load()
        arp, loop = self.tracks["arp"], self.p.sections[0]
        before = notes(sc, arp, loop)
        said = bake.cell(sc, arp, loop)
        code = self.p.cell(arp, loop)
        self.assertIn("54 notes", said)
        self.assertIn("voices play these same notes", said)
        self.assertTrue(code.startswith("// baked from the track's rule\nplay(phrase("))
        self.assertEqual(notes(sc, arp, loop), before)
        r = sc.result(arp, loop)
        self.assertFalse(r.rule or r.reads)
        self.assertLess(max(map(len, code.splitlines())), 100)
        self.p.set_cell(arp, loop, code.replace("[0, D3]", "[0, A4]"))          # and it can be edited by hand
        self.assertIn(69, [e.pitch for e in sc.result(arp, loop).events])

    def test_a_swung_late_and_loose_cell_bakes_where_its_notes_fell(self):
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "05-feel.tesserae"))
        sc = Score(p, instruments.scan())
        by = {t.name: t for t in p.tracks}
        laid = next(s for s in p.sections if s.name == "Laid")
        for name in ("snare", "hat", "keys"):                   # late with a rushing roll; loose; a whole part late
            before = list(sc.result(by[name], laid).events)
            self.assertIn("Baked", bake.cell(sc, by[name], laid))
            self.assertTrue(bake.same_notes(sc.result(by[name], laid).events, before))
            self.assertIn("swing(50) | loose(0) | accent(1) | set(late: 0)", p.cell(by[name], laid))

    def test_a_cell_on_an_accented_track_bakes_at_the_levels_heard(self):
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "05-feel.tesserae"))
        sc = Score(p, instruments.scan())
        kick = next(t for t in p.tracks if t.name == "kick")
        kick.code += "accent([1, 0.5])\n"
        before = list(sc.result(kick, p.sections[0]).events)
        self.assertEqual(len({e.controls["amp"] for e in before}), 2)
        self.assertIn("Baked", bake.cell(sc, kick, p.sections[0]))
        self.assertTrue(bake.same_notes(sc.result(kick, p.sections[0]).events, before))

    def test_a_cell_that_records_or_replays_is_left_alone(self):
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "05-feel.tesserae"))
        sc = Score(p, instruments.scan())
        kick = next(t for t in p.tracks if t.name == "kick")
        old = "record(\\x, beats: 4) | play(kicks) | replay(\\x, step: 4)\n"
        p.set_cell(kick, p.sections[0], old)
        with self.assertRaises(bake.Refused) as no:
            bake.cell(sc, kick, p.sections[0])
        self.assertIn("the song's own sound", str(no.exception))
        self.assertEqual(p.cell(kick, p.sections[0]), old)

    def test_a_cell_that_reads_stops_following(self):
        sc = self.load()
        echo, arp, loop = self.tracks["echo"], self.tracks["arp"], self.p.sections[0]
        before = notes(sc, echo, loop)
        bake.cell(sc, echo, loop)
        arp.code = "set(step: 1)\nnote(0)"
        self.assertEqual(notes(sc, echo, loop), before)

    def test_every_cell_of_every_example_bakes_exactly(self):
        for name in ("15-rules", "03-form", "04-tempo", "02-patterns", "12-canon", "01-start"):
            sc = self.load(name)
            for t in self.p.tracks:
                for s in self.p.sections:
                    r = sc.result(t, s)
                    if r.error or not (r.events or self.p.cell(t, s).strip() or r.rule):
                        continue
                    before, fades = notes(sc, t, s), sorted(r.gains)
                    bake.cell(sc, t, s)
                    self.assertEqual(notes(sc, t, s), before, (name, t.name, s.name))
                    if all(at == 0 for at, _, _ in fades):
                        self.assertEqual(sorted(sc.result(t, s).gains), fades, (name, t.name, s.name))

    def test_sounds_without_pitch_and_shared_settings(self):
        sc = self.load()
        hat, loop = self.tracks["hat"], self.p.sections[0]
        bake.cell(sc, hat, loop)
        code = self.p.cell(hat, loop)
        self.assertIn("[1/2], [5/4],", code)
        self.assertIn("hold: 1/4, amp: 0.1))", code)                 # written once, not on every note

    def test_settings_that_differ_stay_on_their_notes(self):
        p = self.p = Project.blank()
        t, s = p.tracks[0], p.sections[0]
        sc = Score(p, self.library)
        p.set_cell(t, s, "note(seq(n, 0, 4), step: 4, hold: seq(n, 1, 2), amp: seq(n, 0.1, 0.2))")
        before = notes(sc, t, s)
        bake.cell(sc, t, s)
        self.assertIn("[0, C4, hold: 1, amp: 0.1]", p.cell(t, s))
        self.assertEqual(notes(sc, t, s), before)

    def test_a_cell_at_its_tracks_own_tempo(self):
        p = self.p = Project.blank()
        t, s = p.tracks[0], p.sections[0]
        sc = Score(p, self.library)
        t.code = "tempo(tempo * 3/2)"
        p.set_cell(t, s, "gain(-6, beats: 3) | play(steps([0, 2, 4], step: 1), beats: 24)")
        before, fades = notes(sc, t, s), sc.result(t, s).gains
        self.assertEqual(len(before), 24)
        self.assertNotIn("not kept", bake.cell(sc, t, s))
        self.assertEqual(notes(sc, t, s), before)
        self.assertEqual(sc.result(t, s).gains, fades)                # a fade at the start is kept

    def test_what_cannot_be_baked_is_left_alone(self):
        p = self.p = Project.blank()
        t, s = p.tracks[0], p.sections[0]
        sc = Score(p, self.library)
        for code, words in (("", "nothing here"), ("note(", "mistake"), ("scale(\\midi) | note(60.5, step: 4)", "between semitones"),
                            ("scale(\\midi) | note(3, step: 4)", "below C0")):
            p.set_cell(t, s, code)
            with self.assertRaises(bake.Refused) as caught:
                bake.cell(sc, t, s)
            self.assertIn(words, str(caught.exception), code)
            self.assertEqual(p.cell(t, s), code)
        p.set_cell(t, s, "rest(4) | gain(-6) | note(0, step: 4)")
        self.assertIn("fades part-way through were not kept", bake.cell(sc, t, s))
        p.set_cell(t, s, "// silent")
        bake.cell(sc, t, s)
        self.assertEqual(p.cell(t, s), "// baked from its code\n// baked: nothing plays here\n")

    def test_a_track_bakes_only_its_generated_cells(self):
        sc = self.load()
        snare, loop, brk = self.tracks["snare"], *self.p.sections
        kick = self.tracks["kick"]
        written = self.p.cell(kick, brk)
        self.assertEqual(bake.track(sc, kick), "Baked 1 cell on kick")       # its Break cell is written by hand
        self.assertEqual(self.p.cell(kick, brk), written)
        self.assertEqual(bake.track(sc, snare), "Baked 2 cells on snare")    # one plays the rule, one reads the hat
        with self.assertRaises(bake.Refused):
            bake.track(sc, snare)

    def test_the_form_is_written_out_as_it_played(self):
        sc = self.load()
        before = song(sc)
        self.assertEqual(bake.form(sc), "Baked the form: 7 parts, now written out in a row")
        self.assertEqual(self.p.form.splitlines()[1],
                         "Loop(energy: 1/10) | Loop(energy: 2/5) | Loop(energy: 7/10) | Loop(energy: 1) | Break | "
                         "Loop(energy: 1, lift: 2) | Loop(bars: 2, energy: 3/10) | @")
        self.assertEqual(song(sc), before)
        self.assertEqual(sc.form_result.reads, [])                    # it no longer counts anything
        self.tracks["hat"].code = "rest(1)"
        self.assertEqual(len(sc.parts), 7)

    def test_forms_with_tempo_and_settings(self):
        for name in ("03-form", "04-tempo"):
            sc = self.load(name)
            before, bpm = song(sc), [sc.tempo_map.bpm(b) for b in range(0, int(sc.length), 3)]
            bake.form(sc)
            self.assertEqual(song(sc), before, name)
            self.assertEqual([sc.tempo_map.bpm(b) for b in range(0, int(sc.length), 3)], bpm, name)
        self.assertIn("tempo(132, beats: 16) | Round", self.p.form)

    def test_gaps_values_and_refusals_in_the_form(self):
        p = self.p = Project.blank()
        sc = Score(p, self.library)
        p.set_cell(p.tracks[0], p.sections[0], "note(k, step: 4)")
        p.setup = "k = 0"
        with self.assertRaises(bake.Refused):
            bake.form(sc)                                             # no form
        p.form = "A(k: 1/3, who: \\x, all: [1, D3]) | rest(6) | if(chance(50), { A }, { A(k: 2) }) | @"
        before = song(sc)
        bake.form(sc)
        self.assertIn("A(all: [1, D3], k: 1/3, who: \\x) | rest(6) | A", p.form)
        self.assertEqual(song(sc), before)
        for form, words in (("fork(\\down) | A | @\n> | A | @", "sound together"), ("A | nonsense( | @", "mistake")):
            p.form = form
            with self.assertRaises(bake.Refused) as caught:
                bake.form(sc)
            self.assertIn(words, str(caught.exception))
            self.assertEqual(p.form, form)


if __name__ == "__main__":
    unittest.main()
