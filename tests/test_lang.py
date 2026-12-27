"""python3 -m unittest discover tests"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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
        self.assertTrue(all(a.beat != b.beat for a, b in zip(r.events, r.events[1:])))      # free time: no two together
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

    def test_a_cloud_on_a_lattice_and_under_a_pace(self):
        r = self.run_cell(". | . | cloud(density: 4, spread: 0, beats: 2)", track="lattice(1, 2)\nscale(\\midi, root: 60)\n")
        self.assertEqual({e.pitch for e in r.events}, {62})                                 # centred on the place it stands
        r = self.run_cell("cloud(density: 6, around: 60, spread: 0, beats: 1) | . | cloud(density: 6, around: 72, spread: 0, beats: 1)",
                          track="pace(1)\n")
        self.assertTrue(all((e.pitch == 60) == (int(e.beat) in (0, 3)) for e in r.events) and {e.pitch for e in r.events} == {60, 72})

    def test_a_cloud_says_what_is_wrong(self):
        for code, words in (("cloud(density: 65)", "from 0 to 64"), ("cloud(density: [1, 2, 3])", "one number, or two"),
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
        p = Project.load(str(Path(__file__).resolve().parent.parent / "examples" / "clouds.tesserae"))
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


if __name__ == "__main__":
    unittest.main()
