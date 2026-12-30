"""Videos of the stage: that each picture is of its own moment, that sound and picture keep together, and that nothing is left behind."""
import array
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tesserae import audio, exporting, film, stage, ui  # noqa: E402
from tests.test_export import LIBRARY, SCSYNTH, song  # noqa: E402

LATE = "rest(2) | note(0, hold: 1/2) | rest(3/2)"        # at 120 to the minute, it sounds one second in
TOOLS = shutil.which("ffmpeg") and shutil.which("ffprobe")


class Kept:
    """In place of an encoder: it keeps the pictures, small."""

    def __init__(self, path, w, h, fps, sound, rate):
        self.size, self.pictures, self.closed = (w, h), [], False
        Kept.last = self

    def add(self, data, line):
        self.pictures.append(QImage(data, *self.size, line, QImage.Format_RGB32).scaled(320, 180))

    def close(self):
        self.closed = True

    def give_up(self):
        pass


def light(picture):
    data = picture.convertToFormat(QImage.Format_Grayscale8)
    return sum(bytes(data.constBits())) / (picture.width() * picture.height())


class Drawing(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)

    def draw(self, p, seconds=2.5, **more):
        job = dict(project=p.to_json(), seed=p.seed, name="Tune", span=[0.0, 4.0], body=2.0, seconds=seconds, sound="", traces=str(self.dir),
                   look={}, size="1080", fps=30, out="")
        moments, was = [], stage.Stage.frame

        def frame(view):
            moments.append((view.main.now, view.main.stage_scene()))
            was(view)
        with mock.patch.object(film, "writer", Kept), mock.patch.object(stage.Stage, "frame", frame):
            film.draw({**job, **more})
        self.assertTrue(Kept.last.closed)
        return Kept.last.pictures, moments

    def test_each_picture_is_of_its_own_moment(self):
        p = song([("a", "", [LATE])])
        pictures, moments = self.draw(p)
        self.assertEqual(len(pictures), 75)                     # two and a half seconds, thirty a second
        self.assertEqual(len(moments), 60)                      # of which two are the song
        for n, (beat, _) in enumerate(moments):
            self.assertAlmostEqual(beat, (n + 0.5) / 30 * 2, places=6)
        lit = [any(start != end and "note" in panel.code[start:end] for panel in scene.panels for start, end, _ in panel.lit) for _, scene in moments]
        self.assertEqual(lit.index(True), 30)                   # the note is lit from the first picture after it begins
        self.assertEqual(moments[0][1].title, "tesserae · Tune · " + p.sections[0].name)
        shades = [light(x) for x in pictures[59:]]              # and then it goes dark as the sound rings on
        self.assertEqual(shades, sorted(shades, reverse=True))
        self.assertGreater(shades[0], 3)
        self.assertLess(shades[-1], shades[0] * 0.1)

    def test_a_section_part_way_and_one_with_no_ending(self):
        p = song([("a", "", ["note(0, step: 1)", LATE])], ("", ""))
        pictures, moments = self.draw(p, seconds=2.0, span=[4.0, 8.0])
        self.assertEqual((len(pictures), len(moments)), (60, 60))
        self.assertAlmostEqual(moments[0][0], 4 + 1 / 30, places=6)
        self.assertEqual({scene.part for _, scene in moments}, {1})
        self.assertGreater(light(pictures[-1]), 3)              # nothing rings on, so it does not go dark

    def test_blocks_are_as_high_as_their_track_is_loud(self):
        p = song([("a", "", [LATE]), ("b", "", [LATE])])
        for track, amp in zip(p.tracks, (0.5, 0.05)):
            values = array.array("f", [amp] * round((audio.preroll(48000) + 3) * 750))
            data = values.tobytes()
            (self.dir / f"{track.id}.wav").write_bytes(b"RIFF" + bytes(4) + b"WAVEdata" + len(data).to_bytes(4, "little") + data)
        _, moments = self.draw(p)
        loud, soft = (row.level for row in moments[35][1].rows)
        self.assertAlmostEqual(loud, ui.meter_place(20 * math.log10(0.5)), delta=0.03)
        self.assertAlmostEqual(soft, ui.meter_place(20 * math.log10(0.05)), delta=0.03)

    def test_every_size_and_choice_can_be_drawn(self):
        p = song([("a", "", [LATE])])
        for size in film.SIZES:
            for shows, _ in ui.STAGE_SHOWS:
                pictures, _ = self.draw(p, seconds=0.2, body=0.2, size=size, look={"shows": shows, "colours": "mono", "trails": "stay", "text": "small"})
                self.assertEqual((len(pictures), Kept.last.size), (6, film.SIZES[size]))


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Films(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dir = Path(self.folder.name)

    def job(self, *cells):
        return exporting.Export(song([("a", "", list(cells))], [""] * len(cells)), None, LIBRARY)

    def left(self):
        return sorted(x.name for x in self.dir.iterdir())

    def test_how_loud_a_track_is_all_along(self):
        job = audio.prepare(*(lambda x: (x.project, x.score, x.library))(self.job(LATE)), traces=self.dir)
        audio.write(job, self.dir / "s.wav")
        track, = [x for x in self.dir.iterdir() if x.name != "s.wav"]
        got = audio.trace(track)
        self.assertGreaterEqual(len(got), 750 * job.seconds - 2)
        self.assertLess(max(got[:745]), 1e-4)                   # silent to within a hundredth of a second of its note
        self.assertGreater(max(got[750:800]), 0.01)

    def together(self, **env):
        """Write a film of a note a second in, and measure when it is heard and when it is seen."""
        out = self.dir / "a.mp4"
        parts = []
        with mock.patch.dict(os.environ, env):
            done = self.job(LATE).write(exporting.Options(form="mp4", shows="code", fps=60, ending="tail", tail=0.5, parts="tracks"), out, progress=parts.append)
        self.assertEqual(self.left(), ["a.mp4"])
        self.assertEqual((done.files, done.seconds), ([out], 2.5))
        self.assertEqual(parts, sorted(parts))
        self.assertGreater(sum(0.2 < x < 0.95 for x in parts), 5)      # it says how far it has got while it draws
        self.assertIn(b"ftyp", out.read_bytes()[:16])
        if not TOOLS:
            return
        said = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", str(out)], capture_output=True).stdout)
        sight, sound = said["streams"]
        self.assertEqual((sight["codec_name"], sight["width"], sight["height"], sight["r_frame_rate"], sight["nb_read_frames"], sight["pix_fmt"]),
                         ("h264", 1920, 1080, "60/1", "150", "yuv420p"))
        self.assertEqual((sound["codec_name"], sound["sample_rate"], sound["channels"]), ("aac", "48000", 2))
        for each in (sight, sound):
            self.assertAlmostEqual(float(each["start_time"]), 0, places=3)
            self.assertAlmostEqual(float(each["duration"]), 2.5, delta=0.03)
        run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), *a, "-"], capture_output=True).stdout
        raw = run("-vf", "scale=64:36", "-pix_fmt", "gray", "-f", "rawvideo")
        shades = [sum(raw[i:i + 64 * 36]) for i in range(0, len(raw), 64 * 36)]
        jumps = [abs(b - a) for a, b in zip(shades[40:80], shades[41:80])]
        self.assertEqual(41 + jumps.index(max(jumps)), 60)      # seen from the sixtieth picture, a second in
        heard = array.array("f")
        heard.frombytes(run("-ac", "1", "-f", "f32le"))
        first = next(i for i, x in enumerate(heard) if abs(x) > 0.003)
        self.assertAlmostEqual(first / 48000, 1.0, delta=0.012)         # and heard then

    def test_sound_and_picture_keep_together(self):
        self.together()

    @unittest.skipUnless(TOOLS, "ffmpeg is not installed")
    def test_the_same_where_ffmpeg_writes_it(self):
        self.together(TESSERAE_FFMPEG="1")

    def test_a_film_for_each_section(self):
        done = self.job(LATE, "note(0)").write(exporting.Options(form="mp4", what="sections", fps=30, ending="cut", shows="lines"), self.dir, "Tune")
        self.assertEqual([p.name for p in done.files], self.left())
        self.assertEqual(len(done.files), 2)
        self.assertTrue(all(n.startswith("Tune 0") and n.endswith(".mp4") for n in self.left()))

    def test_stopping_and_failing_leave_nothing(self):
        out, stop = self.dir / "a.mp4", threading.Event()
        out.write_bytes(b"an earlier one")
        with self.assertRaises(audio.Stopped):
            self.job(LATE).write(exporting.Options(form="mp4"), out, progress=lambda x: x > 0.2 and stop.set(), stop=stop)
        self.assertEqual((self.left(), out.read_bytes()), (["a.mp4"], b"an earlier one"))
        with mock.patch.dict(os.environ, {"TESSERAE_FFMPEG": "1", "PATH": "/nowhere"}), mock.patch.object(audio, "scsynth_binary", lambda: SCSYNTH):
            with self.assertRaisesRegex(audio.AudioError, "needs ffmpeg"):
                self.job(LATE).write(exporting.Options(form="mp4"), out)
        self.assertEqual((self.left(), out.read_bytes()), (["a.mp4"], b"an earlier one"))


class Choosing(unittest.TestCase):
    def test_options(self):
        o = exporting.Options(form="mp4", parts="tracks", depth="float", rate=96000, level="loud").sound()
        self.assertEqual((o.parts, o.depth, o.rate, o.level), ("mix", "24", 48000, "loud"))
        self.assertEqual(exporting.Options.from_dict(json.loads(json.dumps(o.to_dict()))), o)
        odd = exporting.Options.from_dict({"form": "mp4", "size": "vast", "fps": 7, "shows": 3})
        self.assertEqual((odd.form, odd.size, odd.fps, odd.shows), ("mp4", "1080", 60, "both"))

    def test_the_export_window(self):
        app = QApplication.instance() or QApplication([])
        w = ui.Main(None, sound=False)
        self.addCleanup(w.deleteLater)
        work = exporting.Export(song([("a", "", [LATE])]), None, LIBRARY)
        d = ui.Exporting(w, work, exporting.Options(parts="tracks", depth="float", level="open"), {})
        d.show()
        app.processEvents()
        self.assertEqual([x.isVisible() for x in (d.shows, d.size, d.fps, d.parts, d.depth, d.rate)], [False] * 3 + [True] * 3)
        d.put(d.form, "mp4")
        app.processEvents()
        self.assertEqual([x.isVisible() for x in (d.shows, d.size, d.fps, d.parts, d.depth, d.rate)], [True] * 3 + [False] * 3)
        self.assertEqual([d.shows.itemData(i) for i in range(d.shows.count())], list(stage.SHOWS))
        self.assertIn("1 file, video, 1920 × 1080 at 60 pictures a second", d.summary.text())
        d.put(d.level, "heard")
        self.assertEqual(d.preset.currentText(), "Video")
        d.put(d.size, "tall")
        d.put(d.shows, "lines")
        self.assertEqual((d.options().size, d.options().shows, d.preset.currentText()), ("tall", "lines", d.CUSTOM))
        d.put(d.form, "wav")                                    # and back: what was chosen for sound is as it was
        app.processEvents()
        self.assertEqual((d.options().parts, d.options().depth, d.parts.isVisible()), ("tracks", "float", True))
        d.close()


if __name__ == "__main__":
    unittest.main()
