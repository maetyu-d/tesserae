"""The stage: a window of its own for an audience, in the way live coders show their screens. It shows code, large, with
each instruction lit as it plays: the code being worked on, or while a song is followed every track's code for the
section sounding. Beside it is a field of blocks, a row for each track, which stand up as their notes sound and are as
tall as they were loud. Each note also sends a light cycle out over the floor, which leaves a wall of light behind it in
its track's colour: how far it runs is how loud the note was and how long it was held, how often it turns is how high
it was, and it never crosses a wall that is still alight, so a busy passage paints the window, or ends in crashes. Each
and there a wall puts out a branch over the open floor, which puts out branches half its size, and they theirs, down
to fine lines. That
idea is taken from Evan Raskob's TronCyclesPainting (pixelist.info); none of its code is here. The stage only shows: the
code is written in the main window, and nothing here changes the song."""
import heapq
import math
import time
from collections import deque
from dataclasses import dataclass

from PySide6.QtCore import QLineF, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (QAction, QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QRadialGradient, QRegion)
from PySide6.QtWidgets import QWidget

from . import depth, laser

SHOWS = ("both", "code", "blocks", "cycles", "lines", "depth", "laser")   # what is on the stage; lines: the trails, the notes they come
#                         from, and no words; depth: the trails in a space with a camera in it, which depth.py draws;
#                         laser: the same in beams of light, which laser.py draws
DEEP = "depth", "laser"
TRAILS = ("fade", "stay", "off")                # what becomes of the light cycles' walls
COLOURS = ("colour", "mono")                    # the tracks' own colours, or white on black
TEXTS = {"small": 34.0, "medium": 26.0, "large": 20.0}       # how many times the code's letters go into the height
INK, QUIET, WRONG = "#f4f4f4", "#9a9a9a", "#ff6b5e"
FADE = 0.9              # how fast a block sinks once its note is over, as a rate for each beat: a bar's notes stay in sight
TALL = 2.1              # the tallest block, in tiles
LOW = 0.08              # a note not sounding: a slab on the floor
GONE = 0.03             # a block with less of its note left than this has sunk
PACE = 0.012            # the least time between two pictures of the field, in seconds: under a screen's 1/60
LATCH = 0.4             # beats after a note starts in which its loudness is still being taken
UNHEARD = 0.75          # how loud a note is taken to be where nothing measures it
STEP = 0.125            # beats a light cycle takes to cross a tile
LIFE = (8, 52)          # the tiles a cycle runs for: the quietest note's, and the loudest's
AGAIN = 6               # tiles' worth of time before one that crashes sets out again, where its note is still held
WALL = 0.6              # how high the wall behind it stands, in tiles
TWIG = (1.3, 1.8, 2.4, 3.3)  # how long the branch a wall puts out may be, in tiles; each branch of a branch is half as long
SHY = 0.12              # how far short of a tile it may not enter a branch stops, in tiles
TWIGS = 4               # how many times over they branch: the first two stand as low walls, the rest lie on the floor
BURST = 0.75            # beats the flash lasts where one ends
FADES = {"fade": (0.25, 0.92, 64), "stay": (1.0, 0.975, float("inf"))}      # beats between one dimming of the walls and
#                         the next, what is left of their light each time, and the steps until a tile can be crossed again
FULL = 0.75             # how much of the floor walls that stay may cover before the oldest go
TURNS = ((1, 0), (0, -1), (-1, 0), (0, 1))


@dataclass(frozen=True)
class Row:
    """A track's row of the field."""
    name: str
    colour: str
    says: str = ""          # the instruction it is on
    level: float = None     # how loud it is now, 0 to 1; None where nothing measures it
    notes: tuple = ()       # (beat within the bar shown, beats held); a beat below 0 is in the bar before
    kick: bool = False      # whether it is a kick drum: seen in depth, its strokes spread over the floor


@dataclass(frozen=True)
class Panel:
    """Some code on the stage: the editor's, or one track's cell."""
    name: str = ""          # whose it is; nothing for the editor's
    colour: str = INK
    code: str = ""
    cursor: int = None      # where the typing is, as a place in the code; None for code that is only watched
    lit: tuple = ()         # (start, end, colour): the instructions sounding
    effects: tuple = ()     # (line, colour): the effects running
    problem: str = ""


@dataclass(frozen=True)
class Scene:
    """All the stage shows at a moment. Two that are equal look the same, so nothing is drawn again."""
    title: str = ""
    panels: tuple = ()
    rows: tuple = ()
    beats: float = 4.0      # the bar the field shows
    steps: int = 16         # and how many tiles across it is
    at: float = None        # the playhead's beat within that bar; None at rest
    origin: float = None    # the beat of the song that bar starts on
    form: tuple = ()        # (section name, whether it is the one playing)
    where: str = ""
    still: bool = False     # reduced motion: nothing rises or falls
    part: int = None        # which of the sections played this is, counted along the song
    tint: str = "#5b8cff"   # the section's colour

    def texts(self):
        """What is in words, which changes far less often than the field does."""
        return self.title, self.panels, self.form, self.where


def loudness(level):
    """A meter's place, 0 to 1 along its bar, as how tall a block is to stand: 0.2 at -36 dB and under, 1 at full scale."""
    return 0.2 + 0.8 * min(1.0, max(0.0, (54.0 * level - 12.0) / 36.0))


def shares(needs, total):
    """Lines of the window given to each piece of code: all it needs where there is room, and where there is not the
    short ones are shown whole and the long ones share what is left. Each has at least one."""
    given, left = [1] * len(needs), total
    for k, i in enumerate(sorted(range(len(needs)), key=lambda i: needs[i])):
        given[i] = max(1, min(needs[i], left // (len(needs) - k)))
        left -= given[i]
    return given


def mono(pixels):
    f = QFont("Menlo")
    f.setStyleHint(QFont.Monospace)
    f.setFixedPitch(True)
    f.setPixelSize(max(1, int(pixels)))
    return f


def shade(colour, by):
    """A colour brought towards black: by 1 it is itself."""
    return QColor(int(colour.red() * by), int(colour.green() * by), int(colour.blue() * by))


def wrapped(code, columns):
    """The code as the lines the stage shows: (line of the code, where the text starts in the code, the text, columns it
    is set in by). A line too long for the window carries on underneath, set in, broken after a | or a space."""
    out, start = [], 0
    for i, line in enumerate(code.split("\n")):
        at, indent = 0, 0
        while len(line) - at > columns - indent:
            room = columns - indent
            cut = line.rfind(" | ", at, at + room - 1)
            cut = cut + 3 if cut > at else line.rfind(" ", at, at + room) + 1
            cut = cut if cut > at else at + room
            out.append((i, start + at, line[at:cut], indent))
            at, indent = cut, min(2, columns - 1)
        out.append((i, start + at, line[at:], indent))
        start += len(line) + 1
    return out


def heights(row, scene):
    """How far each tile of a row stands: {column: (height from 0 to 1, the beat of the note standing there)}. A note
    stands at its full height while it is held and then sinks. One from the bar before is still sinking in this one."""
    out, at, n = {}, scene.at, scene.steps
    for beat, hold, *_ in row.notes:
        column = min(n - 1, int((beat % scene.beats) / scene.beats * n))
        if at is None:
            up = 0.0
        elif scene.still:                   # lit for the beat it starts in, and no more
            up = 1.0 if int(beat) == int(at) and beat >= 0 else 0.0
        else:
            age = at - beat
            up = 0.0 if age < 0 else 1.0 if age <= hold else math.exp(-FADE * (age - hold))
        if beat < 0 and up <= GONE:         # the bar before is only seen while something of it is left
            continue
        if column not in out or up > out[column][0]:
            out[column] = (up, beat)
    return out


class Stage(QWidget):
    """The window. It asks the main window for a Scene many times a second, and draws only when it has changed."""
    closed = Signal()

    def __init__(self, main, shows="both", colours="colour", text="medium", trails="fade"):
        super().__init__(None)
        self.main = main
        self.shows = shows if shows in SHOWS else "both"
        self.colours = colours if colours in COLOURS else "colour"
        self.text = text if text in TEXTS else "medium"
        self.trails = trails if trails in TRAILS else "fade"
        self.scene = Scene()
        self.firsts = {}            # for each piece of code, its first line on show when there is more than fits
        self.hits = {}              # (row, the beat of the song a note starts on) -> how loud it was
        self.heard_at = None        # the beat of the song last listened at
        self.laid = self.shape = None       # where the code's lines go, and the field's size: each (what it is of, it)
        self.ground = self.trail = self.open = None     # the grid, the trails' light, the tiles free to run on: the same
        self.cycles = []            # the light cycles running: each a dict
        self.sent = 0               # how many have set out
        self.glows = {}             # (colour, size, the screen's fineness) -> a cycle's light, drawn once
        self.bursts = []            # (beat, tile, row, whether it crashed): where cycles have just ended
        self.marks = deque()        # (step, from tile, to tile, row): the walls still alight, oldest first
        self.grown = {}             # one of those -> the branches it put out, where it put out any
        self.taken = {}             # tile -> the step a wall was last laid on it
        self.dimmed = None          # the last time the walls were dimmed, counted in dimmings
        self.part = None            # which section the walls were painted in
        self.fresh = None           # (a picture of the walls being made to take the other's place, the walls yet to go in it)
        self.old = None             # (a picture of walls being cleared away, the beat that began)
        self.dirty, self.all = QRegion(), False     # what has changed on screen since it was last drawn
        self.moved = QRegion()      # where the moving things were when it was last drawn
        self.named = None           # the rows' names and words as last drawn
        self.frames = 0             # how many times it has been drawn
        self.drawn_at = 0.0         # when the field last changed on screen
        self.trails_in_depth = depth.Trails()
        self.strips, self.tags = None, {}       # over them, the lines of words as pictures, and the names of tracks
        self.pane = None            # what draws those on the graphics card, in the window; False where nothing can
        self.darkroom = None        # and for a video
        self.floor = self.words = None      # the two pictures kept between frames: (what each is of, the picture)
        self.name_window()
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(480, 270)
        self.resize(960, 540)
        self.addActions([a for a in main.findChildren(QAction) if not a.shortcut().isEmpty()])     # the menus' keys work here too
        self.setAccessibleName("Stage")
        self.setAccessibleDescription("What the audience sees: the code, lit as it plays, and a block for each note.")

    # -- where it is -----------------------------------------------------------
    def present(self):
        """Show it: on the other screen and filling it where there are two, and as a window where there is one."""
        self.fit_pane(True)             # before it is on screen: its window is then made for the graphics card from the first
        home = self.main.screen()
        others = [s for s in QGuiApplication.screens() if s is not home]
        if others:
            self.setGeometry(others[0].geometry())
            self.showFullScreen()
            self.main.activateWindow()          # the typing stays where it was
        else:
            self.show()
            self.raise_()

    def set_full(self, on):
        if on != self.isFullScreen():
            self.showFullScreen() if on else self.showNormal()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.set_full(False) if self.isFullScreen() else self.close()
        elif e.key() in (Qt.Key_F, Qt.Key_F11):
            self.set_full(not self.isFullScreen())
        elif e.key() == Qt.Key_Space:
            self.main.toggle_play()
        else:
            super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, _):
        self.set_full(not self.isFullScreen())

    def closeEvent(self, e):
        e.accept()
        self.closed.emit()

    # -- what it shows -----------------------------------------------------------
    def name_window(self):
        """The title bar says nothing of the program or the song where the picture is not to."""
        self.setWindowTitle("Stage" if self.shows == "lines" else "tesserae — Stage")

    def choose(self, shows=None, colours=None, text=None, trails=None):
        self.shows = shows if shows in SHOWS else self.shows
        self.name_window()
        if colours in COLOURS and colours != self.colours:
            self.trails_in_depth.clear()
        self.colours = colours if colours in COLOURS else self.colours
        self.text = text if text in TEXTS else self.text
        if trails in TRAILS and trails != self.trails:
            self.trails = trails
            self.forget()
        self.fit_pane(self.isVisible())
        self.update()

    def frame(self):
        """Many times a second: take what there is to show, and draw again only the part of the window that has changed.
        Most frames that is the blocks standing, the playhead and a tile or two of trail."""
        if not self.isVisible():
            return
        scene, was = self.main.stage_scene(), self.scene
        if scene == was:
            return
        self.scene = scene
        self.hear(scene)
        if self.shows in DEEP:               # all of it moves
            (self.pane or self).update()
            return
        now = time.monotonic()
        if scene.texts() != was.texts():        # the words are shown at once: the typing must not lag
            self.all = True
        elif now - self.drawn_at < PACE:        # the field is drawn no oftener than a screen shows it
            return
        self.drawn_at = now
        names = [(r.name, r.says) for r in scene.rows]
        if self.all or self.floor_of() != (self.floor and self.floor[0]):       # a new bar, or another shape
            self.update()
        else:
            if names != self.named:
                self.update(self.names_rect())
            self.update(self.moved.united(self.moving()).united(self.dirty))
        self.moved, self.named, self.dirty, self.all = self.moving(), names, QRegion(), False

    def hear(self, scene):
        """Take how loud each note is while it starts: its block keeps that height, however the track goes on. And send
        a light cycle out from each note as it starts, and move those running."""
        if scene.at is None or scene.origin is None:
            return self.forget()
        now, before = scene.origin + scene.at, self.heard_at
        if before is None or now < before - 1e-6:
            self.trails_in_depth.clear()
        if before is not None and now < before - 1e-6:          # gone back: a loop, or played again
            self.clear(now)
            self.hits.clear()
            before = None
        if before is None:                  # just started: a note right at the start has only just sounded
            before = now - STEP
        if self.trails == "stay" and scene.part != self.part and self.part is not None:
            self.clear(now)                 # each section has a clean floor to paint
        self.heard_at, self.part = now, scene.part
        if self.shows in DEEP:
            return self.hear_in_depth(scene, before, now)
        for y, row in enumerate(scene.rows):
            for beat, hold, *more in row.notes:
                if row.level is not None and 0 <= scene.at - beat <= max(hold, LATCH):
                    key = (y, round(scene.origin + beat, 3))
                    self.hits[key] = max(self.hits.get(key, 0.0), row.level)
                if before < scene.origin + beat <= now:
                    self.spawn(y, beat, hold, more[0] if more else None)
        if len(self.hits) > 800:
            self.hits = {k: v for k, v in self.hits.items() if k[1] > now - 3 * scene.beats}
        self.run(now)

    # -- in depth ------------------------------------------------------------------------
    def hear_in_depth(self, scene, before, now):
        """Each note that has started since draws the next piece of its track's line. Those of a chord have a line each."""
        trails, levels = self.trails_in_depth, [None if r.level is None else loudness(r.level) for r in scene.rows]
        started = []
        for y, row in enumerate(scene.rows):
            chord = {}
            for beat, hold, *more in sorted(row.notes, key=lambda n: (n[0], -(n[2] if len(n) > 2 and n[2] is not None else 0))):
                at = scene.origin + beat
                if before < at <= now:
                    chord[round(at, 3)] = voice = chord.get(round(at, 3), -1) + 1
                    if voice < depth.VOICES:
                        started.append((at, y, voice, hold, more[0] if more else None))
        for at, y, voice, hold, pitch in sorted(started, key=lambda s: s[:3]):
            row, loud = scene.rows[y], UNHEARD if levels[y] is None else levels[y]
            trails.note(y, voice, at, hold, pitch, loud, self.hue(row.colour), self.trails == "stay")
            if row.kick and not voice and not scene.still:
                trails.kick(at, loud)
        trails.move(now, levels, self.hue(scene.tint), scene.still)

    def fit_pane(self, make=False):
        """Have the graphics card draw the stage in depth, where there is one and that is what is shown. The pane is not
        to be made while the window is on its way to the screen, or the window stays black."""
        if make and self.shows in DEEP and self.pane is None:
            self.pane = depth.window(self) or False
        if self.pane:
            self.pane.setGeometry(self.rect())
            self.pane.setVisible(self.shows in DEEP)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit_pane()

    def draw_depth_words(self, p):
        """Over the picture in depth: the lines of words, and the names of tracks that have just come in. They are drawn in a
        few dots, with no smoothing, and made larger by a whole number, as the picture is. With lasers they are smooth, as it is."""
        s, w, h, fine = self.scene, self.width(), self.height(), p.device().devicePixelRatioF()
        if self.shows == "laser":
            size = min(w, h) / 42 * {"small": 0.75, "medium": 1.0, "large": 1.35}[self.text]
            return laser.words(p, w, h, s, self.trails_in_depth, max(10.0, size), self.hue, QColor(INK), QColor(QUIET))
        large = max(1, round(depth.dots(round(w * fine), round(h * fine)) * {"small": 0.5, "medium": 0.75, "large": 1.0}[self.text])) / fine
        of = s.title, s.where, s.form, w, h, large
        if not self.strips or self.strips[0] != of:         # they change once a beat at most, so they are kept as pictures
            self.strips = of, depth.captions(s, math.floor(w / large), QColor(INK), QColor(QUIET))
        top, foot = self.strips[1]
        put = lambda x, y, strip: p.drawPixmap(QRectF(round(x * fine) / fine, round(y * fine) / fine, strip.width() * large, strip.height() * large),
                                               strip, QRectF(strip.rect()))
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        put(0, 5 * large, top)
        put(0, h - (depth.LINE + 5) * large, foot)
        for x, y, name, row, bright in self.trails_in_depth.names(w, h, s.rows, depth.LETTER * large / 0.62):
            colour = self.hue(s.rows[row].colour)
            key = name, colour.lighter(125).name() if bright > 0.6 else colour.darker(150).name()       # it goes in steps
            if key not in self.tags:
                if len(self.tags) > 200:
                    self.tags.clear()
                self.tags[key] = depth.tag(name, QColor(key[1]))
            if bright > 0.2:
                put(x, y - 10 * large, self.tags[key])

    def sketch_depth(self, p):
        (laser if self.shows == "laser" else depth).sketch(p, self.width(), self.height(), self.trails_in_depth)

    def paint_depth(self):
        """The stage in depth where it is not the window's own pane that draws it: in a video, or with no graphics card."""
        if self.darkroom is None:
            try:
                if QGuiApplication.platformName() in ("offscreen", "minimal"):
                    raise RuntimeError("there is nothing here to draw on the graphics card with")
                self.darkroom = depth.Darkroom()
            except RuntimeError:
                self.darkroom = False
        p = QPainter(self)
        try:
            if self.darkroom:
                fine = self.devicePixelRatioF()
                picture = self.darkroom.picture(self.trails_in_depth, round(self.width() * fine), round(self.height() * fine), self.shows)
                p.drawImage(QRectF(self.rect()), picture)
            else:
                self.sketch_depth(p)
            self.draw_depth_words(p)
        finally:
            p.end()

    def forget(self):
        """Nothing is playing: no note has been heard, and no wall is alight. Seen in depth, what the song drew stays to be
        looked at until it is played again."""
        if self.marks or self.cycles or self.old:
            self.all = True
        self.hits.clear()
        self.cycles, self.bursts, self.taken, self.grown = [], [], {}, {}
        self.trail = self.fresh = self.dimmed = self.heard_at = self.old = self.part = None
        self.marks.clear()

    # -- the light cycles --------------------------------------------------------------
    def clear(self, now):
        """The walls go, over a beat, and the floor is free again."""
        if self.marks and self.trail and self.trail[0] == self.trail_of():
            self.old = (self.trail[1], now)
        self.cycles, self.bursts, self.taken, self.trail, self.fresh, self.all = [], [], {}, None, None, True
        self.grown = {}
        self.marks.clear()

    def fading(self):
        """How the walls fade, as FADES has it, or None where there are to be no light cycles."""
        if self.scene.still or self.shows in ("code", *DEEP) or self.trails == "off" and self.shows not in ("cycles", "lines"):
            return None
        return FADES["stay" if self.trails == "stay" else "fade"]

    def spawn(self, y, beat, hold, pitch):
        """A cycle sets out from a note's tile; a chord's go different ways. Nothing is left to chance, so a song paints
        much the same picture each time it is played. A high note's turns often and a low one's runs long and straight.
        Some turn always to one hand, and wind round; the others turn to each in turn, and climb across the floor."""
        s = self.scene
        if not self.fading() or not self.geometry_of():
            return
        born = s.origin + beat
        seed = y * 7919 + int(round(born * 8)) * 104729
        others = sum(1 for c in self.cycles if c["row"] == y and abs(c["born"] - born) < 1e-6)
        straight = 3 + y % 4 if pitch is None else max(2, min(9, int(round(9 - (float(pitch) - 30) * 7 / 60.0))))
        self.sent += 1
        self.cycles.append(dict(row=y, born=born, at=(self.column(beat), y), to=None, way=(seed + others) % 4, gone=0,
                                hand=1 if (seed // 4) % 2 else 3, weaves=(seed // 8) % 3 > 0, straight=straight, ran=0,
                                held=int(hold / STEP), n=self.sent, home=(self.column(beat), y), out=0))

    def run(self, now):
        """Move the cycles, in the order they would have moved however often the screen is drawn. One goes straight on
        until it is due to turn, or something is in its way; with nowhere to go it crashes. A louder note's runs further,
        and each runs for as long as its note is held, setting out again if it crashes before that. And dim the walls as time passes."""
        s, g, fading = self.scene, self.geometry_of(), self.fading()
        if not g or not fading:
            if self.marks or self.cycles:
                self.clear(now)
                self.old = None
            return
        every, left, clears = fading
        free, lying = self.free_tiles(), self.lying()
        coming = [(c["born"] + c["gone"] * STEP, c["n"], c) for c in self.cycles]
        heapq.heapify(coming)
        full = False                    # whether a note has found no floor to start on
        while coming and coming[0][0] <= now:
            when, n, c = heapq.heappop(coming)
            step = int(when / STEP + 1e-6)
            if c["to"]:                             # it has crossed a tile: its wall stands there now
                self.marks.append((step, c["at"], c["to"], c["row"]))
                twigs = c.pop("twigs", None)
                c.pop("shaped", None)
                if twigs:
                    self.grown[self.marks[-1]] = twigs
                self.light(g, c["at"], c["to"], c["row"], twigs)
                c["at"], c["to"] = c["to"], None
            if c["out"] > c["gone"]:                # it has crashed, and is waiting to set out again
                c["gone"] += 1
                heapq.heappush(coming, (c["born"] + c["gone"] * STEP, n, c))
                continue
            self.taken[c["at"]] = step
            heard = self.hits.get((c["row"], round(c["born"], 3)))
            heard = s.rows[c["row"]].level if heard is None and c["row"] < len(s.rows) else heard
            life = LIFE[0] + int((LIFE[1] - LIFE[0]) * (UNHEARD if heard is None else loudness(heard)))
            if self.trails == "stay":               # shorter, so that a section's have room to stand together
                life //= 2
            if c["gone"] >= max(life, c["held"]):
                self.bursts.append((when, c["at"], c["row"], False))
                continue
            opened = lambda to: to in free and (to not in self.taken or step - self.taken[to] > clears)
            if c["gone"] == c["out"]:
                c["at"] = self.way_out(c["home"], opened)
                self.taken[c["at"]] = step
            x, y = c["at"]
            on, turn, back = c["way"], (c["way"] + c["hand"]) % 4, (c["way"] + 3 * c["hand"]) % 4
            ways = (turn, on, back) if c["ran"] >= c["straight"] else (on, turn, back)
            if c["gone"] == c["out"]:               # setting out, it may go any way there is
                ways += ((c["way"] + 2) % 4,)
            ways = [(way, (x + TURNS[way][0], y + TURNS[way][1])) for way in ways]
            ways = [(way, to) for way, to in ways if opened(to)]
            if not ways:
                full = full or not c["gone"]
                if c["gone"] != c["out"] or not c["gone"]:
                    self.bursts.append((when, c["at"], c["row"], True))
                if c["gone"] + AGAIN < c["held"]:   # its note is still held: it is to try again
                    c["at"], c["ran"], c["out"] = c["home"], 0, c["gone"] + AGAIN
                    heapq.heappush(coming, (when, n, c))
                continue
            way, to = next((found for found in ways if found[1] not in lying), ways[0])     # round the notes, if it can
            if way != c["way"]:
                c["way"], c["ran"] = way, 0
                if c["weaves"]:
                    c["hand"] = 4 - c["hand"]
            c["to"], c["gone"], c["ran"] = to, c["gone"] + 1, c["ran"] + 1
            self.taken[to] = step
            c["twigs"] = self.twigs(c["at"], to, c["row"], opened)
            heapq.heappush(coming, (c["born"] + c["gone"] * STEP, n, c))
        self.cycles = sorted((c for _, _, c in coming), key=lambda c: c["n"])
        self.bursts = [b for b in self.bursts if now - b[0] < BURST]
        step = int(now / STEP)
        while self.marks and step - self.marks[0][0] > clears:
            self.grown.pop(self.marks.popleft(), None)
        if self.trails == "stay" and len(self.marks) > 40 and (full or len(self.marks) > FULL * len(free)):   # the oldest third goes
            keep = list(self.marks)[len(self.marks) // 3:]
            running, grown = self.cycles, self.grown
            self.clear(now)
            self.marks.extend(keep)
            self.grown = {mark: grown[mark] for mark in keep if mark in grown}
            self.cycles = running
            for at, a, b, _ in keep:
                self.taken[a] = self.taken[b] = at
            for c in running:
                self.taken[c["at"]] = self.taken[c["to"] or c["at"]] = step
        elif len(self.taken) > 6000:
            self.taken = {k: v for k, v in self.taken.items() if step - v <= clears}
        if self.old:
            self.all = True
            if now - self.old[1] >= 1.0:
                self.old = None
        dim = int(now / every)
        ready = self.trail and self.trail[0] == self.trail_of()
        if not ready:
            self.fresh = None
        elif self.dimmed is not None and dim > self.dimmed:
            for picture in self.pictures():
                q = QPainter(picture)
                try:
                    q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
                    q.fillRect(self.rect(), QColor(0, 0, 0, int(round(255 * left ** min(8, dim - self.dimmed)))))
                finally:
                    q.end()
            self.all = True
            if self.trails != "stay" and dim // 16 != self.dimmed // 16:
                self.fresh = (self.layer(True), deque(self.marks))      # so make it again from those still alight
        self.dimmed = dim
        if self.fresh:                  # a few at each frame, so that none of them takes long
            picture, waiting = self.fresh
            some = [waiting.popleft() for _ in range(min(24, len(waiting)))]
            self.stand(picture, g, [m for m in some if step - m[0] <= clears], step, fading)
            if picture is self.trail[1]:
                self.all = True
            if not waiting:
                self.trail, self.fresh, self.all = (self.trail[0], picture), None, True

    def way_out(self, tile, opened, far=9):
        """Where a cycle sets out from: its note's own tile, or where that is walled in, the nearest open floor."""
        beside = lambda at: [(at[0] + dx, at[1] + dy) for dx, dy in TURNS]
        if any(opened(to) for to in beside(tile)):
            return tile
        seen, edge = {tile}, [tile]
        for _ in range(far):
            edge = [to for at in edge for to in beside(at) if to not in seen and not seen.add(to)]
            for at in edge:
                if opened(at) and any(opened(to) for to in beside(at)):
                    return at
        return tile

    def tile_rect(self, g, tile, tiles=1.3):
        """The part of the window something of a cycle's on a tile may reach over."""
        middle = self.place(g, tile[0] + .5, tile[1] + .5)
        return QRectF(middle.x() - tiles * g[0], middle.y() - (tiles + 0.3) * g[0],
                      2 * tiles * g[0], (2 * tiles + 0.3) * g[0]).toAlignedRect()

    def trail_of(self):
        return self.geometry_of(), self.width(), self.height(), self.devicePixelRatioF(), self.colours

    def light(self, g, a, b, row, twigs=None):
        """Stand a tile of wall, from the middle of one tile to the middle of the next, in the picture of the walls, and
        any branches it has put out."""
        if not (self.trail and self.trail[0] == self.trail_of()):
            self.all = True             # the picture is made again, with this in it, when the window is next drawn
            return
        for picture in self.pictures():
            q = QPainter(picture)
            try:
                self.wall(q, g, (a[0] + .5, a[1] + .5), (b[0] + .5, b[1] + .5), row)
                self.draw_twigs(q, g, twigs, row)
            finally:
                q.end()
        self.dirty = self.dirty.united(self.tile_rect(g, a)).united(self.tile_rect(g, b)).united(self.twig_rect(g, twigs))

    def pictures(self):
        """The pictures the walls are in: the one shown, and any being made to take its place."""
        shown = self.trail[1]
        return [shown, self.fresh[0]] if self.fresh and self.fresh[0] is not shown else [shown]

    def stand(self, picture, g, marks, step, fading):
        """Stand many tiles of wall in a picture, each as bright as it would by now have been left. Those that run on
        from one another, and have been dimmed as often, are drawn as one, which is far quicker."""
        every, together, twigs = max(1, int(round(fading[0] / STEP))), {}, {}
        for mark in marks:
            at, a, b, row = mark
            along = 0 if a[0] != b[0] else 1
            together.setdefault((row, at // every, along, a[1 - along]), []).append(min(a[along], b[along]))
            if mark in self.grown:
                twigs.setdefault((row, at // every), []).extend(self.grown[mark])
        q = QPainter(picture)
        try:
            for (row, dims, along, across), starts in together.items():
                strength = fading[1] ** max(0, step // every - dims)
                starts.sort()
                first = last = starts[0]
                for at in starts[1:] + [None]:
                    if at is not None and at <= last + 1:
                        last = at
                        continue
                    ends = (first + .5, across + .5), (last + 1.5, across + .5)
                    self.wall(q, g, *(ends if along == 0 else [end[::-1] for end in ends]), row, strength)
                    first = last = at
            for (row, dims), some in twigs.items():
                self.draw_twigs(q, g, some, row, fading[1] ** max(0, step // every - dims))
        finally:
            q.end()

    def wall(self, p, g, a, b, row, strength=1.0):
        """A piece of a wall of light: a glow along the floor, a sheet one can see through, and a bright edge along the
        top. Light adds to light, so it does not matter which piece is drawn first."""
        colour = self.hue(self.scene.rows[row].colour if row < len(self.scene.rows) else INK)

        def ink(alpha):
            c = QColor(colour)
            c.setAlphaF(alpha * strength)
            return c
        size = g[0]
        foot, top = (self.place(g, *a), self.place(g, *b)), (self.place(g, *a, WALL), self.place(g, *b, WALL))
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        p.setPen(QPen(ink(0.16), max(3.0, size * 0.5), Qt.SolidLine, Qt.FlatCap))
        p.drawLine(*foot)
        p.setPen(Qt.NoPen)
        p.setBrush(ink(0.34 if a[0] != b[0] else 0.24))             # one way it faces the light more than the other
        p.drawPolygon(QPolygonF([foot[0], foot[1], top[1], top[0]]))
        p.setPen(QPen(ink(0.95), max(1.5, size / 11.0), Qt.SolidLine, Qt.FlatCap))
        p.drawLine(*top)
        p.restore()

    def twigs(self, a, b, row, opened):
        """The branches that the tile of wall between two tiles puts out: [(how many branchings in, from, to)], in tiles.
        One wall in eight puts one out, at a right angle to it and a few tiles long. At its end and half way along it
        another leaves it, half as long, to one side and the other, and so on down to fine lines. Which side, where and how long are fixed by where
        the wall is and whose it is. A branch stops short of any tile that is not open: one with a wall still alight on
        it, or under the code. A cycle that comes later goes through branches as if they were not there."""
        along, own = 0 if a[0] != b[0] else 1, (a, b)
        x, y = min(a[0], b[0]), min(a[1], b[1])
        h = (x * 73856093 ^ y * 19349663 ^ (along + 1) * 83492791 ^ (row + 1) * 2654435761) & 0xffffffff
        h = ((h ^ h >> 13) * 0x5bd1e995) & 0xffffffff
        h ^= h >> 15
        if h % 8:
            return []
        out = []

        def reach(x, y, dx, dy, long):
            """How far a branch gets before the next tile is one it may not enter."""
            at, way, gone = (x if dx else y), dx or dy, 0.0
            while True:
                edge = math.floor(at) + 1 if way > 0 else math.ceil(at) - 1
                if gone + abs(edge - at) > long:
                    return long
                gone, at = gone + abs(edge - at), edge
                tile = (edge if way > 0 else edge - 1, math.floor(y)) if dx else (math.floor(x), edge if way > 0 else edge - 1)
                if tile not in own and not opened(tile):
                    return gone - SHY

        def grow(x, y, dx, dy, long, depth, k):
            long = reach(x, y, dx, dy, long)
            if long < 0.05:
                return
            out.append((depth, (x, y), (x + dx * long, y + dy * long)))
            if depth + 1 < TWIGS:
                hand = 1 if h >> k % 29 & 1 else -1
                grow(x + dx * long, y + dy * long, -dy * hand, dx * hand, long / 2, depth + 1, 2 * k + 1)        # at its end
                grow(x + dx * long / 2, y + dy * long / 2, dy * hand, -dx * hand, long / 2, depth + 1, 2 * k + 2)    # and half way
        side, at, long = (1 if h >> 4 & 1 else -1), (0.3, 0.7)[h >> 5 & 1], TWIG[(h >> 6) % len(TWIG)]
        if along == 0:
            grow(x + .5 + at, y + .5, 0, side, long, 0, 7)
        else:
            grow(x + .5, y + .5 + at, side, 0, long, 0, 7)
        return out

    def twig_rect(self, g, twigs):
        """The part of the window some branches are in."""
        if not twigs:
            return QRect()
        ends = [self.place(g, *end) for _, a, b in twigs for end in (a, b)]
        xs, ys = [e.x() for e in ends], [e.y() for e in ends]
        return QRectF(min(xs), min(ys) - WALL * g[0], max(xs) - min(xs), max(ys) - min(ys) + WALL * g[0]).toAlignedRect().adjusted(-3, -3, 3, 3)

    def shaped(self, g, twigs):
        """Branches as they are drawn, worked out once: for each depth of branching, [(how much it faces the light, a
        sheet)] for those that stand, and the lines along their tops, or along the floor."""
        out = []
        for depth in range(TWIGS):
            some = [(a, b) for at, a, b in twigs if at == depth]
            if some:
                high = WALL / 2 ** (depth + 1) if depth < 2 else 0.0
                sheets = [((0.26 if a[0] != b[0] else 0.18) / (depth + 1),
                           QPolygonF([self.place(g, *a), self.place(g, *b), self.place(g, *b, high), self.place(g, *a, high)]))
                          for a, b in some] if high else []
                out.append((depth, sheets, [QLineF(self.place(g, *a, high), self.place(g, *b, high)) for a, b in some]))
        return out

    def of_cycle(self, g, c):
        """A running cycle's branches as they are drawn, and the part of the window they are in: kept while it crosses a tile."""
        twigs = c.get("twigs")
        if not twigs:
            return None
        if c.get("shaped", (None,))[0] != (g, id(twigs)):
            c["shaped"] = ((g, id(twigs)), self.shaped(g, twigs), self.twig_rect(g, twigs))
        return c["shaped"]

    def draw_twigs(self, p, g, twigs, row, strength=1.0, shaped=None):
        """Draw branches: the first as a wall half as high as the one it leaves, the next half as high again, and those
        after as lines of light on the floor, each finer and fainter than the last. Light adds to light here too."""
        if not twigs or strength <= 0:
            return
        colour, size = self.hue(self.scene.rows[row].colour if row < len(self.scene.rows) else INK), g[0]

        def ink(alpha):
            c = QColor(colour)
            c.setAlphaF(min(1.0, alpha * strength))
            return c
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        for depth, sheets, lines in shaped or self.shaped(g, twigs):
            p.setPen(Qt.NoPen)
            for facing, sheet in sheets:
                p.setBrush(ink(facing))
                p.drawPolygon(sheet)
            p.setPen(QPen(ink(0.8 * 0.75 ** depth), max(0.8, size / (16.0 + 6.0 * depth)), Qt.SolidLine, Qt.FlatCap))
            p.drawLines(lines)
        p.restore()

    def walls(self):
        """The picture of the walls, made again from those still alight where the window or the field has changed."""
        of, g = self.trail_of(), self.geometry_of()
        if not (self.trail and self.trail[0] == of):
            self.trail = (of, self.layer(True))
            fading = self.fading()
            if g and self.marks and fading:
                marks = list(self.marks)        # the newest at once; the rest follow over the next frames, if it is playing
                newest = marks[-60:] if self.heard_at is not None and len(marks) > 90 else marks
                self.stand(self.trail[1], g, newest, int(self.heard_at / STEP) if self.heard_at is not None else marks[-1][0], fading)
                if len(newest) < len(marks):
                    self.fresh = (self.trail[1], deque(reversed(marks[:-60])))
        return self.trail[1]

    def ahead(self, c):
        """Where a cycle is just now, between two tiles."""
        x, y = c["at"]
        if not c["to"] or self.heard_at is None:
            return x + .5, y + .5
        part = min(1.0, max(0.0, (self.heard_at - c["born"]) / STEP - (c["gone"] - 1)))
        return x + .5 + (c["to"][0] - x) * part, y + .5 + (c["to"][1] - y) * part

    def draw_cycle(self, p, g, c):
        """The cycle itself, in its own light, and the wall it is just laying."""
        x, y = self.ahead(c)
        a = g[0]
        colour = self.hue(self.scene.rows[c["row"]].colour if c["row"] < len(self.scene.rows) else INK)
        self.wall(p, g, (c["at"][0] + .5, c["at"][1] + .5), (x, y), c["row"])
        kept = c["to"] and self.of_cycle(g, c)
        if kept:                        # the branches of the wall it is laying come up as it crosses the tile
            self.draw_twigs(p, g, c["twigs"], c["row"], abs(x - c["at"][0] - .5) + abs(y - c["at"][1] - .5), kept[1])
        middle, glow = self.place(g, x, y, 0.2), self.glow(colour, a * 1.05)
        p.drawPixmap(middle - QPointF(a * 1.05, a * 1.05), glow)
        p.setPen(Qt.NoPen)
        long, wide = (.36, .13) if TURNS[c["way"]][0] else (.13, .36)
        if self.shows != "lines":
            self.box(p, g, x - long, x + long, y - wide, y + wide, 0.36, QColor(INK), 1.0)

    def glow(self, colour, size):
        """A round light in a colour: a picture kept for each, since many are drawn at every frame."""
        fine = self.devicePixelRatioF()
        of = (colour.rgb(), round(size, 2), fine)
        if of not in self.glows:
            if len(self.glows) > 60:
                self.glows.clear()
            picture = QPixmap(max(1, round(2 * size * fine)), max(1, round(2 * size * fine)))
            picture.setDevicePixelRatio(fine)
            picture.fill(QColor(0, 0, 0, 0))
            light = QRadialGradient(QPointF(size, size), size)
            for at, alpha in ((0.0, 0.75), (0.35, 0.28), (1.0, 0.0)):
                ink = QColor(colour)
                ink.setAlphaF(alpha)
                light.setColorAt(at, ink)
            q = QPainter(picture)
            q.setRenderHint(QPainter.Antialiasing)
            q.setPen(Qt.NoPen)
            q.setBrush(light)
            q.drawEllipse(QPointF(size, size), size, size)
            q.end()
            self.glows[of] = picture
        return self.glows[of]

    def draw_burst(self, p, g, burst):
        """Where a cycle has ended: a ring spreading over the floor, and if it crashed, pieces thrown up out of it."""
        when, (x, y), row, crashed = burst
        gone = min(1.0, max(0.0, (self.heard_at - when) / BURST))
        ink = self.hue(self.scene.rows[row].colour if row < len(self.scene.rows) else INK)
        ink.setAlphaF((1.0 - gone) * (0.95 if crashed else 0.5))
        x, y, r = x + .5, y + .5, 0.2 + (0.9 if crashed else 0.45) * gone
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(ink, max(1.5, g[0] / 12.0)))
        p.drawPolygon(QPolygonF([self.place(g, x + r * i, y + r * j) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]))
        if crashed and self.shows != "lines":
            p.setPen(Qt.NoPen)
            pieces, size = QPainterPath(), g[0] * 0.11 * (1.0 - 0.6 * gone)
            for i in range(8):
                out = gone * (0.7 + 0.35 * (i % 3))
                at = self.place(g, x + out * math.cos(i * math.pi / 4), y + out * math.sin(i * math.pi / 4),
                                WALL + (1.1 + 0.3 * (i % 2)) * gone - 1.9 * gone * gone)
                pieces.addPolygon(QPolygonF([at + QPointF(-size, 0), at + QPointF(0, -size), at + QPointF(size, 0), at + QPointF(0, size)]))
            p.fillPath(pieces, ink)

    def lying(self):
        """The tiles with a note on them: a cycle goes round those."""
        s = self.scene
        return {(self.column(b), y) for y, row in enumerate(s.rows) for b, *_ in row.notes if b >= 0}

    def free_tiles(self):
        """The tiles a cycle may run on: those of the floor, carried on past the field over the whole window, that are
        in sight and not under the code or the lines of words."""
        g = self.geometry_of()
        lay = self.lay()
        of = (g, self.width(), self.height(), lay["ends"], self.shows == "lines")
        if self.open and self.open[0] == of:
            return self.open[1]
        a, b, ox, oy = g
        w, h, small, pitch = self.width(), self.height(), self.small(), lay["pitch"]
        if self.shows == "lines":       # there are no words to keep clear of
            small = 0.0
        found = set()
        for x, y in self.tiles_in_sight(g):
            sx, sy = ox + (x + y + 1) * a, oy + (y - x) * b
            if a < sx < w - a and small * 3 + b < sy < h - small * 3 - b and \
                    not any(sx < ex + a and ey - pitch - b < sy < ey + a for ex, ey in lay["ends"]):
                found.add((x, y))
        self.open = (of, found)
        return found

    def tiles_in_sight(self, g):
        """Every tile of the floor, carried on in all directions, that the window could show."""
        a, b, ox, oy = g
        corners = [(((sx - ox) / a - (sy - oy) / b) / 2.0, ((sx - ox) / a + (sy - oy) / b) / 2.0)
                   for sx in (0, self.width()) for sy in (0, self.height())]
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        return [(x, y) for x in range(int(min(xs)) - 1, int(max(xs)) + 2) for y in range(int(min(ys)) - 1, int(max(ys)) + 2)]

    def hue(self, colour):
        return QColor(INK if self.colours == "mono" else colour)

    def unit(self):
        """The height of the code's letters in pixels: everything else is sized from the window too."""
        return max(9.0, min(self.height(), self.width()) / TEXTS[self.text])

    def small(self):
        return max(10.0, min(self.height() / 46.0, self.width() / 46.0, self.unit()))

    def layer(self, clear):
        fine = self.devicePixelRatioF()
        picture = QPixmap(max(1, round(self.width() * fine)), max(1, round(self.height() * fine)))
        picture.setDevicePixelRatio(fine)
        picture.fill(QColor(0, 0, 0, 0 if clear else 255))
        return picture

    def paintEvent(self, e):
        self.frames += 1
        if self.shows in DEEP:
            return None if self.pane else self.paint_depth()
        look = (self.width(), self.height(), self.devicePixelRatioF(), self.shows, self.colours, self.text)
        of = self.floor_of()
        if self.shows != "code" and (not self.floor or self.floor[0] != of):       # the floor and the notes lying on it
            self.floor = (of, self.layer(False) if self.shows == "lines" else self.grid().copy())
            q = QPainter(self.floor[1])
            try:
                self.draw_floor(q)
            finally:
                q.end()
        if not self.words or self.words[0] != (look, self.scene.texts()):          # the code, and the lines of words
            self.words = ((look, self.scene.texts()), self.layer(True))
            q = QPainter(self.words[1])
            try:
                q.setRenderHint(QPainter.Antialiasing)
                if self.shows == "both" or self.shows == "code":
                    self.draw_code(q)
                if self.shows != "lines":
                    self.draw_lines(q)
            finally:
                q.end()
        p = QPainter(self)
        try:
            if self.shows == "code":
                p.fillRect(self.rect(), QColor("#000000"))
            else:
                p.drawPixmap(0, 0, self.floor[1])
                if self.old and self.heard_at is not None:
                    p.setOpacity(max(0.0, 1.0 - (self.heard_at - self.old[1])))
                    p.drawPixmap(0, 0, self.old[0])
                    p.setOpacity(1.0)
                if self.marks:
                    p.drawPixmap(0, 0, self.walls())
                p.setRenderHint(QPainter.Antialiasing)
                self.draw_moving(p, e.region().intersects(self.names_rect()))
            p.drawPixmap(0, 0, self.words[1])
        finally:
            p.end()

    def grid(self):
        """The floor's lines, carried on over the whole window: a picture kept until the field changes shape."""
        g = self.geometry_of()
        of = (g, self.width(), self.height(), self.devicePixelRatioF())
        if not (self.ground and self.ground[0] == of):
            self.ground = (of, self.layer(False))
            if g:
                q = QPainter(self.ground[1])
                try:
                    q.setRenderHint(QPainter.Antialiasing)
                    q.setPen(QPen(QColor("#161616"), 1))
                    tiles = self.tiles_in_sight(g)
                    xs, ys = [t[0] for t in tiles], [t[1] for t in tiles]
                    for x in range(min(xs), max(xs) + 2):
                        q.drawLine(self.place(g, x, min(ys)), self.place(g, x, max(ys) + 1))
                    for y in range(min(ys), max(ys) + 2):
                        q.drawLine(self.place(g, min(xs), y), self.place(g, max(xs) + 1, y))
                finally:
                    q.end()
        return self.ground[1]

    # -- the field -------------------------------------------------------------------
    def geometry_of(self):
        """The field's (tile half-width, tile half-height, x and y of its far-left corner), or None with nothing to show.
        It sits at the bottom right and is as large as the window allows without running under the code: its far edge
        slopes, so short lines of code leave it most of the window. With no code on show it has the window."""
        s, w, h = self.scene, self.width(), self.height()
        if not s.rows or self.shows == "code":
            return None
        ends = self.lay()["ends"]
        n, r, small = s.steps, len(s.rows), self.small()
        name = (max(len(row.name) for row in s.rows) + 1.5) * small * 0.62       # the rows' names, at its near left
        of = (w, h, self.shows, self.text, n, r, name, ends)
        if self.shape and self.shape[0] == of:
            return self.shape[1]
        edge, foot, head = small * 1.6, small * 3.2, small * 3.0

        def fits(a):
            b, ox = a / 2.0, w - edge - (n + r) * a
            oy = h - foot - r * b
            if ox - name < edge * 0.5 or oy - n * b - TALL * a < head:
                return False
            for x, y in ends:           # no line of code may reach under it
                if x >= ox - name and y > (oy - b - small if x < ox else oy - (min(x, ox + n * a) - ox) / 2.0 - TALL * a * 0.85):
                    return False
            return True
        low, high = w * 0.36 / (n + r), w * (0.4 if self.shows in ("cycles", "lines") else 1.0) / (n + r)
        if fits(low):                   # the largest that fits; where none does, the smallest, with the code over it
            for _ in range(20):
                mid = (low + high) / 2.0
                low, high = (mid, high) if fits(mid) else (low, mid)
        a = low
        b, ox = a / 2.0, w - edge - (n + r) * a
        oy = h - foot - r * b
        if self.shows in ("blocks", "cycles"):      # with the window to itself, it sits in the middle
            ox -= (ox - name - edge * 0.5) / 2.0
            oy -= (oy - n * b - TALL * a - head) / 2.0
        elif self.shows == "lines":                 # and with no names beside it, in the very middle
            ox, oy = (w - (n + r) * a) / 2.0, (h + (n - r) * b) / 2.0
        self.shape = (of, (a, b, ox, oy))
        return self.shape[1]

    def place(self, g, x, y, z=0.0):
        a, b, ox, oy = g
        return QPointF(ox + (x + y) * a, oy + (y - x) * b - z * a)

    def field_rect(self):
        g = self.geometry_of()
        if not g:
            return self.rect()
        top = g[3] - self.scene.steps * g[1] - TALL * g[0] - 4
        return QRect(0, int(top), self.width(), self.height() - int(top))      # its rows' names reach to the left edge

    def names_rect(self):
        g = self.geometry_of()
        if not g:
            return QRect()
        a, b, ox, oy = g
        return QRect(0, int(oy - 2), int(ox + len(self.scene.rows) * a) + 2, int(len(self.scene.rows) * b + b + 6))

    def floor_of(self):
        """What the picture of the floor depends on: it is made again only when one of these changes."""
        s = self.scene
        return (self.geometry_of(), self.devicePixelRatioF(), self.shows, self.colours, self.text, s.steps, s.beats,
                s.still, tuple((r.colour, tuple(sorted({self.column(b) for b, *_ in r.notes if b >= 0}))) for r in s.rows))

    def column(self, beat):
        s = self.scene
        return min(s.steps - 1, int((beat % s.beats) / s.beats * s.steps))

    def rise(self, up, loud=UNHEARD):
        """How far a block stands, in tiles, and how bright it is, from how much of its note is left and how loud it was."""
        return (0.28 if self.scene.still or self.shows == "cycles" else LOW + (TALL - LOW) * up * loud), 0.32 + 0.68 * up

    def tile(self, p, g, x, y, colour, up=0.0):
        """A note with no height, where only the lines are shown: what its line sets out from. An outline, filled with
        light while it sounds."""
        at = QPolygonF([self.place(g, x + i, y + j) for i, j in ((.1, .1), (.9, .1), (.9, .9), (.1, .9))])
        p.setBrush(shade(colour, 0.2 + 0.8 * up))
        p.setPen(QPen(shade(colour, 0.5 + 0.5 * up), max(1.0, g[0] / 16.0)))
        p.drawPolygon(at)
        p.setPen(Qt.NoPen)

    def block(self, p, g, x, y, z, colour, bright):
        self.box(p, g, x + .1, x + .9, y + .1, y + .9, z, colour, bright)

    def box(self, p, g, x0, x1, y0, y1, z, colour, bright):
        at = lambda *where: self.place(g, *where)
        for points, by in (([at(x0, y0), at(x0, y1), at(x0, y1, z), at(x0, y0, z)], 0.4),
                           ([at(x0, y1), at(x1, y1), at(x1, y1, z), at(x0, y1, z)], 0.62),
                           ([at(x0, y0, z), at(x1, y0, z), at(x1, y1, z), at(x0, y1, z)], 1.0)):
            p.setBrush(shade(colour, by * bright))
            p.drawPolygon(QPolygonF(points))

    def draw_floor(self, p):
        """The tiles of the floor, and on them every note of the bar, lying flat until it sounds."""
        s, g = self.scene, self.geometry_of()
        if not g:
            return
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        n, r = s.steps, len(s.rows)
        per_beat = n / s.beats
        lying = [{self.column(b) for b, *_ in row.notes if b >= 0} for row in s.rows]
        for x in range(n - 1, -1, -1):          # from the far side to the near
            on_beat = abs(x / per_beat - round(x / per_beat)) < 1e-6
            for y in range(r):
                if self.shows == "lines":
                    if x in lying[y]:
                        self.tile(p, g, x, y, self.hue(s.rows[y].colour))
                elif x in lying[y]:
                    z, bright = self.rise(0.0)
                    self.block(p, g, x, y, z, self.hue(s.rows[y].colour), bright)
                else:
                    p.setBrush(QColor("#1d1d1d" if on_beat else "#101010"))
                    p.drawPolygon(QPolygonF([self.place(g, x + .1, y + .1), self.place(g, x + .9, y + .1),
                                             self.place(g, x + .9, y + .9), self.place(g, x + .1, y + .9)]))

    def standing(self):
        """The blocks standing above the floor now: (column, row, how much of the note is left, how loud it was), far
        ones first. A note is as loud as its track was while it started."""
        s = self.scene
        if s.at is None:
            return []
        found = []
        for y, row in enumerate(s.rows):
            for x, (up, beat) in heights(row, s).items():
                if up > GONE:
                    heard = self.hits.get((y, round(s.origin + beat, 3))) if s.origin is not None else None
                    heard = row.level if heard is None else heard
                    found.append((x, y, up, UNHEARD if heard is None else loudness(heard)))
        return sorted(found, key=lambda f: (-f[0], f[1]))

    def moving(self):
        """The parts of the window holding what moves from frame to frame: the playhead, the standing blocks, the light
        cycles and the flashes where they end."""
        s, g = self.scene, self.geometry_of()
        if not g or s.at is None:
            return QRegion()
        a, b = g[0], g[1]
        x = s.at / s.beats * s.steps
        ends = self.place(g, x, 0), self.place(g, x, len(s.rows))
        found = QRegion(QRectF(ends[0], ends[1]).normalized().adjusted(-a / 6, -a / 6, a / 6, a / 6).toAlignedRect().adjusted(-2, -2, 2, 2))
        blocks = QRectF()
        for x, y, _, _ in self.standing():
            left, right = self.place(g, x, y), self.place(g, x + 1, y + 1)
            blocks = blocks.united(QRectF(left.x(), left.y() - b - TALL * a, right.x() - left.x(), 2 * b + TALL * a))
        if not blocks.isEmpty():
            found = found.united(blocks.toAlignedRect().adjusted(-2, -2, 2, 2))
        for c in self.cycles:
            found = found.united(self.tile_rect(g, c["at"]).united(self.tile_rect(g, c["to"] or c["at"])))
            kept = self.of_cycle(g, c)
            if kept:
                found = found.united(kept[2])
        for _, tile, _, crashed in self.bursts:
            found = found.united(self.tile_rect(g, tile, 2.4 if crashed else 1.3))
        return found

    def draw_moving(self, p, names=True):
        """Over the floor: the playhead, the blocks standing, and each row's name. With no code on show, what its track
        is playing is written beside the name."""
        s, g = self.scene, self.geometry_of()
        if not g:
            return
        a, b = g[0], g[1]
        if s.at is not None and self.shows != "lines":
            x = s.at / s.beats * s.steps
            p.setPen(QPen(QColor(INK), max(1.5, a / 14)))
            p.drawLine(self.place(g, x, 0), self.place(g, x, len(s.rows)))
        p.setPen(Qt.NoPen)
        things = [(-x, y, 0, (x, y, up, loud)) for x, y, up, loud in self.standing()]
        for c in self.cycles:
            if c["out"] > c["gone"]:            # crashed, and yet to set out again
                continue
            x, y = self.ahead(c)
            things.append((-math.floor(x), math.floor(y), 1, c))
        for _, _, kind, it in sorted(things, key=lambda t: t[:3]):       # the far ones first, so the near stand before them
            if kind:
                self.draw_cycle(p, g, it)
            else:
                x, y, up, loud = it
                z, bright = self.rise(up, loud)
                p.setPen(Qt.NoPen)
                if self.shows == "lines":
                    self.tile(p, g, x, y, self.hue(s.rows[y].colour), up)
                    continue
                self.block(p, g, x, y, z, self.hue(s.rows[y].colour), bright)
        for burst in self.bursts if self.heard_at is not None else ():
            self.draw_burst(p, g, burst)
        if not names or self.shows == "lines":
            return
        size = max(9.0, min(b * 0.82, self.small()))
        p.setFont(mono(size))
        fm = QFontMetricsF(p.font())
        for y, row in enumerate(s.rows):
            end = self.place(g, 0, y + 0.5)
            right, base = end.x() - size * 0.7, end.y() + b * 0.5 + size * 0.35
            p.setPen(self.hue(row.colour))
            p.drawText(QPointF(right - fm.horizontalAdvance(row.name), base), row.name)
            room = right - fm.horizontalAdvance(row.name + "  ") - size
            if row.says and self.shows == "blocks" and room > fm.horizontalAdvance("abc…"):
                says = fm.elidedText(row.says, Qt.ElideRight, room)
                p.setPen(QColor(QUIET))
                p.drawText(QPointF(right - fm.horizontalAdvance(row.name + "  " + says), base), says)

    # -- the code --------------------------------------------------------------------
    def lay(self):
        """Where each line of the code goes: {"size", "letter", "pitch", "left", "lines", "problems", "ends"}. A line is
        (panel, y, x, the line of its code, where its text starts in the code, the text, whether it is the panel's first on
        show, whether more of the panel follows unseen). ends is where each ends, at its right and its foot, which is what
        the field keeps clear of. Several pieces of code share the height; one with more lines than its share shows the
        part being typed in or sounding."""
        s, w, h = self.scene, self.width(), self.height()
        panels = s.panels if self.shows in ("both", "code") else ()
        of = (w, h, self.shows, self.text, panels)
        if self.laid and self.laid[0] == of:
            return self.laid[1]
        small, n = self.small(), len(panels)
        top = small * 3.4
        room = h - top - small * 3.4
        size = self.unit() * (0.8 if n > 1 else 1.0)       # every track's code at once is set a little smaller
        size = max(8.0, min(size, room / (1.75 * (n + 0.45 * (n - 1)))) if n else size)
        fm = QFontMetricsF(mono(size))
        letter, pitch, left = fm.horizontalAdvance("m"), size * 1.75, self.unit() * 1.3
        gap = pitch * 0.45
        gutter = (max(len(q.name) for q in panels) + 2) * letter if any(q.name for q in panels) else 0.0
        wide = w - left if self.shows == "code" else w * (0.46 if n > 1 else 0.66)
        columns = max(8, int((wide - left - gutter) / letter))
        wraps = [wrapped(q.code, columns) for q in panels]
        given = shares([len(x) + (1 if q.problem else 0) for x, q in zip(wraps, panels)],
                       max(n, int((room - gap * (n - 1)) / pitch))) if n else []
        lines, problems, ends, y = [], [], [], top
        for k, (q, parts) in enumerate(zip(panels, wraps)):
            rows = max(1, given[k] - (1 if q.problem else 0))
            keep = q.cursor if q.cursor is not None else q.lit[0][0] if q.lit else None
            if keep is not None:
                keep = max((j for j, (_, start, _, _) in enumerate(parts) if start <= keep), default=0)
            first = self.firsts.get((q.name, len(q.code)), 0)
            if len(parts) <= rows:
                first = 0
            elif keep is not None:      # keep that on show, moving no further than it takes
                first = max(min(first, keep), keep - rows + 1)
            first = max(0, min(first, max(0, len(parts) - rows)))
            self.firsts = {(q.name, len(q.code)): first, **{key: v for key, v in self.firsts.items() if key[0] != q.name}}
            # The field is to keep its size while the code scrolls, so a piece that scrolls is as wide as its widest line.
            widest = max((indent + len(text) for _, _, text, indent in parts), default=0) + 4 if len(parts) > rows else None
            for j, (i, start, text, indent) in enumerate(parts[first:first + rows], first):
                x = left + gutter + indent * letter
                more = j == first + rows - 1 and j < len(parts) - 1
                lines.append((k, y, x, i, start, text.replace("\t", " "), j == first, more))
                ends.append((round(x + (len(text) + 1.5) * letter if widest is None else left + gutter + widest * letter),
                             round(y + pitch)))
                y += pitch
            if q.problem:
                problems.append((y, left + gutter, q.problem.split("\n")[0]))
                ends.append((round(w * 0.7), round(y + pitch)))
                y += pitch
            y += gap
        if gutter:                      # the names down the left are to be kept clear of too
            ends += [(round(left + gutter), e[1]) for e in ends]
        self.laid = (of, dict(size=size, letter=letter, pitch=pitch, left=left, lines=lines, problems=problems,
                              ends=tuple(ends)))
        return self.laid[1]

    def draw_code(self, p):
        s, w = self.scene, self.width()
        lay = self.lay()
        letter, pitch, left = lay["letter"], lay["pitch"], lay["left"]
        font = mono(lay["size"])
        fm = QFontMetricsF(font)
        back = QColor(0, 0, 0, 205)
        notes = {}                      # where each line's comment begins, for each panel
        for k, q in enumerate(s.panels):
            at = 0
            for i, line in enumerate(q.code.split("\n")):
                notes[k, i] = at + line.find("//") if "//" in line else None
                at += len(line) + 1
        typing = {k: max((line[4] for line in lay["lines"] if line[0] == k and line[4] <= q.cursor), default=None)
                  for k, q in enumerate(s.panels) if q.cursor is not None}       # the line each cursor is on
        p.setFont(font)
        for k, y, x0, i, start, text, heads, more in lay["lines"]:
            q = s.panels[k]
            base = y + (pitch - 2 + fm.ascent() - fm.descent()) / 2
            mine = typing.get(k) == start
            if text or mine:
                p.fillRect(QRectF(x0 - letter * 0.5, y, (len(text) + 1) * letter, pitch - 2), back)
            if heads and q.name:                # whose code it is
                p.fillRect(QRectF(left - letter * 0.5, y, (len(q.name) + 1) * letter, pitch - 2), back)
                p.setPen(self.hue(q.colour))
                p.drawText(QPointF(left, base), q.name)
            if i in dict(q.effects):            # an effect running: a bar in its colour beside the line that asks for it
                p.fillRect(QRectF(x0 - letter * 1.1, y, letter * 0.35, pitch - 2), self.hue(dict(q.effects)[i]))
            inks = [QUIET if notes[k, i] is not None and start + c >= notes[k, i] else INK for c in range(len(text))]
            for a, b, colour in q.lit:          # the instructions sounding, on their colours
                lo, hi = max(a - start, 0), min(b - start, len(text))
                if hi > lo:
                    p.fillRect(QRectF(x0 + lo * letter, y, (hi - lo) * letter, pitch - 2), self.hue(colour))
                    inks[lo:hi] = ["#000000"] * (hi - lo)
            c = 0
            while c < len(text):                # each run of one colour at a stroke
                end = c
                while end < len(text) and inks[end] == inks[c]:
                    end += 1
                if text[c:end].strip():
                    p.setPen(QColor(inks[c]))
                    p.drawText(QPointF(x0 + c * letter, base), text[c:end])
                c = end
            if more:                            # there is more of it than is shown
                p.setPen(QColor(QUIET))
                p.drawText(QPointF(x0 + (len(text) + 1) * letter, base), "…")
            if mine:                            # where the typing is
                p.fillRect(QRectF(x0 + (q.cursor - start) * letter, y + 2, max(2.0, letter * 0.16), pitch - 6), QColor(INK))
        if lay["problems"]:
            p.setFont(mono(self.small() * 1.15))
            fm = QFontMetricsF(p.font())
            for y, x, words in lay["problems"]:
                words = fm.elidedText(words, Qt.ElideRight, w * 0.7 - x)
                p.fillRect(QRectF(x - letter * 0.5, y, fm.horizontalAdvance(words) + letter, pitch - 2), back)
                p.setPen(QColor(WRONG))
                p.drawText(QPointF(x, y + (pitch - 2 + fm.ascent() - fm.descent()) / 2), words)

    # -- the lines along the top and bottom --------------------------------------
    def draw_lines(self, p):
        s, w, h = self.scene, self.width(), self.height()
        size = self.small()
        p.setFont(mono(size))
        fm = QFontMetricsF(p.font())
        left = self.unit() * 1.3
        p.setPen(QColor(QUIET))
        p.drawText(QPointF(left, size * 1.9), fm.elidedText(s.title, Qt.ElideRight, w - 2 * left))
        base = h - size * 1.1
        where = s.where
        p.setPen(QColor(INK))
        p.drawText(QPointF(w - left - fm.horizontalAdvance(where), base), where)
        x, room = left, w - 2 * left - fm.horizontalAdvance(where) - size * 2
        for i, (name, playing) in enumerate(s.form):
            words = name + ("" if i == len(s.form) - 1 else " · ")
            wide = fm.horizontalAdvance(words)
            if x + wide > left + room:
                p.setPen(QColor(QUIET))
                p.drawText(QPointF(x, base), "…")
                break
            if playing:
                p.fillRect(QRectF(x - size * 0.3, base - fm.ascent() - 1, fm.horizontalAdvance(name) + size * 0.6, fm.height() + 2), QColor(INK))
            p.setPen(QColor("#000000" if playing else QUIET))
            p.drawText(QPointF(x, base), name)
            p.setPen(QColor(QUIET))
            p.drawText(QPointF(x + fm.horizontalAdvance(name), base), words[len(name):])
            x += wide
