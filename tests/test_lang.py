"""python3 -m unittest discover tests"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
from tesserae.lang import Context, layout, run, tidy, with_heads, with_rows  # noqa: E402


MIDI = "scale(\\midi)"     # most tests write piano-key numbers


def go(code, header=MIDI, length=4, **kw):
    kw.setdefault("params", {"amp": 0.1, "cutoff": 900})
    return run([("setup", header), ("cell", code)], Context(length=length, **kw))


class Language(unittest.TestCase):
    def hear(self, code, expected, header=MIDI, length=4, **kw):
        r = go(code, header, length, **kw)
        self.assertIsNone(r.error, str(r.error))
        got = " ".join(f"{e.pitch}@{e.beat:g}" for e in r.events)
        self.assertEqual(got, expected)
        return r

    def fails(self, code, words, header=MIDI, **kw):
        r = go(code, header, **kw)
        self.assertIsNotNone(r.error)
        self.assertIn(words, str(r.error))

    # These follow the examples in boustro's guide.
    def test_row_repeats(self):
        self.hear("note(60, step: 1) | rest(1)", "60@0 60@2")

    def test_boustrophedon_loop(self):
        self.hear("> | note(0, step: 1/2) | note(2, step: 1/2) | v\n^ | note(7, step: 1/2) | note(4, step: 1/2) | <",
                  "0@0 2@0.5 4@1 7@1.5 0@2 2@2.5", length=3)

    def test_lead_in(self):
        self.hear("set(step: 1) | v |         |         |\n | > | note(0) | note(2) | v\n | ^ | | note(4) | <",
                  "0@0 2@1 4@2 0@3")

    def test_stop(self):
        self.hear("note(0, step: 1) | note(4, step: 1) | stop()", "0@0 4@1")
        self.hear("note(0, step: 1) | @", "0@0")

    def test_steps_and_variations(self):
        d = "\ndef tune = steps([0, _, 2, 4, _, 7, 4, 2], step: 1/2)\ndef ending = tune.with([3, 9], [7/2, 11])"
        self.hear("play(tune) | play(ending)" + d,
                  "0@0 2@1 4@1.5 7@2.5 4@3 2@3.5 0@4 2@5 4@5.5 7@6.5 9@7 11@7.5", length=8)
        self.hear("play(rise.mirror())\ndef rise = steps([0, 2, 4, 7], step: 1/2)", "7@0 4@0.5 2@1 0@1.5", length=2)

    def test_phrase(self):
        self.hear("play(a)\ndef a = phrase([0, 0], [3/2, 4], [7/4, 5], [2, 2, hold: 1], beats: 4)", "0@0 4@1.5 5@1.75 2@2")

    def test_own_instruction(self):
        self.hear("ping(0, 0.08) | ping(4, 0.2)\ndef ping(k, loud) { note(k, step: 1, amp: loud) }", "0@0 4@1", length=2)

    def test_scale(self):
        self.hear("note(0) | note(2) | note(7) | note(D4) | note(-1)", "62@0 65@1 74@2 62@3 60@4",
                  "scale(\\dorian, root: D4) | set(step: 1)", length=5)
        self.hear("chord(0, inversion: 1, step: 4)", "72@0 64@0 67@0", "scale(\\major, root: C4)")

    def test_ratchet(self):
        r = self.hear("note(49, step: 1, hits: 4, amp: [0.4, 0.2])", "49@0 49@0.25 49@0.5 49@0.75", length=1)
        self.assertAlmostEqual(r.events[1].controls["amp"], 0.2)

    def test_mask(self):
        self.hear("mask(euclid(3, 8), { note(step: 1/2) })", "None@0 None@1.5 None@3")
        self.hear("mask([1, 0, 1, 1], { note(1, step: 1) }, rotate: 1)", "1@0 1@1 1@3")

    def test_choices(self):
        self.hear("if(t % 8 == 0, { note(7, step: 1) }, { note(0, step: 1) })", "7@0 0@1 7@2 0@3")
        self.hear("note(1, step: 1) | branch(n == 1, \\down, \\right) | @\n. | note(2, step: 1) | @", "1@0 2@1")

    def test_flow_returns_on_time(self):
        self.hear("note(0, step: 1) | flow(fill, 1) | note(5, step: 2)\nfill: note(9, step: 2/3) | . | .",
                  "0@0 9@1 9@1.66667 5@2")

    def test_jump_and_skip(self):
        self.hear("note(0, step: 1) | jump(end) | note(1)\nend: note(3, step: 3) | . | .", "0@0 3@1")
        self.hear("note(0, step: 1) | # | note(1, step: 1) | note(2, step: 1)", "0@0 2@1", length=2)

    def test_rewriting(self):
        self.hear("cell(1, 0).set(\\degree, 60 + t) | note(0, step: 1)", "60@0 64@1 68@2 72@3")
        self.hear("note(60, step: 1) | cell(0, 0).transpose(12)", "60@0 72@1 84@2 96@3")
        self.hear("note(60, step: 1) | cell(0, 0).replace({ note(50 + n, step: 1) })", "60@0 51@1 52@2 53@3")

    def test_two_heads(self):
        self.hear("head 0 0\nhead 0 1\nnote(1, step: 2)\nnote(2, step: 1)", "1@0 2@0 2@1 1@2 2@2 2@3")

    def test_mirrors(self):
        self.hear("note(1, step: 1) | \\\n. | note(2, step: 1)", "1@0 2@1", length=2)

    def test_variables_and_exact_time(self):
        self.hear("k = k0 | note(k, step: 1/3)\ndef k0 = seq(n, 5, 6)", " ".join(
            f"{5 + i % 2}@{i / 3:g}" for i in range(12)))

    def test_chance_repeats(self):
        code = "note(60 + rand(12))"
        a, b, c = go(code), go(code), go(code, seed=2)
        self.assertEqual([e.pitch for e in a.events], [e.pitch for e in b.events])
        self.assertNotEqual([e.pitch for e in a.events], [e.pitch for e in c.events])

    def test_shared_code_can_be_overridden(self):
        self.hear("note(k, step: 4)", "3@0", MIDI + "\ndef k = 3")
        self.hear("note(k, step: 4)\ndef k = 4", "4@0", MIDI + "\ndef k = 3")

    def test_numbers_are_scale_steps(self):
        self.hear("note(0) | note(2) | note(7) | note(-1)", "60@0 64@1 72@2 59@3", "set(step: 1)")
        self.hear("note(60.5, step: 4)", "60.5@0")

    def test_note_names_stay_fixed(self):
        d = "scale(\\minor, root: D3)"
        self.hear("note(7 + D3, step: 1) | note(D3 + 1/2, step: 1) | note([D3, F3] + 12, step: 1) | note(F3 - D3, step: 1)",
                  "57@0 50.5@1 62@2 65@2 55@3", d)
        self.fails("note(D3 * 2)", "note name")

    def test_def_values_are_worked_out_once(self):
        r = go("two(rand(100))\ndef two(k) { note([k, k], step: 4) }")
        self.assertEqual(r.events[0].pitch, r.events[1].pitch)

    def test_shared_code_only_prepares(self):
        for code in ("#", "v", "flow(cell(0, 0), 1)", "rest(1)", "stop()"):
            self.fails("note(60)", "only prepare", code)
        self.hear("note(k, step: 4)", "61@0", MIDI + " | k = 61")

    def test_shared_settings_skip_sounds_without_them(self):
        r = run([("setup", "set(ffreq: 500, amp: 0.3)"), ("track x", ""), ("cell", "note(0, step: 4)")],
                Context(length=4, params={"amp": 0.1}))
        self.assertEqual(r.events[0].controls, {"amp": 0.3})
        r = run([("setup", ""), ("track x", "set(ffreq: 500)"), ("cell", "note(0)")], Context(length=4, params={"amp": 0.1}))
        self.assertIn("track x", str(r.error))

    def test_chance_survives_reordering(self):
        a = go("note(60 + rand(12))", key="7/9", track=0)
        b = go("note(60 + rand(12))", key="7/9", track=3)
        self.assertEqual([e.pitch for e in a.events], [e.pitch for e in b.events])

    def test_playheads_do_not_share_def_depth(self):
        heads = "".join(f"head 0 {i}\n" for i in range(100))
        r = go(heads + "ping()\n" * 100 + "def ping() { note(60, step: 1) }")
        self.assertIsNone(r.error, str(r.error))

    def test_glyphs_inside_braces(self):
        self.hear("note(1, step: 1) | if(n == 2, { @ }, { . }) | if(n, { }, { rest(9) })", "1@0 1@1")
        self.fails("note(cell(0, 0).get(\\degree))", "its own setting")

    def test_walk_and_weights(self):
        r = go("note(walk(min: 60, max: 63), step: 1/4)", length=16)
        pitches = [e.pitch for e in r.events]
        self.assertEqual(pitches[0], 60)
        self.assertTrue(all(60 <= p <= 63 for p in pitches) and len(set(pitches)) == 4)
        self.assertTrue(all(abs(a - b) == 1 for a, b in zip(pitches, pitches[1:])))
        r = go("note(choose([60, 72], weights: [0, 1]), step: 1)")
        self.assertEqual({e.pitch for e in r.events}, {72})
        self.fails("note(choose([1, 2], weights: [1]))", "as many weights")

    def test_holds(self):
        r = go("note(60, step: 2) | note(60, step: 1, hits: 2) | set(hold: 3) | note(60, step: 1, hold: 1/8)")
        self.assertEqual([e.hold for e in r.events], [2, 0.5, 0.5, 0.125])

    def test_helpful_messages(self):
        self.fails("set(step: 1/2)\nnote(60)", "round row 0")
        self.fails("note(60 | note(62)", "bracket is left open")
        self.fails("chord(60)", "write the notes")
        self.fails("note(60)", "at least one step", "scale([])")

    def test_gain(self):
        r = go("gain(-6) | note(60, step: 2) | gain(to: -60, beats: 8) | @")
        self.assertEqual(r.gains, [(0.0, -6.0, 0.0), (2.0, -60.0, 8.0)])
        r = run([("setup", ""), ("section Out", "gain(-40, beats: sectionLength)"), ("cell", "note(0)")], Context(length=8))
        self.assertEqual(r.gains, [(0.0, -40.0, 8.0)])
        self.fails("gain(-200)", "decibels")
        self.fails("gain(0, beats: 0)", "longer than zero")

    def test_relative_turns(self):
        # A square walked with clockwise turns, whichever way the playhead comes in.
        square = "note(1, step: 1) | R\nR | note(2, step: 1)"
        self.hear(square, "1@0 2@1 1@2 2@3")
        self.hear("head 1 1 <\n" + square, "2@0 1@1 2@2 1@3")
        self.hear("note(1, step: 1) | U", "1@0 1@1 1@2 1@3")
        self.hear("note(1, step: 1) | L\n. | note(2, step: 1)", "1@0 2@1 1@2 2@3")
        self.hear("note(1, step: 1) | turn(\\clockwise) | note(9)\n. | note(2, step: 3) | .", "1@0 2@1")
        self.hear("note(1, step: 1) | branch(n == 1, \\back, \\ahead) | note(3, step: 1)", "1@0 1@1 3@2 1@3")
        self.fails("turn(\\sideways)", "\\clockwise")
        self.fails("R = 3 | note(R)", "already means something")

    def test_fork(self):
        self.hear("if(beat == 0, { fork(\\down) }) | note(1, step: 2)\n> | note(2, step: 1)", "1@0 2@0 2@1 1@2 2@2 2@3")
        # The second playhead keeps what the first had set, and anything it was wrapped in.
        self.hear("k = 5 | transpose(12, { fork(\\down) }) | note(k, step: 4)\n. | > | note(k, step: 4)", "5@0 17@0")
        self.fails("fork(\\down) | note(1, step: 1)\n. | note(2, step: 1)", "more than 32 playheads")
        a, b = go("fork(\\down) | @\nnote(60 + rand(12), step: 1) | ."), go("fork(\\down) | @\nnote(60 + rand(12), step: 1) | .")
        self.assertEqual([e.pitch for e in a.events], [e.pitch for e in b.events])
        self.fails("note(1)", "only prepare", "fork(\\down)")

    def test_errors_and_playheads_know_their_cell(self):
        self.assertEqual(go("note(1) | note(\n. | .").error.cell, (1, 0))
        self.assertEqual(go("rest(1) | v\n. | note(nope)").error.cell, (1, 1))
        self.assertIsNone(go("note(1)", "note(1)").error.cell)
        r = go("note(1, step: 1) | v\n. | note(2, step: 1)", length=2)
        self.assertEqual([t[5:] for t in r.trace], [(0, 0), (1, 1)])

    def test_grid_text_round_trip(self):
        code = "// tune\nhead 0 1\n> | note(0)  // top\n\ndef k = 1\nfill: note(k,\n  step: 1)|.|v"
        rows, heads = layout(code)
        self.assertEqual(rows, [[">", "note(0)"], ["fill: note(k, step: 1)", "", "v"]])
        self.assertEqual(heads, [(0, 1, ">")])
        self.assertEqual(layout("def a = 1")[0], [])
        rows[0][1] = "note(7)"
        rows.append(["", "rest(1)"])
        new = with_rows(code, rows)
        self.assertEqual(new, "// tune\nhead 0 1\n>                      | note(7)  // top\n\ndef k = 1\n"
                              "fill: note(k, step: 1) | .       | v\n.                      | rest(1)")
        self.assertEqual(layout(new)[0], [[">", "note(7)"], ["fill: note(k, step: 1)", "", "v"], ["", "rest(1)"]])
        self.assertEqual(with_rows(new, [["note(1)"]]), "// tune\nhead 0 1\nnote(1)  // top\n\ndef k = 1")
        self.assertEqual(with_rows("// c\ndef a = 1", [["x"], [], ["y"]]), "// c\nx\n.\ny\ndef a = 1")
        self.assertEqual(with_rows("a | b\ndef k = 1", []), "def k = 1")
        self.assertEqual(with_heads(code, [(0, 0, ">"), (2, 1, "<")]).split("\n")[:4], ["// tune", "head 0 0", "head 2 1 <", "> | note(0)  // top"])
        self.assertNotIn("head", with_heads(code, [(0, 0, ">")]))

    def test_empty(self):
        for code in ("", "// only a comment", ".\nv"):
            r = go(code)
            self.assertEqual(r.events, [])

    def test_mistakes(self):
        self.fails("note(60)\nnote(", "cell, line 2")
        self.fails("v | <\n> | ^", "without playing or resting")
        self.fails("note(1, cutof: 3)", "no control 'cutof'")
        self.fails("note(a)\ndef a = a + 1", "uses itself")
        self.fails("a()\ndef a() { a() }", "uses itself")
        self.fails("note(1)", "only prepare", "note(1)")
        self.fails("note(1) note(2)", "between cells")
        self.fails("k = 99999 * 99999 * 99999 * 99999", "too large")
        self.fails("[1, 2][2]", "places 0 to 1")
        self.fails("import os", "between cells")
        self.fails("note(1).__class__", "is missing")
        self.fails("(" * 5000, "nested")
        self.fails("note(9999)", "outside 0 to 127")
        self.fails("note(60)", "scale(\\midi)", "")
        self.fails("nota(60)", "did you mean note?")
        for bare in ("note", "rest | note(0)", "note(seq)", "note(0, step: steps)"):
            self.fails(bare, "needs brackets after it")
        for called in ("bar()", "note(beat())", "a: note(0) | a()", "k = 3 | note(k())"):
            self.fails(called, "takes no brackets")
        self.fails("scale(minor)", "did you mean \\minor, with a backslash?")
        self.fails("turn(down)", "did you mean \\down, with a backslash?")
        self.fails("tune\ndef tune = steps([60])", "play( )")

    def test_runaways_stop_quickly(self):
        for code in ("note(1, step: 1/9000, hits: 256)", "a = [1] | a = [a, a] | note(a[0] == a[1])",
                     "note(a)\ndef a = b+b+b+b\ndef b = c+c+c+c\ndef c = d+d+d+d\ndef d = f+f+f+f\ndef f = t+t+t+t",
                     "play(steps([1], step: 1/9000), beats: 9999999)"):
            start = time.process_time()         # this process's own work, so a busy machine does not fail it
            go(code, length=1024)
            self.assertLess(time.process_time() - start, 3, code)

    def test_tidy(self):
        self.assertEqual(tidy("note(0)|v\n.|note(12)  | <\ndef a = 1"),
                         "note(0) | v\n.       | note(12) | <\ndef a = 1")


class Stochastic(unittest.TestCase):
    """Chance with a shape: distributions, clouds, walks between walls, and sieves."""
    def run_cell(self, code, length=4, **kw):
        return run([("setup", "scale(\\midi)"), ("track t", kw.pop("track", "")), ("cell", code)], Context(length=length, **kw))

    def pitches(self, code, **kw):
        r = self.run_cell(code, **kw)
        self.assertIsNone(r.error, str(r.error))
        return [e.pitch for e in r.events]

    def fails(self, code, words, **kw):
        r = self.run_cell(code, **kw)
        self.assertIsNotNone(r.error, code)
        self.assertIn(words, str(r.error))

    def test_distributions_have_their_shapes(self):
        n = 400
        near = self.pitches("note(60 + round(gauss(0, 3)), step: 1/4)", length=n / 4)
        self.assertEqual(len(near), n)
        self.assertTrue(-0.6 < sum(near) / n - 60 < 0.6)
        self.assertTrue(0.55 < sum(abs(p - 60) <= 3 for p in near) / n < 0.9)       # two in three within one spread
        self.assertTrue(min(near) < 56 and max(near) > 64)
        leaps = self.pitches("note(60 + clamp(round(cauchy(0, 1)), -40, 40), step: 1/4)", length=n / 4)
        self.assertTrue(sum(abs(p - 60) <= 1 for p in leaps) / n > 0.5 and max(abs(p - 60) for p in leaps) > 12)
        lean = self.pitches("note(60 + floor(linear(0, 10)), step: 1/4)", length=n / 4)
        self.assertTrue(set(lean) <= set(range(60, 70)) and lean.count(60) > 2.5 * lean.count(68))
        flat = self.pitches("note(60 + floor(uniform(0, 4)), step: 1/4)", length=n / 4)
        self.assertEqual(set(flat), {60, 61, 62, 63})
        counts = self.pitches("note(60 + poisson(3), step: 1/4)", length=n / 4)
        self.assertTrue(2.6 < sum(counts) / n - 60 < 3.4 and min(counts) == 60)
        self.assertEqual(set(self.pitches("note(60 + poisson(0) + round(gauss(2, 0)))")), {62})

    def test_waiting_times_and_rounding(self):
        r = self.run_cell("note(60, step: max(1/8, round(expo(1/2), 1/8)))", length=200)
        gaps = [b.beat - a.beat for a, b in zip(r.events, r.events[1:])]
        self.assertTrue(0.4 < sum(gaps) / len(gaps) < 0.62, sum(gaps) / len(gaps))
        self.assertTrue(sum(g < 0.5 for g in gaps) > len(gaps) / 2 and max(gaps) > 1.5)     # mostly short, some long
        self.assertTrue(all((g * 8) == int(g * 8) for g in gaps))
        self.assertEqual(self.pitches("note(round(60.5)) | note(round(59.4)) | note(60 + round(7, 4)) | note(60 + round(-1.5))", length=1),
                         [61, 59, 68, 59])
        for code, words in (("note(60 + gauss(0, -1))", "spread of zero or more"), ("note(60, step: expo(0))", "mean above zero"),
                            ("note(round(1, 0))", "grain above zero"), ("note(poisson(-1))", "0 to 1000"), ("note(gauss(1))", "gauss takes 2")):
            self.fails(code, words)

    def test_the_same_take_gives_the_same_numbers(self):
        code = "take({}) | note(60 + round(gauss(0, 5)) + poisson(2), step: max(1/4, round(expo(1/2), 1/4)))"
        self.assertEqual(self.pitches(code.format(1), length=16), self.pitches(code.format(1), length=16))
        self.assertNotEqual(self.pitches(code.format(1), length=16), self.pitches(code.format(2), length=16))

    def test_a_cloud_has_a_density_and_a_centre(self):
        r = self.run_cell("cloud(density: 6, around: 60, spread: 3, beats: 100)", length=100)
        self.assertIsNone(r.error)
        count = len(r.events)
        self.assertTrue(520 < count < 680, count)
        self.assertTrue(59.5 < sum(e.pitch for e in r.events) / count < 60.5)
        self.assertTrue(all(0 <= e.beat < 100 for e in r.events) and r.events == sorted(r.events, key=lambda e: e.beat))
        self.assertTrue(sum(e.beat * 4 != int(e.beat * 4) for e in r.events) > 0.9 * count)   # free time: on no grid you could hear
        self.assertEqual(self.pitches("cloud(density: 0, beats: 2) | note(60)"), [60])      # a silent cloud still takes its time
        r = self.run_cell("cloud(density: 6, around: 60) | note(72, step: 4)", length=8)
        self.assertEqual([(e.pitch, e.beat) for e in r.events if e.pitch == 72], [(72, 4)])   # one bar unless told

    def test_a_cloud_can_thicken_glide_and_keep_to_a_grid(self):
        r = self.run_cell("cloud(density: [0, 12], around: [48, 72], spread: [0, 2], beats: 40, grain: 1/4, low: 48, high: 74)", length=40)
        self.assertIsNone(r.error)
        first, second = [e for e in r.events if e.beat < 20], [e for e in r.events if e.beat >= 20]
        self.assertTrue(len(second) > 2 * len(first) > 0, (len(first), len(second)))
        self.assertTrue(sum(e.pitch for e in second) / len(second) > sum(e.pitch for e in first) / len(first) + 8)
        self.assertTrue(all(e.beat * 4 == int(e.beat * 4) and 48 <= e.pitch <= 74 for e in r.events))
        self.assertEqual(len({(e.beat, e.pitch) for e in r.events}), len(r.events))         # on a grid, never the same note twice
        walls = self.pitches("cloud(density: 10, around: 60, spread: 40, low: 58, high: 62, beats: 20)", length=20)
        self.assertEqual(set(walls), {58, 59, 60, 61, 62})
        self.assertTrue(min(self.pitches("cloud(density: 10, around: 60, spread: 6, low: 60, beats: 10)", length=10)) >= 60)
        flat = self.pitches("cloud(density: 10, around: 60, spread: 2, shape: \\uniform, beats: 20)", length=20)
        self.assertEqual(set(flat), {58, 59, 60, 61, 62})
        wide = self.pitches("cloud(density: 10, around: 60, spread: 1, shape: \\cauchy, low: 30, high: 90, beats: 40)", length=40)
        self.assertTrue(max(abs(p - 60) for p in wide) > 12)
        r = self.run_cell("cloud(density: 4, around: 60, amp: 0.3, hold: 2)")
        self.assertTrue(r.events and all(e.controls["amp"] == 0.3 and e.hold == 2 for e in r.events))

    def test_each_note_of_a_cloud_has_its_own_settings(self):
        code = "cloud(density: 8, around: 60, beats: 20, amp: uniform(0.02, 0.1), hold: max(1/8, round(expo(1/2), 1/8)))"
        r = self.run_cell(code, length=20, params={"amp"})
        self.assertIsNone(r.error, str(r.error))
        amps, holds = [e.controls["amp"] for e in r.events], {e.hold for e in r.events}
        self.assertTrue(len(set(amps)) > len(amps) / 2 and 0.02 <= min(amps) < 0.035 and 0.085 < max(amps) <= 0.1)
        self.assertTrue(len(holds) > 4 and all(x * 8 == int(x * 8) and x > 0 for x in holds))
        again = self.run_cell(code, length=20, params={"amp"})
        self.assertEqual([(e.beat, e.pitch, e.hold, e.controls) for e in r.events], [(e.beat, e.pitch, e.hold, e.controls) for e in again.events])
        r = self.run_cell("cloud(density: 8, around: 60, beats: 20, amp: [0, 1], hold: [1/4, 2])", length=20, params={"amp"})
        for e in r.events:                              # two numbers: from the cloud's start to its end
            self.assertAlmostEqual(e.controls["amp"], e.beat / 20, places=3)
            self.assertAlmostEqual(e.hold, 0.25 + 1.75 * e.beat / 20, places=2)
        plain = self.run_cell("cloud(density: 8, around: 60, beats: 20)", length=20)
        fixed = self.run_cell("cloud(density: 8, around: 60, beats: 20, amp: 0.3)", length=20, params={"amp"})
        self.assertEqual([(e.beat, e.pitch) for e in plain.events], [(e.beat, e.pitch) for e in fixed.events])   # a plain setting draws nothing
        for code, words in (("cloud(amp: [])", "one number, or up to 64"), ("cloud(hold: 0)", "longer than zero"),
                            ("cloud(amp: \\up)", "amp needs a number"), ("cloud(wobble: 1, density: 0)", "no control 'wobble'"),
                            ("cloud(1, 2, 3, 4)", "too many values")):
            self.fails(code, words, params={"amp"})

    def test_a_cloud_keeps_to_the_notes_it_is_given(self):
        minor = [("setup", "scale(\\minor, root: 48)"), ("track t", "")]
        def heard(code, length=50):
            r = run(minor + [("cell", code)], Context(length=length))
            self.assertIsNone(r.error, str(r.error))
            return [e.pitch for e in r.events]
        triad = heard("cloud(density: 8, around: 7, spread: 5, from: [0, 2, 4], beats: 50)")
        self.assertTrue(set(triad) >= {48, 51, 55, 60, 63, 67, 72} and all(p % 12 in (0, 3, 7) for p in triad))    # C minor, any octave
        self.assertTrue(triad.count(60) > 3 * triad.count(84) and triad.count(60) > 3 * triad.count(43))            # likelier near the centre
        self.assertTrue(350 < len(triad) < 450)                                                                     # the density is unchanged
        weighted = heard("cloud(density: 8, around: 2, spread: 3, from: [0, 2, 4], weights: [8, 1, 1], low: 0, high: 6, beats: 50)")
        self.assertEqual(set(weighted), {48, 51, 55})
        self.assertTrue(weighted.count(48) > 3 * weighted.count(51) and weighted.count(48) > 3 * weighted.count(55))
        self.assertEqual(set(heard("cloud(density: 6, around: 1, spread: 0, from: [0, 4], beats: 4)", 4)), {48})    # no spread: the nearest
        self.assertEqual(set(heard("cloud(density: 6, around: 3, spread: 0.2, shape: \\uniform, from: [0], beats: 4)", 4)), {48})
        self.assertEqual(set(heard("cloud(density: 6, around: 30, spread: 9, from: [0, 7, 14], low: 5, high: 8, beats: 4)", 4)), {60})
        r = run(minor + [("cell", "cloud(density: 6, around: [0, 21], spread: 1, from: [0, 2, 4], beats: 16, grain: 1/4)")], Context(length=16))
        early, late = [e.pitch for e in r.events if e.beat < 4], [e.pitch for e in r.events if e.beat >= 12]
        self.assertTrue(max(early) < min(late) and all(p % 12 in (0, 3, 7) for p in early + late))                  # it climbs through the chord
        leaps = heard("cloud(density: 6, around: 7, spread: 1, shape: \\cauchy, from: [0, 2, 4], beats: 50)")
        self.assertTrue(max(leaps) - min(leaps) > 24 and leaps.count(60) > len(leaps) / 3)
        for code, words in (("cloud(from: [])", "from: lists the scale steps"), ("cloud(from: 3)", "from: lists the scale steps"),
                            ("cloud(from: [0, 2], weights: [1])", "as many weights"), ("cloud(weights: [1])", "goes with from:"),
                            ("cloud(from: [0], weights: [0])", "not all zero"), ("cloud(from: [0], weights: [-1])", "zero or more"),
                            ("cloud(from: [0], low: 1, high: 5)", "lies between low and high"), ("cloud(from: [1/2])", "whole number")):
            r = run(minor + [("cell", code)], Context(length=4))
            self.assertIn(words, str(r.error), code)

    def test_a_clouds_settings_can_have_any_shape(self):
        r = self.run_cell("cloud(density: [0, 12, 0], around: [60, 72, 60], spread: [0, 3, 0], beats: 30, grain: 1/4, amp: [0, 1, 0])",
                          length=30, params={"amp"})
        self.assertIsNone(r.error, str(r.error))
        fifths = [[e for e in r.events if a <= e.beat < a + 6] for a in range(0, 30, 6)]
        counts = [len(f) for f in fifths]
        self.assertTrue(counts[2] > 2 * counts[0] and counts[2] > 2 * counts[4] and counts[1] > counts[0] and counts[3] > counts[4], counts)
        middle, ends = sum(e.pitch for e in fifths[2]) / counts[2], [sum(e.pitch for e in f) / len(f) for f in (fifths[0], fifths[4])]
        self.assertTrue(middle > max(ends) + 5 and abs(ends[0] - ends[1]) < 2.5)            # it swells, climbs and comes back
        for e in r.events:
            self.assertAlmostEqual(e.controls["amp"], 1 - abs(e.beat - 15) / 15, delta=0.02)        # the grain moves a note a little
        steps = self.run_cell("cloud(density: 10, around: [60, 60, 72, 72], spread: 0, beats: 30)", length=30)
        self.assertEqual({e.pitch for e in steps.events if e.beat < 10}, {60})
        self.assertEqual({e.pitch for e in steps.events if e.beat >= 20}, {72})
        one = self.run_cell("cloud(density: [3], around: [60], beats: 8)", length=8)
        self.assertEqual([(e.beat, e.pitch) for e in one.events],
                         [(e.beat, e.pitch) for e in self.run_cell("cloud(density: 3, around: 60, beats: 8)", length=8).events])
        self.fails("cloud(density: [1, 2, 99])", "from 0 to 64")
        self.fails("cloud(spread: [1, -1, 1])", "spread is zero or more")

    def test_a_chain_remembers_where_it_is(self):
        round_ = "note(chain([60, 62, 64], [[0, 1, 0], [0, 0, 1], [1, 0, 0]]), step: 1/2)"
        self.assertEqual(self.pitches(round_), [60, 62, 64, 60, 62, 64, 60, 62])            # certain weights: a fixed round
        self.assertEqual(self.pitches(round_.replace("]])", "]], start: 64)"))[:4], [64, 60, 62, 64])
        line = self.pitches("note(chain([60, 64, 67], [[1, 4, 1], [3, 1, 3], [4, 1, 0]]), step: 1/4)", length=200)
        pairs = list(zip(line, line[1:]))
        after = lambda a, b: pairs.count((a, b)) / max(1, sum(1 for p in pairs if p[0] == a))
        self.assertEqual(line[0], 60)
        self.assertTrue(0.55 < after(60, 64) < 0.78 and 0.68 < after(67, 60) < 0.92 and (67, 67) not in pairs, (after(60, 64), after(67, 60)))
        self.assertEqual(line, self.pitches("note(chain([60, 64, 67], [[1, 4, 1], [3, 1, 3], [4, 1, 0]]), step: 1/4)", length=200))
        shared = "def tune = chain([60, 62, 64], [[0, 1, 0], [0, 0, 1], [1, 0, 0]])\nnote(tune, step: 1) | note(tune + 12, step: 1)"
        self.assertEqual(self.pitches(shared, length=6), [60, 74, 64, 72, 62, 76])          # one chain behind a def, read in two places
        apart = "note(chain([60, 62], [[0, 1], [1, 0]]), step: 1) | note(chain([60, 62], [[0, 1], [1, 0]]), step: 1)"
        self.assertEqual(self.pitches(apart), [60, 60, 62, 62])                             # written twice: two chains
        chords = self.run_cell("note(chain([[60, 64], [62, 65]], [[0, 1], [1, 0]]), step: 2)")
        self.assertEqual([e.pitch for e in chords.events], [60, 64, 62, 65])
        for code, words in (("note(chain([60], []))", "needs 1 rows of 1 weights"), ("note(chain(3, 4))", "a list of 1 to 64 states"),
                            ("note(chain([60, 62], [[1, 1], [0, 0]]), step: 1)", "nowhere to go from 62"),
                            ("note(chain([60, 62], [[1, 1], [1, 1]], start: 61))", "61 is not one"),
                            ("note(chain([60, 62], [[1, -1], [1, 1]]), step: 1)", "weights are zero or more"),
                            ("note(chain([60]))", "or a tune to learn from"), ("chain = 3 | note(60)", "already means something")):
            self.fails(code, words)

    def test_a_note_left_to_chance_never_fails(self):
        for take in range(30):                          # a draw beyond the range of pitch is left out and its time passes
            r = self.run_cell(f"scale(\\midi) | take({take}) | note(round(cauchy(60, 30)), step: 1/4) | <", length=8)
            self.assertIsNone(r.error, f"take {take}: {r.error}")
            self.assertTrue(all(0 <= e.pitch <= 127 for e in r.events))
        wild = self.run_cell("scale(\\midi) | k = round(uniform(100, 160)) | note(k, step: 1) | note(60, step: 1)", length=16)
        self.assertIsNone(wild.error)                   # through a name as well, and the rhythm holds
        self.assertEqual([e.beat for e in wild.events if e.pitch == 60], [1, 3, 5, 7, 9, 11, 13, 15])
        self.assertTrue(8 < len(wild.events) < 16)
        chord = self.run_cell("scale(\\midi) | note([60, 130 + choose([0, 5])], step: 4)")
        self.assertEqual([e.pitch for e in chord.events], [60])
        tune = self.run_cell("scale(\\midi) | play(steps([60, 64, 67, 72], step: 1).wander(100, 80))")
        self.assertIsNone(tune.error)
        for code in ("note(200)", "k = 200 | note(k)", "k = round(gauss(60, 1)) | k = 200 | note(k)",
                     "note(60 + choose([0, 1]), step: 1) | note(200)", "transpose(100, { note(60) })"):
            self.fails("scale(\\midi) | " + code, "outside 0 to 127")          # what you write there is still a mistake

    def test_a_time_left_to_chance_never_fails(self):
        for take in range(30):                          # a draw at or below zero takes the shortest step there is
            r = self.run_cell(f"scale(\\midi) | take({take}) | note(60, step: gauss(0.5, 0.5))", length=8)
            self.assertIsNone(r.error, f"take {take}: {r.error}")
        r = self.run_cell("scale(\\midi) | note(60, step: uniform(-2, -1)) | note(62, step: 1)")
        self.assertEqual([(round(e.beat * 480), e.pitch) for e in r.events][:4], [(0, 60), (1, 62), (481, 60), (482, 62)])
        for code in ("k = expo(1/100000) | note(60, step: k) | rest(1)", "rest(uniform(-2, -1)) | note(60, step: 1)",
                     "set(step: gauss(0, 0.001)) | note(60) | rest(1)", "note(60, step: 1, hold: uniform(-2, -1))"):
            self.assertIsNone(self.run_cell("scale(\\midi) | " + code).error, code)
        for code in ("note(60, step: 0)", "k = -1 | note(60, step: k)", "rest(0)", "set(step: 0)"):
            self.fails("scale(\\midi) | " + code, "longer than zero")                # written so, it is still a mistake

    def test_dealing_gives_each_once_before_any_again(self):
        line = self.pitches("scale(\\midi) | note(deal([60, 62, 64, 67, 69]), step: 1/4)", length=50)
        packs = [line[i:i + 5] for i in range(0, 200, 5)]
        self.assertTrue(all(sorted(pack) == [60, 62, 64, 67, 69] for pack in packs))        # every pack is the whole list
        self.assertTrue(len({tuple(pack) for pack in packs}) > 10)                          # in an order left to chance
        self.assertTrue(all(a != b for a, b in zip(line, line[1:])))                        # and never the same twice running
        self.assertEqual(self.pitches("scale(\\midi) | note(deal([60]), step: 1)"), [60, 60, 60, 60])
        two = self.pitches("scale(\\midi) | note(deal([60, 62]), step: 1) | note(deal([72, 74]), step: 1)", length=8)
        self.assertEqual([sorted(two[0:8:2][i:i + 2]) for i in (0, 2)], [[60, 62], [60, 62]])   # each deal has its own pack
        for code in ("note(deal(3))", "note(deal([]))", "note(deal())"):
            self.assertIsNotNone(self.run_cell(code).error, code)

    def test_a_time_bracket(self):
        code = "scale(\\midi) | take({}) | bracket({{ note(60) }}, start: [1, 4], end: [6, 10])"
        seen = set()
        for take in range(40):
            r = self.run_cell(code.format(take), length=20)
            self.assertIsNone(r.error, str(r.error))
            self.assertEqual(len(r.events), 2)                              # the playhead moves on when the bracket closes
            for at, e in zip((0, 10), r.events):
                self.assertTrue(at + 1 <= e.beat <= at + 4 and at + 6 <= e.beat + e.hold <= at + 10 + 1e-9, (e.beat, e.hold))
            seen.add(round(r.events[0].beat, 3))
        self.assertTrue(len(seen) > 30)                                     # where it falls is left to chance
        r = self.run_cell("scale(\\midi) | bracket({ note(60) }, start: [0, 2], end: [3, 6], step: 4)", length=16)
        self.assertEqual([int(e.beat // 4) for e in r.events], [0, 1, 2, 3])       # step: when the playhead moves on
        self.assertTrue(any(e.beat + e.hold > 4 * (i + 1) for i, e in enumerate(r.events)))  # so one may sound into the next
        r = self.run_cell("scale(\\midi) | bracket({ note(60) }, start: [0, 2], end: [3, 6], grain: 1/2)", length=60)
        self.assertTrue(all((e.beat * 2) % 1 == 0 and (e.hold * 2) % 1 == 0 and e.hold >= 0.5 for e in r.events))
        r = self.run_cell("scale(\\midi) | bracket({ note(60) }, start: 1, end: 3)", length=8)
        self.assertEqual([(e.beat, e.hold) for e in r.events], [(1, 2), (4, 2), (7, 2)])    # one time each: no freedom
        r = self.run_cell("scale(\\midi) | bracket({ note([60, 64, 67], amp: 0.1) }, end: [2, 4])", length=4, params={"amp"})
        self.assertEqual([(e.beat, e.pitch) for e in r.events], [(0, 60), (0, 64), (0, 67)])
        self.assertTrue(len({e.hold for e in r.events}) == 1 and 2 <= r.events[0].hold <= 4)
        r = self.run_cell("scale(\\midi) | bracket({ note(60) }, start: [0, 6], end: [1, 13/2], grain: 1/2)", length=130)
        self.assertTrue(all(e.hold >= 0.5 and e.beat % 6.5 + e.hold <= 6.5 for e in r.events))   # windows that overlap
        for code, words in (("bracket({ note(60) })", "write bracket"), ("bracket(note(60), end: [1, 2])", "in { }"),
                            ("bracket({ note(60) }, start: [4, 2], end: [6, 8])", "from the earlier time to the later"),
                            ("bracket({ note(60) }, start: [4, 5], end: [1, 2])", "ends after it may begin"),
                            ("bracket({ note(60) }, start: [0, 1, 2], end: 4)", "a window [earliest, latest]"),
                            ("bracket({ note(200) }, end: [1, 2])", "outside 0 to 127")):
            self.fails("scale(\\midi) | " + code, words)

    def test_counting_in_groups(self):
        self.assertEqual(self.pitches("scale(\\midi) | note(60 + group(beat, [3, 2, 4]), step: 1)", length=10),
                         [60, 60, 60, 61, 61, 62, 62, 62, 62, 60])
        self.assertEqual(self.pitches("scale(\\midi) | note(60 + within(beat, [3, 2, 4]), step: 1)", length=10),
                         [60, 61, 62, 60, 61, 60, 61, 62, 63, 60])
        r = self.run_cell("scale(\\midi) | if(within(beat * 2, [3, 3, 2]) == 0, { note(60, step: 1/2) }, { rest(1/2) })")
        self.assertEqual([e.beat for e in r.events], [0, 1.5, 3])           # an additive rhythm: 3 + 3 + 2
        self.fails("note(group(1, [3, 0]))", "more than zero")
        self.fails("note(within(1, 3))", "a count and a list")
        self.fails("proportion([3, 2], [\\A, \\B])", "belongs in the form")

    def test_a_scale_of_harmonics(self):
        import math
        got = self.pitches("scale(harmonics(8), root: 48) | note(seq(beat, 0, 1, 2, 3, 4, 5, 6, 7, 8), step: 1)", length=9)
        for k, pitch in zip(range(8, 17), got):                     # partials 8 to 15, then the octave
            self.assertAlmostEqual(pitch, 48 + 12 * math.log2(k / 8), places=6)
        got = self.pitches("scale(harmonics([2, 3, 4, 5, 7, 9]), root: 46) | note(seq(beat, 0, 1, 2, 3, 4, 5, 6), step: 1)", length=7)
        for k, pitch in zip((2, 3, 4, 5, 7, 9), got):
            self.assertAlmostEqual(pitch, 46 + 12 * math.log2(k / 2), places=6)
        self.assertEqual(got[6], 46 + 36)                           # it comes round three octaves up
        chord = self.pitches("scale(harmonics(4), root: 48) | chord(0, voices: 4, step: 4)")
        self.assertEqual([round(p, 2) for p in chord], [48, 55.02, 60, 67.02])
        self.assertIsNone(self.run_cell("scale(harmonics(8), root: 48) | cloud(density: 4, around: 4, spread: 2, from: [0, 2, 4])").error)
        for code, words in (("scale(harmonics(0))", "between 1 and 32"), ("scale(harmonics([]))", "a partial to start from"),
                            ("scale(harmonics([1, 200]))", "from 1 to 64"), ("scale(harmonics(8), period: 7)", "its own period")):
            self.fails(code + " | note(0)", words)

    def test_a_value_that_sways(self):
        r = self.run_cell("scale(\\midi) | note(60, step: 1, pan: sway(8))", length=8, params={"pan"})
        self.assertEqual([round(e.controls["pan"], 2) for e in r.events], [0, 0.71, 1, 0.71, 0, -0.71, -1, -0.71])
        r = self.run_cell("scale(\\midi) | cloud(density: 3, around: 60, beats: 8, pan: sway(8, 1/4))", length=8, params={"pan"})
        import math
        for e in r.events:                                          # each note of a cloud at its own time
            self.assertAlmostEqual(e.controls["pan"], math.sin(2 * math.pi * (e.beat / 8 + 0.25)), places=5)
        self.fails("note(0, pan: sway(0))", "more than zero", params={"pan"})
        r = self.run_cell("head 0 0\nhead 1 0 <\nscale(\\midi) | note(60, step: 1, pan: sway(4, 1/3)) | whenMet({ turn(\\back) })", params={"pan"})
        self.assertIsNone(r.error, str(r.error))                    # with several playheads on the board as well

    def test_a_scale_of_tempos(self):
        self.assertEqual(self.pitches("scale(\\midi) | note(round(tempoStep(12, 60)), step: 4)"), [120])
        self.assertEqual(self.pitches("scale(\\midi) | note(round(tempoStep(7, 60)), step: 4)"), [90])
        self.assertEqual(self.pitches("scale(\\midi) | note(round(tempoStep(12) / tempo * 30), step: 4)"), [60])   # of the song's tempo
        self.assertIsNone(self.run_cell("tempo(tempoStep(-5)) | note(0, step: 4)").error)
        self.fails("note(tempoStep())", "how many steps up")
        self.fails("k = 99999 | k = tempoStep(k) | note(0)", "up to 96 steps either way")       # not a runaway number

    def test_a_phrase_stretched_and_expanded(self):
        tune = "def tune = phrase([0, 60], [1, 62], [3/2, 67], [2, 60], beats: 4)\nscale(\\midi) | "
        got = lambda code, **kw: [(e.beat, e.pitch) for e in self.run_cell(tune + code, **kw).events]
        self.assertEqual(got("play(tune.stretch(1/2))", length=2), [(0, 60), (0.5, 62), (0.75, 67), (1, 60)])
        self.assertEqual(got("play(tune.stretch(2))", length=8), [(0, 60), (2, 62), (3, 67), (4, 60)])
        self.assertEqual(self.run_cell(tune + "play(tune.stretch(2))", length=8).events[0].hold, 0.5)
        self.assertEqual([p for _, p in got("play(tune.expand(2))")], [60, 64, 74, 60])
        self.assertEqual([p for _, p in got("play(tune.expand(-1))")], [60, 58, 53, 60])        # turned upside down
        self.assertEqual([p for _, p in got("play(tune.expand(1/2))")], [60, 61, 64, 60])
        self.assertEqual(got("play(tune.stretch(1/2).expand(2))", length=2), [(0, 60), (0.5, 64), (0.75, 74), (1, 60)])
        self.fails(tune + "play(tune.stretch(0))", "from 1/64 to 64 times")
        for code, words in (("note(times(\\A))", "belongs in the form"), ("after(\\A, x: 1)", "belongs in the form"),
                            ("formula(tune, \\A)", "belongs in the form")):
            self.fails(tune + code, words)

    def test_scales_of_equal_steps_and_of_ratios(self):
        import math
        got = self.pitches("scale(\\alpha, root: 60) | note(seq(beat, 0, 4, 5, 9), step: 1)", length=4)
        for n, pitch in zip((0, 4, 5, 9), got):                     # Carlos's alpha: 78 cents a step, and no octave
            self.assertAlmostEqual(pitch, 60 + n * 0.77965, places=6)
        self.assertAlmostEqual(got[3], 67.02, places=1)             # nine steps make a pure fifth, near enough
        self.assertEqual(self.pitches("scale(equal(100), root: 60) | note(seq(beat, 0, 4, 7), step: 1)", length=3), [60, 64, 67])
        just = "scale(ratios([1, 9/8, 5/4, 4/3, 3/2, 5/3, 15/8]), root: 60) | note(seq(beat, 0, 1, 2, 3, 4, 5, 6, 7), step: 1)"
        for ratio, pitch in zip((1, 9/8, 5/4, 4/3, 3/2, 5/3, 15/8, 2), self.pitches(just, length=8)):
            self.assertAlmostEqual(pitch, 60 + 12 * math.log2(ratio), places=6)
        octave = self.pitches("scale(ratios([1, 5/4, 3/2, 2]), root: 60) | note(seq(beat, 0, 3), step: 1)", length=2)
        self.assertEqual(octave, [60, 72])                          # a last ratio of 2 is where it comes round
        for code, words in (("scale(equal(2))", "from 5 to 1200"), ("scale(ratios([]))", "a list of them"),
                            ("scale(ratios([0, 1]))", "above zero"), ("scale(equal(78), period: 3)", "its own period")):
            self.fails(code + " | note(0)", words)

    def test_a_line_shared_and_a_note_called_up(self):
        tune = "def tune = phrase([0, 60], [1, 62], [3/2, 67], [2, 60], [3, 64], beats: 4)\nscale(\\midi) | "
        got = lambda code, **kw: [(e.beat, e.pitch) for e in self.run_cell(tune + code, **kw).events]
        parts = [got(f"play(tune.share(3, {k}))") for k in range(3)]
        self.assertEqual(parts, [[(0, 60), (2, 60)], [(1, 62), (3, 64)], [(1.5, 67)]])
        self.assertEqual(sorted(sum(parts, [])), got("play(tune)"))            # between them, the whole tune
        self.fails(tune + "play(tune.share(3, 3))", "they count from 0")
        self.assertEqual([p for _, p in got("note(tune.at(beat), step: 1)", length=7)], [60, 62, 67, 60, 64, 60, 62])
        self.assertEqual(got("note(tune.transpose(12).at(-1), step: 4)"), [(0, 76)])
        self.assertIsNone(self.run_cell(tune + "note(tune.at(drift(2) * 5), step: 1/2)").error)

    def test_a_glide_from_the_note_before(self):
        r = self.run_cell("scale(\\midi) | set(glide: 1/2) | note(60, step: 1) | note(67, step: 1) | note([60, 64], step: 1) "
                          "| note(64, step: 1/4, glide: 4) | stop()")
        self.assertEqual([(e.pitch, e.glide) for e in r.events],
                         [(60, None), (67, (60, 0.5)), (60, (67, 0.5)), (64, (67, 0.5)), (64, (60, 0.25))])    # no longer than the note
        r = self.run_cell("def tune = phrase([0, 60], [1, 62], [2, 62], beats: 4)\nscale(\\midi) | play(tune, glide: 1/4)")
        self.assertEqual([e.glide for e in r.events], [None, (60, 0.25), None])                               # the same pitch: nothing to slide
        r = self.run_cell("note(0, step: 1, glide: 1) | note(0, step: 1)", pitched=False, length=2)
        self.assertEqual([e.glide for e in r.events], [None, None])
        self.fails("note(0, glide: \\a)", "glide needs a number")
        r = self.run_cell("scale(\\midi) | note(60, step: 1) | fork(\\down) | note(67, step: 1, glide: 1/2) | stop()\n"
                          ". | . | note(72, step: 1, glide: 1/2) | stop()", length=4)
        self.assertEqual(sorted((e.pitch, e.glide) for e in r.events if e.glide), [(67, (60, 0.5)), (72, (60, 0.5))])  # a fork remembers
        tune = "def tune = phrase([0, 0], [1, 1], [2, 0], [3, 2], beats: 4)\n"
        two = ("scale(ratios([1, 5/4, 3/2])) | k = chain(tune, learn: \\pitch) | note(k, step: 1) "
               "| scale(ratios([1, 9/8, 4/3])) | j = chain(tune, learn: \\pitch) | note(j, step: 1)")
        r = self.run_cell(tune + two, length=16)
        self.assertIsNone(r.error, str(r.error))
        for e in r.events:                                          # each chain keeps to the scale it learnt in
            self.assertIn(round(e.pitch % 12, 2), (0, 3.86, 7.02) if e.beat % 2 == 0 else (0, 2.04, 4.98))
        r = self.run_cell("tempo(tempo * 2) | scale(\\midi) | note(60, step: 1) | note(67, step: 1, glide: 1/2) | stop()")
        self.assertEqual([(e.beat, e.hold, e.glide) for e in r.events][1][0::2], (0.5, (60, 0.25)))    # at the track's own tempo
        from tesserae import audio, instruments, lang
        mix, inst = audio.Mix() if hasattr(audio, "Mix") else None, next(i for i in instruments.scan().values() if i.pitched)
        if mix is not None:
            from tesserae.model import Project
            track = Project.blank().tracks[0]
            mix.note(track, inst, lang.Event(0.0, 1.0, 72, {}, (60, 0.5)), 1.0, 0)
            self.assertEqual(len(mix.bends), 16)
            self.assertAlmostEqual(mix.bends[-1][0], 0.5)
            self.assertAlmostEqual(audio.decode(mix.bends[-1][1][0])[1][-1], 440.0 * 2 ** (3 / 12), places=3)           # it arrives on the note

    def test_a_value_that_drifts(self):
        code = "scale(\\midi) | note(60, step: 1/4, amp: drift(4) / 4 + 0.5)"
        levels = lambda c, **kw: [e.controls["amp"] for e in self.run_cell(c, length=16, params={"amp"}, **kw).events]
        first = levels(code)
        self.assertEqual(first, levels(code))                                   # the same every time
        self.assertTrue(all(0.25 <= v <= 0.75 for v in first) and max(first) - min(first) > 0.1)
        self.assertTrue(max(abs(a - b) for a, b in zip(first, first[1:])) < 0.06)   # and smooth
        self.assertNotEqual(first, levels(code.replace("drift(4)", "drift(4, 1)")))
        self.assertNotEqual(first, levels("take(1) | " + code))                 # another take, another wander
        self.fails("note(drift(0))", "more than zero")

    def test_a_phrase_built_up_and_cut_down(self):
        tune = "def tune = phrase([0, 60], [1, 62], [3/2, 67], [2, 60], [3, 64], [7/2, 65], beats: 4)\nscale(\\midi) | "
        got = lambda code, **kw: [(e.beat, e.pitch) for e in self.run_cell(tune + code, **kw).events]
        whole_tune = got("play(tune)")
        sizes = [got(f"play(tune.build({k}))") for k in range(8)]
        self.assertEqual([len(x) for x in sizes], [0, 1, 2, 3, 4, 5, 6, 6])
        for less, more in zip(sizes, sizes[1:]):                    # each keeps its place, and none is taken back
            self.assertTrue(set(less) <= set(more) <= set(whole_tune))
        self.assertEqual(got("play(tune.build(2, [5, 0, 3]))"), [(0, 60), (3.5, 65)])
        self.fails(tune + "play(tune.build(2, [9]))", "notes 0 to 5")
        self.assertEqual(got("play(tune.first(3))", length=4), [(0, 60), (1, 62), (1.5, 67), (2, 60), (3, 62), (3.5, 67)])  # two beats long
        self.assertEqual(got("play(tune.first(1))", length=2), [(0, 60), (1, 60)])
        self.assertEqual(got("play(tune.last(3))", length=4), [(0, 60), (1, 64), (1.5, 65), (2, 60), (3, 64), (3.5, 65)])
        self.assertEqual(got("play(tune.first(99))"), whole_tune)
        self.assertEqual(got("play(tune.first(2).pad(1))", length=5), [(0, 60), (1, 62), (2.5, 60), (3.5, 62)])
        self.fails(tune + "play(tune.pad(-1))", "0 to 64 beats")
        self.assertIsNone(self.run_cell(tune + "play(tune.pad(gauss(0, 1)))").error)       # chance never makes a mistake

    def test_phasing_and_what_results(self):
        tune = "def tune = phrase([0, 60], [1, 62], [3/2, 67], [2, 60], [3, 64], [7/2, 65], beats: 4)\nscale(\\midi) | "
        got = lambda code, **kw: [(e.beat, e.pitch) for e in self.run_cell(tune + code, **kw).events]
        slid = got("play(tune.first(1).phase(1/2, 8))", length=12)          # one note a beat: it slides by half a beat, then holds
        self.assertEqual(slid[0], (0, 60))
        late = [beat % 1 for beat, _ in slid]
        self.assertEqual(late, sorted(late))
        self.assertEqual(late[-3:], [0.5, 0.5, 0.5])
        self.fails(tune + "play(tune.phase(1/2, 0))", "more than zero")
        both = got("play(tune.first(2).with(tune.last(2).transpose(12)))", length=1.5)
        self.assertEqual(both, [(0, 60), (0, 76), (0.5, 77), (1, 62)])
        two = "tune.with(tune.transpose(7).rotate(1))"
        self.assertEqual([p for _, p in got(f"play({two}.top())")], [71, 72, 67, 67, 69, 74, 67, 65])
        self.assertEqual([p for _, p in got(f"play({two}.bottom())")], [60, 72, 62, 67, 60, 74, 64, 65])
        moved = got("play(tune.displace(2))")
        self.assertEqual([(b, p % 12) for b, p in moved], [(b, p % 12) for b, p in got("play(tune)")])     # the same notes, other octaves
        self.assertNotEqual(moved, got("play(tune)"))

    def test_arpeggios_and_curves(self):
        got = lambda code, **kw: [e.pitch for e in self.run_cell(code, **kw).events]
        self.assertEqual(got("scale(\\major, root: 60) | play(arp([0, 2, 4], \\updown, step: 1/4, octaves: 2))", length=3),
                         [60, 64, 67, 72, 76, 79, 76, 72, 67, 64, 60, 64])
        chord = "scale(\\midi) | play(arp([C4, E4, G4, B4], \\%s, step: 1/4))"
        for shape, notes in (("up", [60, 64, 67, 71]), ("down", [71, 67, 64, 60]), ("converge", [60, 71, 64, 67]),
                             ("downup", [71, 67, 64, 60, 64, 67])):
            self.assertEqual(got(chord % shape, length=len(notes) / 4), notes, shape)
        self.assertEqual(got("scale(\\midi) | play(arp([60, 64, 67], step: 1).first(2))", length=2), [60, 64])
        self.fails("play(arp([0, 2], \\sideways))", "an arpeggio goes")
        self.fails("play(arp(3))", "the notes of a chord")
        r = self.run_cell("scale(\\midi) | note(60, hits: 5, step: 4, amp: curve([0, 0.4, 0]))", params={"amp"})
        self.assertEqual([round(e.controls["amp"], 2) for e in r.events], [0, 0.2, 0.4, 0.2, 0])
        r = self.run_cell("def tune = steps([60, 62, 64, 65], step: 1)\nscale(\\midi) | play(tune, amp: curve([0.1, 0.5]))", params={"amp"})
        self.assertEqual([round(e.controls["amp"], 2) for e in r.events], [0.1, 0.2, 0.3, 0.4])
        self.fails("note(0, amp: curve(3))", "its shape from start to end", params={"amp"})

    def test_a_control_that_moves_while_a_note_sounds(self):
        r = self.run_cell("scale(\\midi) | note(60, step: 4, amp: over([0, 0.2, 0]))", params={"amp"})
        self.assertEqual((r.events[0].controls["amp"], r.events[0].moves), (0.0, (("amp", (0.0, 0.2, 0.0)),)))
        r = self.run_cell("def tune = steps([60, 62], step: 2, amp: over([0.1, 0.3]))\nscale(\\midi) | play(tune)", params={"amp"})
        self.assertEqual([e.moves for e in r.events], [(("amp", (0.1, 0.3)),)] * 2)         # each note its own shape
        self.fails("note(0, amp: over(3))", "the control's shape while the note sounds", params={"amp"})
        self.fails("note(0, wobble: over([0, 1]))", "no control 'wobble'", params={"amp"})
        from tesserae import audio, instruments, lang
        from tesserae.model import Project
        mix, inst = audio.Mix(), next(i for i in instruments.scan().values() if i.pitched)
        mix.note(Project.blank().tracks[0], inst, lang.Event(0.0, 4.0, 60, {"amp": 0.0}, None, (("amp", (0.0, 0.2, 0.0)),)), 1.0, 0)
        levels = [audio.decode(m[0])[1][-1] for _, m in mix.bends]
        self.assertEqual(len(levels), 96)
        self.assertAlmostEqual(max(levels), 0.2, places=3)
        self.assertAlmostEqual(levels[-1], 0.0, places=6)
        self.assertEqual(mix.bends[-1][0], 4.0)                                             # it ends as the note does

    def test_an_echo_made_of_notes(self):
        r = self.run_cell("scale(\\midi) | echo(2, 3/4, { note(60, step: 4, amp: 0.4) })", params={"amp"})
        self.assertEqual([(e.beat, round(e.controls["amp"], 3)) for e in r.events], [(0, 0.4), (0.75, 0.24), (1.5, 0.144)])
        r = self.run_cell("echo(2, 1/4, { note(0, step: 4) }, fade: 0.5)", params={"amp": 0.2})
        self.assertEqual([(e.beat, e.controls.get("amp")) for e in r.events], [(0, None), (0.25, 0.1), (0.5, 0.05)])     # from the instrument's own level
        r = self.run_cell("def tune = steps([60, 62, 64], step: 1)\nscale(\\midi) | echo(1, 1/2, { play(tune) }) | note(72, step: 1)")
        self.assertEqual([(e.beat, e.pitch) for e in r.events], [(0, 60), (0.5, 60), (1, 62), (1.5, 62), (2, 64), (2.5, 64), (3, 72)])
        r = self.run_cell("scale(\\midi) | echo(3, 3, { note(60, step: 4) })")
        self.assertEqual([e.beat for e in r.events], [0, 3])                                # none after the cell ends
        self.fails("echo(0, 1, { note(0) })", "1 to 16 times")
        self.fails("echo(2, 1)", "how many, how far apart")

    def test_a_note_that_beats(self):
        hertz = lambda p: 440.0 * 2 ** ((p - 69) / 12)
        a, b = self.pitches("scale(\\midi) | note([69, beating(69, 2)], step: 4)")
        self.assertAlmostEqual(hertz(b) - hertz(a), 2, places=6)
        a, b = self.pitches("scale(\\major, root: 45) | transpose(12, { note([0, beating(0, 3)], step: 4) })")
        self.assertAlmostEqual(hertz(b) - hertz(a), 3, places=6)                            # counted where it sounds
        a, b = self.pitches("scale(\\midi) | note([40, beating(40, -1/2)], step: 4)")
        self.assertAlmostEqual(hertz(a) - hertz(b), 0.5, places=6)
        self.fails("note(beating(0, 900))", "up to 64 a second")

    def test_phrases_joined_morphed_and_shifted(self):
        tune = ("def tune = phrase([0, 60], [1, 62], [3/2, 67], [2, 60], beats: 4)\n"
                "def other = phrase([0, 72], [1/2, 70], [1, 69], beats: 2)\nscale(\\midi) | ")
        got = lambda code, **kw: [(e.beat, e.pitch) for e in self.run_cell(code, **kw).events]
        self.assertEqual(got(tune + "play(tune.then(other))", length=6),
                         [(0, 60), (1, 62), (1.5, 67), (2, 60), (4, 72), (4.5, 70), (5, 69)])
        self.assertEqual(got(tune + "play(tune.morph(other, 0))"), got(tune + "play(tune)"))
        self.assertEqual(got(tune + "play(tune.morph(other, 1))", length=2), got(tune + "play(other)", length=2))
        self.assertEqual(got(tune + "play(tune.morph(other, 1/2))", length=3), [(0, 66), (0.75, 66), (1.25, 68)])
        scale = "def tune = steps([0, 2, 4], step: 1)\nscale(\\major, root: 60) | "
        self.assertEqual(got(scale + "play(tune.with(tune.shift(2)))", length=3), [(0, 60), (0, 64), (1, 64), (1, 67), (2, 67), (2, 71)])
        named = "def tune = steps([C4, E4, G4, Fs4], step: 1)\nscale(\\major, root: 60) | play(tune.shift(2))"
        self.assertEqual([p for _, p in got(named)], [64, 67, 71, 69])                      # a note outside the scale takes the nearest step
        self.assertEqual([p for _, p in got("def tune = steps([60, 62], step: 1)\nscale(\\midi) | play(tune.shift(2))", length=2)], [62, 64])

    def test_swing_late_and_loose(self):
        beats_of = lambda code, **kw: [round(e.beat, 3) for e in self.run_cell(code, **kw).events]
        self.assertEqual(beats_of("swing(75) | note(0, step: 1/2)", length=2), [0, 0.75, 1, 1.75])
        self.assertEqual(beats_of("swing(60, 1/4) | note(0, step: 1/4)", length=1), [0, 0.3, 0.5, 0.8])
        self.assertEqual(beats_of("swing(75) | note(0, step: 1/4)", length=1), [0, 0.375, 0.75, 0.875])     # what lies between swings with it
        self.assertEqual(beats_of("swing(75) | swing(50) | note(0, step: 1/2)", length=1), [0, 0.5])
        self.assertEqual(beats_of("swing(40) | note(0, step: 1/2)", length=1), [0, 0.4])                    # ahead of the beat
        self.fails("swing(99) | note(0)", "from 10 to 90")
        self.assertEqual(beats_of("note(0, step: 1, late: 1/16) | note(0, step: 1, late: -1/16)", length=2), [0.062, 0.938])
        self.assertEqual(beats_of("note(0, step: 1, late: -1)", length=1), [0])                             # never before the cell
        self.assertTrue(beats_of("note(0, step: 1, late: 5)", length=1)[0] < 1)                             # nor after it
        r = self.run_cell("note(0, step: 1)", length=4, track="set(late: 1/8)")
        self.assertEqual([e.beat for e in r.events], [0.125, 1.125, 2.125, 3.125])                          # a whole part behind
        loose = beats_of("loose(1/16) | note(0, step: 1)", length=8)
        self.assertEqual(loose, beats_of("loose(1/16) | note(0, step: 1)", length=8))
        self.assertTrue(all(abs(b - k) <= 0.0626 for k, b in enumerate(loose)) and len({round(b % 1, 3) for b in loose}) > 4)
        self.assertNotEqual(loose, beats_of("take(1) | loose(1/16) | note(0, step: 1)", length=8))
        self.assertEqual(beats_of("loose(1/16) | loose(0) | note(0, step: 1)", length=2), [0, 1])
        self.fails("loose(3) | note(0)", "from 0 to 1 beat")
        r = self.run_cell("note(0, step: 1/2)", length=1, track="swing(75)\nloose(0)\nset(amp: 0.2)")
        self.assertEqual([(e.beat, e.controls["amp"]) for e in r.events], [(0, 0.2), (0.75, 0.2)])   # in a track's code they prepare
        self.assertIsNone(self.run_cell("", length=1, track="swing(75)\nset(amp: 0.2)").error)        # and are not a rule

    def test_a_roll_that_rushes(self):
        r = self.run_cell("note(0, hits: 6, step: 4, rush: 4)")
        gaps = [b.beat - a.beat for a, b in zip(r.events, r.events[1:])] + [4 - r.events[-1].beat]
        self.assertEqual(len(r.events), 6)
        self.assertAlmostEqual(gaps[0] / gaps[-1], 4, places=1)                     # it ends four times as fast
        self.assertTrue(all(a > b for a, b in zip(gaps, gaps[1:])))
        self.assertAlmostEqual(sum(gaps), 4)
        self.assertAlmostEqual(r.events[0].hold, gaps[0], places=2)                 # each as long as its gap
        r = self.run_cell("note(0, hits: 4, step: 2, rush: 1/2)", length=2)
        gaps = [b.beat - a.beat for a, b in zip(r.events, r.events[1:])]
        self.assertTrue(all(a < b for a, b in zip(gaps, gaps[1:])))                 # and one that slows
        self.assertEqual([e.beat for e in self.run_cell("note(0, hits: 2, step: 1, rush: 1)", length=1).events], [0, 0.5])
        self.assertEqual(len(self.run_cell("note(0, step: 1, rush: 4)", length=1).events), 1)

    def test_a_phrase_cut_up(self):
        tune = "def tune = steps([60, 61, 62, 63, 64, 65, 66, 67], step: 1/2)\nscale(\\midi) | "
        got = lambda code, **kw: [(e.beat, e.pitch) for e in self.run_cell(tune + code, **kw).events]
        self.assertEqual(got("play(tune.cut(8, [0, 0, 3, 2, 7, 7, _, 1]))"),
                         [(0, 60), (0.5, 60), (1, 63), (1.5, 62), (2, 67), (2.5, 67), (3.5, 61)])
        self.assertEqual(got("play(tune.cut(4, [3, 0]))", length=2), [(0, 66), (0.5, 67), (1, 60), (1.5, 61)])     # as long as its slices
        dealt = got("play(tune.cut(4))")
        self.assertEqual(sorted(p for _, p in dealt), list(range(60, 68)))          # by chance: every slice once, whole
        self.assertEqual({(a[1], b[1]) for a, b in zip(dealt[::2], dealt[1::2])}, {(60, 61), (62, 63), (64, 65), (66, 67)})
        self.assertEqual([p for _, p in got("play(tune.stutter(8, 2, 3))")], [60, 61, 62, 62, 62, 65, 66, 67])
        self.fails(tune + "play(tune.cut(4, [9]))", "slices 0 to 3")
        self.fails(tune + "play(tune.stutter(8, 2))", "plays slice 3 four times")

    def test_pitch_that_moves_off_its_note(self):
        r = self.run_cell("note(60, step: 4, bend: over([0, -0.3, 0]))")
        self.assertEqual((r.events[0].pitch, r.events[0].moves), (60, (("bend", (0.0, -0.3, 0.0)),)))
        r = self.run_cell("note(60, step: 2, bend: 0.25) | note(60, step: 2, bend: drift(1) / 4)")
        self.assertEqual(r.events[0].pitch, 60.25)                          # a number is a fixed detuning
        self.assertTrue(59.75 <= r.events[1].pitch <= 60.25 and r.events[1].pitch != 60)
        r = self.run_cell("note(60, step: 2, bend: wow(0.2, 3))")
        (name, a), (_, b) = r.events[0].moves[0], r.events[1].moves[0]
        self.assertEqual(name, "bend")
        self.assertTrue(max(a) <= 0.2 and min(b) >= -0.2 and max(a) > 0.15)
        self.assertAlmostEqual(a[-1], b[0], places=6)                       # one wave across the notes, as on a tape
        r = self.run_cell("note(0, step: 4, cutoff: wow(400, 2, 1200))", params={"cutoff"})
        shape = r.events[0].moves[0][1]
        self.assertEqual((r.events[0].controls["cutoff"], round(min(shape)), round(max(shape))), (1200, 801, 1599))
        self.fails("note(0, wibble: wow(1, 2))", "no control 'wibble'", params={"amp"})
        self.fails("note(0, bend: wow(1, 0))", "more than zero")
        self.fails("note(0, bend: \\a)", "bend needs a number")
        from tesserae import audio, instruments, lang
        from tesserae.model import Project
        mix, inst = audio.Mix(), next(i for i in instruments.scan().values() if i.pitched)
        hertz = lambda pitch: 440.0 * 2 ** ((pitch - 69) / 12)
        on, _ = mix.note(Project.blank().tracks[0], inst, lang.Event(0.0, 2.0, 69, {}, (57, 1.0), (("bend", (0.0, 1.0)),)), 1.0, 0)
        heard = [audio.decode(m[0])[1][-1] for _, m in mix.bends]
        self.assertEqual(len(heard), 64)
        self.assertAlmostEqual(heard[31], hertz(69 + 0.5), places=2)        # the glide done, and half the bend on top of it
        self.assertAlmostEqual(heard[-1], hertz(70), places=2)
        self.assertIn(hertz(57), [round(v, 6) for v in audio.decode(on[-1])[1] if isinstance(v, float)] or [hertz(57)])

    def test_time_that_bends(self):
        tune = "def tune = steps([60, 61, 62, 63, 64, 65, 66, 67], step: 1/2)\n"
        got = lambda code, **kw: [(round(e.beat, 3), e.pitch) for e in self.run_cell(tune + code, **kw).events]
        self.assertEqual([b for b, _ in got("play(tune.warp([0, 0.7, 1]))")], [0, 0.7, 1.4, 2.1, 2.8, 3.1, 3.4, 3.7])
        self.assertEqual([b for b, _ in got("play(tune.warp(curve([0, 1, 4])))")], [0, 0.25, 0.5, 0.75, 1, 1.75, 2.5, 3.25])
        self.assertEqual(got("play(tune.warp([0, 1]))"), got("play(tune)"))                 # a straight line changes nothing
        self.fails(tune + "play(tune.warp([0, 1, 0.5]))", "not run backwards")
        self.fails(tune + "play(tune.warp(3))", "along the way")
        uneven = self.run_cell("play(steps([60, 62, _, 65, 67], step: [3/8, 3/8, 1/4]))", length=1.75)
        self.assertEqual([(e.beat, e.pitch, e.hold) for e in uneven.events], [(0, 60, 0.375), (0.375, 62, 0.375), (1, 65, 0.375), (1.375, 67, 0.375)])
        self.fails("play(steps([0], step: []))", "a list of them to go round")

    def test_bars_of_a_track_s_own(self):
        from tesserae.lang import bar_lines
        # bars written as time signatures go round one at a time, and bar counts them from the start of the cell
        self.assertEqual(self.pitches("metre(7/8, 5/8, 3/4) | note(bar, step: 1/2)", length=9.5), [0] * 7 + [1] * 5 + [2] * 6 + [3])
        self.assertEqual(self.pitches("metre([3/4, 2/4]) | note(bar, step: 1)", length=6), [0, 0, 0, 1, 1, 2])
        self.assertEqual(self.pitches("metre(7/8, 3/4) | note(beatsPerBar * 2, step: 1/2)", length=7), [7] * 7 + [6] * 6 + [7])
        self.assertEqual(self.pitches("note(bar, step: 1)", track="metre(3/4)", length=7), [0, 0, 0, 1, 1, 1, 2])      # a track's code
        self.assertEqual(self.pitches("note(bar, step: 1)", length=6, beats_per_bar=3), [0, 0, 0, 1, 1, 1])             # none: the section's
        self.assertEqual(self.pitches("metre(3/4) | note(bar, step: 3) | metre() | note(bar, step: 1)", length=5), [0, 0, 1])
        # each row of a cell can keep its own
        both = self.run_cell("head 0 0\nhead 0 1\nmetre(3/4) | note(bar, step: 1)\nnote(bar + 60, step: 1)", length=5)
        self.assertEqual(sorted((e.beat, e.pitch) for e in both.events),
                         [(0, 0), (0, 60), (1, 0), (1, 60), (2, 0), (2, 60), (3, 1), (3, 60), (4, 1), (4, 61)])
        # accents start again at its own bar lines
        P = {"amp": 0.1}
        amps = lambda code, **kw: [round(e.controls.get("amp", -1), 3) for e in self.run_cell(code, params=P, **kw).events]
        self.assertEqual(amps("metre(3/4) | accent([1, 0.5]) | note(0, step: 1)", length=6), [-1, 0.05, -1, -1, 0.05, -1])
        self.assertEqual(amps("note(0, step: 1)", track="metre(3/4)\naccent([1, 0.5])", length=6), [-1, 0.05, -1, -1, 0.05, -1])
        self.assertEqual(amps("metre(7/8, 5/8) | accent([2, 1, 1], 1/2) | note(0, step: 1/2)", length=6.5),
                         [0.2, -1, -1, 0.2, -1, -1, 0.2, 0.2, -1, -1, 0.2, -1, 0.2])
        # a recording with no length is one bar, and that is the track's own
        taped = self.run_cell("metre(7/8) | record(\\a) | rest(4)")
        self.assertEqual([(e.hold, e.sample) for e in taped.events], [(3.5, ("record", "a"))])
        # where its bars begin, for drawing; a row that loops says its metre once
        res = self.run_cell("metre(7/8, 5/8, 3/4) | note(0, step: 1/2)", length=16)
        self.assertEqual(len(res.metres), 1)
        self.assertEqual(bar_lines(res.metres, 16), [3.5, 6.0, 9.0, 12.5, 15.0])
        self.assertEqual(bar_lines(self.run_cell("note(0)").metres, 16), [])
        late = self.run_cell("note(0, step: 4) | metre(3/4) | note(0, step: 8)", length=12)
        self.assertEqual(bar_lines(late.metres, 12), [6.0, 9.0])
        self.assertEqual(bar_lines(self.run_cell("metre(3/4) | rest(6) | metre() | rest(10)", length=16).metres, 16), [3.0])
        self.assertEqual(bar_lines(both.metres, 5), [3.0])                  # only the row that set one
        # in the form it changes nothing, as accent( ) does not
        self.assertIsNone(self.run_cell("metre(5/8) | note(0)", sections={}).error)
        self.fails("metre(7)", "as in metre(7/4) for 7 beats")
        self.fails("metre(0)", "longer than zero")
        self.fails("metre(1/32)", "a quarter of a beat at least")
        self.fails("metre(3/4, step: 1)", "no setting 'step'")
        self.fails("metre([3/4, [2/4]], 1)", "time signatures")

    def test_accents_against_the_track_level(self):
        P = {"amp": 0.1}
        amps = lambda code, **kw: [round(e.controls.get("amp", -1), 3) for e in self.run_cell(code, params=P, **kw).events]
        self.assertEqual(amps("set(amp: 0.2) | note(0, hits: 4, step: 4, accent: [1, 0.5])"), [0.2, 0.1, 0.2, 0.1])
        self.assertEqual(amps("note(0, hits: 2, step: 4, accent: [1.5, 0.5])"), [0.15, 0.05])           # the sound's own level, if none is set
        self.assertEqual(amps("note(0, hits: 3, step: 4, accent: curve([0.5, 1]))"), [0.05, 0.075, -1])
        tune = "def tune = steps([0, 2, 4], step: 1)\n"                    # on play, a list goes round the notes
        self.assertEqual(amps(tune + "play(tune, beats: 5, accent: [1, 0.5])", length=5), [-1, 0.05, -1, 0.05, -1])
        self.assertEqual(amps(tune + "play(tune, beats: 4, amp: [0.3, 0.2, 0.1])"), [0.3, 0.2, 0.1, 0.3])
        # by place in the bar: the list goes round within the bar, and rests do not move it
        self.assertEqual(amps("accent([1, 0.5, 0.7, 0.5]) | set(amp: 0.2) | note(0, step: 1)", length=6), [0.2, 0.1, 0.14, 0.1, 0.2, 0.1])
        self.assertEqual(amps("accent([2, 1]) | play(steps([0, _, 0, 0, _, 0, 0, 0], step: 1/2))"), [0.2, -1, -1, 0.2, -1, -1])
        self.assertEqual(amps("accent([1, 0.5], 1/2) | note(0, step: 1/2)", length=2), [-1, 0.05, -1, 0.05])
        self.assertEqual(amps("accent([2, 1]) | note(0, step: 1, accent: 0.5, amp: 0.4)", length=2), [0.4, 0.2])    # the two multiply
        self.assertEqual(amps("accent([2, 1]) | accent(1) | note(0, step: 2)"), [-1, -1])
        self.assertEqual(amps("note(0, step: 1)", track="accent([1, 0.5])\nset(amp: 0.3)"), [0.3, 0.15, 0.3, 0.15])
        self.assertIsNone(self.run_cell("", track="accent([1, 0.5])\nset(amp: 0.3)", params=P).error)  # it prepares, as set does
        self.fails("accent([9])", "from 0 to 8")
        self.fails("accent([])", "how loud each beat")
        self.fails("note(0, accent: \\a)", "accent needs a number")

    def test_recording_and_replaying_the_song(self):
        got = lambda code, **kw: [(e.beat, e.hold, e.sample, e.controls) for e in self.run_cell(code, **kw).events if e.sample]
        self.assertEqual(got("record(\\loop, beats: 2) | note(0, step: 2) | replay(\\loop, step: 2)"),
                         [(0, 2, ("record", "loop"), {}), (2, 2, ("replay", "loop", 0.0, 1.0, 1.0, False), {})])
        self.assertEqual([s[4:] for _, _, s, _ in got("replay(\\a, step: 1, speed: 2) | replay(\\a, step: 1, speed: 1/2, reverse: 1) | "
                                                      "replay(\\a, step: 2, speed: \\fit, reverse: 1)")],
                         [(2.0, False), (-0.5, False), ("fit", True)])
        self.assertEqual(got("replay(\\a, step: 4, amp: 0.5, pan: -1)")[0][3], {"amp": 0.5, "pan": -1.0})
        sliced = got("replay(\\a, slice: 3, slices: 16, hits: 4, step: 1) | replay(\\a, start: 1/4, end: 1/2, step: 3)")
        self.assertEqual([(b, h, s[2:4]) for b, h, s, _ in sliced],
                         [(0, 0.25, (0.1875, 0.25)), (0.25, 0.25, (0.1875, 0.25)), (0.5, 0.25, (0.1875, 0.25)), (0.75, 0.25, (0.1875, 0.25)),
                          (1, 3, (0.25, 0.5))])
        chopped = got("replay(\\a, slices: 8, order: [0, 1, 2, 2, _, 4, 7, 6], step: 1/2)")
        self.assertEqual([(b, s[2]) for b, _, s, _ in chopped], [(0, 0), (0.5, 0.125), (1, 0.25), (1.5, 0.25), (2.5, 0.5), (3, 0.875), (3.5, 0.75)])
        spread = got("replay(\\a, step: 4, hits: 3, amp: curve([1, 0.5]), pan: [-1, 1])")
        self.assertEqual([(round(c["amp"], 2), c["pan"]) for _, _, _, c in spread], [(1, -1), (0.75, 1), (0.5, -1)])
        self.assertEqual(got("record(\\a) | rest(4)")[0][1], 4)                # a bar, if no length is given
        for code, words in (("replay(3)", "the name of a recording"), ("replay(\\a, speed: 0)", "how many times as fast"),
                            ("replay(\\a, slice: 4, slices: 4)", "slices count from 0"), ("replay(\\a, slices: 4, order: 3)", "the slices to play"),
                            ("replay(\\a, start: 1/2, end: 1/4)", "start before end"), ("record(\\a, beats: 300)", "256 beats at most"),
                            ("replay(\\a, cutoff: 3)", "no setting 'cutoff'"), ("replay(\\a, amp: 9)", "as it was recorded")):
            self.fails(code, words)

    def test_asking_for_effects(self):
        FX = {"reverb": {"mix": 0.3, "room": 0.7}, "lowpass": {"mix": 1, "cutoff": 1200}, "delay": {"mix": 0.4, "time": 0.375}}
        run = lambda code, **kw: self.run_cell(code, effects=FX, **kw)
        self.assertEqual(run("fx(\\reverb, mix: 0.3) | note(60)", length=16).effects, [(0.0, None, "reverb", (("mix", 0.3),))])   # once, though the cell goes round
        self.assertEqual(run("fx(\\lowpass, cutoff: 400) | note(60, step: 2) | fx(\\lowpass, cutoff: 2000) | note(60, step: 2)").effects,
                         [(0.0, None, "lowpass", (("cutoff", 400.0),)), (2.0, None, "lowpass", (("cutoff", 2000.0),))])
        self.assertEqual(run("fx(\\lowpass, cutoff: over([200, 4000]), to: \\drums) | note(60)").effects,
                         [(0.0, "drums", "lowpass", (("cutoff", (200.0, 4000.0)),))])
        self.assertEqual(run("fx(\\reverb, to: \\all) | fx(\\delay, beats: 3/4) | note(60)").effects,
                         [(0.0, "all", "reverb", ()), (0.0, None, "delay", (("beats", 0.75),))])
        r = run("", track="bus(\\drums)\nfx(\\reverb)")
        self.assertEqual((r.error, r.bus, r.effects, r.events), (None, "drums", [(0.0, None, "reverb", ())], []))      # they prepare, as set does
        r = run("fx(\\reverb) | note(60, step: 2)", track="tempo(60)", tempo=120)
        self.assertEqual(r.effects[0][0], 0.0)
        for code, words in (("fx(3)", "the name of an effect"), ("fx(\\flange)", "there is no effect 'flange' (there are: delay, lowpass, reverb)"),
                            ("fx(\\reverb, size: 2)", "reverb has no control 'size' (it has: mix, room)"), ("fx(\\reverb, beats: 1)", "no control 'beats'"),
                            ("fx(\\reverb, to: 3)", "the name of a bus"), ("fx(\\reverb, mix: \\a)", "mix needs a number"),
                            ("bus(\\drums) | note(60)", "belongs in the track's code")):
            r = run(code)
            self.assertIn(words, str(r.error), code)
        self.assertIn("\\all is the whole song already", str(run("note(60)", track="bus(\\all)").error))

    def test_an_effect_that_listens_to_a_track(self):
        FX = {"vocode": {"mix": 1, "by": 0, "gain": 1}, "reverb": {"mix": 0.3}}
        run = lambda code, there=None, **kw: self.run_cell(code, effects=FX, shapers={"t": "", "talk": "", "thin": "thin has no out"} if there is None else there,
                                                           track_name="t", **kw)
        self.assertEqual(run("fx(\\vocode, by: \\talk, mix: over([0, 1])) | note(60)").effects,
                         [(0.0, None, "vocode", (("by", "talk"), ("mix", (0.0, 1.0))))])
        self.assertEqual(run("fx(\\vocode, by: \\t, to: \\all) | note(60)").effects, [(0.0, "all", "vocode", (("by", "t"),))])      # the song can listen to it
        for code, words in (("fx(\\vocode)", "vocode needs the track that shapes the sound, as in fx(\\vocode, by: \\drums)"),
                            ("fx(\\vocode, by: 3)", "by: is the name of a track"), ("fx(\\vocode, by: \\nobody)", "no track called nobody (there are: t, talk, thin)"),
                            ("fx(\\vocode, by: \\t)", "one cannot shape itself"), ("fx(\\vocode, by: \\thin)", "thin has no out"),
                            ("fx(\\reverb, by: \\talk)", "reverb has no control 'by'")):
            self.assertIn(words, str(run(code).error), code)
        self.assertIn("t has no out", str(run("fx(\\vocode, by: \\talk)", {"t": "t has no out", "talk": ""}).error))

    def test_an_effect_that_plays_through_a_sound(self):
        FX = {"imprint": {"mix": 0.5, "gain": 1, "sound": -1}}
        run = lambda code, sounds=("bells",): self.run_cell(code, effects=FX, sounds=frozenset(sounds))
        self.assertEqual(run("fx(\\imprint, sound: \\bells) | note(60)").effects, [(0.0, None, "imprint", (("sound", "bells"),))])
        for code, words in (("fx(\\imprint)", "imprint needs one of the project's own sounds"), ("fx(\\imprint, sound: 3)", "sound: is the name of"),
                            ("fx(\\imprint, sound: \\door)", "no sound file called door (it has: bells)")):
            self.assertIn(words, str(run(code).error), code)
        self.assertIn("it has none: drop one on the window", str(run("fx(\\imprint, sound: \\door)", ()).error))

    def test_a_rest_as_a_pitch(self):
        r = self.run_cell("scale(\\midi) | note(_, step: 1) | note(60, step: 1) | note(_ + 12, step: 1) | note([64, _], step: 1)")
        self.assertEqual([(e.beat, e.pitch) for e in r.events], [(1, 60), (3, 64)])

    def test_a_chain_learns_rhythm(self):
        tune = "def tune = phrase([0, 60], [1, 62], [3/2, 64], [2, 60, hold: 1/2], [7/2, 67], beats: 4)\nscale(\\midi) | "
        got = lambda code, **kw: [(e.beat, e.pitch, e.hold) for e in self.run_cell(tune + code, **kw).events]
        whole = got("note(chain(tune, learn: \\both))", length=8)       # each note with the time to the next: here, the tune again
        self.assertEqual(whole[:5], [(0, 60, 0.25), (1, 62, 0.25), (1.5, 64, 0.25), (2, 60, 0.5), (3.5, 67, 0.25)])
        self.assertEqual([(b - 4, p, h) for b, p, h in whole[5:]], whole[:5])
        self.assertEqual([p for _, p, _ in got("note(chain(tune, learn: \\both) + 12)")], [72, 74, 76, 72, 79])
        self.assertEqual([b for b, _, _ in got("note(chain(tune, learn: \\both), step: 1)")], [0, 1, 2, 3])   # a step given here wins
        self.assertEqual(got("note(chain(tune, learn: \\both, start: 64))")[0][:2], (0, 64))
        beats = [b for b, _, _ in got("note(72, step: chain(tune, learn: \\rhythm))", length=200)]
        gaps = [b - a for a, b in zip(beats, beats[1:])]
        self.assertEqual(set(gaps), {0.5, 1, 1.5})                      # only the tune's own lengths
        self.assertTrue(0.3 < gaps.count(0.5) / len(gaps) < 0.7)        # three of its five are a half
        drums = self.run_cell("def hits = phrase([0, 0], [3/4, 0], [2, 0], beats: 4)\nnote(step: chain(hits, learn: \\rhythm))",
                              length=8, pitched=False)
        self.assertEqual([e.beat for e in drums.events][:4], [0, 0.75, 2, 4])      # from a tune without pitch as well
        hush = "def hush = steps([_, _], step: 1)\nscale(\\midi) | "
        self.assertEqual(len(self.run_cell(hush + "note(60, step: chain(hush, learn: \\rhythm))").events), 16)  # the step it had
        self.assertEqual(self.run_cell(hush + "note(chain(hush, learn: \\both)) | note(70, step: 1)").events[0].pitch, 70)
        for code, words in (("note(chain(tune, learn: \\loud))", "learn: is \\pitch, \\rhythm or \\both"),
                            ("note(chain([0, 1], [[1, 1], [1, 1]], learn: \\both))", "learn: is what a chain takes from a tune"),
                            ("note(chain(tune, learn: \\both) * 2)", "a note from a chain")):
            self.fails(tune + code, words)

    def test_a_chain_remembers_more_than_one_note(self):
        tune = "def tune = steps([60, 62, 60, 64, 60, 65, 60, 67], step: 1/2)\nscale(\\midi) | "
        one = self.pitches(tune + "note(chain(tune), step: 1/4)", length=50)
        two = self.pitches(tune + "note(chain(tune, order: 2), step: 1/4)", length=50)
        cycle = [60, 62, 60, 64, 60, 65, 60, 67]
        self.assertEqual(two, [cycle[i % 8] for i in range(200)])       # two notes back settles what follows every 60
        self.assertNotEqual(one, two)                                   # one note back does not
        loose = "def tune = steps([60, 62, 64, 60, 62, 67, 60, 62, 64, 65], step: 1/2)\nscale(\\midi) | "
        line = self.pitches(loose + "note(chain(tune, order: 2), step: 1/4)", length=100)
        runs = set(zip(line, line[1:], line[2:]))
        self.assertEqual(runs, {(60, 62, 64), (62, 64, 60), (64, 60, 62), (60, 62, 67), (62, 67, 60), (67, 60, 62),
                                (62, 64, 65), (64, 65, 60), (65, 60, 62)})         # every run of three is one the tune has
        for code, words in (("note(chain(tune, order: 5))", "order goes from 1 to 4"),
                            ("note(chain(tune, order: 3/2))", "whole number"),
                            ("note(chain([0, 1], [[1, 1], [1, 1]], order: 2))", "order: is how many notes back")):
            self.fails(tune + code, words)
        long = "def tune = steps([" + ", ".join(str(__import__("random").Random(i).randrange(40, 100)) for i in range(300)) + "], step: 1/4)\nscale(\\midi) | "
        self.fails(long + "note(chain(tune, order: 3), step: 1)", "up to 256 different runs of 3 notes")

    def test_a_chain_with_nothing_to_learn_from(self):
        quiet = "def hush = steps([_, _], step: 1)\ndef seed = steps([60, 62, 64], step: 1)\nscale(\\midi) | "
        r = self.run_cell(quiet + "note(chain(hush), step: 1) | note(70, step: 1)")
        self.assertEqual([(e.beat, e.pitch) for e in r.events], [(1, 70), (3, 70)])     # it rests
        r = self.run_cell(quiet + "note(chain(hush, or: seed), step: 1) | <")
        self.assertEqual([e.pitch for e in r.events], [60, 62, 64, 60])                 # or learns from the tune named
        r = self.run_cell(quiet + "note(chain(seed, or: hush), step: 1) | <")
        self.assertEqual([e.pitch for e in r.events], [60, 62, 64, 60])
        self.fails(quiet + "note(chain(seed, or: 3))", "or: needs a tune")
        self.fails("note(chain([0, 2], [[1, 1], [1, 1]], or: 3))", "or: is the tune a chain learns from")

    def test_a_cloud_never_fails_by_chance(self):
        for take in range(40):                          # a leap beyond the range of pitch is left out, whatever is drawn
            r = self.run_cell(f"take({take}) | cloud(density: 8, around: 60, spread: 3, shape: \\cauchy, beats: 8)", length=8)
            self.assertIsNone(r.error, f"take {take}: {r.error}")
            self.assertTrue(r.events and all(0 <= e.pitch <= 127 for e in r.events))
        top = self.run_cell("cloud(density: 8, around: 126, spread: 6, beats: 20)", length=20)
        self.assertIsNone(top.error)
        self.assertTrue(40 < len(top.events) < 130 and max(e.pitch for e in top.events) == 127)
        chord = self.run_cell("cloud(density: 8, around: 126, spread: 9, from: [0, 4, 7], beats: 20)", length=20)
        self.assertIsNone(chord.error)
        self.assertTrue(chord.events and all(e.pitch <= 127 and e.pitch % 12 in (0, 4, 7) for e in chord.events))
        self.fails("note(200)", "outside 0 to 127")                                         # a note you write still says so

    def test_a_clouds_walls_can_move(self):
        r = self.run_cell("cloud(density: 10, around: 60, spread: 30, low: [60, 48], high: [60, 72], beats: 40)", length=40)
        self.assertIsNone(r.error, str(r.error))
        for e in r.events:                              # a wedge opening from one note
            self.assertTrue(abs(e.pitch - 60) <= round(12 * e.beat / 40) + 0.5, (e.beat, e.pitch))
        self.assertEqual({e.pitch for e in r.events if e.beat < 1}, {60})
        late = {e.pitch for e in r.events if e.beat > 36}
        self.assertTrue(min(late) < 52 and max(late) > 68)
        rising = self.pitches("cloud(density: 10, around: 0, spread: 0, low: [50, 60, 50], beats: 30)", length=30)
        self.assertTrue(max(rising) >= 59 and min(rising) >= 50)                            # a floor alone lifts what lies under it
        self.fails("cloud(low: [0, 9], high: [5, 5])", "at or above its low")
        self.fails("cloud(low: [])", "one number, or up to 64")

    def test_a_cloud_follows_a_phrase(self):
        minor = [("setup", "scale(\\minor, root: 48)"), ("track t", "")]
        code = "def chords = steps([[0, 2, 4], [3, 5, 7]], step: 4)\ncloud(density: 8, around: 7, spread: 5, from: chords, beats: 16)"
        r = run(minor + [("cell", code)], Context(length=16))
        self.assertIsNone(r.error, str(r.error))
        first, second = [e.pitch for e in r.events if e.beat % 8 < 4], [e.pitch for e in r.events if e.beat % 8 >= 4]
        self.assertEqual(({p % 12 for p in first}, {p % 12 for p in second}), ({0, 3, 7}, {5, 8, 0}))   # C minor, then F minor; round again
        self.assertTrue(len(set(first)) > 4 and 100 < len(r.events) < 160)                  # in several octaves, at its own density
        gaps = "def chords = steps([[0, 2, 4], _, [3, 5, 7], _], step: 2, hold: 1)\ncloud(density: 8, around: 7, spread: 5, from: chords, beats: 8)"
        r = run(minor + [("cell", gaps)], Context(length=8))
        self.assertEqual({e.pitch % 12 for e in r.events if e.beat < 4}, {0, 3, 7})         # in a silence, the notes last heard
        other = [("setup", "scale(\\major, root: 60)"), ("track t", "")]                   # the tune is in C; the cloud in its own scale
        code = "def tune = steps([C4, E4, G4], step: 1)\nscale(\\minor, root: A2) | cloud(density: 9, around: 7, spread: 4, from: tune, beats: 12)"
        r = run(other + [("cell", code)], Context(length=12))
        self.assertIsNone(r.error, str(r.error))
        self.assertTrue(all(e.pitch % 12 == (0, 4, 7)[int(e.beat) % 3] for e in r.events))  # whichever one note sounds then
        silent = "def none = steps([_, _], step: 2)\ncloud(density: 8, around: 60, spread: 3, from: none, beats: 4)"
        self.assertTrue(len(set(self.pitches(silent))) > 4)                                 # nothing to follow: it goes where it likes
        self.fails("def tune = steps([0, 1], step: 1)\ncloud(from: tune, weights: [1, 1])", "goes with a list of steps")

    def test_a_chain_learns_from_a_tune(self):
        tune = "def tune = steps([60, 62, 64, 62, 60, 62, 64, 67], step: 1/2)\n"
        line = self.pitches(tune + "note(chain(tune), step: 1/4)", length=100)
        pairs = set(zip(line, line[1:]))
        self.assertEqual(pairs, {(60, 62), (62, 64), (64, 62), (62, 60), (64, 67), (67, 60)})   # only what the tune does
        self.assertEqual(line[0], 60)
        after = lambda a, b: sum(1 for p in zip(line, line[1:]) if p == (a, b)) / sum(1 for p in line[:-1] if p == a)
        self.assertTrue(0.52 < after(62, 64) < 0.8 and 0.35 < after(64, 67) < 0.65)          # as often as the tune does it
        self.assertEqual(self.pitches("def tune = steps([60, 62, 64], step: 1)\nnote(chain(tune), step: 1)", length=7), [60, 62, 64, 60, 62, 64, 60])
        self.assertEqual(self.pitches(tune + "note(chain(tune, start: 67), step: 1)", length=2), [67, 60])
        r = run([("setup", "scale(\\minor, root: 48)"), ("cell", "def tune = steps([0, 2, 4], step: 1)\nnote(chain(tune.transpose(12)), step: 1)")],
                Context(length=4))
        self.assertEqual([e.pitch for e in r.events], [60, 63, 67, 60])
        mixed = self.pitches("def tune = steps([60, [62, 65], _, 64], step: 1)\nnote(chain(tune), step: 1)")
        self.assertEqual(mixed, [60, 64, 60, 64])                                           # chords and rests are passed over
        for code, words in (("def tune = steps([0, 1], step: 1)\nnote(chain(tune, [[1]]))", "counts its own weights"),
                            ("note(chain([1, 2]))", "or a tune to learn from")):
            self.fails(code, words)

    def test_a_cloud_on_a_lattice_and_under_a_pace(self):
        r = self.run_cell(". | . | cloud(density: 4, spread: 0, beats: 2)", track="lattice(1, 2)\nscale(\\midi, root: 60)\n")
        self.assertEqual({e.pitch for e in r.events}, {62})                                 # centred on the place it stands
        r = self.run_cell("cloud(density: 6, around: 60, spread: 0, beats: 1) | . | cloud(density: 6, around: 72, spread: 0, beats: 1)",
                          track="pace(1)\n")
        self.assertTrue(all((e.pitch == 60) == (int(e.beat) in (0, 3)) for e in r.events) and {e.pitch for e in r.events} == {60, 72})

    def test_a_cloud_says_what_is_wrong(self):
        for code, words in (("cloud(density: 65)", "from 0 to 64"), ("cloud(density: [])", "one number, or up to 64"),
                            ("cloud(spread: -1)", "spread is zero or more"), ("cloud(shape: \\square)", "\\gauss, \\uniform or \\cauchy"),
                            ("cloud(low: 5, high: 2)", "at or above its low"), ("cloud(beats: 0)", "longer than zero"),
                            ("cloud(around: \\up)", "needs a number"), ("cloud(wobble: 2)", "no control 'wobble'")):
            self.fails(code, words.replace("\\\\", "\\"), params={"amp"})

    def test_a_walk_with_a_spread(self):
        line = self.pitches("note(walk(min: 50, max: 70, spread: 3, start: 60), step: 1/4)", length=100)
        moves = [abs(b - a) for a, b in zip(line, line[1:])]
        self.assertEqual(line[0], 60)
        self.assertTrue(all(50 <= p <= 70 for p in line))
        self.assertTrue(0 in moves and max(moves) >= 6 and sum(m <= 3 for m in moves) / len(moves) > 0.6)   # mostly short, some long
        self.assertTrue(min(line) <= 52 and max(line) >= 68)                                # it reaches the walls and comes back
        plain = self.pitches("note(walk(min: 60, max: 63), step: 1/4)", length=16)
        self.assertTrue(all(abs(b - a) == 1 for a, b in zip(plain, plain[1:])) and plain[0] == 60)
        self.assertEqual(set(self.pitches("note(walk(min: 60, max: 61, spread: 50), step: 1/4)", length=20)), {60, 61})
        self.fails("note(walk(spread: 2, step: 2))", "not both")
        self.fails("note(walk(spread: -2))", "spread of zero or more")

    def test_sieves(self):
        r = run([("cell", "scale(sieve([3, 0], [4, 1]), root: C3) | note(seq(beat, 0, 1, 2, 3, 4, 5, 6, 7, -1), step: 1)")], Context(length=9))
        self.assertEqual([e.pitch for e in r.events], [48, 49, 51, 53, 54, 57, 60, 61, 45])          # repeats at the octave
        r = run([("cell", "scale(sieve(5, [7, 2]), root: C2) | note(seq(beat, 0, 1, 2, 10, 11, 12, -1), step: 1)")], Context(length=7))
        self.assertEqual([e.pitch for e in r.events], [36, 38, 41, 66, 71, 73, 31])                  # repeats every 35 semitones
        r = run([("cell", "scale([0, 3, 7, 10], period: 14, root: C3) | note(seq(beat, 0, 3, 4, 8), step: 1)")], Context(length=4))
        self.assertEqual([e.pitch for e in r.events], [48, 58, 62, 76])
        r = run([("cell", "scale(sieve([3, 0], [4, 1]), root: C3) | chord(0, step: 4)")], Context(length=4))
        self.assertEqual([e.pitch for e in r.events], [48, 51, 54])
        r = run([("cell", "scale(sieve(1), root: 60) | note(7, step: 4)")], Context(length=4))     # every semitone
        self.assertEqual([e.pitch for e in r.events], [67])
        for code, words in (("scale(sieve([13, 0], [11, 0]))", "repeats every 143"), ("scale(sieve([3, 0, 1]))", "[every, from]"),
                            ("scale(sieve(0))", "from 1 to 48"), ("scale(\\minor, period: 14)", "written as a list"),
                            ("scale([0, 2], period: 200)", "1 to 96")):
            r = run([("cell", code + " | note(0)")], Context(length=4))
            self.assertIn(words, str(r.error), code)


class CloudsExample(unittest.TestCase):
    def test_it_plays_in_its_key_and_thickens(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "16-clouds.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([q.section.name for q in score.parts], ["Mist", "Mist", "Storm", "Storm", "Mist"])
        rain, counts = p.tracks[1], []
        for q in score.parts:
            for t in p.tracks:
                r = score.result(t, q.section, q)
                self.assertIsNone(r.error, f"{t.name}, {q.section.name}: {r.error}")
                self.assertTrue(all(e.pitch is None or e.pitch % 12 in (2, 5, 7, 9, 0) for e in r.events), t.name)   # D F G A C
            counts.append(len(score.result(rain, q.section, q).events))
        self.assertTrue(counts[0] < counts[1] and counts[2] < counts[3] and counts[4] < counts[1], counts)


class HearsayExample(unittest.TestCase):
    """The example where one written tune is passed on by learnt chains."""
    def test_every_line_is_learnt_from_the_tune(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "18-hearsay.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual("".join(q.section.name[0] for q in score.parts), "THRRRRT")
        teller, hearer, rumour, _, bass, kick, hat = p.tracks
        played = {}
        for q in score.parts:
            for t in p.tracks:
                r = score.result(t, q.section, q)
                self.assertIsNone(r.error, f"{t.name}, {q.section.name}: {r.error}")
                self.assertTrue(all(e.pitch is None or e.pitch % 12 in (2, 4, 5, 7, 9, 11, 0) for e in r.events), t.name)  # D dorian
                played[t.name, q.section.name, q.visit] = r.events
        moves = lambda events: {(a.pitch, b.pitch, round((b.beat - a.beat) * 4)) for a, b in zip(events, events[1:])}
        tune = played["teller", "Told", 0]
        self.assertEqual([e.pitch for e in tune[:10]], [69, 65, 67, 69, 74, 72, 69, 65, 67, 62])
        self.assertTrue(moves([e for e in played["hearer", "Heard", 0]]) <= {(a + 12, b + 12, d) for a, b, d in moves(tune)})
        tellings = [played["rumour", "Rumour", v] for v in range(4)]
        self.assertTrue(moves(tellings[0]) <= moves(tune))
        for before, after in zip(tellings, tellings[1:]):               # each telling makes only moves the one before made
            self.assertTrue(moves(after) <= moves(before) | {(before[-1].pitch, before[0].pitch, 2)}, moves(after) - moves(before))
        self.assertEqual(len({tuple((e.beat, e.pitch) for e in one) for one in tellings}), 4)       # and no two are the same
        lengths = lambda events: {round((b.beat - a.beat) * 8) for a, b in zip(events, events[1:])}
        self.assertEqual(lengths(played["kick", "Rumour", 0]), {4, 8})
        self.assertEqual(lengths(played["bass", "Rumour", 0]), {4, 8})                              # the kick's lengths
        self.assertEqual(lengths(played["hat", "Rumour", 0]), {2, 4})                               # and half of them


class BracketsExample(unittest.TestCase):
    """The example of time brackets, dealing and a proportioned form, which is new on every play."""
    def test_whatever_the_performance_it_holds(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "20-brackets.tesserae"))
        self.assertTrue(p.indeterminate)
        lib, heard = instruments.scan(), set()
        for seed in (1, 77, 4242):
            p.seed = seed
            score = Score(p, lib)
            self.assertIsNone(score.form_result.error)
            self.assertEqual("".join(q.section.name[0] for q in score.parts), "OOTCC")       # 2 + 1 + 2 units
            self.assertEqual([float(q.start) for q in score.parts], [0, 20, 40, 60, 80])      # of five bars each
            for q in score.parts:
                for t in p.tracks:
                    r = score.result(t, q.section, q)
                    self.assertIsNone(r.error, f"{t.name}, {q.section.name}: {r.error}")
                    self.assertTrue(all(e.pitch is None or e.pitch % 12 in (5, 7, 9, 0, 2) for e in r.events), t.name)  # F G A C D
            long = score.result(p.tracks[0], p.sections[0], score.parts[0]).events
            self.assertEqual(len(long), 2)
            for at, e in zip((0, 10), long):                                                  # each inside its windows
                self.assertTrue(at <= e.beat <= at + 4 and at + 8 <= e.beat + e.hold <= at + 12 + 1e-9)
            bass = score.result(p.tracks[3], p.sections[0], score.parts[0]).events
            self.assertEqual([(e.beat, e.pitch) for e in bass], [(0, 41), (8, 48), (12, 45)])  # where each group of bars begins
            heard.add(tuple(round(e.beat, 3) for e in long))
        self.assertEqual(len(heard), 3)                                                       # no two performances alike


class OvertonesExample(unittest.TestCase):
    """The example on a scale of harmonics whose form is a formula."""
    def test_one_tune_and_one_series_make_it(self):
        import math
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "21-overtones.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([(q.section.name, float(q.start)) for q in score.parts],
                         [("Still", 0), ("Moving", 16), ("Still", 24), ("Moving", 32), ("Still", 48), ("Moving", 56)])
        partials = {round(12 * math.log2(k / 8), 3) for k in range(8, 16)}
        pans = set()
        for q in score.parts:
            for t in p.tracks:
                r = score.result(t, q.section, q)
                self.assertIsNone(r.error, f"{t.name}, {q.section.name}: {r.error}")
                for e in r.events:                                  # every pitch a partial of one A
                    self.assertIn(round((e.pitch - 33) % 12, 3), partials, t.name)
                    pans.add(round(e.controls.get("pan", 0), 2))
        voice = p.tracks[1]
        firsts = [score.result(voice, q.section, q).events[0].pitch for q in score.parts if q.section.name == "Still"]
        self.assertEqual([round(x, 2) for x in firsts], [57, 60.86, 62.51])        # the tune's own notes, one to a section
        self.assertTrue(len(pans) > 8 and min(pans) < -0.9 and max(pans) > 0.9)     # and the sound moves


class PureExample(unittest.TestCase):
    """The example in just intonation, with a shared line, a gliding lead and drift."""
    def test_tuning_touch_and_uncertainty(self):
        import math
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "22-pure.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([q.section.name for q in score.parts], ["Round", "Round", "Sing", "Round", "Sing"])
        just = {round(12 * math.log2(r) % 12, 3) for r in (1, 9/8, 5/4, 4/3, 3/2, 5/3, 15/8)}
        by = {t.name: t for t in p.tracks}
        for q, root in zip(score.parts, (48, 41, 41, 43, 48)):
            for t in p.tracks:
                r = score.result(t, q.section, q)
                self.assertIsNone(r.error, f"{t.name}, {q.section.name}: {r.error}")
                for e in r.events:                                  # every pitch a ratio of the root the form gave
                    self.assertIn(round((e.pitch - root) % 12, 3), just, t.name)
        first = score.parts[0]
        parts = [[(e.beat, e.pitch) for e in score.result(by[n], first.section, first).events] for n in ("one", "two", "three")]
        self.assertEqual([len(x) for x in parts], [6, 6, 4])
        self.assertEqual(len({beat for x in parts for beat, _ in x}), 16)       # no two of them on the same note
        sing = score.parts[2]
        lead = score.result(by["three"], sing.section, sing).events
        self.assertTrue(all(e.glide for e in lead[1:]) and lead[0].glide is None)
        pans = [e.controls["pan"] for e in score.result(by["one"], sing.section, sing).events]
        self.assertTrue(max(pans) - min(pans) > 0.3 and len(set(pans)) > 8)


class ProcessExample(unittest.TestCase):
    """The example that builds one pattern up, phases it, adds to it and thins it out."""
    def test_one_pattern_changed_by_rules(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "19-process.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([q.section.name for q in score.parts], ["Build"] * 8 + ["Phase", "Add", "Still"])
        by = {t.name: t for t in p.tracks}
        notes = lambda name, q: score.result(by[name], q.section, q).events
        for q in score.parts:
            for t in p.tracks:
                self.assertIsNone(score.result(t, q.section, q).error, f"{t.name}, {q.section.name}")
        built = [{(e.beat, e.pitch) for e in notes("one", q)} for q in score.parts[:8]]
        self.assertEqual([len(x) for x in built], [2 * (k + 1) for k in range(8)])      # a note more each time, twice a section
        self.assertTrue(all(a < b for a, b in zip(built, built[1:])))
        phase = score.parts[8]
        late = [e.beat % 0.5 for e in notes("two", phase)]
        self.assertEqual(late[0], 0)
        self.assertAlmostEqual(max(late), 0.5 - 1 / 12, places=3)                       # it slides, a twelfth of a beat a time
        self.assertEqual([e.pitch for e in notes("two", phase)][-8:], [69, 62, 69, 65, 74, 69, 77, 74])       # and settles half a beat on
        top = {(e.beat, e.pitch - 12) for e in notes("three", phase)}
        self.assertTrue(top <= {(e.beat, e.pitch) for n in ("one", "two") for e in notes(n, phase)})
        grown = [sum(1 for e in notes("one", score.parts[9]) if bar * 4 <= e.beat < bar * 4 + 4) for bar in range(8)]
        self.assertEqual(grown, [16] * 8)
        first_bar = [e.pitch for e in notes("one", score.parts[9]) if e.beat < 4]
        self.assertEqual(len(set(first_bar)), 2)                                        # two notes of the arpeggio, then three…
        self.assertEqual(len({e.pitch for e in notes("one", score.parts[9]) if 12 <= e.beat < 16}), 5)
        still = notes("one", score.parts[10])
        self.assertEqual({e.pitch % 12 for e in still}, {2, 9, 5})                      # the same notes, wherever they fall


class EchoesExample(unittest.TestCase):
    """The example with a drone that breathes and beats, and an echoed sequence that turns into another."""
    def test_long_tones_echoes_and_beats(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "09-echoes.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        by = {t.name: t for t in p.tracks}
        parts = {q.section.name: q for q in score.parts}
        notes = lambda name, section: score.result(by[name], parts[section].section, parts[section]).events
        for q in score.parts:
            for t in p.tracks:
                self.assertIsNone(score.result(t, q.section, q).error, f"{t.name}, {q.section.name}")
        hertz = lambda pitch: 440.0 * 2 ** ((pitch - 69) / 12)
        for section in parts:                                       # one tone a section, beating once in two seconds
            low, above = notes("drone", section)
            self.assertEqual((low.hold, len(low.moves)), (32, 1))
            self.assertAlmostEqual(hertz(above.pitch) - hertz(low.pitch), 0.5, places=6)
        heard = notes("seq", "Pulse")
        dry = [e for e in heard if e.controls["amp"] == 0.15]
        self.assertEqual((len(dry), len(heard)), (64, 248))         # each note three times more, but for the last few
        self.assertEqual(sorted({round(e.controls["amp"] / 0.15, 3) for e in heard}), [0.216, 0.36, 0.6, 1])
        first = lambda name, bar: [e.pitch for e in notes(name, "Turn") if bar * 4 <= e.beat < bar * 4 + 4 and e.controls["amp"] == 0.15]
        self.assertEqual(first("seq", 0), [52, 55, 59, 55, 64, 59, 55, 59])         # the tune
        self.assertEqual(first("seq", 7), [52, 59, 64, 67, 64, 59, 67, 64])         # the other
        self.assertNotIn(first("seq", 3), (first("seq", 0), first("seq", 7)))       # and between
        dorian = {4, 6, 7, 9, 11, 1, 2}
        self.assertTrue({e.pitch % 12 for e in notes("thirds", "Turn")} <= dorian)  # thirds that stay in the key


class FeelExample(unittest.TestCase):
    """The example that plays one bar of drums straight, then swung and laid back, then cut up."""
    def test_feel_rolls_and_cuts(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "05-feel.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([q.section.name for q in score.parts], ["Straight", "Laid", "Chop", "Laid"])
        by = {t.name: t for t in p.tracks}
        beats_of = lambda name, i: [round(e.beat, 3) for e in score.result(by[name], score.parts[i].section, score.parts[i]).events]
        for q in score.parts:
            for t in p.tracks:
                self.assertIsNone(score.result(t, q.section, q).error, f"{t.name}, {q.section.name}")
        self.assertEqual(beats_of("kick", 0)[:3], [0, 1.5, 2.5])
        self.assertEqual(beats_of("snare", 0)[:3], [1, 3, 3.75])
        self.assertEqual(beats_of("snare", 1)[:3], [1.042, 3.042, 3.842])           # late by a 24th, and the last sixteenth swung
        roll = [b for b in beats_of("snare", 1) if 14 <= b < 16]
        gaps = [b - a for a, b in zip(roll, roll[1:])]
        self.assertEqual(len(roll), 7)
        self.assertTrue(all(a > b for a, b in zip(gaps, gaps[1:])))                 # the roll rushes
        hats = beats_of("hat", 1)
        self.assertTrue(all(abs(b - k / 2) <= 0.026 for k, b in enumerate(hats)) and len({round(b % 0.5, 3) for b in hats}) > 10)
        self.assertEqual(beats_of("kick", 2)[:3], [0, 0.5, 1])                      # slice 0 twice, then slice 3
        lead = [e.pitch for e in score.result(by["lead"], score.parts[2].section, score.parts[2]).events]
        self.assertEqual(lead[:8], [62, 65, 69, 69, 69, 69, 65, 69])                # one slice caught and repeated
        self.assertEqual(sorted(lead[8:16]), sorted([62, 65, 69, 74, 72, 69, 65, 69]))


class TapeExample(unittest.TestCase):
    """The example with wavering pitch, a tune through bent time, uneven steps and a section in seven."""
    def test_wow_warp_and_seven(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "08-tape.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([(q.section.name, float(q.start), float(q.beats)) for q in score.parts],
                         [("Reel", 0, 16), ("Bent", 16, 32), ("Seven", 48, 28), ("Bent", 76, 16)])
        by = {t.name: t for t in p.tracks}
        got = lambda name, i: score.result(by[name], score.parts[i].section, score.parts[i])
        for i, q in enumerate(score.parts):
            for t in p.tracks:
                self.assertIsNone(got(t.name, i).error, f"{t.name}, {q.section.name}")
        pad = got("pad", 0).events
        self.assertTrue(all(e.moves and e.moves[0][0] == "bend" and max(map(abs, e.moves[0][1])) <= 0.25 for e in pad))
        self.assertEqual(len({e.moves for e in pad[:3]}), 1)                        # a chord's notes waver as one
        self.assertEqual(got("lead", 0).events[0].moves, (("bend", (-0.5, 0.0, 0.0, 0.0)),))
        shape = got("bass", 0).events[0].moves[0]
        self.assertEqual((shape[0], round(min(shape[1])), round(max(shape[1]))), ("modIndex", 40, 140))
        lead = [round(e.beat, 3) for e in got("lead", 1).events]
        self.assertEqual(lead[8:16], [12, 12.7, 13.4, 14.1, 14.8, 15.1, 15.4, 15.7])   # spread, then crowded
        self.assertEqual([round(e.beat, 3) for e in got("pluck", 1).events][:7], [0, 0.75, 1.5, 2, 2.75, 3.5, 4])
        self.assertEqual([e.beat for e in got("kick", 2).events][:6], [0, 2, 4, 7, 9, 11])     # two, two and three
        self.assertEqual([e.beat for e in got("pad", 2).events][::3], [0, 7, 14, 21])
        self.assertEqual(score.where(48 + 7)[0] - score.where(48)[0], 1)            # a bar of seven on the counter


class StressExample(unittest.TestCase):
    """The example where the notes stay the same and each section's code says where the weight falls."""
    def test_where_the_weight_falls(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "06-stress.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([q.section.name for q in score.parts], ["Even", "Fours", "Threes", "Seven", "Drift", "Fours"])
        by = {t.name: t for t in p.tracks}
        own = {t.name: float(t.code.split("set(amp: ")[1].split(")")[0]) for t in p.tracks}
        def weights(name, i, count):
            r = score.result(by[name], score.parts[i].section, score.parts[i])
            self.assertIsNone(r.error, f"{name}, part {i}")
            return [round(e.controls.get("amp", own[name]) / own[name], 2) for e in r.events][:count]
        for i in range(6):
            self.assertEqual(set(weights("kick", i, 99)), {1})                      # the kick's own code keeps it out
        self.assertEqual(set(weights("bass", 0, 99)), {1})
        self.assertEqual(weights("bass", 1, 8), [1.3, 1.3, 0.4, 0.4, 0.8, 0.8, 0.4, 0.4])
        self.assertEqual(weights("bass", 2, 8), [1.3, 0.4, 0.4, 1.3, 0.4, 0.4, 1.3, 0.4])
        self.assertEqual(weights("hat", 2, 8), [1.3, 1.3, 0.4, 0.4, 0.4, 0.4, 1.3, 1.3])
        self.assertEqual(weights("bass", 3, 16)[::2], [1.3, 0.4, 1.3, 0.4, 1.3, 0.4, 0.4, 1.3])     # seven, then the next bar
        self.assertEqual(weights("hat", 4, 6), [1.3, 0.3, 0.3, 0.3, 0.3, 1.3])
        self.assertEqual(weights("mallet", 4, 9), [1.3, 0.4, 0.4, 0.8, 0.4, 0.4, 0.4, 1.3, 0.4])    # eight notes under seven accents
        pitches = lambda i: [e.pitch for e in score.result(by["mallet"], score.parts[i].section, score.parts[i]).events][:8]
        self.assertEqual(pitches(0), pitches(4))                                    # the notes themselves never change


class ResampleExample(unittest.TestCase):
    """The example where a tape track records the band and then plays only what it caught."""
    def test_the_tape_is_the_instrument(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "11-resample.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([q.section.name for q in score.parts], ["Play", "Back", "Cut", "Slow", "Play", "Cut"])
        for q in score.parts:
            for t in p.tracks:
                self.assertIsNone(score.result(t, q.section, q).error, f"{t.name}, {q.section.name}")
        tape = next(t for t in p.tracks if t.name == "tape")
        heard = [(beat, e) for beat, t, e in score.between(0, score.length) if t is tape]
        self.assertTrue(heard and all(e.sample for _, e in heard))                  # nothing on the tape track is a note
        whole = []                                                                  # when each recording is complete
        for beat, e in heard:
            if e.sample[0] == "record":
                whole.append(beat + e.hold)
            else:
                self.assertTrue(whole and whole[0] <= beat, f"a replay at beat {beat} has nothing to play")
        self.assertEqual(whole, [16, 80])
        of = lambda i: [e for e in score.result(tape, score.parts[i].section, score.parts[i]).events]
        self.assertEqual([(e.beat, e.hold, e.sample[4]) for e in of(1)], [(0, 8, 1.0), (8, 8, -1.0)])
        self.assertEqual([round(e.sample[2] * 8) for e in of(2)[:8]], [0, 1, 0, 3, 6, 6, 2, 7])
        self.assertEqual(len(of(2)), 8 + 2 + 4 + 8 + 16)
        slow = of(3)
        self.assertEqual((slow[0].sample[2:5], slow[0].hold), ((0.0, 0.5, 0.5), 8))
        self.assertEqual([e.sample[4] for e in slow[1:]], ["fit"] * 8)
        self.assertEqual([round(e.controls["amp"], 2) for e in slow[1:]][::7], [1, 0.2])


class RoomsExample(unittest.TestCase):
    """The example with effects on tracks, on a drum bus and on the whole song, for the song, a section and a cell."""
    def test_what_the_sound_passes_through(self):
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "10-rooms.tesserae"))
        score = Score(p, instruments.scan())
        self.assertIsNone(score.form_result.error)
        self.assertEqual([q.section.name for q in score.parts], ["Plain", "Open", "Plain", "Dub", "Wear", "Plain"])
        for q in score.parts:
            for t in p.tracks:
                self.assertIsNone(score.result(t, q.section, q).error, f"{t.name}, {q.section.name}")
        by = {t.name: t for t in p.tracks}
        self.assertEqual({t.name: score.bus_of(t) for t in p.tracks},
                         {"kick": "drums", "snare": "drums", "hat": "drums", "bass": "", "keys": "", "lead": ""})
        names = {t.id: t.name for t in p.tracks}
        uses = {}
        for scope, name, run in score.effect_uses():
            uses.setdefault((names.get(scope[1], scope[1]) if len(scope) > 1 else "all", name), []).append(run)
        whole = lambda key: (len(uses[key]), uses[key][0][0][0], uses[key][0][-1][1])
        for key in (("drums", "compress"), ("all", "reverb"), ("hat", "highpass"), ("keys", "chorus"), ("lead", "delay")):
            self.assertEqual(whole(key), (1, 0, score.length), key)             # one effect, running the whole song
        self.assertEqual([v["mix"] for _, _, v in uses["all", "reverb"][0]], [0.08, 0.08, 0.45, 0.08, 0.08, 0.6])     # the form's wet
        self.assertEqual([(key, whole(key)[1:]) for key in (("all", "lowpass"), ("drums", "ping"), ("bass", "drive"),
                                                           ("drums", "crush"), ("lead", "ring"))],
                         [(("all", "lowpass"), (16, 32)), (("drums", "ping"), (48, 80)), (("bass", "drive"), (48, 80)),
                          (("drums", "crush"), (80, 96)), (("lead", "ring"), (80, 96))])    # a section's, and a cell's
        self.assertEqual(uses["all", "lowpass"][0][0][2]["cutoff"], (250.0, 600.0, 9000.0))
        self.assertEqual([(a, v["feedback"]) for a, _, v in uses["lead", "delay"][0] if 48 <= a < 80], [(48, 0.45), (64, 0.8)])


if __name__ == "__main__":
    unittest.main()
