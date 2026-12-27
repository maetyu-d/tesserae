"""Renders short projects with scsynth and measures what comes out."""
import math
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tesserae import audio, instruments  # noqa: E402
from tesserae.model import Project  # noqa: E402
from tesserae.score import Score  # noqa: E402

try:
    audio.scsynth_binary()
    SCSYNTH = True
except audio.AudioError:
    SCSYNTH = False
LIBRARY = instruments.scan()
TONE = "note(C4, step: 16, amp: 0.2)"


def project(cells, bars=4, section_code=""):
    """One tone track at 120 bpm; a cell per section."""
    p = Project()
    p.tempo = 120
    track = p.add_track("boustroTone")
    for code in cells:
        s = p.add_section(bars=bars)
        s.code = section_code
        p.set_cell(track, s, code)
    return p


def loudness(p, seconds):
    """RMS in a 0.3 s window centred on each time."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "out.wav"
        audio.render(p, Score(p, LIBRARY), LIBRARY, path)
        with wave.open(str(path)) as w:
            rate = w.getframerate()
            data = struct.unpack(f"<{w.getnframes() * 2}h", w.readframes(w.getnframes()))
    out = []
    for t in seconds:
        part = data[int((t - 0.15) * rate) * 2:int((t + 0.15) * rate) * 2]
        out.append(math.sqrt(sum(x * x for x in part) / len(part)))
    return out


def db(a, b):
    return 20 * math.log10(max(a, 1e-9) / b)


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Gain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full = loudness(project([TONE]), [2])[0]

    def test_score_curve(self):
        p = project(["gain(-20) | gain(-60, beats: 8) | " + TONE, TONE, "gain(0, beats: 4) | " + TONE])
        score = Score(p, LIBRARY)
        segments = score.trims(p.tracks[0])
        self.assertEqual(segments, [(0.0, 0.0, 0.0, -20.0), (0.0, 8.0, -20.0, -60.0), (32.0, 36.0, -60.0, 0.0)])
        self.assertAlmostEqual(score.trim_at(segments, 4), -40)
        self.assertEqual(score.trim_state(p.tracks[0], 20), (-60.0, -60.0, 0.0))    # held through the middle section
        self.assertEqual(score.trim_state(p.tracks[0], 33), (-45.0, 0.0, 3.0))

    def test_step(self):
        got = loudness(project(["gain(-20) | " + TONE]), [2])[0]
        self.assertAlmostEqual(db(got, self.full), -20, delta=0.5)

    def test_fade_is_linear_in_decibels_and_holds(self):
        at = loudness(project(["gain(-40, beats: 8) | " + TONE]), [1, 3, 6])     # beats 2, 6 and 12
        for got, want in zip(at, (-10, -30, -40)):
            self.assertAlmostEqual(db(got, self.full), want, delta=1.5)

    def test_gain_carries_into_the_next_section(self):
        p = project(["gain(-20) | note(C4, step: 8, amp: 0.2)", "note(C4, step: 8, amp: 0.2)"], bars=2)
        self.assertAlmostEqual(db(loudness(p, [6])[0], self.full), -20, delta=0.5)

    def test_section_code_fades_the_track(self):
        p = project([TONE], section_code="gain(-30)")
        self.assertAlmostEqual(db(loudness(p, [2])[0], self.full), -30, delta=0.5)


if __name__ == "__main__":
    unittest.main()
