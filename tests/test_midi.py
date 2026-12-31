"""MIDI files, out and in: what is written is read back, by hand and by tesserae, and has to be the same notes."""

import os
import random
import struct
import tempfile
import unittest
from collections import Counter
from fractions import Fraction
from pathlib import Path

from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tesserae import audio, exporting, instruments, midi  # noqa: E402
from tesserae.model import Project  # noqa: E402
from tesserae.score import Score  # noqa: E402

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None
LIBRARY = instruments.scan()
EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def song(tracks, sections=1, bars=1, form=""):
    """tracks: [(name, instrument, its cell in each section)]."""
    p = Project()
    p.form = form
    made = [p.add_section(None, bars) for _ in range(sections)]
    for name, instrument, *cells in tracks:
        t = p.add_track(instrument, name)
        for s, cell in zip(made, cells):
            p.set_cell(t, s, cell)
    return p


def score(p):
    return Score(p, LIBRARY)


def new():
    return Path(tempfile.mkdtemp()) / "a.mid"


def written(p, **k):
    path = new()
    return path, midi.write(path, p, score(p), LIBRARY, **k)


def file(*tracks, division=480, kind=1):
    """A MIDI file from [(ticks to wait, bytes), ...] for each track."""
    out = b"MThd" + struct.pack(">IHHH", 6, kind, len(tracks), division)
    for events in tracks:
        data = b"".join(midi.quantity(wait) + event for wait, event in events)
        out += b"MTrk" + struct.pack(">I", len(data)) + data
    path = new()
    path.write_bytes(out)
    return path


def on(key, strength=100, channel=0):
    return bytes([0x90 | channel, key, strength])


def off(key, channel=0):
    return bytes([0x80 | channel, key, 0])


def notes(found):
    return [(float(b), float(h), k, v) for x in found.voices for b, h, k, v in x.notes]


def played(p):
    """What a project plays: [(beat, pitch)] and how many there are of each."""
    s = score(p)
    for t in p.tracks:
        for x in p.sections:
            assert not s.result(t, x).error, s.result(t, x).error.message
    assert not s.form_result.error, s.form_result.error.message
    return Counter((round(float(b), 4), e.pitch) for b, _, e, _ in s.placed(0, s.length))


class Writing(unittest.TestCase):
    def test_the_bytes_are_a_midi_file(self):
        path, (many, left, told) = written(song([("tune", "boustroTone", "play(phrase([0, C4], beats: 4, hold: 1, amp: 0.1))")]))
        data = path.read_bytes()
        self.assertEqual(data[:14], b"MThd" + struct.pack(">IHHH", 6, 1, 2, midi.TICKS))
        self.assertEqual((many, left, told), (1, [], []))
        self.assertIn(b"\x00\xff\x51\x03\x07\xa1\x20", data)        # 120 beats a minute
        self.assertIn(b"\x00\xff\x58\x04\x04\x02\x18\x08", data)    # four four
        self.assertIn(b"\xff\x06\x01A", data)                       # the section's name
        self.assertIn(b"\x00\xff\x03\x04tune\x00\x90\x3c\x64\x87\x40\x80\x3c\x00", data)       # one beat of 960 ticks

    def test_lengths_of_time(self):
        for n, want in ((0, "00"), (127, "7f"), (128, "8100"), (16383, "ff7f"), (16384, "818000"), (0x0FFFFFFF, "ffffff7f")):
            self.assertEqual(midi.quantity(n).hex(), want)
            self.assertEqual(midi.number(midi.quantity(n), 0), (n, len(want) // 2))

    def test_a_louder_note_is_a_higher_velocity(self):
        path, _ = written(song([("a", "boustroTone", "play(phrase([0, C4, amp: 0.4], [1, D4, amp: 0.1], beats: 4, hold: 1/2))")]))
        self.assertEqual([v for *_, v in notes(midi.read(path))], [100, 50])

    def test_the_form_transposition_and_voices_are_played_out(self):
        p = song([("a", "boustroTone", "note(C4 + lift) | .", "note(C5 + lift) | .")], 2, form="A | B | A(transpose: 2) | @")
        p.tracks[0].code = "lift = 0\nvoice(\\high, lift: 12)\n"
        path, _ = written(p)
        got = midi.read(path)
        self.assertEqual(sorted(got.voices[0].notes)[0][0], 0)
        self.assertEqual({k for b, _, k, _ in got.voices[0].notes if b >= 8}, {62, 74})
        self.assertEqual([n for _, n in got.marks], ["A", "B", "A"])

    def test_metres_and_tempos(self):
        p = song([("a", "boustroTone", "note(C4)", "note(C4)", "note(C4)")], 3)
        p.sections[1].beats, p.sections[2].beats = 3.5, 3
        p.sections[2].code = "tempo(60)"
        path, _ = written(p)
        got = midi.read(path)
        self.assertEqual(got.metres, [(0, 4), (4, Fraction(7, 2)), (Fraction(15, 2), 3)])
        self.assertEqual(got.tempos, [(0, 120.0), (Fraction(15, 2), 60.0)])

    def test_a_gliding_tempo_takes_as_long(self):
        p = song([("a", "boustroTone", "note(C4)")], bars=4)
        p.sections[0].code = "tempo(200, beats: 16)"
        path, _ = written(p)
        got, s = midi.read(path), score(p)
        self.assertGreater(len(got.tempos), 32)
        self.assertAlmostEqual(midi.TempoMap(120, [(b, t, 0) for b, t in got.tempos]).seconds(16), s.tempo_map.seconds(16), 3)

    def test_a_drum_is_on_the_drum_channel(self):
        path, _ = written(song([("kick", "kick808", "note(0)"), ("hat", "hihatElectro", "note(0)"), ("tune", "boustroTone", "note(C4)")]))
        self.assertEqual({v.name: (v.channel == 9, v.notes[0][2]) for v in midi.read(path).voices},
                         {"kick": (True, 36), "hat": (True, 42), "tune": (False, 60)})

    def test_part_of_a_song(self):
        p = song([("a", "boustroTone", "play(phrase([0, C4], [5, E4], [15, G4], beats: 16, hold: 8))")], bars=4)
        path, (many, *_) = written(p, span=(4, 12))
        self.assertEqual((many, notes(midi.read(path))[0][:3]), (1, (1.0, 7.0, 64)))        # and it is not held past the end

    def test_what_it_cannot_hold_is_said(self):
        p = song([("a", "boustroTone", "play(phrase([0, C4], [1, D4], beats: 4, hold: 1))"), ("b", "boustroTone", "note(C4)"), ("c", "boustroTone")])
        p.tracks[0].code, p.tracks[1].mute = "tuning(7)\nscale(\\chromatic)\n", True
        _, (_, left, told) = written(p)
        self.assertEqual(left, [("b", "muted"), ("c", "nothing plays on it")])
        with self.assertRaises(midi.MidiError):
            written(song([("a", "boustroTone")]))

    def test_the_same_note_struck_again_ends_the_first(self):
        path, (many, *_) = written(song([("a", "boustroTone", "play(phrase([0, C4], [1, C4], [1, C4], beats: 4, hold: 3))")]))
        self.assertEqual((many, [n[:2] for n in notes(midi.read(path))]), (2, [(0.0, 1.0), (1.0, 3.0)]))


class Reading(unittest.TestCase):
    def test_running_status_and_silent_note_ons(self):
        got = midi.read(file([(0, on(60)), (480, bytes([60, 0])), (0, bytes([64, 80])), (240, bytes([64, 0])), (0, b"\xff\x2f\x00")]))
        self.assertEqual(notes(got), [(0.0, 1.0, 60, 100), (1.0, 0.5, 64, 80)])

    def test_the_pedal_holds_notes(self):
        got = midi.read(file([(0, bytes([0xB0, 64, 127])), (0, on(60)), (240, off(60)), (720, bytes([0xB0, 64, 0])), (0, b"\xff\x2f\x00")]))
        self.assertEqual(notes(got), [(0.0, 2.0, 60, 100)])

    def test_one_track_with_several_channels_is_several(self):
        got = midi.read(file([(0, b"\xc0\x00"), (0, b"\xc1\x20"), (0, on(60)), (0, on(36, channel=1)), (480, off(60)), (0, off(36, 1)),
                              (0, on(38, channel=9)), (0, on(42, channel=9)), (10, off(38, 9)), (0, off(42, 9))], kind=0))
        self.assertEqual([(q.name, q.instrument, [n[2] for n in q.notes]) for q in midi.parts_of(got, LIBRARY)],
                         [("piano", "everythingRhodes", [60]), ("bass", "moogBass", [36]), ("snare", "snareElectro", [None]), ("hat", "hihatElectro", [None])])

    def test_files_that_cannot_be_read_say_why(self):
        path = new()
        for data, why in ((b"", "not a MIDI file"), (b"RIFFxxxxWAVE", "not a MIDI file"), (b"MThd" + struct.pack(">IHHH", 6, 2, 1, 96), "several songs"),
                          (b"MThd" + struct.pack(">IHHH", 6, 1, 1, 0xE728), "film frames"), (b"MThd" + struct.pack(">IHHH", 6, 1, 0, 96), "no notes")):
            path.write_bytes(data)
            with self.assertRaisesRegex(midi.MidiError, why):
                midi.read(path)
        with self.assertRaises(midi.MidiError):
            midi.read(path.parent / "not there.mid")

    def test_damage_never_does_worse_than_be_refused(self):
        p = song([("a", "boustroTone", "play(phrase([0, C4], [1, E4], [2, G4], beats: 4, hold: 1))"), ("kick", "kick808", "note(0)")])
        good, chance, path, refused = written(p)[0].read_bytes(), random.Random(4), new(), 0
        for _ in range(400):
            data = bytearray(good)
            for _ in range(chance.randint(1, 4)):
                data[chance.randrange(len(data))] = chance.randrange(256)
            path.write_bytes(data[:chance.randint(10, len(data))] if chance.random() < 0.3 else data)
            try:
                played(midi.song(midi.read(path), LIBRARY)[0])
            except midi.MidiError:
                refused += 1
        self.assertGreater(refused, 20)


class ThereAndBack(unittest.TestCase):
    def test_lessons_come_back_with_the_same_notes(self):
        for name in ("01-start", "04-tempo", "07-odd-bars", "12-canon", "20-brackets"):
            with self.subTest(name):
                p = Project.load(EXAMPLES / f"{name}.tesserae")
                path, (many, *_) = written(p)
                found = midi.read(path)
                back, lost = midi.song(found, LIBRARY)
                self.assertEqual(lost, [])
                self.assertEqual(sum(played(back).values()), many)
                want = Counter((round(float(b), 4), k) for v in found.voices if v.channel != 9 for b, _, k, _ in v.notes)
                self.assertFalse(want - played(back))
                self.assertAlmostEqual(score(p).tempo_map.seconds(score(p).length), score(back).tempo_map.seconds(score(back).length), 1)

    def test_what_comes_again_is_one_section(self):
        p = song([("a", "boustroTone", "note(C4)", "note(E4)")], 2, form="A | B | A | B | @")
        back, _ = midi.song(midi.read(written(p)[0]), LIBRARY)
        self.assertEqual([s.name for s in back.sections], ["A", "B"])
        self.assertIn("A | B | A | B | @", back.form)

    def test_a_file_with_no_sections_is_divided(self):
        got = midi.read(file([(480 * 4 * 20, on(60)), (480, off(60))]))
        back, _ = midi.song(got, LIBRARY)
        self.assertEqual(sum(s.bars for s in back.sections if s.name != "A") + 8 * back.form.split("\n")[1].split(" | ").count("A"), 21)
        self.assertEqual(played(back), {(80.0, 60): 1})

    def test_a_long_song_s_sections_are_not_called_what_code_already_means(self):
        """L turns a playhead to the left, so a form with a section of that name went backwards from it."""
        events = []
        for bar in range(8 * 30):           # every eight bars different, but for the last eight, which are the first again
            events += [(0, on(40 + bar // 8 % 29)), (480 * 4, off(40 + bar // 8 % 29))]
        got = midi.read(file(events))
        back, _ = midi.song(got, LIBRARY)
        s = score(back)
        self.assertEqual((len(back.sections), s.length), (29, 8 * 30 * 4))
        self.assertEqual(set(s.section_names()), {x.name for x in back.sections})
        self.assertEqual(sum(played(back).values()), 240)

    def test_a_tempo_that_wanders_takes_as_long(self):
        tempo = lambda bpm: b"\xff\x51\x03" + struct.pack(">I", round(60e6 / bpm))[1:]
        got = midi.read(file([(0, tempo(100)), (700, tempo(60)), (300, tempo(140)), (2000, tempo(90))], [(0, on(60)), (480 * 32, off(60))]))
        back, lost = midi.song(got, LIBRARY)
        self.assertIn("average", lost[0])
        want = midi.TempoMap(120, [(b, t, 0) for b, t in got.tempos]).seconds(32)
        self.assertAlmostEqual(score(back).tempo_map.seconds(32), want, 2)

    def test_names_that_code_cannot_say(self):
        got = midi.read(file([(0, b"\xff\x03\x0b1. Le Pi\xe8ce"), (0, b"\xff\x06\x07verse 1"), (0, on(60)), (480, off(60))]))
        back, _ = midi.song(got, LIBRARY)
        self.assertEqual((back.tracks[0].name, back.sections[0].name), ("lePiece", "Verse1"))
        self.assertIn("Verse1", score(back).section_names())

    def test_timing_is_tidied_only_if_asked(self):
        path = file([(7, on(60)), (470, off(60)), (15, on(62)), (100, off(62))])
        got = midi.read(path)
        self.assertEqual(sorted(played(midi.song(got, LIBRARY)[0])), [(round(7 / 480, 4), 60), (round(492 / 480, 4), 62)])
        self.assertEqual(sorted(played(midi.song(got, LIBRARY, [Fraction(1, 4)])[0])), [(0.0, 60), (1.0, 62)])
        self.assertEqual(midi.lined_up([(Fraction(65, 100), Fraction(1, 3), 60, 9)], [Fraction(1, 4), Fraction(1, 3)])[0][:2], (Fraction(2, 3), Fraction(1, 3)))

    def test_added_to_a_song(self):
        p = song([("a", "boustroTone", "note(C4)")], bars=2)
        p.setup = "swing(70)\nset(late: 1/8)\n"          # the song's own feel must not move the notes
        found = midi.read(file([(480 * 10 + 240, on(60)), (240, off(60))]))
        s = score(p)
        tracks, sections, lost = midi.into(p, s, found, LIBRARY)
        self.assertEqual((len(tracks), len(sections), lost), (1, 1, []))
        self.assertEqual([(float(b), e.pitch) for b, t, e, _ in s.placed(0, s.length) if t is tracks[0]], [(10.5, 60)])

    def test_put_in_a_cell(self):
        p = song([("a", "boustroTone", "note(C4)")])
        found = midi.read(file([(480, on(64)), (240, off(64)), (480 * 8, on(65)), (10, off(65))]))
        self.assertEqual(midi.fill(p, score(p), found, LIBRARY, p.tracks[0], p.sections[0])[:2], (1, 1))
        self.assertEqual(played(p), {(1.0, 64): 1})


class Exports(unittest.TestCase):
    def test_from_the_export_window_s_choices(self):
        p = song([("a", "boustroTone", "note(C4)", "note(D4)"), ("quiet", "boustroTone")], 2)
        work, folder = exporting.Export(p, None, LIBRARY), Path(tempfile.mkdtemp())
        whole = work.write(exporting.PRESETS["MIDI"], folder / "all.mid")
        self.assertEqual((whole.files, whole.left_out), ([folder / "all.mid"], [("quiet", "nothing plays on it")]))
        self.assertGreater(whole.notes, 1)
        o = exporting.Options(what="sections", form="mid", parts="tracks", level="peak")
        self.assertEqual(o.sound().parts, "mix")
        self.assertEqual([f.name for f in work.write(o, folder, "x").files], ["x 01 A.mid", "x 02 B.mid"])
        self.assertEqual(sorted(f.name for f in folder.iterdir()), ["all.mid", "x 01 A.mid", "x 02 B.mid"])
        self.assertEqual({k for *_, k, _ in notes(midi.read(folder / "x 02 B.mid"))}, {62})

    def test_a_song_with_no_notes_leaves_nothing_behind(self):
        folder = Path(tempfile.mkdtemp())
        with self.assertRaises(audio.AudioError):
            exporting.Export(song([("a", "boustroTone")]), None, LIBRARY).write(exporting.Options(form="mid"), folder / "a.mid")
        self.assertEqual(list(folder.iterdir()), [])


@unittest.skipUnless(QApplication, "PySide6 is not installed")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tesserae import ui
        self.ui, self.w = ui, ui.Main(sound=False)
        self.addCleanup(self.w.deleteLater)
        self.path = file([(0, b"\xff\x03\x04tune"), (0, on(60)), (480, off(60))], [(0, on(38, channel=9)), (10, off(38, 9))])
        self.found = midi.read(self.path)

    def test_a_new_song_counts_as_unsaved(self):
        self.w.place_midi(self.path, self.found)
        self.assertEqual([t.name for t in self.w.project.tracks], ["tune", "snare"])
        self.assertIn("•", self.w.windowTitle())
        self.assertIsNone(self.w.path)

    def test_tracks_in_this_song_are_one_step_to_undo(self):
        before = self.w.project.to_json()
        self.w.place_midi(self.path, self.found, "song", section=self.w.project.sections[0])
        self.assertEqual(len(self.w.project.tracks), 3)
        self.w.undo()
        self.assertEqual(self.w.project.to_json(), before)

    def test_a_cell_takes_one_track(self):
        cell = (self.w.project.tracks[0], self.w.project.sections[0])
        asking = self.ui.ImportingMidi(self.w, "a.mid", self.found, midi.parts_of(self.found, LIBRARY), "cell", None, cell)
        self.assertFalse(asking.go.isEnabled())
        asking.tracks.item(1).setCheckState(Qt.Unchecked)
        self.assertTrue(asking.go.isEnabled())
        self.assertEqual((asking.chosen(), asking.steps()), ([0], None))
        self.w.place_midi(self.path, self.found, "cell", [0], None, None, cell)
        self.assertIn("C4", self.w.project.cell(*cell))
        self.w.undo()
        self.assertEqual(self.w.project.cell(*cell), "")

    def test_dropping_a_file_asks_where_it_goes(self):
        from PySide6.QtCore import QMimeData, QPoint, QPointF, QUrl
        from PySide6.QtGui import QDropEvent
        data, asked = QMimeData(), []
        data.setUrls([QUrl.fromLocalFile(str(self.path)), QUrl.fromLocalFile(str(self.path))])
        self.assertFalse(self.w.editor.canInsertFromMimeData(data))         # not typed into the code
        self.w.show()
        self.app.processEvents()
        self.w.bring_midi = lambda path, cell=None: asked.append((path, cell and cell[1].name))
        at = QPoint(int((self.ui.HEADER_W + 40) * self.ui.Z), int((self.ui.HEADER_H + 40) * self.ui.Z))
        self.w.dropEvent(QDropEvent(QPointF(self.w.grid.scroll.viewport().mapTo(self.w, at)), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
        self.app.processEvents()
        self.assertEqual(asked, [(self.path, "A"), (self.path, None)])

    def test_the_menu_and_the_export_window(self):
        self.assertIn("Import MIDI…", [a.text() for a in self.w.menus["File"].actions()])
        self.w.place_midi(self.path, self.found)
        work = exporting.Export(self.w.project, None, LIBRARY, None, self.w.score)
        asking = self.ui.Exporting(self.w, work, exporting.PRESETS["MIDI"], {})
        self.assertEqual((asking.preset.currentText(), asking.go.isEnabled()), ("MIDI", True))
        for row in (asking.parts_row, asking.level_row, asking.ending_row):
            self.assertFalse(asking.rows.isRowVisible(row))
        asking.put(asking.form, "wav")
        for row in (asking.parts_row, asking.level_row, asking.ending_row):
            self.assertTrue(asking.rows.isRowVisible(row))


if __name__ == "__main__":
    unittest.main()
