"""Sound files brought in from outside: read whatever their kind, named for their files, and played by replay( )."""

import array
import atexit
import math
import random
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
import wave
from pathlib import Path

from tests.test_frozen import LIBRARY, SCSYNTH, scored, song
from tesserae import audio, frozen, soundfiles
from tesserae.importing import ImportProblem
from tesserae.model import Project

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None
CONVERTS = bool(shutil.which("afconvert") or shutil.which("ffmpeg"))


def folder():
    """Somewhere for files, gone once the tests are over: sounds are large."""
    path = tempfile.mkdtemp(prefix="tesserae-test-")
    atexit.register(shutil.rmtree, path, True)
    return Path(path)


def tone(path, seconds=1.0, hertz=440.0, rate=48000, channels=2, level=0.5):
    """A WAV of 16-bit numbers holding a sine."""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(32767 * level * math.sin(2 * math.pi * hertz * i / rate))) * channels
                               for i in range(int(seconds * rate))))
    return Path(path)


def pitch_of(samples, rate=48000):
    """The frequency of a plain tone, from how often its left side rises through nothing."""
    left = samples[0::2]
    ups = [i for i in range(1, len(left)) if left[i - 1] < 0 <= left[i]]
    return (len(ups) - 1) * rate / (ups[-1] - ups[0])


class Names(unittest.TestCase):
    def test_names_from_files(self):
        for file, name in (("01 Kick (hard).wav", "kickHard"), ("KICK.WAV", "kick"), ("Bär töne.aif", "barTone"), ("808kick.wav", "s808kick"),
                           ("12.wav", "s12"), ("!!!.wav", "sound"), ("it's.wav", "its"), ("rain_and-wind.flac", "rainAndWind")):
            self.assertEqual(soundfiles.name_for(file), name)
            self.assertTrue(frozen.SAID.match(name))
        self.assertEqual(soundfiles.name_for("kick.wav", {"kick", "kick2"}), "kick3")
        self.assertEqual(soundfiles.name_for("take 2.wav", {"take2"}), "take2_2")
        self.assertLessEqual(len(soundfiles.name_for("x" * 300 + ".wav")), 32)

    def test_looking_in_folders(self):
        top = folder()
        (top / "more").mkdir()
        (top / ".hidden").mkdir()
        for name in ("b.wav", "a.MP3", "notes.txt", "._a.wav", "more/c.flac", ".hidden/d.wav"):
            (top / name).write_bytes(b"")
        self.assertEqual([p.name for p in soundfiles.find([top])[0]], ["a.MP3", "b.wav", "c.flac"])
        self.assertEqual([p.name for p in soundfiles.find([top / "b.wav", top / "notes.txt"])[0]], ["b.wav"])
        most, soundfiles.MOST = soundfiles.MOST, 2
        try:
            self.assertEqual(soundfiles.find([top])[1], 1)          # what is left out is counted, to be said
        finally:
            soundfiles.MOST = most


@unittest.skipUnless(CONVERTS, "nothing here converts sound files")
class Files(unittest.TestCase):
    def setUp(self):
        self.tmp, self.out = folder(), folder()

    def kept(self, path):
        kept = soundfiles.bring(path, self.out)
        self.assertTrue(frozen.sound_formed("x", kept))
        return kept, frozen.read(self.out / kept["file"])

    def test_kinds_rates_and_channels(self):
        plain = tone(self.tmp / "plain.wav")
        files = [plain, tone(self.tmp / "-mono 44.wav", rate=44100, channels=1), tone(self.tmp / "low.wav", rate=8000, channels=1)]
        if shutil.which("afconvert"):
            for name, how in (("x.m4a", ("mp4f", "aac")), ("x.flac", ("flac", "flac")), ("x.aif", ("AIFF", "BEI24"))):
                subprocess.run(["afconvert", "-f", how[0], "-d", how[1], str(plain), str(self.tmp / name)], check=True, capture_output=True)
                files.append(self.tmp / name)
        for path in files:
            kept, (rate, samples) = self.kept(path)
            self.assertEqual(rate, 48000, path.name)
            self.assertAlmostEqual(kept["seconds"], 1.0, delta=0.06, msg=path.name)
            self.assertEqual(kept["from"], path.name)
            self.assertAlmostEqual(pitch_of(samples), 440, delta=2, msg=path.name)
            for side in (samples[0::2], samples[1::2]):             # one channel is heard on both sides, no quieter
                self.assertAlmostEqual(max(side[4800:-4800]), 0.5, delta=0.04, msg=path.name)

    def test_what_is_refused(self):
        def refused(path, why):
            with self.assertRaises(ImportProblem) as e:
                soundfiles.bring(path, self.out)
            self.assertIn(why, str(e.exception))
        (self.tmp / "junk.wav").write_bytes(b"not a sound" * 100)
        refused(self.tmp / "junk.wav", "not a sound file")
        refused(self.tmp / "gone.wav", "not there")
        (self.tmp / "broken.wav").write_bytes(frozen.wav(array.array("f", [0.1, 0.1, float("nan"), 0.1] * 500)))
        refused(self.tmp / "broken.wav", "not sound")
        long, soundfiles.LONGEST = soundfiles.LONGEST, 0.5
        try:
            refused(tone(self.tmp / "long.wav"), "minutes long")
        finally:
            soundfiles.LONGEST = long
        self.assertEqual(list(self.out.iterdir()), [])              # and nothing is left of any of them

    def test_the_outline(self):
        with wave.open(str(self.tmp / "x.wav"), "wb") as w:         # loud, then half as loud, then nothing
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(b"".join(struct.pack("<hh", x, -x) for x in [20000] * 16000 + [10000] * 16000 + [0] * 16000))
        kept, _ = self.kept(self.tmp / "x.wav")
        got = soundfiles.outline(self.out / kept["file"], 6)
        for x, wanted in zip(got, (1, 1, 0.5, 0.5, 0, 0)):
            self.assertAlmostEqual(x, wanted, delta=0.01)
        self.assertEqual(soundfiles.outline(self.tmp / "gone.wav", 3), [1, 1, 1])

    def test_the_project_file(self):
        p, t, s = song("replay(\\x)")
        p.sounds["x"] = soundfiles.bring(tone(self.tmp / "a & b.wav"), self.out)
        self.assertEqual(Project.from_json(p.to_json()).sounds, p.sounds)
        p.sounds["x"]["from"] = 7
        self.assertEqual(set(Project.from_json(p.to_json()).sounds["x"]), {"file", "seconds"})


class Pitch(unittest.TestCase):
    def result(self, cell):
        p, t, s = song(cell)
        return scored(p).result(t, s)

    def test_pitch_is_a_rate(self):
        rates = lambda cell: [round(e.sample[4], 4) for e in self.result(cell).events]
        self.assertEqual(rates("replay(\\x, pitch: 12) | @"), [2])
        self.assertEqual(rates("replay(\\x, pitch: -12, speed: -1) | @"), [-0.5])
        self.assertEqual(rates("replay(\\x, pitch: 12, reverse: 1) | @"), [-2])
        self.assertEqual(rates("replay(\\x, hits: 4, pitch: [0, 12, -12]) | @"), [1, 2, 0.5, 1])
        self.assertEqual(rates("replay(\\x, slices: 4, order: [0, _, 2], pitch: [0, 7]) | @"), [1, round(2 ** (7 / 12), 4)])
        self.assertIn("-60 to 60", str(self.result("replay(\\x, pitch: 61)").error))
        self.assertIn("use one of them", str(self.result("replay(\\x, pitch: 1, speed: \\fit)").error))

    @unittest.skipUnless(SCSYNTH and CONVERTS, "scsynth is not installed")
    def test_how_it_sounds(self):
        tmp = folder()
        p, t, s = song("replay(\\x, step: 1) | replay(\\x, step: 1, pitch: 12) | replay(\\x, step: 1, pitch: -5) | @")     # half a second each
        score = scored(p)
        p.sounds["x"] = soundfiles.bring(tone(tmp / "x.wav", rate=44100, channels=1), score.files.work)
        audio.render(p, score, LIBRARY, tmp / "out.wav")
        self.assertEqual(audio.render.missed, [])
        with wave.open(str(tmp / "out.wav")) as w:
            data = struct.unpack(f"<{w.getnframes() * 2}h", w.readframes(w.getnframes()))
        for i, hertz in enumerate((440, 880, 440 * 2 ** (-5 / 12))):
            part = data[int((i * 0.5 + 0.1) * 48000) * 2:int((i * 0.5 + 0.4) * 48000) * 2]
            self.assertAlmostEqual(pitch_of(part), hertz, delta=hertz * 0.005)

    @unittest.skipUnless(SCSYNTH and CONVERTS, "scsynth is not installed")
    def test_one_brought_in_while_playing(self):
        tmp = folder()
        p, t, s = song("replay(\\x, step: 1)", bars=8)
        t.gain = 0.001                                              # so far down that nothing is heard
        score = scored(p)
        server = audio.Server()
        try:
            player = audio.Player(p, score, LIBRARY, server)
            player.start(0.0)

            def run(seconds):
                end = time.time() + seconds
                while time.time() < end:
                    player.pump()
                    time.sleep(0.01)
            run(0.4)
            self.assertIn("x", server.mix.missed)
            p.sounds["x"] = soundfiles.bring(tone(tmp / "x.wav"), score.files.work)
            player.hear_sounds()
            run(1.2)
            self.assertIn("x", server.mix.sounds)
            server.ask_levels()
            run(0.1)
            self.assertAlmostEqual(20 * math.log10(server.peak(("track", t.id))), -66, delta=2)     # half of full scale, 60 dB down
            self.assertEqual(server.failures, [])
            player.stop()
        finally:
            server.close()


@unittest.skipUnless(SCSYNTH and CONVERTS, "scsynth is not installed")
class Playback(unittest.TestCase):
    """That a sound is played as it is, and that a long one keeps in step with the song."""
    LONG = "replay(\\x, step: 40) | @"               # twenty seconds, in a section of four

    @classmethod
    def setUpClass(cls):
        cls.tmp = folder()
        cls.long = tone(cls.tmp / "long.wav", seconds=20, level=0.1)       # -20 dB at its peaks

    def rendered(self, cell, path, tempo=120, form="", bars=2):
        p, t, s = song(cell, form, bars)
        t.gain, p.tempo = 1.0, tempo
        score = scored(p)
        p.sounds["x"] = soundfiles.bring(path, score.files.work)
        audio.render(p, score, LIBRARY, self.tmp / "out.wav")
        with wave.open(str(self.tmp / "out.wav")) as w:
            return struct.unpack(f"<{w.getnframes() * 2}h", w.readframes(w.getnframes()))

    def test_every_sample_and_no_seam(self):
        chance = random.Random(1)
        n = 48000 + 1237                                            # not a whole number of the server's blocks
        noise = [chance.randint(-9000, 9000) for _ in range(n)]
        with wave.open(str(self.tmp / "noise.wav"), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(b"".join(struct.pack("<hh", x, x) for x in noise))
        data = self.rendered("replay(\\x, step: 4)", self.tmp / "noise.wav", tempo=240 * 48000 / n)[0::2]     # one bar long
        at = next(i for i in range(9000) if all(abs(data[i + k] - noise[k]) <= 2 for k in range(50)))
        for i in range(2 * n):                                      # twice round, the first sample and the join as well
            if abs(data[at + i] - noise[i % n]) > 2:
                self.fail(f"sample {i} of {n} is {data[at + i]}, not {noise[i % n]}")

    def test_a_long_one_in_a_render(self):
        peak = lambda data, a, b: max(map(abs, data[int(a * 48000) * 2:int(b * 48000) * 2])) / 32768
        data = self.rendered(self.LONG, self.long, form="A | A | A | @")
        self.assertAlmostEqual(len(data) / 96000, 16, delta=0.2)
        for second in range(1, 12):
            self.assertAlmostEqual(peak(data, second + 0.2, second + 1), 0.1, delta=0.005)      # one of it, however often it starts
        self.assertLess(peak(data, 12.3, 16), 0.001)                # and it ends with the song
        short = tone(self.tmp / "short.wav", seconds=3, level=0.1)
        data = self.rendered("rest(6) | replay(\\x, step: 6) | @", short)
        self.assertAlmostEqual(peak(data, 5.2, 5.9), 0.1, delta=0.005)      # a short one, begun on the last beats, rings out

    def test_fitted_and_cut_off(self):
        """As the question's answers write them: in a section of four seconds, with another after it."""
        path = tone(self.tmp / "six.wav", seconds=6)
        peak = lambda data, a, b: max(map(abs, data[int(a * 48000) * 2:int(b * 48000) * 2])) / 32768
        for how, hertz in (("", 440), (", speed: \\fit", 660)):
            data = self.rendered(f"replay(\\x, step: sectionLength{how})", path)
            self.assertAlmostEqual(pitch_of(data[48000:-96000 * 5]), hertz, delta=2)
            self.assertAlmostEqual(peak(data, 3.8, 4.0), 0.5, delta=0.02)
            self.assertLess(peak(data, 4.1, 8), 0.001)

    def played(self, cell, checks, at=0.0, loop=None, edit=None, second=False):
        """Play a song far too quietly to be heard: its track's peaks in dB, as they would be, at some seconds in."""
        p, t, s = song(cell)
        if second:
            p.add_section("B", 2)
        t.gain = 0.001
        score = scored(p)
        p.sounds["x"] = soundfiles.bring(self.long, score.files.work)
        server, heard = audio.Server(), []
        try:
            player = audio.Player(p, score, LIBRARY, server)
            player.start(at, loop)
            began = time.time()
            for check in checks:
                while time.time() - began < check:
                    if edit and time.time() - began > edit[0]:
                        p.set_cell(t, s, edit[1])
                        edit = None
                    player.pump()
                    server.ask_levels()
                    time.sleep(0.01)
                    server.drain()
                heard.append(20 * math.log10(max(server.peak(("track", t.id)) or 0, 1e-9)) + 60)
            self.assertEqual(server.failures, [])
            player.stop()
            self.assertEqual(server.mix.ringing, [])
        finally:
            server.close()
        return heard

    def near(self, levels, wanted=-20):
        for level in levels:
            self.assertAlmostEqual(level, wanted, delta=1)

    def test_joined_and_looped(self):
        self.near(self.played(self.LONG, (0.5, 1.5), at=4.0))                           # started part-way into it
        self.near(self.played(self.LONG, (0.7, 1.7, 2.7, 3.7), loop=(0.0, 2.0)))        # a second round: it does not pile up
        self.near(self.played(self.LONG, (0.7, 1.7, 2.7), at=8.0, loop=(8.0, 10.0), second=True))   # still sounding from the section before

    def test_edited_while_playing(self):
        before, after = self.played(self.LONG, (0.9, 2.4), edit=(1.0, ""))
        self.near([before])
        self.assertLess(after, -45)                                 # it goes with its code
        before, after = self.played(".", (0.9, 1.9), edit=(1.0, self.LONG))
        self.assertLess(before, -90)
        self.near([after])                                          # and comes with it, without waiting for the next time round
        self.near(self.played(self.LONG, (0.9, 1.9), edit=(1.0, self.LONG + "  // the rain")))

    def test_the_song_ending(self):
        levels = self.played(self.LONG, (1.7, 3.6), at=4.0)         # the song has two seconds left
        self.near(levels[:1])
        self.assertLess(levels[1], -45)                             # the meter falls 24 dB a second

    def test_where_it_is_joined(self):
        mix = audio.Mix()
        mix.sounds["x"] = (1, 20.0)
        p, t, s = song("replay(\\x, step: 40) | @")
        said = []
        real, audio.message = audio.message, lambda *a: said.append(a) or real(*a)
        try:
            def sent(cell, into):
                p.set_cell(t, s, cell)
                event = scored(p).result(t, s).events[0]
                del said[:]
                mix.sample(t, event, 1.0, 0.0, event.hold / 2, into=into)
                new = [a for a in said if a[0] == "/s_new" and a[1] == audio.REPLAY]
                return dict(zip(new[0][5::2], new[0][6::2])) if new else None
            got = sent(self.LONG, 5.0)
            self.assertEqual((got["from"], got["to"], got["dur"]), (0.25, 1.0, 15.0))
            got = sent("replay(\\x, step: 40, speed: -2) | @", 5.0)     # backwards, it has come down from the end
            self.assertEqual((got["from"], got["to"], got["dur"]), (0.0, 0.5, 5.0))
            self.assertIsNone(sent(self.LONG, 19.9))                # hardly any of it is left
        finally:
            audio.message = real


@unittest.skipUnless(QApplication and CONVERTS, "PySide6 is not installed")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tesserae import ui
        self.ui, self.warned = ui, []
        self.box, ui.QMessageBox.warning = ui.QMessageBox.warning, lambda *a: self.warned.append(a[-1])
        self.w = ui.Main(None, sound=False)
        self.asked, self.answer = [], "keep"
        def ask(question, lengths, choices, default):
            self.default = default
            self.asked.append((f"{question} {lengths}", {c[0]: c[1:] for c in choices}))
            return self.answer
        self.w.ask_placing = ask
        self.w.resize(1200, 800)
        self.w.show()
        self.app.processEvents()
        self.tmp = folder()
        self.t, self.s = self.w.project.tracks[0], self.w.project.sections[0]

    def tearDown(self):
        self.ui.QMessageBox.warning = self.box
        for timer in (self.w.tick, self.w.frames, self.w.watch, self.w.autosave):
            timer.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()

    def drop(self, paths, widget=None, at=None):
        from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
        from PySide6.QtGui import QDropEvent
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        self.assertFalse(self.w.editor.canInsertFromMimeData(data))     # not typed into the code
        widget = widget or self.w.editor
        self.w.dropEvent(QDropEvent(QPointF(widget.mapTo(self.w, at or QPoint(50, 20))), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
        self.app.processEvents()

    def cell(self):
        from PySide6.QtCore import QPoint
        return self.w.grid.scroll.viewport(), QPoint(int((self.ui.HEADER_W + 40) * self.ui.Z), int((self.ui.HEADER_H + 40) * self.ui.Z))

    def test_importing(self):
        w, p = self.w, self.w.project
        (self.tmp / "bad.wav").write_bytes(b"no")
        w.bring_sounds([tone(self.tmp / "Kick.wav"), tone(self.tmp / "snare.wav", hertz=300), self.tmp / "bad.wav"])
        self.assertEqual(sorted(p.sounds), ["kick", "snare"])
        self.assertIn("bad.wav", self.warned[-1])
        self.assertIn("Imported \\kick, \\snare", w.said)
        w.undo()
        self.assertEqual(p.sounds, {})                              # all of it was one step
        w.redo()
        self.assertEqual(set(w.score.sounds()), {"kick", "snare"})
        w.bring_sounds([self.tmp / "Kick.wav"])                     # the same again adds nothing
        self.assertEqual(len(p.sounds), 2)
        self.assertIn("already", w.said)
        other = folder()
        w.bring_sounds([tone(other / "Kick.wav", hertz=100)])       # another of that name does not take its place
        self.assertEqual(sorted(p.sounds), ["kick", "kick2", "snare"])
        was = p.sounds["kick"]["file"]
        w.bring_sounds([tone(other / "new.wav", hertz=150)], replacing="kick")      # unless that is what is asked for
        self.assertNotEqual(p.sounds["kick"]["file"], was)
        self.assertEqual(len(p.sounds), 3)
        w.undo()
        self.assertEqual(p.sounds["kick"]["file"], was)
        p.set_cell(self.t, self.s, "record(\\tom) | record(\\tom2)")
        w.bring_sounds([tone(other / "tom.wav", hertz=90)])         # nor does one take a name the song records under
        self.assertIn("tom3", p.sounds)

    def test_dropping(self):
        w, p = self.w, self.w.project
        self.drop([tone(self.tmp / "loop.wav", seconds=2)], *self.cell())           # a bar long
        self.assertEqual(p.cell(self.t, self.s), "replay(\\loop, step: 4)")
        self.assertIn("4 times", self.asked[0][1]["keep"][1])
        self.assertEqual(w.selection, ("cell", self.t.id, self.s.id))
        self.assertEqual(len(w.score.result(self.t, self.s).events), 4)             # so it goes round the four bars
        self.assertEqual(w.editor.toPlainText(), "replay(\\loop, step: 4)")
        self.drop([tone(self.tmp / "hit.wav", seconds=0.7, hertz=200)], *self.cell())       # there is something there now
        self.assertEqual(p.cell(self.t, self.s), "replay(\\loop, step: 4)")
        self.assertIn("hit", p.sounds)
        w.undo()
        w.undo()
        self.assertEqual((p.sounds, p.cell(p.tracks[0], p.sections[0])), ({}, ""))      # the sound and its code were one step
        self.t, self.s = p.tracks[0], p.sections[0]
        self.drop([self.tmp / "hit.wav"], *self.cell())
        self.assertEqual(p.cell(self.t, self.s), "replay(\\hit, step: sectionLength)")     # not a loop: once
        self.assertEqual(len(w.score.result(self.t, self.s).events), 1)
        self.drop([self.tmp / "loop.wav"])                          # elsewhere, it is only brought in
        self.assertIn("loop", p.sounds)
        self.assertEqual(len(p.cells), 1)
        self.assertEqual(len(self.asked), 2)                        # and nothing is asked then, or of a cell with something in it
        self.assertEqual(self.warned, [])

    def put(self, path, answer):
        """Drop a file on the first cell, answering so: the code it is given, and its section's bars."""
        p = self.w.project
        self.answer, self.t, self.s = answer, p.tracks[0], p.sections[0]
        p.cells.clear()
        self.w.bring_sounds([path], (self.t, self.s))
        return p.cell(self.t, self.s), self.s.bars

    def test_which_gives_way(self):
        w, p = self.w, self.w.project
        long = tone(self.tmp / "long.wav", seconds=21, rate=8000)   # in a cell of 8 seconds, 4 bars
        steps = len(w.undo_stack)
        self.assertEqual(self.put(long, None), ("", 4))             # called off: not even brought in
        self.assertEqual((p.sounds, len(w.undo_stack)), ({}, steps))
        self.assertIn("How should long.wav fit this cell? The file is 21 seconds; the cell is 8 seconds (4 bars).", self.asked[-1][0])
        self.assertEqual([c[1] for c in self.asked[-1][1].values()],
                         ["Section A becomes 11 bars", "No other track changes; adds 7 empty bars at the end", "2.6× faster, 17 semitones higher", "Plays the first 8 seconds"])
        self.assertEqual(self.put(long, "cell"), ("replay(\\long, step: sectionLength)", 11))
        self.assertEqual(w.bars.value(), 11)
        self.assertIn("now has 11 bars", w.said)
        w.undo()                                                    # the sound, its code and the section's length together
        self.assertEqual((p.sounds, p.sections[0].bars, len(p.cells)), ({}, 4, 0))
        self.assertEqual(self.put(long, "keep"), ("replay(\\long, step: sectionLength)", 4))
        self.assertEqual(self.put(long, "file"), ("replay(\\long, step: sectionLength, speed: \\fit)", 4))
        event, = w.score.result(self.t, self.s).events
        self.assertEqual((event.hold, event.sample[4]), (16, "fit"))
        self.s.bars = 6                                             # and so it goes on fitting
        self.assertEqual(w.score.result(self.t, self.s).events[0].hold, 24)
        self.s.bars = 4
        asked = len(self.asked)
        self.assertEqual(self.put(tone(self.tmp / "same.wav", seconds=8.03, rate=8000), None)[0], "replay(\\same, step: sectionLength)")
        self.assertEqual(len(self.asked), asked)                    # they are the same length: there is nothing to ask

    def test_lengths_and_tempos(self):
        w, p = self.w, self.w.project
        s = p.sections[0]
        self.assertEqual([w.bars_to_hold(x, s) for x in (1, 2, 2.01, 2.5, 8, 21, 512)], [1, 1, 1, 2, 4, 11, 256])
        self.assertIsNone(w.bars_to_hold(600, s))
        s.code = "tempo(60)"                                        # its own tempo
        self.assertEqual(w.bars_to_hold(21, s), 6)
        s.code = "tempo(240, beats: 16)"                            # faster and faster, so it takes more of them
        bars = w.bars_to_hold(21, s)
        for n, enough in ((bars - 1, False), (bars, True)):
            s.bars = n
            self.assertEqual(w.section_seconds(s) >= 21 - 0.06, enough)
        s.code, s.bars, p.form = "", 4, "A(bars: 2) | @"
        self.assertIsNone(w.bars_to_hold(21, s))
        self.put(tone(self.tmp / "x.wav", seconds=5, rate=8000), "keep")
        self.assertIn("4 seconds (2 bars)", self.asked[-1][0])
        self.assertEqual(self.asked[-1][1]["cell"][1:3], ("The form sets how long section A is", False))

    def test_the_default(self):
        """A long sound is to be heard whole, unless that would change what another track plays."""
        w, p = self.w, self.w.project
        long, short = tone(self.tmp / "long.wav", seconds=21, rate=8000), tone(self.tmp / "short.wav", seconds=3, rate=8000)
        default = lambda path: (self.put(path, None), self.default)[1]
        self.assertEqual((default(long), default(short)), ("cell", "keep"))
        other = p.add_track("boustroTone")
        self.assertEqual(default(long), "cell")                     # one with nothing in it does not matter
        self.assertIn("11 bars, on every track", self.asked[-1][1]["cell"][1])
        other.code = "note(0)"                             # its rule plays, though it has no cell here
        self.assertTrue(w.score.result(other, p.sections[0], w.score.first(p.sections[0])).events)
        self.assertEqual(default(long), "run")
        other.code = ""
        p.cells[(other.id, p.sections[0].id)] = "note(0)"
        self.w.bring_sounds([long], (p.tracks[0], p.sections[0]))
        self.assertEqual(self.default, "run")
        p.cells.clear()
        p.form = "A(bars: 2) | @"                                   # nor can what cannot be chosen be the default
        self.assertEqual(default(long), "keep")

    def test_running_on(self):
        """All of a sound is heard, and nothing that any other track plays is changed by it."""
        w, p = self.w, self.w.project
        a, s = p.tracks[0], p.sections[0]
        rule, cell, voices = (p.add_track("boustroTone") for _ in range(3))
        rule.code = "set(step: 1)\nnote(0)"                         # plays in every cell that is empty
        p.cells[(cell.id, s.id)] = "note(3)"
        voices.code = "voice(\\low, { note(-12) })\nnote(0)"
        w.changed(structure=True)
        others = lambda: [(round(b, 6), t.id, e.pitch) for b, t, e in w.score.between(0, w.score.length) if t.id != a.id]
        was, long = others(), tone(self.tmp / "long.wav", seconds=21, rate=8000)
        self.assertTrue(was)

        def heard():
            """Seconds from when it starts to where its code, or the song, ends."""
            m, (event,) = w.score.tempo_map, w.score.result(p.tracks[0], p.sections[0], w.score.first(p.sections[0])).events
            return min(m.seconds(event.hold), m.seconds(w.score.length))
        self.answer = "run"
        w.bring_sounds([long], (a, s))
        self.assertEqual(p.cell(a, s), "replay(\\long, step: 42) | @")
        self.assertEqual([x.bars for x in p.sections], [4, 7])
        self.assertIn("with section B added", w.said)
        self.assertEqual(others(), was)
        self.assertGreaterEqual(heard(), 21)
        w.undo()
        self.assertEqual(([x.bars for x in p.sections], p.sounds, len(p.cells)), ([4], {}, 1))
        # where there is song enough after it, nothing is added
        a, s, after = p.tracks[0], p.sections[0], p.add_section("B", 12)
        w.changed(structure=True)
        was, ids = others(), p.next_id
        w.bring_sounds([long], (a, s))
        self.assertEqual((self.asked[-1][1]["run"][1], len(p.sections), p.next_id), ("No other track changes", 2, ids))
        self.assertEqual(others(), was)
        self.assertGreaterEqual(heard(), 21)
        # a track with its own tempo counts its own beats, and a section with another tempo has fewer of them to the minute
        p.cells.pop((a.id, s.id))
        a.code, after.code = "tempo(180)", "tempo(50)"
        w.bring_sounds([long], (a, s))
        self.assertGreaterEqual(heard(), 21)
        self.assertLess(w.score.tempo_map.seconds(w.score.result(a, s, w.score.first(s)).events[0].hold), 23)
        # the form decides how long the song is, and whether the cell is played again
        a.code = after.code = ""
        self.answer = None
        for form, words, able in (("A | B(bars: 2) | @", "Plays 12 seconds of it, until the song ends", True),
                                  ("A | B(bars: 1) | A | @", "Plays 10 seconds of it, until this cell plays again", True),
                                  ("A | A | B | @", "This cell plays again straight after", False), ("B | A | @", "The song ends with this cell", False),
                                  ("B | @", "The form does not play section A", False)):
            p.cells.pop((a.id, s.id), None)
            p.form = form
            w.bring_sounds([long], (a, s))
            self.assertEqual(self.asked[-1][1]["run"][1:3], (words, able), form)
            self.assertEqual((len(p.sections), self.default != "run"), (2, not able), form)
        self.assertNotIn("run", (w.bring_sounds([tone(self.tmp / "short.wav", seconds=3, rate=8000)], (a, s)), self.asked[-1][1])[1])

    def tall(self, track, section, places):
        """How much of a cell's height its waveform takes, so far across it."""
        w, grid = self.w, self.w.grid
        self.app.processEvents()
        sx, wide = next((sx, wide) for s, sx, wide in grid.section_spans() if s is section)
        y, image = grid.track_y(track), grid.scroll.viewport().grab().toImage()
        ratio, Z = image.devicePixelRatio(), self.ui.Z
        found = []
        for place in places:
            x = int((sx + 5 + place * (wide - 10)) * Z * ratio)
            column = [image.pixelColor(x, int(row * Z * ratio)).lightness() for row in range(int(y + 30), int(y + self.ui.ROW_H - 6))]
            found.append(sum(v > 130 for v in column) / len(column))
        return found

    def test_drawn_as_a_waveform(self):
        w, p = self.w, self.w.project
        with wave.open(str(self.tmp / "x.wav"), "wb") as f:         # two seconds: loud, half as loud, then almost nothing
            f.setnchannels(2)
            f.setsampwidth(2)
            f.setframerate(48000)
            f.writeframes(b"".join(struct.pack("<hh", x, x) for v in (24000, 12000, 200) for x in [v, -v] * 16000))
        self.answer = "keep"
        w.select(("setup",))
        w.bring_sounds([self.tmp / "x.wav"])
        def drawn(code, places):
            p.set_cell(self.t, self.s, code)
            w.changed()
            return self.tall(self.t, self.s, places)
        near = lambda got, wanted: [self.assertAlmostEqual(a, b, delta=0.09, msg=f"{got}") for a, b in zip(got, wanted)]
        full = drawn("replay(\\x, step: 16, speed: \\fit)", (0.15,))[0]
        self.assertGreater(full, 0.8)
        third = (full, full / 2, 0.03)
        near(drawn("replay(\\x, step: 16, speed: \\fit)", (0.15, 0.5, 0.85)), third)             # over all of the cell
        near(drawn("replay(\\x, step: 4)", (0.04, 0.125, 0.21, 0.29, 0.375, 0.46)), third * 2)    # and over each quarter of it
        near(drawn("replay(\\x, step: 16) | @", (0.04, 0.125, 0.21, 0.4, 0.8)), (*third, 0, 0))  # once, and then nothing
        near(drawn("replay(\\x, step: 4, speed: -1)", (0.04, 0.125, 0.21)), third[::-1])         # turned round
        near(drawn("replay(\\x, step: 8, pitch: -12)", (0.08, 0.25, 0.42)), third)               # drawn out
        near(drawn("replay(\\x, step: 4, amp: 1/2)", (0.04, 0.125)), (full / 2, full / 4))
        near(drawn("replay(\\x, slices: 3, order: [2, 0], step: 8)", (0.02, 0.52)), (0.03, full))
        self.assertLess(len(w.grid.drawn_waves), 60)                # a loop's rounds are worked out once
        # whatever else the cells show, and with its file gone, it can still be drawn
        for show in ("board", "caption", "over"):
            w.cell_text = show
            w.grid.update()
            self.app.processEvents()
        w.grid.waves.clear()
        w.files.find(p.sounds["x"]["file"]).unlink()
        w.grid.update()
        self.assertLess(self.tall(self.t, self.s, (0.6,))[0], 0.1)

    def test_drawn_where_it_runs_on(self):
        w, p = self.w, self.w.project
        self.answer = "run"
        b = p.add_section("B", 2)
        c = p.add_section("C", 8)
        w.changed(structure=True)
        w.bring_sounds([tone(self.tmp / "long.wav", seconds=16, rate=8000)], (self.t, self.s))      # 4 bars, then 2, then 2 of 8
        key = lambda s: (self.t.id, s.id)
        runs = w.grid.running()
        self.assertEqual(set(runs), {key(b), key(c)})
        for section, wanted in ((b, (0, 1, 0.5, 0.75)), (c, (0, 0.25, 0.75, 1))):
            (*got, name, loud, home), = runs[key(section)]
            for x, y in zip(got, wanted):
                self.assertAlmostEqual(x, y, places=3)
            self.assertEqual((name, loud, home), ("long", 1.0, "A"))
        self.assertEqual(w.grid.running_words(runs[key(b)]), "\\long from A")
        self.assertIs(w.grid.running(), runs)                       # not worked out again until something changes
        w.set_access("reader", True)
        self.assertIn("\\long from A still sounding", " ".join(str(x) for x in w.grid.access_items()) + self.said_of(w.grid.access_items()))
        w.set_access("reader", False)
        p.set_cell(self.t, c, "replay(\\long, step: 4) | @")       # starting it again there ends the first
        w.changed()
        self.assertEqual(set(w.grid.running()), {key(b)})
        p.form = "A | C | B | @"                                    # and it is the song's order that counts
        p.cells.pop(key(c))
        w.changed(structure=True)
        runs = w.grid.running()
        self.assertEqual(set(runs), {key(c)})
        self.assertAlmostEqual(runs[key(c)][0][1], 0.5, places=3)
        p.cells.clear()
        w.changed()
        self.assertEqual(w.grid.running(), {})

    def said_of(self, items):
        """Every name in what a screen reader is given."""
        found = []
        def walk(x):
            if isinstance(x, (list, tuple)):
                for y in x:
                    walk(y)
            elif isinstance(x, dict):
                walk(list(x.values()))
            elif isinstance(x, str):
                found.append(x)
            elif hasattr(x, "__dict__"):
                walk(list(vars(x).values()))
        walk(items)
        return " ".join(found)

    def test_words_for_pace(self):
        for pace, words in ((15, "15× faster, 47 semitones higher"), (0.25, "4× slower, 24 semitones lower"), (1.09, "9% faster, 1 semitone higher"),
                            (1.01, "1% faster, 17 cents higher"), (0.9, "10% slower, 2 semitones lower"), (2.625, "2.6× faster, 17 semitones higher")):
            self.assertEqual(self.ui.paced(pace), words)

    def test_the_pictures(self):
        look = lambda kind, room, seconds, after, turns=1, reach=8: self.ui.Picture(kind, room, seconds, after, turns, reach, [1.0] * 64, "#ffffff").layout_of()
        self.assertEqual(look("cell", 8, 21, 22), (22, [(0, 21, True)], 8))
        self.assertEqual(look("file", 8, 21, 22), (8, [(0, 8, True)], 21))
        self.assertEqual(look("keep", 8, 21, 22), (8, [(0, 21, False), (0, 8, True)], None))
        self.assertEqual(look("keep", 8, 2, 2, 4), (8, [(i * 2, 2, True) for i in range(4)], None))
        self.assertEqual(look("keep", 8, 0.35, 2), (8, [(0, 0.35, True)], None))
        self.assertEqual(look("run", 8, 21, 22, 1, 30), (8, [(0, 21, True)], None))
        self.assertEqual(look("run", 8, 21, 22, 1, 12), (8, [(0, 21, False), (0, 12, True)], None))
        for kind in ("cell", "run", "file", "keep"):                       # and each can be drawn, even one too short to see
            for seconds in (0.001, 0.35, 21, 600):
                self.assertFalse(self.ui.Picture(kind, 8, seconds, max(2, seconds), 1, 9, [0.0] * 64, "#ffffff").grab().isNull())

    def test_the_question(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        def answered(how):
            seen = []
            def act():
                box = next(x for x in self.app.topLevelWidgets() if isinstance(x, self.ui.Placing) and x.isVisible())
                for label in (x for b in box.buttons.values() for x in b.lines):
                    self.assertGreaterEqual(label.width(), label.sizeHint().width())        # all its words are to be seen
                seen.append([(b.accessibleName(), b.isEnabled(), b.isDefault()) for b in box.buttons.values()])
                how(box)
            QTimer.singleShot(50, act)
            words = "said at such length that the panel has to be made wider than it would have been, or else it is cut short"
            choices = [("cell", "Cell", words, False, None), ("file", "File", "b", True, None), ("keep", "Keep", "c", True, None)]
            return self.ui.Main.ask_placing(self.w, "How?", "Long.", choices, "keep"), seen[0]
        got, seen = answered(lambda box: box.buttons["file"].click())
        self.assertEqual((got, seen), ("file", [("Cell", False, False), ("File", True, False), ("Keep", True, True)]))
        self.assertEqual(answered(lambda box: QTest.keyClick(box, Qt.Key_Return))[0], "keep")
        self.assertIsNone(answered(lambda box: QTest.keyClick(box, Qt.Key_Escape))[0])

    def test_a_folder_of_both(self):
        w, inst = self.w, next(i for i in LIBRARY.values() if i.path)
        tone(self.tmp / "one.wav")
        self.drop([self.tmp])
        self.assertIn("one", w.project.sounds)
        self.assertEqual(self.warned, [])                           # that it has no SynthDefs is nothing wrong
        shutil.copy(inst.path, self.tmp / inst.path.name)
        tone(self.tmp / "two.wav", hertz=250)
        self.drop([self.tmp])
        self.assertIn("two", w.project.sounds)
        self.assertTrue(w.project.synths)

    def test_the_menu(self):
        w, p = self.w, self.w.project
        w.fill_sounds_menu()
        self.assertIn("None yet", w.sounds_menu.actions()[0].text())
        w.bring_sounds([tone(self.tmp / "a & b.wav")])

        def items():
            w.fill_sounds_menu()
            self.first = w.sounds_menu.actions()[0]                 # held on to, or Qt lets go of the menu
            self.menu = self.first.menu()
            return {a.text(): a for a in self.menu.actions()}
        self.assertIn("1.0 seconds, from a && b.wav", items())
        w.rename_sound("aB", "two words")
        self.assertIn("aB", p.sounds)
        w.rename_sound("aB", "bell")
        self.assertEqual(list(p.sounds), ["bell"])
        w.select(("track", self.t.id))
        w.use_sound("bell")
        self.assertIn("Select a cell", w.said)
        w.select(("cell", self.t.id, self.s.id))
        items()["Play in the Selected Cell"].trigger()
        self.assertEqual(p.cell(self.t, self.s), "replay(\\bell, step: 2)")            # half a bar long, so eight of them
        self.assertEqual(len(self.asked), 1)
        self.assertFalse(items()["Rename (it is in use)"].isEnabled())
        self.assertFalse(items()["Remove from This Project (it is in use)"].isEnabled())
        w.use_sound("bell")
        self.assertIn("something in it already", w.said)

    def test_saving_and_opening(self):
        w = self.w
        w.bring_sounds([tone(self.tmp / "bell.wav")], (self.t, self.s))
        path = self.tmp / "x.tesserae"
        w.path = str(path)
        w.save()
        self.assertEqual({f.name for f in (self.tmp / "x.audio").iterdir()}, w.project.audio_files())
        (self.tmp / "bell.wav").unlink()                            # the project has its own copy
        w.open(path, ask=False)
        self.assertIn("bell", w.score.sounds())
        self.assertEqual(w.project.sounds["bell"]["from"], "bell.wav")


if __name__ == "__main__":
    unittest.main()
