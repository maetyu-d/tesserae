"""Tempo from code: the song's, through the form or a section, and a track's own."""
import math
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
from tesserae import audio, instruments  # noqa: E402
from tesserae.model import Project  # noqa: E402
from tesserae.score import Score, TempoMap  # noqa: E402

try:
    audio.scsynth_binary()
    SCSYNTH = True
except audio.AudioError:
    SCSYNTH = False
LIBRARY = instruments.scan()
TICK = "note(72, step: 1, hold: 1/8, amp: 0.3)"


def song(cells=(TICK,), form="", track_code="", section_code="", bars=2, tempo=120):
    p = Project()
    p.tempo, p.setup = tempo, "scale(\\midi)"
    for i, code in enumerate(cells):
        p.add_track("boustroTone").name = f"t{i}"
    for name in "AB":
        s = p.add_section(bars=bars)
        s.name = name
    p.sections[1].code = section_code
    p.tracks[-1].code = track_code
    for t, code in zip(p.tracks, cells):
        for s in p.sections:
            p.set_cell(t, s, code)
    p.form = form
    return p, Score(p, LIBRARY)


def beats(score, track=0):
    t = score.project.tracks[track]
    return [round(float(b), 4) for b, tr, e in score.between(0, score.length) if tr is t]


def onsets(p, score):
    """Seconds at which sound starts in a render."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "out.wav"
        audio.render(p, score, LIBRARY, path)
        with wave.open(str(path)) as w:
            rate, n = w.getframerate(), w.getnframes()
            data = struct.unpack(f"<{n * 2}h", w.readframes(n))[::2]
    found, quiet, step = [], True, rate // 500
    for i in range(0, len(data) - step, step):
        loud = max(abs(x) for x in data[i:i + step]) > 300
        if loud and quiet and (not found or i / rate - found[-1] > 0.1):
            found.append(i / rate)
        quiet = not loud
    return found


class Map(unittest.TestCase):
    def test_steps(self):
        m = TempoMap(120, [(4, 60, 0), (8, 240, 0)])
        self.assertEqual([m.seconds(b) for b in (0, 4, 6, 8, 12)], [0, 2, 4, 6, 7])
        self.assertEqual([m.bpm(b) for b in (0, 4, 7.9, 8)], [120, 60, 60, 240])
        for b in (0, 1.5, 4, 5.25, 8, 20):
            self.assertAlmostEqual(m.beat(m.seconds(b)), b)

    def test_glide(self):
        m = TempoMap(60, [(0, 120, 8)])
        self.assertAlmostEqual(m.bpm(4), 90)
        self.assertAlmostEqual(m.seconds(8), 60 * 8 / 60 * math.log(2))      # the integral of 60 / bpm
        self.assertAlmostEqual(m.seconds(10), m.seconds(8) + 1)
        for b in (0, 3, 7.5, 8, 9):
            self.assertAlmostEqual(m.beat(m.seconds(b)), b)
        m = TempoMap(60, [(0, 120, 8), (4, 60, 0)])                          # a change takes over from a glide
        self.assertEqual((m.bpm(3.999) > 89, m.bpm(4), m.bpm(9)), (True, 60, 60))


class Tempo(unittest.TestCase):
    def test_the_form_sets_the_songs_tempo(self):
        p, score = song(form="A | tempo(60) | A | tempo(120, beats: 8) | A | @")
        m = score.tempo_map
        self.assertEqual([m.bpm(b) for b in (0, 8, 15.9)], [120, 60, 60])
        self.assertAlmostEqual(m.bpm(20), 90)
        self.assertEqual(m.seconds(16), 4 + 8)
        self.assertEqual(beats(score), [float(b) for b in range(24)])        # beats are untouched; only the clock moves

    def test_a_section_sets_the_songs_tempo(self):
        p, score = song(section_code="tempo(60)")
        self.assertEqual([score.tempo_map.bpm(b) for b in (0, 7.9, 8, 15)], [120, 120, 60, 60])
        p, score = song(section_code="tempo(60, beats: 8)", form="B | A | @")
        self.assertAlmostEqual(score.tempo_map.bpm(4), 90)
        self.assertEqual(score.tempo_map.bpm(12), 60)                         # it stays until the next change

    def test_a_tracks_own_tempo(self):
        p, score = song(cells=(TICK, TICK), track_code="tempo(180)")
        self.assertEqual(beats(score, 0)[:4], [0, 1, 2, 3])
        self.assertEqual(beats(score, 1)[:7], [0, 0.6667, 1.3333, 2, 2.6667, 3.3333, 4])   # three in the time of two
        self.assertEqual(len(beats(score, 1)), 24)
        p, score = song(cells=(TICK, "tempo(tempo / 2) | note(60, step: 1)"))
        self.assertEqual(beats(score, 1)[:3], [0, 2, 4])
        p, score = song(cells=(TICK, "tempo(90) | gain(-6, beats: 3) | note(60, step: 3, hold: 3)"))
        r = score.result(p.tracks[1], p.sections[0])
        self.assertEqual((r.gains[0], float(r.events[0].hold), r.trace[0][:2]), ((0.0, -6.0, 4.0), 4.0, (0.0, 4.0)))

    def test_a_tracks_tempo_follows_the_song(self):
        p, score = song(cells=(TICK, TICK), track_code="tempo(tempo * 2)", form="A | tempo(60) | A | @")
        self.assertEqual(beats(score, 1)[:3] + beats(score, 1)[16:19], [0, 0.5, 1, 8, 8.5, 9])

    def test_where_tempo_cannot_go(self):
        for cell, words in (("note(60, step: 1) | tempo(90)", "before the first note"), ("tempo(90, beats: 4)", "cannot glide"),
                            ("tempo(5)", "from 10 to 1000")):
            p, score = song(cells=(cell,))
            self.assertIn(words, str(score.result(p.tracks[0], p.sections[0]).error))
        p, score = song()
        p.setup = "tempo(90)"
        self.assertIn("toolbar", str(score.result(p.tracks[0], p.sections[0]).error))

    @unittest.skipUnless(SCSYNTH, "scsynth is not installed")
    def test_rendered_timing(self):
        p, score = song(cells=(TICK,), form="A(bars: 1) | tempo(60) | A(bars: 1) | @")
        got = onsets(p, score)
        self.assertEqual(len(got), 8)
        for a, b in zip(got, [0, 0.5, 1, 1.5, 2, 3, 4, 5]):
            self.assertAlmostEqual(a - got[0], b, delta=0.02)
        p, score = song(cells=("tempo(180) | " + TICK,), form="A(bars: 1) | @")
        got = onsets(p, score)
        self.assertEqual(len(got), 6)
        self.assertAlmostEqual(got[-1] - got[0], 5 / 3, delta=0.02)


if __name__ == "__main__":
    unittest.main()
