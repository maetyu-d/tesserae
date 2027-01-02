"""Sections triggered over OSC: the messages, the moments things happen at, and the window."""
import math
import os
import socket
import struct
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import scratch  # noqa: E402,F401  (first: it says where temporary files go)
from tesserae import audio, instruments, triggers  # noqa: E402
from tesserae.audio import bundle, message  # noqa: E402
from tesserae.model import Project  # noqa: E402
from tesserae.score import Score  # noqa: E402

LIBRARY = instruments.scan()
try:
    SCSYNTH = audio.scsynth_binary()
except audio.AudioError:
    SCSYNTH = None


def three(tempo=240.0):
    """Three sections of two bars, each with its own pitches."""
    p = Project()
    p.tempo = tempo
    t = p.add_track("boustroTone")
    t.gain = 0.001
    for name, pitch in (("Intro", 0), ("Big Fight", 12), ("Outro", 24)):
        p.set_cell(t, p.add_section(name, 2), f"note({pitch}, step: 1, hold: 0.5)")
    return p


class Messages(unittest.TestCase):
    def setUp(self):
        self.p = three()
        self.a, self.b, self.c = self.p.sections

    def asked(self, address, *args):
        got = triggers.understand(self.p, address, list(args))
        return got and (got[0] if len(got) == 1 else (got[1].name, got[2].visit, got[2].start, got[2].then))

    def test_naming_a_section(self):
        want = ("Big Fight", 0, "bar", "loop")
        for args in (("Big Fight",), ("big_fight",), (2,), (2.0,), ("2",)):
            self.assertEqual(self.asked("/tesserae/section", *args), want, args)
        for address in ("/tesserae/section/Big_Fight", "/tesserae/section/big-fight", "/tesserae/section/2", "/Tesserae/Section/Big_Fight"):
            self.assertEqual(self.asked(address), want, address)
            self.assertEqual(self.asked(address, 1.0), want, address)       # a button
            self.assertIsNone(self.asked(address, 0.0), address)            # and its being let go
        self.assertEqual(self.asked("/tesserae/section", "Outro", 2)[1], 1)
        self.assertEqual(self.asked("/tesserae/section/Outro/2")[1], 1)
        self.assertEqual(self.asked("/tesserae/section", "Outro", "now", "once"), ("Outro", 0, "now", "stop"))
        self.assertEqual(self.asked("/tesserae/section/Outro", "beat back"), ("Outro", 0, "beat", "back"))
        self.assertEqual((self.asked("/tesserae/play"), self.asked("/tesserae/stop", 1), self.asked("/tesserae/stop", 0)), ("play", "stop", None))

    def test_what_is_not_there(self):
        for address, *args in (("/tesserae/section", "Nowhere"), ("/tesserae/section", 4), ("/tesserae/section", 0), ("/tesserae/section",),
                               ("/tesserae/section", float("nan")), ("/tesserae/section", "Outro", "sideways"), ("/else",), ("/tesserae/section/Nowhere",)):
            with self.assertRaises(triggers.Unknown, msg=(address, args)):
                triggers.understand(self.p, address, args)

    def test_numbers_that_are_not(self):
        for odd in (float("nan"), float("inf"), -float("inf"), 10 ** 30, "²", "", " "):
            for args in (["Outro", odd], [odd]):
                try:
                    triggers.understand(self.p, "/tesserae/section", args)
                except triggers.Unknown:
                    pass
            for address in ("/tesserae/section/Outro", "/tesserae/play", "/tesserae/section/" + str(odd)):
                try:
                    triggers.understand(self.p, address, [odd])
                except triggers.Unknown:
                    pass
        self.assertEqual(self.asked("/tesserae/section", "Outro", 5.0)[1], 4)       # which the song then does not have

    def test_saved_the_same_however_chosen(self):
        """The order that choices were made in is not a change: a song taken back to what was saved is as it was saved."""
        one, other = three(), three()
        one.cue, other.cue = {"then": "on", "start": "now"}, {"start": "now", "then": "on"}
        one.sections[0].cue, other.sections[0].cue = {"again": "keep", "start": "end"}, {"start": "end", "again": "keep"}
        self.assertEqual(one.to_json(), other.to_json())
        self.assertEqual(Project.from_json(one.to_json()).to_json(), one.to_json())

    def test_choices_go_from_the_song_to_the_section_to_the_message(self):
        self.p.cue = {"start": "beat", "then": "on"}
        self.b.cue = {"then": "back", "address": "/fight"}
        self.assertEqual(self.asked("/tesserae/section", "Intro"), ("Intro", 0, "beat", "on"))
        self.assertEqual(self.asked("/fight"), ("Big Fight", 0, "beat", "back"))
        self.assertEqual(self.asked("/fight", "now"), ("Big Fight", 0, "now", "back"))
        self.assertEqual(self.asked("/tesserae/section", 2), ("Big Fight", 0, "beat", "back"))

    def test_they_are_kept_with_the_song(self):
        plain = self.p.to_json()
        self.assertNotIn('"cue"', plain)                    # a song that says nothing of them is written as it always was
        self.p.cue, self.b.cue = {"start": "now"}, {"then": "stop", "address": "/fight"}
        again = Project.from_json(self.p.to_json())
        self.assertEqual((again.cue, [s.cue for s in again.sections]), ({"start": "now"}, [{}, {"then": "stop", "address": "/fight"}, {}]))
        self.assertEqual(again.duplicate_section(again.sections[1]).cue, {"then": "stop"})
        self.p.cue, self.b.cue = {"start": "sometime", "then": []}, {"address": "  my boss! #1 "}
        again = Project.from_json(self.p.to_json())
        self.assertEqual((again.cue, again.sections[1].cue), ({}, {"address": "/my_boss!_1"}))

    def test_reading(self):
        self.assertEqual(triggers.read(message("/a", 1, 0.5, "x")), [("/a", [1, 0.5, "x"])])
        self.assertEqual(triggers.read(bundle(None, [message("/a", 1), message("/b")])), [("/a", [1]), ("/b", [])])
        self.assertEqual(triggers.read(b"/a\0\0"), [("/a", [])])
        with self.assertRaises(ValueError):
            triggers.read(b"/a\0\0abc\0")                      # types that do not say they are
        self.assertEqual(triggers.read(b"/a\0\0,TFd\0\0\0\0" + struct.pack(">d", 2.5)), [("/a", [True, False, 2.5])])
        good = bundle(None, [message("/abc", 1, 0.5, "hello", b"12345")])
        for data in (b"", b"junk", b"/a\0\0,i\0\0", b"/a\0\0,b\0\0\xff\xff\xff\xff", b"#bundle\0" + b"\0" * 8 + b"\x7f\xff\xff\xff", b"\xff" * 40, b"/\xff\0\0"):
            with self.assertRaises(ValueError, msg=data):
                triggers.read(data)
        for n in range(len(good)):                          # cut short anywhere, it is refused or read, and nothing worse
            try:
                triggers.read(good[:n])
            except ValueError:
                pass

    def test_hearing(self):
        ear = triggers.Ear(0)
        try:
            self.assertEqual(ear.socks[0].getsockname()[0], "127.0.0.1")        # not to be reached from elsewhere
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:
                for data in (message("/a", 1), b"junk", message("/b")):
                    out.sendto(data, ("127.0.0.1", ear.port))
            time.sleep(0.05)
            got = ear.heard()
            self.assertEqual([got[0], got[1][0], got[2]], [("/a", [1]), None, ("/b", [])])
            self.assertEqual(ear.heard(), [])
            with self.assertRaises(OSError):
                triggers.Ear(ear.port)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:       # a flood comes a little at a time, and is cut short
                out.sendto(bundle(None, [message("/a", i) for i in range(400)]), ("127.0.0.1", ear.port))
            time.sleep(0.05)
            got = [ear.heard() for _ in range(40)]
            self.assertEqual((max(map(len, got)), sum(map(len, got))), (16, triggers.FLOOD))
        finally:
            ear.close()


class Nothing:
    """A server that keeps what it is sent, and plays none of it."""

    def __init__(self):
        self.mix, self.sent, self.failures, self.over, self.mended, self.streams = audio.Mix(), [], [], {}, 0, {}

    def send(self, data):
        self.sent.append(data)

    def __getattr__(self, name):
        return lambda *_, **__: None


class Moments(unittest.TestCase):
    """When things happen, on a clock of the test's own: 240 beats a minute, so a bar is a second."""

    def setUp(self):
        self.now = 1000.0
        self.clock = unittest.mock.patch.object(audio.time, "time", lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.p = three()
        self.a, self.b, self.c = self.p.sections
        self.server = Nothing()
        self.player = audio.Player(self.p, Score(self.p, LIBRARY), LIBRARY, self.server)

    def run_for(self, seconds):
        """Where the song is, every hundredth of a second."""
        places = []
        for _ in range(round(seconds * 100)):
            self.now += 0.01
            self.player.pump()
            places.append(self.player.position)
        return places

    def cue(self, section, **how):
        return triggers.cue_for(self.p, section, **how)

    def heard(self):
        """What the server would come to play: [(seconds since the start, pitch)], once all that was taken back is."""
        waiting, done = [], []
        for data in self.server.sent:
            if data.startswith(b"/clearSched"):
                waiting = []
            elif data.startswith(b"#bundle"):
                when = struct.unpack_from(">Q", data, 8)[0] / (1 << 32) - audio.NTP
                waiting += [(when, args) for address, args in triggers.read(data) if address == "/s_new" and "boustroTone" in args]
        for when, args in waiting:
            done.append((round(when - 1000.05, 2), round(69 + 12 * math.log2(args[args.index("freq") + 1] / 440))))
        return sorted(done)

    def test_on_the_next_bar_and_round_until_another(self):
        self.player.start(0.0)
        self.run_for(0.5)
        self.assertTrue(self.player.trigger(self.cue(self.b)))
        self.assertEqual(self.player.pending.section, self.b.id)
        places = self.run_for(8)
        at = next(i for i, x in enumerate(places) if x >= 8)
        self.assertAlmostEqual(places[at - 1], 4, delta=0.1)            # the first bar is played to its end
        self.assertTrue(all(8 <= x < 16 for x in places[at:]))          # and then the section, round and round
        self.assertEqual(sum(b < a for a, b in zip(places[at:], places[at + 1:])), 3)
        self.player.trigger(self.cue(self.c))
        places = self.run_for(3)
        self.assertTrue(all(8 <= x < 16 or 16 <= x < 24 for x in places))
        self.assertGreaterEqual(places[-1], 16)
        self.assertEqual(self.player.cue.section, self.c.id)

    def test_at_once(self):
        self.player.start(0.0)
        self.run_for(0.63)
        before = self.now - 1000.05
        self.player.trigger(self.cue(self.b, start="now"))
        self.assertIsNone(self.player.pending)
        self.assertEqual(self.player.cue.section, self.b.id)
        began = self.player.t_sent - 1000.05
        self.assertAlmostEqual(began, before + audio.SWIFT, places=3)
        self.server.sent = [d for d in self.server.sent]
        self.run_for(1)
        notes = self.heard()
        root = min(pitch for _, pitch in notes)
        later = [(when, pitch - root) for when, pitch in notes if when > began - 0.01]
        self.assertEqual([pitch for _, pitch in later[:3]], [12 * (later[0][1] // 12)] * 3)       # nothing of the old section after it
        for i, (when, _) in enumerate(later[:3]):
            self.assertAlmostEqual(when, began + i * 0.25, delta=0.02)
        self.assertEqual(self.player.position >= 8, True)

    def waiting(self):
        """What the server is still to do, once all that was taken back is: [(seconds since the start, address, arguments)]."""
        found = []
        for data in self.server.sent:
            if data.startswith(b"/clearSched"):
                found = []
            elif data.startswith(b"#bundle"):
                when = struct.unpack_from(">Q", data, 8)[0] / (1 << 32) - audio.NTP
                found += [(round(when - 1000.05, 3), address, args) for address, args in triggers.read(data) if when > 1]
        return found

    def test_what_was_to_sound_later_does_not(self):
        """A replay and a recording that had been sent for a moment after the cut are not begun at it instead."""
        u = self.p.add_track("boustroTone")
        self.p.set_cell(u, self.a, "record(\\x, beats: 1) | rest(2) | replay(\\x, step: 1/4) | record(\\y, beats: 1/4)")
        self.player.start(0.0)
        self.run_for(0.45)                                              # beat 2 is at half a second, and has been sent
        mix = self.server.mix
        self.assertEqual((len(mix.ringing), sorted(mix.takes)), (1, ["x", "y"]))
        node = mix.ringing[0].node
        self.player.trigger(self.cue(self.b, start="now"))
        cut = round(self.player.chunks[-1][1] - 1000.05, 3)
        self.assertLess(cut, 0.5)
        later = [(when, address, args) for when, address, args in self.waiting() if when >= cut - 0.001]
        self.assertEqual([x for x in later if x[1] == "/s_new" and x[2][0] in (audio.REPLAY, audio.RECORD)], [])
        self.assertEqual((mix.ringing, mix.takes["y"], len(mix.takes["x"])), ([], [], 1))
        self.assertIn(node, self.server.over)
        self.assertIn((cut, "/n_set", [node, "gate", 0]), later)       # in case the server had begun it already
        self.run_for(0.3)
        self.assertGreaterEqual(self.player.position, 8)

    def test_taking_back_a_landing(self):
        """A section that was about to begin, and had been sent, gives way to one triggered just before it would have."""
        self.player.start(0.0)
        self.run_for(0.5)
        self.player.trigger(self.cue(self.b))
        self.run_for(0.4)                                               # the bar is at one second: sent, and not yet heard
        self.assertEqual(self.player.cue.section, self.b.id)
        self.player.trigger(self.cue(self.c, start="now", then="back"))
        (ident, _, beat), loop, within, cue, until = self.player.home   # it goes back to the song as it was: the first bar
        self.assertEqual((ident, loop, cue, until), (self.a.id, None, None, None))
        self.assertAlmostEqual(beat, 3.56, delta=0.1)
        places = self.run_for(2.5)
        self.assertGreaterEqual(max(places), 23.5)
        self.assertAlmostEqual(places[-1], 5.4, delta=0.3)              # and on through the song from there
        self.assertIsNone(self.player.loop)

    def test_falling_behind(self):
        """If the computer is kept busy for a while, the song goes on from where it was, and does not rush to catch up."""
        self.player.start(0.0)
        self.run_for(1.0)
        sent, before = self.player.gone, len(self.server.sent)
        self.now += 3.0
        self.player.pump()
        due = [struct.unpack_from(">Q", data, 8)[0] / (1 << 32) - audio.NTP for data in self.server.sent[before:]
               if data.startswith(b"#bundle")]
        self.assertTrue(due)
        self.assertGreaterEqual(min(x for x in due if x > 1), self.now)
        self.assertLess(self.player.gone - sent, 1.0)
        self.assertAlmostEqual(self.run_for(1.0)[-1], sent + 3.8, delta=0.2)

    def test_falling_behind_with_a_replay(self):
        """A long replay sounded on through the pause, so it is ended, and joined again where the song has got to."""
        u = self.p.add_track("boustroTone")
        self.p.set_cell(u, self.a, "record(\\x, beats: 1) | rest(1) | replay(\\x, step: 6, speed: \\fit)")
        self.player.start(0.0)
        self.run_for(0.8)
        mix, before = self.server.mix, len(self.server.sent)
        node = mix.ringing[0].node
        self.now += 0.5
        self.player.pump()
        told = [x for data in self.server.sent[before:] if data.startswith(b"#bundle") for x in triggers.read(data)]
        self.assertIn(("/n_set", node, "gate", 0), [(address, args[0], *args[-2:]) for address, args in told])
        self.assertEqual(len(mix.ringing), 1)
        self.assertNotEqual(mix.ringing[0].node, node)
        for start in triggers.STARTS:                       # and a trigger that came meanwhile does not wait the pause out
            self.now += 3.0
            self.player.trigger(self.cue(self.c if self.player.position < 16 else self.b, start=start))
            self.assertLessEqual(self.player.at - self.player.gone if self.player.pending else 0, 8)

    def sent_late(self):
        """How many messages were sent when their moment had passed."""
        return sum(1 < struct.unpack_from(">Q", data, 8)[0] / (1 << 32) - audio.NTP < when - 0.0101
                   for when, data in self.server.timed if data.startswith(b"#bundle"))

    def timed(self):
        send, self.server.timed = self.server.send, []
        self.server.send = lambda data: (self.server.timed.append((self.now, data)), send(data))

    def test_begun_again_while_the_end_rings(self):
        """A section that ends the song, and another triggered while its last notes still sound: a third ends them too."""
        self.timed()
        self.p.set_cell(self.p.tracks[0], self.a, "note(0, step: 1/2, hold: 6)")
        self.player.trigger(self.cue(self.a, then="stop"))
        self.run_for(2.2)
        self.assertFalse(self.player.playing)
        self.player.trigger(self.cue(self.b))
        self.run_for(0.05)
        self.player.trigger(self.cue(self.c, start="now"))
        self.run_for(0.5)
        self.assertEqual(self.hanging(), [])

    def test_made_longer_after_its_end(self):
        """All of the song has been sent, and then there is more of it, but the computer was busy meanwhile."""
        self.timed()
        self.player.start(20.0)
        self.run_for(0.95)
        self.assertTrue(self.player.ended)
        self.c.bars = 4
        self.player.retime("keep")
        self.now += 1.0
        self.run_for(0.5)
        self.assertTrue(self.player.playing and not self.player.ended)
        self.assertEqual(self.sent_late(), 0)

    def steps(self):
        """The small steps that notes have been told to move in: [(when, node, pitch)]."""
        return [(struct.unpack_from(">Q", data, 8)[0] / (1 << 32) - audio.NTP, args[0], args[2]) for data in self.server.sent
                if data.startswith(b"#bundle") for address, args in triggers.read(data) if address == "/n_set" and args[1] == "freq"]

    def test_steps_are_sent_as_they_fall_due(self):
        """A chord that slides for two bars is hundreds of messages, more than would arrive if they were all sent at once."""
        self.p.set_cell(self.p.tracks[0], self.a, "note([0, 4, 7], step: 8, bend: over([0, 12]))")
        self.timed()
        most, before = 0, 0
        self.player.start(0.0)
        for _ in range(100):
            self.now += 0.01
            self.player.pump()
            most, before = max(most, len(self.server.sent) - before), len(self.server.sent)
        self.assertLess(most, 100)
        self.player.trigger(self.cue(self.b, start="now"))             # what it was still to do is forgotten with it
        self.run_for(0.2)
        nodes, cut = {node for _, node, _ in self.steps()}, self.now
        self.run_for(0.5)
        self.assertEqual(len(nodes), 3)
        self.assertEqual(self.hanging(), [])
        self.assertEqual(self.sent_late(), 0)
        self.player.trigger(self.cue(self.a, start="now", then="stop"))
        self.run_for(2.5)
        last = {}
        for when, node, hertz in self.steps():
            if node not in nodes:
                last[node] = hertz
        self.assertFalse(self.player.playing)                           # and one that is let finish gets all the way
        begun = {args[1]: args[args.index("freq") + 1] for data in self.server.sent if data.startswith(b"#bundle")
                 for address, args in triggers.read(data) if address == "/s_new" and args[1] in last}
        self.assertEqual(len(last), 3)
        for node, hertz in last.items():
            self.assertAlmostEqual(hertz / begun[node], 2, delta=0.01)

    def hanging(self):
        """The notes that the server would be left sounding, if it did all it was told and nothing that was taken back."""
        begun, ended, waiting = {}, {}, []
        for when, data in self.server.timed:
            if data.startswith(b"/clearSched"):
                waiting = [x for x in waiting if x[0] <= when]
            elif data.startswith(b"#bundle"):
                due = struct.unpack_from(">Q", data, 8)[0] / (1 << 32) - audio.NTP
                waiting += [(due, address, args) for address, args in triggers.read(data) if due > 1]
        for due, address, args in waiting:
            if address == "/s_new" and args[0] == "boustroTone":
                begun[args[1]] = due
            elif address == "/n_set" and args[1:3] == ["gate", 0]:
                ended[args[0]] = max(ended.get(args[0], 0), due)
        return [node for node, due in begun.items() if ended.get(node, 0) < due]

    def test_no_note_is_left_sounding(self):
        """However triggers fall, and however close together, every note that began is ended."""
        import random
        send = self.server.send
        self.server.send = lambda data: (self.server.timed.append((self.now, data)), send(data))
        for i, s in enumerate(self.p.sections):
            self.p.set_cell(self.p.tracks[0], s, f"note({i * 12}, step: 1/2, hold: 3)")
        for seed in range(40):
            chance = random.Random(seed)
            self.server.timed, self.server.sent = [], []
            self.player.start(chance.choice((0.0, 6.0, 19.0)))
            for _ in range(10):
                self.run_for(chance.choice((0.01, 0.02, 0.05, 0.12, 0.3, 0.9)))
                self.now += chance.choice((0, 0, 0, 0, 0.1, 0.4))           # now and then the computer is busy
                self.player.trigger(self.cue(chance.choice(self.p.sections), start=chance.choice(list(triggers.STARTS)),
                                             then=chance.choice(list(triggers.THENS)), again=chance.choice(list(triggers.AGAINS))))
            self.run_for(0.5)
            self.assertEqual(self.hanging(), [], seed)
            self.player.stop()

    def test_left_playing_at_its_very_end(self):
        """One that is to be left playing, told so when what follows it has been sent already, goes round and not on."""
        for then, again in (("loop", True), ("stop", False)):
            self.player.start(0.0)
            self.run_for(1.95)
            self.assertGreater(self.player.where(self.player.sent), 8)
            self.player.trigger(self.cue(self.a, then=then, again="keep"))
            places = [x for x in self.run_for(1) if x is not None]
            self.assertLess(max(places), 8.001)
            self.assertEqual(self.player.playing, again)
            if again:
                self.assertAlmostEqual(places[-1], 3.6, delta=0.1)      # without losing the beat

    def test_back_finds_its_place_after_an_edit(self):
        self.player.start(0.0)
        self.run_for(2.3)                                               # a beat or so into the second section
        self.player.trigger(self.cue(self.c, start="now", then="back"))
        self.run_for(0.3)
        self.a.bars = 4
        self.player.retime(None)
        self.run_for(1.9)
        self.assertEqual(self.player.score.parts_at(self.player.position)[0].section, self.b)

    def test_one_triggered_as_the_song_ends(self):
        self.player.start(20.0)
        self.run_for(0.95)                                              # the last bar is over, and its last notes ring
        self.assertTrue(self.player.ended and self.player.playing)
        self.player.trigger(self.cue(self.a))
        places = self.run_for(3)
        self.assertTrue(self.player.playing and not self.player.ended)
        self.assertLess(places[-1], 8)

    def test_a_bar_that_is_nearly_here_is_not_missed(self):
        self.player.start(0.0)
        self.run_for(0.95)                                              # a tenth of a second before the bar, which has been sent
        self.assertGreater(self.player.gone, 4)
        self.player.trigger(self.cue(self.c))
        self.assertAlmostEqual(self.player.t_sent, 1001.05, places=3)
        self.run_for(0.3)
        self.assertGreaterEqual(self.player.position, 16)

    def test_on_the_beat_and_at_the_end(self):
        self.player.start(0.0)
        self.run_for(0.4)
        self.player.trigger(self.cue(self.c, start="beat"))
        self.assertAlmostEqual(self.player.at if self.player.pending else self.player.gone, 2, places=6)
        self.run_for(0.5)
        self.assertGreaterEqual(self.player.position, 16)
        self.player.trigger(self.cue(self.a, start="end"))
        places = self.run_for(2.2)
        self.assertGreater(max(places), 23.8)                           # all of it is heard first
        self.assertLess(places[-1], 8)

    def test_what_comes_after(self):
        def after(then, seconds=2.6):
            self.player.start(0.0)
            self.run_for(0.55)
            self.player.trigger(self.cue(self.b, start="now", then=then))
            return self.run_for(seconds)
        places = after("on")
        self.assertGreater(places[-1], 16)                              # on into the section that follows it in the song
        self.assertIsNone(self.player.cue)
        places = after("stop")
        self.assertIsNone(places[-1])
        self.assertFalse(self.player.playing)
        places = after("back")
        self.assertAlmostEqual(places[-1], 4.3, delta=0.5)              # where it had got to, two bars ago, and on from there
        self.assertIsNone(self.player.cue)

    def test_back_returns_to_a_triggered_loop(self):
        self.player.start(cue=self.cue(self.a))
        self.run_for(0.5)
        self.player.trigger(self.cue(self.b, start="bar", then="back"))
        self.run_for(1.5)
        self.player.trigger(self.cue(self.c, start="bar", then="back"))     # one on top of another goes back to the first
        self.run_for(4)
        self.assertLess(self.player.position, 8)
        self.assertEqual((self.player.cue.section, self.player.loop), (self.a.id, (0.0, 8.0)))

    def test_one_that_is_playing(self):
        self.player.start(cue=self.cue(self.b))
        self.run_for(0.5)
        self.player.trigger(self.cue(self.b, start="now", again="keep"))
        self.assertGreater(self.run_for(0.1)[-1], 10)
        self.player.trigger(self.cue(self.b, start="now", again="restart"))
        self.assertLess(self.run_for(0.1)[-1], 9)

    def test_it_stays_with_its_section_through_an_edit(self):
        self.player.start(cue=self.cue(self.b))
        self.run_for(0.5)
        was = self.player.position
        self.a.bars = 4
        self.player.retime(None)
        self.assertEqual(self.player.loop, (16.0, 24.0))
        self.assertAlmostEqual(self.run_for(0.3)[-1], was + 8 + 1.2, delta=0.15)
        self.player.trigger(self.cue(self.c))
        self.p.remove_section(self.b)
        self.player.retime(None)
        self.assertIsNone(self.player.cue)
        self.assertEqual(self.player.pending.section, self.c.id)        # what waits still has its turn
        self.run_for(1.2)
        self.assertEqual(self.player.cue.section, self.c.id)
        self.assertFalse(self.player.trigger(triggers.Cue(self.b.id)))

    def test_a_held_note_ends_where_the_section_does(self):
        self.p.set_cell(self.p.tracks[0], self.a, "note(0, step: 8, hold: 8)")
        self.player.start(0.0)
        self.run_for(0.5)
        self.assertEqual(sum(x[4] for x in self.player.log), 1)
        del self.server.sent[:]
        self.player.trigger(self.cue(self.b, start="now"))
        off = [d for d in self.server.sent if d.startswith(b"#bundle") and ("/n_set" in str(triggers.read(d))) and "gate" in str(triggers.read(d))]
        self.assertEqual(len(off), 1)
        self.assertEqual(len(self.server.over), 1)


@unittest.skipUnless(SCSYNTH, "scsynth is not installed")
class Sound(unittest.TestCase):
    def test_a_sound_gone_before_its_last_change(self):
        """Lesson 8 has plucked notes whose tone moves for longer than they ring: nothing is wrong, and nothing is said."""
        p = Project.load(Path(__file__).parent.parent / "examples/08-tape.tesserae")
        for t in p.tracks:
            t.gain = 0.0
        library, effects = instruments.for_project(p)
        try:
            server = audio.Server()
        except audio.AudioError as e:
            self.skipTest(str(e))
        try:
            player = audio.Player(p, Score(p, library, effects), library, server)
            player.start(0.0)
            end = time.time() + 2.5
            while time.time() < end:
                player.pump()
                time.sleep(0.01)
            self.assertEqual(server.failures, [])
            player.stop()
        finally:
            server.close()

    def test_nothing_is_late(self):
        """The sounds of the whole song are loaded before its first note has a time, so no message is sent after it was due."""
        p = Project.load(Path(__file__).parent.parent / "examples/27-undertow.tesserae")
        for t in p.tracks:
            t.gain = 0.0
        library, effects = instruments.for_project(p)
        try:
            server = audio.Server()
        except audio.AudioError as e:
            self.skipTest(str(e))
        late, send = [], server.send

        def sent(data):
            if data.startswith(b"#bundle"):
                due = struct.unpack_from(">Q", data, 8)[0] / (1 << 32) - audio.NTP
                if due > 1:
                    late.append(time.time() - due)
            send(data)
        server.send = sent
        try:
            for _ in range(4):                      # more than once only if the computer was busy with something else
                del late[:]
                server.loaded = {name: path for name, path in server.loaded.items() if name.startswith("tesserae")}
                player = audio.Player(p, Score(p, library, effects), library, server)
                player.start(0.0)
                player.pump()
                if max(late) < 0:
                    break
                player.stop()
            self.assertGreater(len(late), 20)
            self.assertLess(max(late), 0)
            self.assertLessEqual({t.instrument for t in p.tracks}, set(server.loaded))
            self.assertEqual(server.failures, [])
            player.stop()
        finally:
            server.close()

    def test_sections_come_and_go_cleanly(self):
        """With effects, buses, held notes and recordings about, nothing is asked of the server that it cannot do."""
        p = three(200)
        t = p.tracks[0]
        p.sections[1].code = "fx(\\hall, mix: 0.3)"
        p.set_cell(t, p.sections[0], "note(0, step: 8, hold: 8, amp: 0.5)")
        u = p.add_track("boustroTone")
        u.gain = 0.001
        u.code = "bus(\\b)"
        p.set_cell(u, p.sections[1], "note([0, 7], step: 1/4, hold: 3) | fx(\\ping, mix: 0.3)")
        p.set_cell(u, p.sections[2], "record(\\x, beats: 2) | rest(2) | replay(\\x, step: 2)")
        server = audio.Server()
        try:
            player = audio.Player(p, Score(p, LIBRARY), LIBRARY, server)
            player.start(0.0)
            for i, (section, start) in enumerate([(1, "now"), (2, "beat"), (0, "now"), (1, "bar"), (2, "now"), (1, "now"), (0, "beat")]):
                end = time.time() + 0.45
                while time.time() < end:
                    player.pump()
                    server.ask_levels()
                    time.sleep(0.01)
                player.trigger(triggers.cue_for(p, p.sections[section], start=start))
            end = time.time() + 1.5
            while time.time() < end:
                player.pump()
                server.ask_levels()
                time.sleep(0.01)
            self.assertEqual(server.failures, [])
            level = 20 * math.log10(max(server.peak(("track", t.id)), 1e-9))
            self.assertAlmostEqual(level, -66, delta=2)             # one long note, and none left over from before
            self.assertLess(server.peak(("track", u.id)), 1e-4)
            player.stop()
        finally:
            server.close()


try:
    from PySide6.QtWidgets import QApplication
    from tesserae import ui
except ImportError:
    ui = None


@unittest.skipUnless(ui, "PySide6 is not installed")
class Window(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.w = ui.Main(sound=False)
        self.w.tick.stop()
        self.w.adopt(three(), None)
        self.w.show()
        self.server = Nothing()
        self.server.alive = lambda: True
        self.server.peak = lambda key: None
        self.w.server = self.server
        self.w.player = audio.Player(self.w.project, self.w.score, LIBRARY, self.server)
        self.assertEqual(self.w.set_listening(True, 0), "")
        self.out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def tearDown(self):
        self.out.close()
        self.w.set_listening(False, triggers.PORT, False)
        self.w.stop()
        self.w.saved = self.w.project.to_json()
        self.w.close()
        self.w.deleteLater()

    def say(self, *args):
        self.out.sendto(message(*args), ("127.0.0.1", self.w.ear.port))
        time.sleep(0.03)
        self.w.pump()

    def test_messages_play_sections(self):
        w = self.w
        a, b, c = w.project.sections
        self.say("/tesserae/section", "Big Fight")
        self.assertTrue(w.player.playing)                                   # a song that is not playing starts with it
        self.assertEqual((w.player.cue.section, w.cue_words(b)), (b.id, "looping"))
        self.say("/tesserae/section", 3)
        self.assertEqual((w.cue_words(b), w.cue_words(c)), ("looping", "next, on the bar"))
        self.assertTrue(any("next, on the bar" in x["name"] for x in w.grid.access_items()[0]["kids"]))
        self.assertFalse(w.grid.grab().isNull())
        self.say("/tesserae/section", "Nowhere")
        self.assertIn("no section called Nowhere", w.ear_said)
        self.assertIn("no section called Nowhere", w.statusBar().currentMessage())
        self.say("/tesserae/section/Intro", "now")
        self.assertEqual(w.cue_words(a), "looping")
        w.select(("section", c.id))                                         # choosing another to work on does not move it
        self.assertEqual(w.player.loop, (0.0, 8.0))
        a.bars = 3
        w.changed(structure=True)
        self.assertEqual(w.player.loop, (0.0, 12.0))
        w.select(("section", a.id))
        w.loop_box.setChecked(True)                                         # a loop chosen by hand takes over
        self.assertIsNone(w.player.cue)
        self.assertEqual(w.cue_words(a), "looping")
        w.pump()
        self.assertEqual(w.cue_words(a), "")
        self.assertEqual(w.player.loop, w.loop_range())
        self.say("/tesserae/section", 3, "now", "on")                       # and gives way to the next trigger, even one
        self.assertFalse(w.loop_box.isChecked())                            # that goes on with the song
        self.assertIsNone(w.player.loop)
        w.refresh()
        self.assertIsNone(w.player.loop)
        w.loop_box.setChecked(True)
        self.assertEqual(w.player.loop, w.loop_range())
        w.player.trigger(triggers.cue_for(w.project, b, start="now", then="back"))
        w.pump()
        self.assertFalse(w.loop_box.isChecked())
        w.player.jump(w.player.until - 0.01)                                # when that is over, the loop is what plays again
        for _ in range(40):
            time.sleep(0.01)
            w.pump()
        self.assertTrue(w.loop_box.isChecked())
        self.assertEqual(w.player.loop, w.loop_range())
        w.select(("section", b.id))                                         # chosen while it was away: that is looped now
        self.say("/tesserae/section", 3, "now", "back")
        w.select(("section", a.id))
        w.player.jump(w.player.until - 0.01)
        for _ in range(40):
            time.sleep(0.01)
            w.pump()
        self.assertEqual(w.player.loop, (0.0, 12.0))
        self.say("/tesserae/section", 2, "now")
        self.assertFalse(w.loop_box.isChecked())
        self.say("/tesserae/stop")
        self.assertTrue(w.loop_box.isChecked())                             # as it was before anything was triggered
        self.assertFalse(w.player.playing)
        self.assertEqual(w.cue_words(b), "")
        self.say("/tesserae/play")
        self.assertTrue(w.player.playing)
        self.say("/tesserae/play")
        self.assertTrue(w.player.playing)

    def test_a_performance_that_has_it_less_often(self):
        """A new performance is drawn as the song starts, and may not play a section as often as the last one did."""
        w = self.w
        w.project.form = "Intro | Big_Fight | Intro | @"
        w.project.sections[1].name = "Big_Fight"
        w.project.indeterminate = True
        w.changed(structure=True)
        a = w.project.sections[0]

        def drawn():
            w.project.form = "Intro | @"
        w.new_performance = drawn
        w.trigger(a, triggers.cue_for(w.project, a, visit=1))
        self.assertFalse(w.player.playing)
        self.assertIn("as often", w.statusBar().currentMessage())

    def test_a_section_the_form_leaves_out(self):
        w = self.w
        w.project.form = "Intro | @"
        w.changed(structure=True)
        w.trigger(w.project.sections[2])
        self.assertIn("never plays Outro", w.statusBar().currentMessage())
        self.assertFalse(w.player.playing)

    def test_the_settings(self):
        w = self.w
        a, b, _ = w.project.sections
        d = ui.Triggers(w)
        undo = len(w.undo_stack)
        d.song["start"].setCurrentIndex(d.song["start"].findData("now"))
        self.assertEqual(w.project.cue, {"start": "now"})
        _, address, start, then = d.rows[b.id]
        address.setText("boss fight")
        address.editingFinished.emit()
        then.setCurrentIndex(then.findData("back"))
        self.assertEqual(b.cue, {"address": "/boss_fight", "then": "back"})
        self.assertEqual(len(w.undo_stack), undo + 3)
        other = d.rows[a.id][1]
        other.setText("/boss_fight")
        other.editingFinished.emit()
        self.assertEqual((a.cue, other.text()), ({}, ""))                   # one address, one section
        other.setText("/tesserae/stop")
        other.editingFinished.emit()
        self.assertEqual((a.cue, other.text()), ({}, ""))                   # and none of tesserae's own
        self.say("/boss_fight", 1)
        self.assertEqual(w.player.cue, triggers.Cue(b.id, 0, "now", "back"))
        self.say("/boss_fight", "<b>loud</b>")
        d.tell()
        self.assertEqual(d.came.textFormat(), ui.Qt.PlainText)              # shown as it came
        self.assertIn("/boss_fight <b>loud</b>", d.came.text())
        self.say("/boss_fight", 1)
        d.tell()
        self.assertIn("/boss_fight 1", d.came.text())
        self.assertIn(str(w.ear.port), d.where.text())
        d.song["start"].setCurrentIndex(d.song["start"].findData("bar"))
        self.assertEqual(w.project.cue, {})                                 # the usual is not written down
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as taken:
            taken.bind(("127.0.0.1", 0))
            d.port.setValue(taken.getsockname()[1])
            self.assertIn("in use", d.where.text())
            self.assertFalse(d.on.isChecked() or w.ear)
        d.close()
        w.undo()
        self.assertEqual(w.project.cue, {"start": "now"})


if __name__ == "__main__":
    unittest.main()
