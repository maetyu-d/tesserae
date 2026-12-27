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


if __name__ == "__main__":
    unittest.main()
