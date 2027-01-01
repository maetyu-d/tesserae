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
light = lambda image: sum(image.pixelColor(x, y).red() for x in range(0, 640, 3) for y in range(0, 360, 3))
again = room.picture(t, 640, 360)
tall = room.picture(t, 360, 640)
print("drawn", light(drawn) > 1.5 * light(bare), drawn == again, tall.width(), tall.height())
"""


@unittest.skipUnless(sys.platform == "darwin", "reached through the Mac's display")
class Card(unittest.TestCase):
    def test_the_graphics_card_draws_it(self):
        env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
        run = subprocess.run([sys.executable, "-c", CARD], capture_output=True, text=True, timeout=60, cwd=ROOT,
                             env={**env, "QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM": "1"})
        if run.stdout.startswith("none"):
            self.skipTest(run.stdout)
        self.assertEqual(run.stdout.split(), ["drawn", "True", "True", "360", "640"], run.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
