"""The stage in depth: what each note draws, and that it can be drawn."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from tesserae import depth

INK, ROOT = QColor("#ffb02e"), Path(__file__).resolve().parent.parent


class Lines(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.t = depth.Trails()

    def play(self, pitches, row=0, step=0.5, hold=0.5, start=0.0, loud=0.7, stay=False):
        for i, pitch in enumerate(pitches):
            at = start + i * step
            self.t.note(row, 0, at, hold, pitch, loud, INK, stay)
            self.t.move(at, [loud] * (row + 1), INK)
        return self.t.lines[row, 0]

    def test_each_note_goes_on_from_the_last(self):
        line = self.play([60, 62, 64, 62, 60, 67, 60, 59] * 3)
        pieces = list(line.pieces)
        self.assertEqual(len(pieces), depth.FEW + 8)
        for a, b in zip(pieces, pieces[1:]):
            self.assertEqual(a.b, b.a)
            self.assertLessEqual(a.end, b.start)

    def test_a_longer_note_runs_further(self):
        far = []
        for hold in (0.2, 1.0, 2.0, 4.0):
            self.t.clear()
            piece = self.play([60], hold=hold).pieces[-1]
            far.append(abs(piece.b[0] - piece.a[0]) + abs(piece.b[2] - piece.a[2]))
        self.assertEqual(far, [1, 2, 3, 5])

    def test_it_turns_where_the_tune_turns(self):
        line = self.play([60, 61, 62])
        way = line.way
        self.play([61], start=1.5)
        self.assertNotEqual(line.way % 2, way % 2)

    def test_high_notes_do_not_climb(self):
        heights = []
        for pitch in (30, 100):
            self.t.clear()
            heights.append([p.b[1] for p in self.play([pitch] * 4).pieces])
        self.assertEqual(*heights)

    def test_no_line_runs_through_another_and_all_stay_in_sight(self):
        for i in range(600):
            for row in range(6):
                self.t.note(row, 0, i * 0.25, 0.25, 50 + (i * (row + 2)) % 13, 0.6, INK)
            self.t.move(i * 0.25, [0.6] * 6, INK)
        cells = [c for l in self.t.lines.values() for p in l.pieces for c in p.cells]
        self.assertLess(len(cells) - len(set(cells)), len(cells) * 0.02)       # but where one was shut in on every side
        self.assertEqual(set(cells), set(self.t.taken))
        self.assertTrue(all(x * x + z * z <= (depth.REACH + 1) ** 2 for x, z, _ in cells))
        self.assertLess(len({f for *_, f in cells}), depth.FLOORS + 1)

    def test_the_oldest_go_out_and_their_room_is_used_again(self):
        line = self.play([60, 64, 67] * 4000, step=0.25, hold=0.25)
        self.assertEqual(len(line.pieces), depth.MANY)
        self.assertLess(self.t.top, 200)
        self.assertEqual(len(self.t.free) + len(self.t.going) + len(line.pieces), depth.ROOM)

    def test_trails_can_stay(self):
        line = self.play([60, 64, 67] * 2000, step=0.25, hold=0.25, stay=True)
        self.assertEqual(len(line.pieces), depth.STAY)

    def test_a_song_draws_the_same_each_time(self):
        kept = []
        for _ in range(2):
            self.t.clear()
            self.play([60, 64, 67, 72, 67, 64] * 10)
            kept.append(self.t.data.tobytes())
        self.assertEqual(*kept)

    def test_loud_brings_the_camera_nearer_and_a_note_is_as_bright_as_it_is_heard(self):
        line = self.play([60] * 80, loud=0.25)
        far = self.t.camera(1600, 900)[2]
        self.play([60] * 80, start=40.0, loud=1.0)
        self.assertLess(self.t.camera(1600, 900)[2], far - 3)
        self.t.note(0, 0, 80.0, 1.0, 60, 0.3, INK)
        self.t.move(80.1, [0.9], INK)               # heard a moment after it starts
        self.assertAlmostEqual(line.pieces[-1].loud, 0.9)
        self.t.move(81.0, [1.0], INK)               # and not by what comes later
        self.assertAlmostEqual(line.pieces[-1].loud, 0.9)

    def test_a_name_is_there_when_its_track_comes_in_and_goes(self):
        from tesserae.stage import Row
        rows = [Row("flute", "#ffffff")]
        self.play([60] * 4)
        self.assertEqual([n[2] for n in self.t.names(1600, 900, rows, 20)], ["flute"])
        self.play([60] * 40, start=2.0)
        self.assertEqual(self.t.names(1600, 900, rows, 20), [])

    def test_a_dart_points_where_its_line_goes_and_comes_round_at_a_turn(self):
        line = self.play([60, 61, 62])
        self.t.move(1.4, [0.7], INK)
        before = self.t.heading(line)
        self.t.note(0, 0, 1.5, 0.5, 61, 0.7, INK)
        self.t.move(1.5, [0.7], INK)
        self.assertEqual(self.t.heading(line), before)
        self.t.move(1.5 + depth.SWING / 4, [0.7], INK)
        self.assertAlmostEqual(sum(v * v for v in self.t.heading(line)), 1.0)
        self.t.move(1.5 + depth.SWING, [0.7], INK)
        a, b = line.pieces[-1].a, line.pieces[-1].b
        self.assertAlmostEqual(sum(v * (y - x) for v, x, y in zip(self.t.heading(line), a, b)), sum((y - x) ** 2 for x, y in zip(a, b)) ** 0.5)
        self.assertNotEqual(self.t.heading(line), before)

    def test_reduced_motion_holds_the_camera(self):
        was = self.t.angle
        self.t.move(0.0, [0.5], INK, still=True)
        self.t.move(4.0, [0.5], INK, still=True)
        self.assertEqual(self.t.angle, was)

    def test_it_can_be_drawn_without_a_graphics_card(self):
        self.play([60, 64, 67, 72] * 10)
        image = QImage(640, 360, QImage.Format_RGB32)
        p = QPainter(image)
        depth.sketch(p, 640, 360, self.t)
        p.end()
        self.assertGreater(len({image.pixel(x, y) for x in range(0, 640, 4) for y in range(0, 360, 4)}), 30)


class Looks(unittest.TestCase):
    """The two ways of drawing it."""

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_each_is_told_everything_when_it_takes_over(self):
        trails, lights = depth.Trails(), {"depth": "dots", "laser": "beams"}
        for look, drawn, whole in (("depth", "dots", True), ("depth", "dots", False), ("laser", "beams", True), ("laser", "beams", False), ("depth", "dots", True)):
            trails.whole = False
            self.assertEqual(depth.lit(lights, look, trails), drawn)
            self.assertEqual(trails.whole, whole)

    def test_lasers_can_be_drawn_without_a_graphics_card_and_have_their_words(self):
        from types import SimpleNamespace
        from tesserae import laser
        from tesserae.stage import Row
        trails = depth.Trails()
        for i in range(8):
            trails.note(0, 0, i / 2, 0.5, 60 + i % 3, 0.8, INK)
            trails.move(i / 2, [0.8], INK)
        scene = SimpleNamespace(title="tesserae · a song", where="1 . 3   100 bpm", form=(("First", True), ("Second", False)), rows=[Row("flute", "#ffb02e")], tint="#2ee6a6")
        image = QImage(640, 360, QImage.Format_RGB32)
        p = QPainter(image)
        laser.sketch(p, 640, 360, trails)
        bare = image.copy()
        laser.words(p, 640, 360, scene, trails, 12, QColor, QColor("#f4f4f4"), QColor("#9a9a9a"))
        p.end()
        changed = [y for y in range(360) for x in range(0, 640, 2) if image.pixel(x, y) != bare.pixel(x, y)]
        self.assertTrue(min(changed) < 40 and max(changed) > 320 and any(60 < y < 300 for y in changed))      # the top, the foot, and a name between


class Land(unittest.TestCase):
    def test_the_mountains_are_the_same_each_time_and_stand_clear_of_the_trails(self):
        made = depth.land()
        self.assertEqual(made, depth.land())
        corners = [made[i:i + 8] for i in range(0, len(made), 8)]
        self.assertEqual(len(corners), 18 * 3 * sum(many for _, many, *_ in depth.RANGES))
        self.assertGreater(min((c[0] ** 2 + c[2] ** 2) ** 0.5 for c in corners), depth.REACH + 30)      # and of the camera, going round them
        self.assertTrue(all(0 <= c[1] <= max(r[3] for r in depth.RANGES) for c in corners))
        self.assertTrue(all(c[5] >= 0 and abs(c[4] ** 2 + c[5] ** 2 + c[6] ** 2 - 1) < 1e-3 for c in corners))      # each face turned up


class Words(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_they_are_drawn_in_whole_dots_with_no_smoothing(self):
        from types import SimpleNamespace
        scene = SimpleNamespace(title="tesserae · a very long name indeed for a song", where="12 . 3   100 bpm",
                                form=(("First", False), ("Second", True), ("Third", False), ("Fourth", False)))
        for wide in (60, 150, 400):
            for strip in depth.captions(scene, wide, QColor("#ffffff"), QColor("#808080")):
                image = strip.toImage()
                self.assertEqual((image.width(), image.height()), (wide, depth.LINE))
                self.assertLessEqual({image.pixelColor(x, y).alpha() for x in range(wide) for y in range(depth.LINE)}, {0, 255})

    def test_the_dots_are_as_large_whichever_way_up_the_picture_is(self):
        self.assertEqual([depth.dots(*s) for s in ((1920, 1080), (1080, 1920), (1600, 900), (320, 180))], [5, 5, 4, 1])


class Kept(unittest.TestCase):
    """What is kept from one frame to the next, so that a song costs little to play and to show."""

    def setUp(self):
        from tesserae import instruments
        from tesserae.model import Project
        self.p = Project.load(ROOT / "examples" / "01-start.tesserae")
        self.library, self.effects = instruments.for_project(self.p)

    def facts(self, score):
        return [(beat, track.id, repr(event), at) for beat, track, event, at in score.placed(0, score.length)], score.length, score.effect_uses()

    def test_cells_are_worked_out_again_after_any_edit(self):
        from tesserae.score import Score
        p, score = self.p, Score(self.p, self.library, self.effects)
        t, s = p.tracks[0], p.sections[0]
        edits = (lambda: p.set_cell(t, s, "note(0) | note(7)"), lambda: setattr(t, "code", "set(amp: 0.2)\nvoice(\\up, amp: 0.1)"),
                 lambda: setattr(p, "setup", p.setup + "\ntwice = 2"), lambda: setattr(p, "tempo", 77), lambda: setattr(s, "bars", s.bars + 1),
                 lambda: setattr(p, "seed", 9), lambda: setattr(p, "form", ""), lambda: p.tracks.reverse(), lambda: setattr(s, "beats", 3),
                 lambda: p.set_cell(t, s, "note(3, step: choose([1/2, 1/4]))"), lambda: p.set_take(t, s, 2), lambda: setattr(t, "name", "other"))
        for i, edit in enumerate(edits):
            self.facts(score)
            edit()
            self.assertIsNone(Score(p, self.library, self.effects).result(t, s).error, f"edit {i}")
            self.assertEqual(self.facts(score), self.facts(Score(p, self.library, self.effects)), f"edit {i}")

    def test_a_cell_is_looked_up_and_not_worked_out_while_nothing_changes(self):
        from tesserae.score import Score
        score = Score(self.p, self.library, self.effects)
        before, worked, work_out = self.facts(score), [], score.work_out
        score.work_out = lambda *a: (worked.append(a), work_out(*a))[1]
        self.assertEqual(self.facts(score), before)
        self.assertEqual(worked, [])

    def test_short_stretches_hold_the_notes_the_whole_does(self):
        from tesserae.score import Score
        score, step = Score(self.p, self.library, self.effects), 0.037
        whole = [x[:1] + (x[1].id, repr(x[2])) for x in score.placed(0, 16)]
        pieces = [x[:1] + (x[1].id, repr(x[2])) for i in range(round(16 / step) + 1) for x in score.placed(i * step, min(16, (i + 1) * step))]
        self.assertEqual(pieces, whole)
        self.assertGreater(len(whole), 20)


CARD = """
import sys
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
from tesserae import depth
t = depth.Trails()
try:
    room = depth.Darkroom()
except RuntimeError as e:
    print("none", e); sys.exit(0)
t.move(0.0, [0.8], QColor("#2ee6a6"))
bare = room.picture(t, 640, 360)
for i in range(40):
    t.note(0, 0, i / 2, 0.5, 60 + i % 5, 0.8, QColor("#ffb02e")); t.move(i / 2, [0.8], QColor("#2ee6a6"))
drawn = room.picture(t, 640, 360)
amber = lambda image: sum(c.red() > 130 and c.red() > 1.3 * c.green() for c in (image.pixelColor(x, y) for x in range(0, 640, 2) for y in range(0, 360, 2)))
again = room.picture(t, 640, 360)
def white(image, at):                       # dots as light as a dart is, round where a line has got to
    x, y, _ = t.seen(at, t.camera(640, 360), 640)
    return sum(min(c.red(), c.green(), c.blue()) > 130 for c in (image.pixelColor(int(x) + i, int(y) + j) for i in range(-8, 9) for j in range(-8, 9)))
line, place, _ = t.heads()[0]
s, c = __import__("math").sin(t.angle), __import__("math").cos(t.angle)
t.lines["wall"] = depth.Line(9, (0, 0), 0, 1, 3)          # a wall of another track, between the dart and the camera
near = place[0] - 2 * s, place[1] + 0.9, place[2] - 2 * c
t.put(5000, near[0] - 3 * c, near[1], near[2] + 3 * s, 0.0, near[0] + 3 * c, near[1], near[2] - 3 * s, 0.1, 0.1, 0.1, 1.0, 1.0, depth.NEVER, 0, 0, 0)
was, t.top = white(drawn, place), 5001
whole = was > 20 and white(room.picture(t, 640, 360), place) >= was
tall = room.picture(t, 360, 640)
big = depth.dots(640, 360)
crisp = all(drawn.pixel(x, y) == drawn.pixel(x - x % big, y - y % big) for x in range(640) for y in range(0, 360, 5))
shades = {drawn.pixelColor(x, y).green() for x in range(0, 640, big) for y in range(0, 360, big)}
del t.lines["wall"]; t.put(5000, *[0.0] * 16)
beams = room.picture(t, 640, 360, "laser")
steady = beams == room.picture(t, 640, 360, "laser")
smooth = len({beams.pixel(x, y) for x in range(640) for y in range(0, 360, 5)}) > 2000        # and not in few shades, as the other is
back = room.picture(t, 640, 360)
lasers = steady and smooth and amber(beams) > 100 and white(beams, place) > 10 and back == drawn
print("drawn", amber(bare) == 0 and amber(drawn) > 100, drawn == again, tall.width(), tall.height(), big, crisp, shades <= {round(i * 255 / 31) for i in range(32)}, whole, lasers)
"""


@unittest.skipUnless(sys.platform == "darwin", "reached through the Mac's display")
class Card(unittest.TestCase):
    def test_the_graphics_card_draws_it(self):
        env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
        run = subprocess.run([sys.executable, "-c", CARD], capture_output=True, text=True, timeout=60, cwd=ROOT,
                             env={**env, "QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM": "1"})
        if run.stdout.startswith("none"):
            self.skipTest(run.stdout)
        self.assertEqual(run.stdout.split(), ["drawn", "True", "True", "360", "640", "2", "True", "True", "True", "True"], run.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
