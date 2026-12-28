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


class Sampling(unittest.TestCase):
    """The song records its own sound and plays it back."""
    def messages(self, mix, event, when=0.0, seconds=1.0):
        from tesserae.model import Project
        self.track = getattr(self, "track", None) or Project.blank().tracks[0]
        ahead, start = mix.sample(self.track, event, 0.8, when, seconds)
        return [audio.decode(m) for m in ahead], [audio.decode(m) for m in start]

    def test_the_messages(self):
        from tesserae import lang
        mix = audio.Mix()
        replay = lambda *rest, **controls: lang.Event(0.0, 2.0, None, controls, sample=("replay", "loop", *rest))
        self.assertEqual(self.messages(mix, replay(0.0, 1.0, 1.0, False)), ([], []))        # nothing recorded yet
        self.assertEqual(mix.missed, {"loop"})
        ahead, start = self.messages(mix, lang.Event(0.0, 2.0, None, {}, sample=("record", "loop")), when=10.0, seconds=1.5)
        self.assertEqual(ahead, [("/b_alloc", [0, 72000, 2])])
        self.assertEqual((start[0][0], start[0][1][0], start[0][1][2:4], start[0][1][4:]),
                         ("/s_new", audio.RECORD, [1, audio.TAPE], ["buf", 0, "in", 0]))
        self.assertEqual(self.messages(mix, replay(0.0, 1.0, 1.0, False), when=11.0), ([], []))     # still recording
        said = lambda e, **kw: dict(zip(*[iter(self.messages(mix, e, **kw)[1][-1][1][4:])] * 2))
        plain = said(replay(0.0, 1.0, 1.0, False), when=11.5, seconds=4.0)
        self.assertEqual((plain["buf"], plain["rate"], plain["dur"], plain["amp"], plain["out"]), (0, 1.0, 1.5, 1.0, audio.FIRST_BUS))
        self.assertEqual(said(replay(0.0, 1.0, 1.0, False), when=12, seconds=0.5)["dur"], 0.5)      # cut off, as a note is
        half = said(replay(0.5, 1.0, -2.0, False, amp=0.5, pan=-1.0), when=12, seconds=4.0)
        self.assertEqual((half["from"], half["to"], half["rate"], half["dur"], half["amp"], half["pan"]), (0.5, 1.0, -2.0, 0.375, 0.5, -1.0))
        self.assertEqual(said(replay(0.0, 0.5, "fit", True), when=12, seconds=3.0)["rate"], -0.25)  # 0.75 s of sound over 3
        self.messages(mix, lang.Event(0.0, 2.0, None, {}, sample=("record", "loop")), when=20.0, seconds=1.0)
        self.assertEqual(said(replay(0.0, 1.0, 1.0, False), when=20.5)["buf"], 0)           # the old one, until the new is whole
        self.assertEqual(said(replay(0.0, 1.0, 1.0, False), when=21.0)["buf"], 1)

    def test_a_rendered_replay_is_the_sound_that_was_recorded(self):
        import math, struct, tempfile, wave
        from tesserae import instruments
        from tesserae.model import Project
        from tesserae.score import Score
        p = Project.blank()
        for t in list(p.tracks):
            p.remove_track(t)
        p.tempo = 120
        tone, tape = p.add_track("boustroTone", "tone"), p.add_track("boustroTone", "tape")
        tape.gain = 0.5
        p.sections[0].bars = 2
        p.set_cell(tone, p.sections[0], "scale(\\midi) | set(amp: 0.2) | note(57, step: 1) | note(64, step: 1) | rest(6)")
        p.set_cell(tape, p.sections[0], "record(\\x, beats: 2) | rest(4) | replay(\\x, step: 2) | replay(\\x, step: 1, slice: 1, slices: 2) | rest(1)")
        library = instruments.scan()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                audio.render(p, Score(p, library), library, Path(tmp) / "x.wav")
            except audio.AudioError as e:
                self.skipTest(str(e))
            w = wave.open(str(Path(tmp) / "x.wav"))
            rate, data = w.getframerate(), w.readframes(w.getnframes())
        left = struct.unpack(f"<{len(data) // 2}h", data)[::2]
        rms = lambda at, length=0.4: math.sqrt(sum(v * v for v in left[int((at + 0.06) * rate):int((at + 0.06 + length) * rate)]) / (length * rate))
        self.assertEqual(audio.render.missed, [])
        self.assertAlmostEqual(rms(2.0) / rms(0.0), 0.5, places=2)      # the first note again, at the tape track's level
        self.assertAlmostEqual(rms(2.5) / rms(0.5), 0.5, places=2)
        self.assertAlmostEqual(rms(3.0) / rms(0.5), 0.5, places=2)      # the second half of it alone
        self.assertLess(rms(1.2), 2)                                    # and silence between


if __name__ == "__main__":
    unittest.main()
