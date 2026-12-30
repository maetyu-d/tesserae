"""Values the form passes into a section, and the rule a track's empty cells play."""
import os
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
from tesserae import instruments, lang                     # noqa: E402
from tesserae.model import Project                         # noqa: E402
from tesserae.score import Score                           # noqa: E402

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "15-rules.tesserae"


def run(cell, track="", setup="", section="", given=None, length=4):
    r = lang.run([("setup", setup), ("section A", section), ("track t", track), ("cell", cell)],
                 lang.Context(length=length, given=given))
    return r


def pitches(r):
    assert r.error is None, r.error
    return [e.pitch for e in r.events]


def form(code, setup=""):
    return lang.run([("setup", setup), ("form", code)], lang.Context(length=64, sections={"A": 4, "B": 8}))


class Passed(unittest.TestCase):
    def test_a_passed_value_is_read_in_the_cell(self):
        self.assertEqual(pitches(run("note(k, step: 4)", given={"k": 7})), [72])

    def test_it_stands_in_for_a_default_wherever_the_default_is_written(self):
        for where in ("setup", "section", "track"):
            self.assertEqual(pitches(run("note(k, step: 4)", **{where: "k = 2"})), [64], where)
            self.assertEqual(pitches(run("note(k, step: 4)", given={"k": 7}, **{where: "k = 2"})), [72], where)

    def test_code_after_the_default_sees_the_passed_value(self):
        r = run("note(0, step: 4)", setup="key = C4\nscale(\\major, root: key)", given={"key": lang.note_name("F3")})
        self.assertEqual(pitches(r), [53])
        self.assertEqual(pitches(run("note(j, step: 4)", setup="k = 1\nj = k + 1", given={"k": 5})), [71])

    def test_the_cell_can_still_change_it(self):
        self.assertEqual(pitches(run("k = 4 | note(k, step: 4)", given={"k": 7})), [67])

    def test_forked_playheads_get_it_too(self):
        r = run("fork(\\down) | note(k, step: 4)\nnote(k + 2, step: 4)", given={"k": 7})
        self.assertEqual(sorted(pitches(r)), [72, 76])

    def test_without_a_value_or_a_default_the_name_is_unknown(self):
        self.assertIsNotNone(run("note(k, step: 4)").error)

    def test_the_form_passes_any_name_it_likes(self):
        r = form("A(energy: 0.2, key: F3, who: \\kick, all: [1, D3, \\x]) | B(bars: 1, transpose: 5, energy: 1) | @")
        self.assertIsNone(r.error)
        first, second = r.plays
        self.assertEqual({k: lang.shown(v) for k, v in first[6].items()}, {"energy": "0.2", "key": "F3", "who": "\\kick", "all": "[1, D3, \\x]"})
        self.assertEqual((second[2], second[5], second[6]), (4, 5, {"energy": 1}))      # the four settings still work
        self.assertEqual(lang.shown(Fraction(1, 3)), "1/3")

    def test_values_can_be_worked_out_in_the_form(self):
        r = form("A(energy: n / 4) | if(n < 3, { jump(cell(0, 0)) }) | @")
        self.assertEqual([p[6]["energy"] for p in r.plays], [0, Fraction(1, 4), Fraction(1, 2)])

    def test_names_that_mean_something_are_refused(self):
        for name in ("beat", "visit", "note", "C4", "A", "tune"):
            self.assertIn("already means something", str(form(f"A({name}: 1) | @", setup="def tune = steps([0])").error), name)

    def test_only_plain_values_can_be_passed(self):
        self.assertIn("can be passed", str(form("A(p: steps([0, 1])) | @").error))


class Rule(unittest.TestCase):
    RULE = "set(step: 1)\n> | note(0) | note(2) | <"

    def test_an_empty_cell_plays_its_tracks_rule(self):
        r = run("", track=self.RULE)
        self.assertEqual(pitches(r), [60, 64, 64, 60])
        self.assertTrue(r.rule)

    def test_a_written_cell_replaces_the_rule_but_keeps_what_it_prepared(self):
        r = run("note(7)", track=self.RULE)
        self.assertEqual(pitches(r), [72] * 4)                       # the rule's notes are gone, its step of 1 is not
        self.assertFalse(r.rule)

    def test_a_comment_alone_keeps_the_cell_silent(self):
        r = run("// not here", track=self.RULE)
        self.assertEqual((pitches(r), r.rule), ([], False))

    def test_no_rule_no_notes(self):
        r = run("", track="set(step: 1)")
        self.assertEqual((pitches(r), r.rule), ([], False))
        self.assertFalse(lang.has_rule("set(step: 1)\ndef a = 1\nk = 2"))
        self.assertTrue(lang.has_rule(self.RULE))
        self.assertTrue(lang.has_rule("note(0"))                    # unreadable: counted, so its mistake shows

    def test_a_rule_reads_passed_values_defs_and_visit(self):
        r = lang.run([("setup", "def up = k + visit"), ("section A", ""), ("track t", "note(up, step: 4)"), ("cell", "")],
                     lang.Context(length=4, given={"k": 2}, visit=2))
        self.assertEqual(pitches(r), [67])

    def test_a_rule_can_have_playheads_and_places(self):
        r = run("", track="set(step: 1)\nhead 1 0\nnote(0) | back: note(4) | jump(back)")
        self.assertEqual(pitches(r), [67] * 4)
        r = run("", track="head 0 0\nhead 0 1\nnote(0, step: 4)\nnote(4, step: 4)")
        self.assertEqual(sorted(pitches(r)), [60, 67])

    def test_a_place_named_above_the_rule_is_a_mistake(self):
        self.assertIn("rule's rows", str(run("", track="top: set(step: 1)\nnote(0)").error))

    def test_mistakes_in_a_rule_are_the_tracks(self):
        e = run("", track="set(step: 1)\nnote(0) | nonsense(").error
        self.assertEqual((e.source, e.line), ("track t", 2))
        e = run("", track="set(step: 1)\n> | <").error
        self.assertEqual(e.source, "track t")

    def test_setup_and_sections_still_cannot_play(self):
        for where in ("setup", "section"):
            self.assertIn("can only prepare", str(run("note(0)", **{where: "note(0)"}).error))
            self.assertIn("belong in cells", str(run("note(0)", **{where: "head 0 0\nk = 1"}).error))


class InTheSong(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = instruments.scan()

    def setUp(self):
        self.p = Project.load(str(EXAMPLE))
        self.score = Score(self.p, self.library)
        self.tracks = {t.name: t for t in self.p.tracks}

    def test_each_playing_gets_its_own_values(self):
        parts = self.score.parts
        self.assertIsNone(self.score.form_result.error)
        self.assertEqual([dict(part.given).get("energy") for part in parts],
                         [Fraction(1, 10), Fraction(2, 5), Fraction(7, 10), 1, None, 1, Fraction(3, 10)])
        kick = [len(self.score.result(self.tracks["kick"], part.section, part).events) for part in parts]
        self.assertEqual(kick, [0, 16, 16, 20, 0, 20, 8])            # silent, plain, plain, doubled, written silent...
        self.assertEqual(len({part.key for part in parts if part.section.name == "Loop"}), 6)

    def test_passed_values_reach_pitch(self):
        arp, parts = self.tracks["arp"], self.score.parts
        low = self.score.result(arp, parts[3].section, parts[3]).events[0].pitch
        high = self.score.result(arp, parts[5].section, parts[5]).events[0].pitch
        self.assertEqual(high - low, 3)                              # lift: 2 is two steps of D minor: D to F

    def test_the_form_goes_on_until_the_hat_is_busy(self):
        hat = self.tracks["hat"]
        counts = [len(self.score.result(hat, part.section, part).events) for part in self.score.parts[:4]]
        self.assertTrue(all(c < 45 for c in counts[:3]) and counts[3] >= 45, counts)
        self.assertEqual(self.score.form_result.reads, ["count"])
        hat.code = "note(step: 1/4)"                                 # busy from the start: one playing is enough
        self.assertEqual([part.section.name for part in self.score.parts], ["Loop", "Break", "Loop", "Loop"])
        hat.code = "rest(1)"                                         # never busy: the form runs to its limit
        self.assertEqual(self.score.length, 256 * 4)

    def test_the_example_has_a_voice(self):
        arp, parts = self.tracks["arp"], self.score.parts
        high, = self.score.voices(arp)
        self.assertEqual([t.name for t in self.score.players()][:3], ["arp", "high", "bass"])
        for part, soft in ((parts[0], 0), (parts[3], 0.5)):
            mine, theirs = self.score.result(high, part.section, part), self.score.result(arp, part.section, part)
            self.assertEqual([e.beat for e in mine.events], [e.beat for e in theirs.events])
            self.assertAlmostEqual(mine.events[0].controls["amp"], theirs.events[0].controls["amp"] * soft)
        loud = parts[5]                                              # the form's lift: 2, and the voice's two more
        self.assertEqual(self.score.result(high, loud.section, loud).events[0].pitch
                         - self.score.result(arp, loud.section, loud).events[0].pitch, 4)

    def test_the_arrangement_shows_the_first_playing(self):
        loop, brk = self.p.sections
        shown = self.score.result(self.tracks["hat"], loop)
        first = self.score.result(self.tracks["hat"], loop, self.score.parts[0])
        self.assertEqual([e.beat for e in shown.events], [e.beat for e in first.events])
        self.assertTrue(shown.rule and not shown.error)
        self.assertFalse(self.score.result(self.tracks["snare"], brk).rule)       # written by hand
        self.assertFalse(self.score.result(self.tracks["kick"], brk).rule)

    def test_rules_are_what_gets_played(self):
        notes = self.score.between(0, self.score.length)
        self.assertGreater(len(notes), 500)
        self.score.project.tracks[0].code = "set(step: 1/4)\n"       # take the arp's rule away
        fewer = self.score.between(0, self.score.length)
        self.assertLess(len(fewer), len(notes) - 200)

    def test_a_broken_rule_is_shown_as_the_tracks_mistake(self):
        hat = self.tracks["hat"]
        hat.code = "note(step: 1/4"
        self.assertIsNotNone(self.score.header_error("track hat"))
        hat.code = "set(amp: 0.1)"
        self.assertIsNone(self.score.header_error("track hat"))

    def test_the_example_reads_other_tracks(self):
        echo, arp, parts = self.tracks["echo"], self.tracks["arp"], self.score.parts
        for part in parts:
            mine, theirs = self.score.result(echo, part.section, part), self.score.result(arp, part.section, part)
            self.assertIsNone(mine.error)
            self.assertEqual((mine.reads, mine.rule), (["arp"], True))
            self.assertEqual(sorted(e.pitch for e in mine.events), sorted(e.pitch + 12 for e in theirs.events))
        brk = self.p.sections[1]
        self.assertEqual([e.beat for e in self.score.result(self.tracks["snare"], brk).events],
                         [e.beat for e in self.score.result(self.tracks["hat"], brk).events])

    def test_it_survives_saving_and_loading(self):
        path = os.path.join(tempfile.mkdtemp(), "again.tesserae")
        self.p.save(path)
        again = Score(Project.load(path), self.library)
        self.assertEqual(len(again.between(0, again.length)), len(self.score.between(0, self.score.length)))


class Reading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = instruments.scan()

    def setUp(self):
        p = self.p = Project.blank()
        self.a, self.sec = p.tracks[0], p.sections[0]
        self.a.name = "a"
        self.b = p.add_track("boustroTone", "b")
        self.k = p.add_track("kick808", "k")
        self.score = Score(p, self.library)

    def cell(self, track, code):
        self.p.set_cell(track, self.sec, code)

    def got(self, track, part=None):
        r = self.score.result(track, self.sec, part)
        self.assertIsNone(r.error, r.error)
        return [(float(e.beat), e.pitch) for e in r.events]

    def test_one_track_reads_another(self):
        self.cell(self.a, "note(0, step: 1) | note(4, step: 3)")
        self.cell(self.b, "play(from(\\a).transpose(12))")
        self.assertEqual(self.got(self.b), [(b, n + 12) for b, n in self.got(self.a)])
        self.assertEqual(self.score.result(self.b, self.sec).reads, ["a"])

    def test_it_follows_edits_to_what_it_reads(self):
        self.cell(self.a, "note(0, step: 4)")
        self.cell(self.b, "play(from(\\a))")
        self.assertEqual(self.got(self.b), [(b, 60) for b in (0, 4, 8, 12)])
        self.cell(self.a, "note(2, step: 8)")
        self.assertEqual(self.got(self.b), [(0, 64), (8, 64)])
        self.a.code = "scale(\\minor)"
        self.assertEqual(self.got(self.b), [(0, 63), (8, 63)])
        self.p.setup = "scale(\\major, root: D4)"
        self.a.code = ""
        self.assertEqual(self.got(self.b), [(0, 66), (8, 66)])

    def test_the_readers_own_scale_does_not_move_what_it_read(self):
        self.cell(self.a, "note(2, step: 16)")
        self.cell(self.b, "scale(\\minor, root: F2) | play(from(\\a))")
        self.assertEqual(self.got(self.b), [(0, 64)])

    def test_a_chain_of_three(self):
        self.cell(self.a, "note(0, step: 16)")
        self.cell(self.b, "play(from(\\a).transpose(1))")
        c = self.p.add_track("boustroTone", "c")
        self.cell(c, "play(from(\\b).transpose(1))")
        self.assertEqual(self.got(c), [(0, 62)])

    def test_reading_a_sound_without_pitch_gives_its_rhythm_on_the_root(self):
        self.cell(self.k, "note(step: 3)")
        self.cell(self.a, "scale(\\major, root: D3) | play(from(\\k))")
        self.assertEqual(self.got(self.a), [(b, 50) for b in (0, 3, 6, 9, 12, 15)])
        self.cell(self.k, "play(from(\\a))")                    # and the other way: the kick takes the rhythm
        self.cell(self.a, "note(0, step: 5)")
        self.assertEqual(self.got(self.k), [(b, None) for b in (0, 5, 10, 15)])

    def test_part_of_what_was_read(self):
        self.cell(self.a, "note(seq(n, 0, 2, 4, 7), step: 1)")
        self.cell(self.b, "play(from(\\a), beats: 2) | rest(14)")
        self.assertEqual(self.got(self.b), [(0, 60), (1, 64)])
        self.cell(self.b, "play(from(\\a).rotate(15))")
        self.assertEqual(self.got(self.b)[:2], [(0, 64), (1, 67)])
        self.cell(self.b, "play(from(\\a).mirror())")
        self.assertEqual(len(self.got(self.b)), 16)

    def test_a_reader_at_its_own_tempo_still_lines_up(self):
        self.cell(self.a, "note(0, step: 3)")
        self.cell(self.b, "tempo(tempo * 2) | play(from(\\a))")
        self.assertEqual([b for b, _ in self.got(self.b)], [b for b, _ in self.got(self.a)])

    def test_two_that_read_each_other_are_both_mistaken(self):
        self.cell(self.a, "play(from(\\b))")
        self.cell(self.b, "play(from(\\a))")
        for t in (self.a, self.b, self.a):
            self.assertIn("read each other", str(self.score.result(t, self.sec).error))
        self.assertIn("a and b read each other, so neither can go first", str(self.score.result(self.a, self.sec).error))
        self.cell(self.b, "note(0, step: 16)")                   # and mending one mends both
        self.assertEqual(self.got(self.a), [(0, 60)])

    def test_mistakes_say_what_is_wrong(self):
        for code, words in (("play(from(\\a))", "reads itself"), ("play(from(\\nobody))", "no track called nobody"),
                            ("play(from(3))", "track's name"), ("play(from(\\b))", "b has a mistake")):
            self.cell(self.b, "note(")
            self.cell(self.a, code)
            self.assertIn(words, str(self.score.result(self.a, self.sec).error), code)
        self.assertIn("already means something", str(run("last = 3 | note(0)").error))

    def test_a_broken_cell_is_read_as_its_last_working_version(self):
        self.cell(self.a, "note(0, step: 16)")
        self.cell(self.b, "play(from(\\a))")
        self.got(self.b)
        self.cell(self.a, "note(0, step: 16")
        self.assertEqual(self.got(self.b), [(0, 60)])

    def test_muted_and_left_out_tracks_can_still_be_read(self):
        self.cell(self.a, "note(0, step: 16)")
        self.cell(self.b, "play(from(\\a).transpose(7))")
        self.a.mute = True
        self.p.form = "A(only: \\b) | @"
        self.assertEqual([(t.name, e.pitch) for _, t, e in self.score.between(0, 16)], [("b", 67)])

    def test_last_is_what_this_cell_played_the_time_before(self):
        self.cell(self.a, "if(visit == 0, { note(0, step: 16) }, { play(last.transpose(2)) })")
        self.p.form = "A | A | A(bars: 1) | A | @"
        parts = self.score.parts
        self.assertEqual([self.got(self.a, part) for part in parts], [[(0, 60)], [(0, 62)], [(0, 64)], [(b, 66) for b in (0, 4, 8, 12)]])      # the one-bar playing, repeated
        self.assertEqual(self.score.result(self.a, self.sec, parts[2]).reads, ["last"])
        self.assertEqual(self.got(self.a), [(0, 60)])            # drawn, or looped alone: the first playing
        self.p.form = "A(transpose: 5) | A | @"                 # the form's own transpose is not read back
        self.assertEqual([e.pitch for _, _, e in self.score.between(0, 32)], [65, 62])

    def test_last_is_empty_the_first_time(self):
        self.cell(self.a, "play(last)")
        self.assertEqual(self.got(self.a), [])
        r = lang.run([("cell", "play(last) | note(0, step: 1)")], lang.Context(length=4))
        self.assertEqual(len(r.events), 0)                      # an empty phrase still lasts the cell

    def test_last_keeps_the_length_of_the_playing_it_came_from(self):
        self.cell(self.a, "if(visit == 0, { note(seq(n, 0, 2), step: 4) }, { play(last.rotate(1)) })")
        self.p.form = "A | A(bars: 2) | @"
        self.assertEqual(self.got(self.a, self.score.parts[1]), [(1, 60), (5, 64)])

    def test_a_long_chain_of_visits_is_worked_out(self):
        self.cell(self.a, "if(visit == 0, { note(0, step: 1) }, { play(last.rotate(1/4)) })")
        self.p.form = "A(bars: 1) | " * 200 + "@"
        self.assertEqual(self.got(self.a, self.score.parts[-1])[0], (0.75, 60))
        self.assertEqual(len(self.score.between(0, self.score.length)), 800)

    def test_feedback_between_two_tracks_goes_through_last(self):
        self.cell(self.a, "if(visit == 0, { note(0, step: 16) }, { play(from(\\b).transpose(1)) })")
        self.cell(self.b, "if(visit == 0, { note(4, step: 16) }, { play(last.transpose(1)) })")
        self.p.form = "A | A | A | @"
        self.assertEqual([self.got(self.a, part) for part in self.score.parts], [[(0, 60)], [(0, 69)], [(0, 70)]])

    def test_a_rule_can_read(self):
        self.cell(self.a, "note(0, step: 16)")
        self.b.code = "play(from(\\a).transpose(12))"
        r = self.score.result(self.b, self.sec)
        self.assertEqual((r.rule, r.reads, [e.pitch for e in r.events]), (True, ["a"], [72]))

    def test_the_form_cannot_read(self):
        self.p.form = "play(from(\\a)) | A | @"
        self.assertIn("belong in cells", str(self.score.form_result.error))


class Voices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = instruments.scan()

    def setUp(self):
        p = self.p = Project.blank()
        self.a, self.sec = p.tracks[0], p.sections[0]
        self.a.name = "a"
        self.b = p.add_track("boustroTone", "b")
        self.score = Score(p, self.library)
        self.a.code = "lift = 0\nvoice(\\high, lift: 4)\nvoice(\\low, lift: -3)\nset(step: 16)"
        p.set_cell(self.a, self.sec, "note(lift)")

    def heard(self, start=0, end=16):
        return sorted((t.name, e.pitch) for _, t, e in self.score.between(start, end))

    def test_a_voice_is_the_track_again_with_other_values(self):
        self.assertEqual([v.name for v in self.score.voices(self.a)], ["high", "low"])
        self.assertEqual(self.heard(), [("a", 55), ("a", 60), ("a", 67)])       # on the track's own channel
        self.assertEqual(self.score.voices(self.b), [])

    def test_a_voice_plays_rules_and_written_cells_alike(self):
        self.p.set_cell(self.a, self.sec, "")
        self.a.code += "\nnote(lift + 1)"
        self.assertEqual(self.heard(), [("a", 57), ("a", 62), ("a", 69)])

    def test_values_take_hold_from_the_voice_line_on(self):
        self.a.code = "lift = 0\nvoice(\\high, lift: 4)\nlift = 1\nset(step: 16)"     # a later starting value does not undo it
        self.assertEqual(self.heard(), [("a", 62), ("a", 67)])

    def test_a_voice_builds_on_what_the_form_passes(self):
        self.a.code = "lift = 0\nvoice(\\high, lift: lift + 4)\nset(step: 16)"
        self.p.form = "A(lift: 1) | @"
        self.assertEqual(self.heard(), [("a", 62), ("a", 69)])

    def test_the_form_picks_voices_out_by_name(self):
        for form, pitches in (("A(mute: \\high) | @", [55, 60]), ("A(only: \\low) | @", [55]), ("A(only: \\a) | @", [55, 60, 67]),
                              ("A(mute: \\a) | @", []), ("A(only: [\\b, \\high]) | @", [67])):
            self.p.form = form
            self.assertEqual([n for _, n in self.heard()], pitches, form)

    def test_a_voice_can_be_read(self):
        self.p.set_cell(self.b, self.sec, "play(from(\\high).transpose(12))")
        self.assertIn(("b", 79), self.heard())
        self.a.code = self.a.code.replace("lift: 4", "lift: 2")
        self.assertIn(("b", 76), self.heard())

    def test_mute_follows_the_track(self):
        events, error, names = self.score.voiced(self.a, self.sec)
        self.assertEqual((len(events), error, names), (2, None, ["high", "low"]))
        self.a.code = "lift = 0\nset(step: 16)"
        self.assertEqual(self.score.voiced(self.a, self.sec), ([], None, []))
        self.assertEqual(self.heard(), [("a", 60)])

    def test_mistakes(self):
        for code, words in (("voice(\\b)", "already a track called b"), ("voice(\\a)", "already a track called a"),
                            ("voice(\\x)\nvoice(\\x)", "two voices called x"), ("voice(3)", "needs a name"),
                            ("voice(\\x, beat: 1)", "already means something"), ("voice(\\x, p: steps([0]))", "can be passed")):
            self.a.code = code
            e = self.score.result(self.a, self.sec).error
            self.assertIn(words, str(e), code)
            self.assertEqual((e.source, self.score.voices(self.a)), ("track a", []))
        self.a.code = ""
        self.p.set_cell(self.a, self.sec, "voice(\\x) | note(0)")
        self.assertIn("belongs in a track's code", str(self.score.result(self.a, self.sec).error))
        self.p.setup = "voice(\\x)"
        self.assertIn("belongs in a track's code", str(self.score.result(self.a, self.sec).error))

    def test_a_mistake_only_the_voice_makes_is_reported(self):
        self.a.code = "lift = 0\nvoice(\\high, lift: 900)\nset(step: 16)"
        self.assertIsNone(self.score.result(self.a, self.sec).error)
        self.assertIsNotNone(self.score.voiced(self.a, self.sec)[1])


class Counting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = instruments.scan()

    def setUp(self):
        p = self.p = Project.blank()
        self.a, self.sec = p.tracks[0], p.sections[0]
        self.a.name = "a"
        self.b = p.add_track("boustroTone", "b")
        p.add_section("B", 1)
        self.score = Score(p, self.library)
        p.setup = "k = 1"
        p.set_cell(self.a, self.sec, "note(0, step: 16 / k)")
        p.set_cell(self.b, self.sec, "note(0, step: 8)")

    def names(self):
        self.assertIsNone(self.score.form_result.error, self.score.form_result.error)
        return "".join(part.section.name for part in self.score.parts)

    def test_the_form_counts_the_section_just_played(self):
        self.p.form = "A(k: 4) | if(count(\\a) == 4, { if(count() == 6, { if(count(\\b) == 2, { B }) }) }) | if(count() == 0, { B }) | @"
        self.assertEqual(self.names(), "ABB")           # the second count is of B, which is empty

    def test_nothing_played_yet_counts_nothing(self):
        self.p.form = "if(count() == 0, { B }) | A | @"
        self.assertEqual(self.names(), "BA")

    def test_it_follows_edits_to_the_cells(self):
        self.p.form = "A | if(count(\\a) > 1, { B }) | @"
        self.assertEqual(self.names(), "A")
        self.p.set_cell(self.a, self.sec, "note(0, step: 1)")
        self.assertEqual(self.names(), "AB")
        self.p.set_cell(self.a, self.sec, "note(0, step: 1")           # a broken cell counts as its last working version
        self.assertEqual(self.names(), "AB")

    def test_a_loop_that_ends_when_enough_is_played(self):
        self.p.form = "k = 1 | more: A(k: k) | k = k * 2 | if(count(\\a) < 16, { jump(more) }) | B | @"
        self.assertEqual(self.names(), "AAAAAB")
        self.assertEqual([dict(part.given).get("k") for part in self.score.parts], [1, 2, 4, 8, 16, None])
        self.assertEqual(len(self.score.between(0, self.score.length)), 1 + 2 + 4 + 8 + 16 + 5 * 2)

    def test_counting_sees_visits_and_last(self):
        self.p.set_cell(self.a, self.sec, "if(visit == 0, { note(0, step: 16) }, { play(last, beats: 16) })")
        self.p.form = "A | A(bars: 8) | A(bars: 16) | if(count(\\a) == 4, { B }) | @"       # 1, then 2, then 4
        self.assertEqual(self.names(), "AAAB")

    def test_each_playhead_counts_its_own(self):
        self.p.form = "fork(\\down) | A(only: \\a) | if(count() == 1, { B }) | @\n> | A(only: \\b) | if(count() == 2, { B }) | @"
        self.assertEqual(self.names(), "AABB")

    def test_tempo_set_before_is_what_the_cells_see(self):
        self.p.set_cell(self.a, self.sec, "if(tempo > 100, { note(0, step: 16) }, { note(0, step: 1) })")
        self.p.form = "tempo(60) | A | if(count(\\a) == 16, { B }) | @"
        self.assertEqual(self.names(), "AB")
        self.assertEqual(self.score.tempo_map.bpm(0), 60)

    def test_mistakes(self):
        self.p.form = "A | if(count(\\nobody) > 1, { B }) | @"
        self.assertIn("no track called nobody", str(self.score.form_result.error))
        self.p.form = "A | if(count(3) > 1, { B }) | @"
        self.assertIn("track's name", str(self.score.form_result.error))

    def test_in_a_cell_it_counts_another_track_here(self):
        self.p.set_cell(self.b, self.sec, "note(count(\\a), step: 16)")
        self.p.form = "A(k: 4) | @"
        self.assertEqual(self.score.result(self.b, self.sec, self.score.parts[0]).events[0].pitch, 67)
        self.p.set_cell(self.b, self.sec, "note(count(), step: 16)")
        self.assertIn("needs a track's name", str(self.score.result(self.b, self.sec).error))


if __name__ == "__main__":
    unittest.main()
