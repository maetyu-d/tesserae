"""The stage in depth: the light cycles' trails in a space with a camera going slowly round it, drawn as the
games consoles of the early 1990s drew: in large dots with hard edges, few shades and nothing smoothed, and of few flat faces.

Each track has a line of its own (each note of a chord has one, up to VOICES), and every note it plays draws the next piece:
a longer note runs further, a tune that turns turns its line, and a louder note is brighter. A line does not run through
another that is still alight: where there is no way round it climbs over. The floor is in the section's colour, and each
stroke of a kick spreads out over it. The louder the song, the nearer the camera.
A line is the lit top of a low wall, and at its end, while it sounds, is a slim dart that lights the floor round it.

Trails is what there is to show, worked out from the notes and nothing else, so a song draws the same each time. Light draws
it, on the graphics card: a piece of a line is handed over once, with the beats it is drawn between, and from then on only
the time changes, so a picture costs the program next to nothing. It is drawn in few dots, and then made larger by a whole
number. Where there is no graphics card, sketch( ) draws it plainly."""
import math
import random
from array import array
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QImage, QOffscreenSurface, QOpenGLContext, QPainter, QPen, QPixmap, QSurfaceFormat

REACH = 16              # how far from the middle a line may go, in tiles
RISE = 1.25             # how high it climbs to go over another
FLOORS = 7              # how many times over it may
WALL = 0.8              # how tall the wall under a line is
OFF = WALL              # how far over the floor the lowest run: their walls stand on it
VOICES = 3              # the most lines one track has: one for each note of a chord
PIECES = 950            # about how many pieces are alight at once, shared among the tracks playing
FEW, MANY = 16, 80      # and the least and the most one line has of them
STAY = 5000             # as many as that, where trails are to stay
ROOM = 6000             # pieces the graphics card has room for
GOING = 6.0             # beats a piece takes to go out
LATCH = 0.4             # beats after a note starts in which how loud it is is still being taken
NEVER = 1e9
TURN = 0.036            # how far round the camera goes in a beat
CALM = 7.0              # beats it takes to come most of the way nearer, or to draw back
WAYS = ((1, 0), (0, 1), (-1, 0), (0, -1))
NAMED = (0.5, 7.0, 2.0) # beats a track's name takes to come up when it comes in, is there, and takes to go
SIZE = 16               # the numbers kept for each piece
HEADS = 128             # the most ends of lines that are shown sounding
LAMPS = 24              # the most darts that light the floor
SWING = 0.16            # beats a dart takes to come round where its line turns
RANGES = ((58.0, 40, 6.0, 3.6), (84.0, 34, 11.0, 9.0), (125.0, 42, 16.0, 14.0))
#                         mountains: how far from the middle, how many, how wide and how tall, at most


class Line:
    """One track's line, or one voice of it."""
    __slots__ = ("row", "at", "floor", "way", "hand", "ran", "straight", "pitch", "up", "last", "entered", "pieces", "loud")

    def __init__(self, row, at, way, hand, straight):
        self.row, self.at, self.way, self.hand, self.straight = row, at, way, hand, straight
        self.floor = self.ran = self.up = 0
        self.pitch = None
        self.last = self.entered = -NEVER
        self.pieces, self.loud = deque(), 0.0


class Piece:
    __slots__ = ("slot", "a", "b", "start", "end", "cells", "row", "loud")


class Trails:
    """What there is to show."""

    def __init__(self):
        self.data = array("f", bytes(4 * SIZE * ROOM))
        self.whole = True               # all of it is to be handed over, and not only what has changed
        self.angle = 0.6
        self.clear()

    def clear(self):
        self.lines, self.taken, self.young = {}, {}, []
        self.fresh, self.free, self.going = set(), deque(range(ROOM)), deque()
        self.top = 0                    # how many places have been used
        self.kicks = deque(maxlen=4)
        self.now, self.near = None, 0.25
        self.tint = QColor("#5b8cff")
        self.glow = [self.tint.redF(), self.tint.greenF(), self.tint.blueF()]
        self.data[:] = array("f", bytes(4 * SIZE * ROOM))
        self.whole = True

    def put(self, slot, *numbers, at=0):
        self.data[slot * SIZE + at:slot * SIZE + at + len(numbers)] = array("f", numbers)
        self.fresh.add(slot)

    # -- a note ------------------------------------------------------------------------
    def line(self, row, voice):
        if (row, voice) not in self.lines:
            turn, far = (row * 3 + voice) * 2.399963, 3.0 + (row * 5 + voice * 3) % 9      # spread as seeds are in a sunflower
            at = int(round(far * math.cos(turn))), int(round(far * math.sin(turn)))
            self.lines[row, voice] = Line(row, at, (row + voice) % 4, 1 if (row + voice) % 2 else 3, 3 + row % 4)
            self.lines[row, voice].floor = (row * 2 + voice) % 5        # they begin at different heights, to pass over and under
        return self.lines[row, voice]

    def clear_run(self, line, way, floor, far):
        """How many tiles are free that way, up to `far`."""
        (x, z), (dx, dz) = line.at, WAYS[way]
        for i in range(1, far + 1):
            x, z = x + dx, z + dz
            if x * x + z * z > REACH * REACH or (x, z, floor) in self.taken:
                return i - 1
        return far

    def note(self, row, voice, beat, hold, pitch, loud, colour, stay=False):
        """A track has played a note: its line goes on by a piece."""
        line = self.line(row, voice)
        if line.pieces and line.pieces[-1].end > beat:      # the last was still on its way, and is there now
            line.pieces[-1].end = beat
            self.put(line.pieces[-1].slot, beat, at=7)
        if beat - line.last > 8.0:
            line.entered = beat
        line.last = beat
        far = 1 if hold < 0.4 else 2 if hold < 1.1 else 3 if hold < 2.5 else 5
        up = 0 if pitch is None or line.pitch is None else (pitch > line.pitch) - (pitch < line.pitch)
        way = line.way
        if up and line.up and up != line.up:        # the tune has turned, and so does its line
            way = (way + (1 if up > 0 else 3)) % 4
        elif line.ran >= line.straight:
            way, line.hand = (way + line.hand) % 4, 4 - line.hand
        line.pitch, line.up = pitch, up or line.up
        found = None
        for floor in [line.floor] + [f for f in range(FLOORS) if f != line.floor]:
            if abs(floor - line.floor) > 1:
                continue
            for turn in (0, line.hand, 4 - line.hand):
                run = self.clear_run(line, (way + turn) % 4, floor, far)
                if run:
                    found = (way + turn) % 4, floor, run
                    break
            if found:
                break
        if not found:                   # shut in: over whatever is there, towards the middle
            x, z = line.at
            way = (2 if x > 0 else 0) if abs(x) >= abs(z) else (3 if z > 0 else 1)
            found = way, min(FLOORS - 1, line.floor + 1), 1
        way, floor, run = found
        line.ran = line.ran + run if way == line.way else run
        line.way = way
        (x, z), (dx, dz) = line.at, WAYS[way]
        piece = Piece()
        piece.cells = [(x + dx * i, z + dz * i, floor) for i in range(1, run + 1)]
        for cell in piece.cells:
            self.taken[cell] = self.taken.get(cell, 0) + 1
        piece.a = float(x), OFF + line.floor * RISE, float(z)
        piece.b = float(x + dx * run), OFF + floor * RISE, float(z + dz * run)
        piece.start, piece.end = beat, beat + max(0.1, min(hold, 4.0))
        piece.row, piece.loud, line.loud = row, loud, loud
        line.at, line.floor = (x + dx * run, z + dz * run), floor
        if not self.free:
            self.retire(max(self.lines.values(), key=lambda l: len(l.pieces)), beat)
            self.free.append(self.going.popleft()[1])
        piece.slot = self.free.popleft()
        self.top = max(self.top, piece.slot + 1)
        line.pieces.append(piece)
        self.young.append(piece)
        self.put(piece.slot, *piece.a, piece.start, *piece.b, piece.end, colour.redF(), colour.greenF(), colour.blueF(), loud, NEVER, 0, 0, 0)
        if stay:
            while sum(len(l.pieces) for l in self.lines.values()) > STAY:
                self.retire(max(self.lines.values(), key=lambda l: len(l.pieces)), beat)
        else:
            playing = sum(1 for l in self.lines.values() if beat - l.last < 32.0)
            while len(line.pieces) > max(FEW, min(MANY, PIECES // max(1, playing))):
                self.retire(line, beat)

    def retire(self, line, beat):
        """A line's oldest piece goes out."""
        piece = line.pieces.popleft()
        for cell in piece.cells:
            if self.taken.get(cell, 0) > 1:
                self.taken[cell] -= 1
            else:
                self.taken.pop(cell, None)
        self.put(piece.slot, beat, at=12)
        self.going.append((beat, piece.slot))

    # -- the time --------------------------------------------------------------------
    def move(self, now, levels, tint, still=False):
        """It is now this beat of the song. levels: how loud each track is, 0.2 to 1, or None where nothing is heard."""
        passed = 0.0 if self.now is None else max(0.0, min(4.0, now - self.now))
        self.now = now
        for piece in self.young:
            level = levels[piece.row] if piece.row < len(levels) else None
            if level is not None and level > piece.loud and now - piece.start <= LATCH:
                piece.loud = level
                self.put(piece.slot, level, at=11)
        self.young = [p for p in self.young if now - p.start <= LATCH]
        while self.going and now - self.going[0][0] > GOING:
            slot = self.going.popleft()[1]
            self.put(slot, *([0.0] * SIZE))
            self.free.appendleft(slot)      # the first to be used again, so that the card has no more to go through than it needs
        loudest = sorted((v for v in levels if v is not None), reverse=True)[:5]
        want = min(1.0, max(0.0, (sum(loudest) / max(1, len(loudest)) - 0.2) / 0.55)) if loudest else 0.4
        part = 1.0 - math.exp(-passed / CALM)
        self.near += (want - self.near) * part
        self.tint = tint
        for i, v in enumerate((tint.redF(), tint.greenF(), tint.blueF())):     # one section's colour runs into the next's
            self.glow[i] += (v - self.glow[i]) * (1.0 - math.exp(-passed / 1.5))
        if not still:
            self.angle = (self.angle + TURN * passed) % (2 * math.pi)

    def kick(self, beat, loud):
        self.kicks.append((beat, loud))

    def heads(self):
        """Where each line has got to, while it sounds: [(line, place, how bright)]."""
        found = []
        for line in self.lines.values():
            if not line.pieces or self.now is None:
                continue
            piece = line.pieces[-1]
            part = min(1.0, max(0.0, (self.now - piece.start) / max(1e-6, piece.end - piece.start)))
            bright = math.exp(-0.9 * max(0.0, self.now - piece.end)) * (0.4 + 0.6 * piece.loud)
            if bright > 0.03:
                found.append((line, tuple(a + (b - a) * part for a, b in zip(piece.a, piece.b)), bright))
        return found

    def heading(self, line):
        """Which way the dart at a line's end points, coming round from the way it did."""
        def way(piece):
            d = [b - a for a, b in zip(piece.a, piece.b)]
            return [v / (math.hypot(*d) or 1.0) for v in d]
        new, part = way(line.pieces[-1]), (self.now - line.pieces[-1].start) / SWING
        if part >= 1.0 or len(line.pieces) < 2:
            return new
        part = max(0.0, part) ** 0.5
        mixed = [a + (b - a) * part for a, b in zip(way(line.pieces[-2]), new)]
        size = math.hypot(*mixed)
        return [v / size for v in mixed] if size > 0.1 else new

    # -- the camera -------------------------------------------------------------------
    def camera(self, w, h):
        """(cos, sin of its bearing, how far off and how high it is, pixels to a tile one tile away, the middle's height)."""
        return (math.cos(self.angle), math.sin(self.angle), 30.0 - 6.0 * self.near, 10.5 + 1.0 * self.near,
                min(1.02 * h, 0.72 * w), h * 0.5 - min(0.33 * h, 0.27 * w))

    def seen(self, place, camera, w):
        """Where a place is in the picture: (x, y, how far off), or None behind the camera."""
        c, s, away, high, f, middle = camera
        x, y, z = place
        far = x * s + z * c + away
        return None if far < 0.8 else (w / 2.0 + (x * c - z * s) * f / far, middle + (high - y) * f / far, far)

    def names(self, w, h, rows, size):
        """The names of tracks that have just come in, each beside its line: [(x, y, name, row, how bright)]."""
        found, kept, camera = [], [], self.camera(w, h)
        rise, stay, fall = NAMED
        for line, place, _ in sorted(self.heads(), key=lambda q: -q[0].entered):
            age = self.now - line.entered
            bright = min(1.0, age / rise, (rise + stay + fall - age) / fall)
            if bright <= 0 or line.row >= len(rows) or line is not self.lines.get((line.row, 0)):
                continue
            at = self.seen(place, camera, w)
            if not at:
                continue
            box = QRectF(at[0] + size, at[1] - size * 1.5, size * 0.62 * len(rows[line.row].name), size * 1.4)
            if not QRectF(0, size * 3, w, h - size * 6).contains(box) or any(box.intersects(b) for b in kept):
                continue
            kept.append(box)
            found.append((box.x(), box.bottom() - size * 0.3, rows[line.row].name, line.row, bright))
        return found


def sketch(p, w, h, trails):
    """The same picture drawn plainly, without the graphics card: in the same few dots, with lines for the floor."""
    big = dots(w, h)
    small = QImage(max(1, math.ceil(w / big)), max(1, math.ceil(h / big)), QImage.Format_RGB32)
    q = QPainter(small)
    try:
        sketch_small(q, small.width(), small.height(), trails)
    finally:
        q.end()
    p.drawImage(QRectF(0, 0, small.width() * big, small.height() * big), small)


def sketch_small(p, w, h, trails):
    p.fillRect(QRectF(0, 0, w, h), QColor("#030209"))
    camera = trails.camera(w, h)

    def stroke(a, b, colour, alpha, wide):
        a, b = trails.seen(a, camera, w), trails.seen(b, camera, w)
        if a and b:
            far = (a[2] + b[2]) / 2.0
            alpha *= math.exp(-max(0.0, far - 10.0) / 22.0)
            if alpha > 0.02:
                ink = QColor(colour)
                ink.setAlphaF(min(1.0, alpha))
                p.setPen(QPen(ink, max(1.0, wide * camera[4] / far), Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(a[0], a[1]), QPointF(b[0], b[1]))
    for g in range(-REACH, REACH + 1, 2):
        stroke((g, 0, -REACH), (g, 0, REACH), trails.tint, 0.25, 0.01)
        stroke((-REACH, 0, g), (REACH, 0, g), trails.tint, 0.25, 0.01)
    if trails.now is None:
        return
    d = trails.data
    for line in trails.lines.values():
        for piece in line.pieces:
            i, age = piece.slot * SIZE, trails.now - piece.start
            if age < 0:
                continue
            part = min(1.0, age / max(1e-6, piece.end - piece.start))
            end = tuple(a + (b - a) * part for a, b in zip(piece.a, piece.b))
            lit = math.exp(-0.5 * max(0.0, trails.now - piece.end))
            ink = QColor.fromRgbF(d[i + 8], d[i + 9], d[i + 10])
            sides = [trails.seen(q, camera, w) for q in (piece.a, end, (end[0], end[1] - WALL, end[2]), (piece.a[0], piece.a[1] - WALL, piece.a[2]))]
            if all(sides):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor.fromRgbF(ink.redF(), ink.greenF(), ink.blueF(), 0.16 + 0.2 * lit))
                p.drawPolygon([QPointF(x, y) for x, y, _ in sides])
            stroke(piece.a, end, ink, 0.35 + 0.3 * piece.loud + 0.35 * lit, 0.07)
    for _, place, bright in trails.heads():
        stroke(place, place, QColor("#ffffff"), 2.0 * bright, 0.28)


# -- on the graphics card --------------------------------------------------------------------

SHADES = """#version 410 core
const float B[16] = float[](0., 8., 2., 10., 12., 4., 14., 6., 3., 11., 1., 9., 15., 7., 13., 5.);
float turn(vec2 dot_) { dot_ = floor(dot_); return (B[int(mod(dot_.x, 4.0)) + 4 * int(mod(dot_.y, 4.0))] + 0.5) / 16.0; }   // where between two shades this dot turns
const float HAZE = 2.0 / 14.0;          // how light the floor is where it can no longer be made out
vec3 floor_(vec3 tint, float near, float light) { return vec3(0.010, 0.008, 0.040) + tint * light * (0.85 + 0.4 * near); }
vec3 ramp(vec3 c, float shade) {        // a hue's few shades: towards night below it, towards white above
    return shade < 1.0 ? c * 0.30 + vec3(0.03, 0.02, 0.09) : shade < 2.0 ? c * 0.50 + vec3(0.03, 0.02, 0.09) : shade < 3.0 ? c * 0.74 + vec3(0.02, 0.01, 0.04) :
           shade < 4.0 ? c : shade < 5.0 ? mix(c, vec3(1.0), 0.45) : mix(c, vec3(1.0), 0.8);
}
"""

SEEN = """#version 410 core
uniform vec4 view;                      // the camera's bearing (cos, sin), how far off, how high
uniform vec4 lens;                      // dots to a tile one tile away, the middle's height, the picture's width and height
uniform vec4 time;                      // the beat now, and how near the camera is
const vec3 SUN = vec3(-0.62, 0.55, -0.56);              // where light comes from, as the camera sees it: its left, over its shoulder
vec3 turned(vec3 p) { return vec3(p.x * view.x - p.z * view.y, p.y, p.x * view.y + p.z * view.x); }
vec3 seen(vec3 p) { p = turned(p); return vec3(p.x, p.y - view.w, p.z + view.z); }
vec4 put(vec3 p) {                      // what is further than 0.9 is in the picture
    return vec4(p.x * lens.x / (lens.z * 0.5), (p.y * lens.x + (lens.w * 0.5 - lens.y) * p.z) / (lens.w * 0.5), p.z - 1.8, p.z);
}
vec3 snap(vec3 p) { return p.z < 0.9 ? p : vec3(floor(p.xy * lens.x / p.z + 0.5) * p.z / lens.x, p.z); }        // its corner on a whole dot
"""
GIVEN = """
layout(location = 0) in vec4 a;         // where it starts, and the beat it does
layout(location = 1) in vec4 b;         // where it ends, and the beat it does
layout(location = 2) in vec4 ink;       // its colour, and how loud
layout(location = 3) in vec4 more;      // the beat it began to go out
float lit(float last) {                 // how light a line is, so long after it was drawn
    return 0.70 + 0.28 * ink.w - 0.16 * (1.0 - exp(-max(last, 0.0) / 30.0)) + 0.5 * exp(-0.8 * max(last, 0.0));
}
"""

PIECE = SEEN + GIVEN + """
out vec2 at;                            // along and across, in dots
out float off;                          // how far off: as 1 over it, which is even across the picture
flat out float long_; flat out float lean; flat out float bright; flat out float gone;
flat out vec3 colour;
void main() {
    float now = time.x, grow = clamp((now - a.w) / max(b.w - a.w, 1e-5), 0.0, 1.0);
    vec3 p = seen(a.xyz), q = seen(mix(a.xyz, b.xyz, grow));
    const float near = 0.9;
    bright = lit(now - max(b.w, a.w));
    gone = clamp((now - more.x) / 6.0, 0.0, 1.0);
    if ((p.z < near && q.z < near) || now < a.w || b.w <= a.w || gone >= 1.0) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
    if (p.z < near) p = mix(p, q, (near - p.z) / (q.z - p.z));
    if (q.z < near) q = mix(q, p, (near - q.z) / (p.z - q.z));
    vec2 s = p.xy * lens.x / p.z, e = q.xy * lens.x / q.z;
    bool end = (gl_VertexID & 1) == 1;
    float side = (gl_VertexID & 2) == 2 ? 1.0 : -1.0, z = end ? q.z : p.z;
    long_ = length(e - s);
    vec2 along = long_ > 1e-3 ? (e - s) / long_ : vec2(1.0, 0.0), across = vec2(-along.y, along.x);
    lean = max(abs(along.x), abs(along.y));             // so that a line is as many dots thick however it leans
    float out_ = 0.06 * lens.x / z + 3.0;
    vec2 place = (end ? e + along * out_ : s - along * out_) + across * side * out_;
    at = vec2(end ? long_ + out_ : -out_, side * out_);
    off = 1.0 / z;
    colour = ink.rgb;
    gl_Position = vec4(place.x / (lens.z * 0.5), (place.y + lens.w * 0.5 - lens.y) / (lens.w * 0.5), 0.0, 1.0);
}"""

INK = SHADES + """
in vec2 at; in float off; flat in float long_; flat in float lean; flat in float bright; flat in float gone; flat in vec3 colour;
uniform vec4 lens;
out vec4 made;
void main() {
    float z = 1.0 / off, far = max(0.72, exp(-pow(max(z - 14.0, 0.0) / 34.0, 1.5))), behind = 0.0;
    float core = clamp(floor(0.075 * lens.x / z + 0.5), 1.0, 4.0) * 0.5, d = abs(at.y) / lean, past = max(-at.x, at.x - long_);
    vec3 c = vec3(0.0);
    if (d > core + 1.0 || past > core + 0.5 || turn(gl_FragCoord.xy) < gone) discard;
    if (d > core || past > core) {                      // a dark edge, so that the nearer of two lines is seen to pass over
        if (z > 30.0) discard;
        behind = 0.9 * off - 0.9 / (z + 0.5);
    } else c = ramp(colour, max(2.0, floor(bright * far * 4.6)));
    gl_FragDepth = clamp(1.0 - 0.9 * off + behind, 0.0, 1.0);
    made = vec4(c, 1.0);
}"""

SIDE = SEEN + GIVEN + """
uniform float tall;
out float down; out float bright;       // how far down the wall, 0 to 1
flat out float face; flat out float gone; flat out vec3 colour;
void main() {
    float now = time.x, grow = clamp((now - a.w) / max(b.w - a.w, 1e-5), 0.0, 1.0);
    gone = clamp((now - more.x) / 6.0, 0.0, 1.0);
    if (now < a.w || b.w <= a.w || gone >= 1.0) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
    vec3 p = (gl_VertexID & 1) == 1 ? mix(a.xyz, b.xyz, grow) : a.xyz;
    down = (gl_VertexID & 2) == 2 ? 1.0 : 0.0;
    vec3 n = normalize(turned(vec3(b.z - a.z, 0.0, a.x - b.x)) + vec3(0.0, 0.0, 1e-4)), q = seen(a.xyz);
    if (dot(n, q) > 0.0) n = -n;        // the face turned this way
    face = max(0.0, dot(n, SUN));
    bright = lit(now - max(b.w, a.w));
    colour = ink.rgb;
    gl_Position = put(seen(p - vec3(0.0, tall * down, 0.0)));
}"""

PAINT = SHADES + """
in float down; in float bright; flat in float face; flat in float gone; flat in vec3 colour;
out vec4 made;
void main() {
    float t = turn(gl_FragCoord.xy), z = 1.0 / gl_FragCoord.w, full = (1.25 - 1.15 * down) * clamp(1.9 * bright - 0.55, 0.62, 1.0);
    if (floor(full * 4.0 + 0.5) / 4.0 <= t || t < gone) discard;        // whole at the top, and fewer dots of it the further down
    float shade = max(bright, 0.8) * (0.9 + 2.3 * face) * (1.0 - 0.45 * down);
    made = vec4(ramp(colour * 0.86, clamp(floor(shade + (t - 0.5) * 0.6), 0.0, 3.0)), 1.0);
    gl_FragDepth = 1.0 - 0.9 / (z + 0.06);                              // a little behind the line along its top
}"""

DART = SEEN + GIVEN + """
uniform float edge;                     // 1 to draw only what stands out round it
flat out vec3 colour; flat out float light;
void main() {                           // eight faces: a long nose, a short tail, and a low back between two narrow sides
    int face = gl_VertexID / 3, corner = gl_VertexID % 3;
    vec3 way = vec3((face & 1) == 1 ? 1.0 : -1.0, (face & 2) == 2 ? 1.0 : -1.0, (face & 4) == 4 ? 1.0 : -1.0);
    float there = smoothstep(0.02, 0.25, ink.w);                        // it closes up as its note dies away
    vec3 size = vec3(way.x > 0.0 ? 0.75 + 0.75 * ink.w : 0.42, way.y > 0.0 ? 0.17 : 0.08, 0.17 + 0.03 * ink.w) * there;
    size.yz *= max(1.0, seen(a.xyz).z * 230.0 / lens.x / 21.0);          // far off it is no thinner, or it would fall to pieces
    vec3 along = b.xyz, side = normalize(vec3(-along.z, 0.0, along.x) + vec3(1e-5, 0.0, 0.0)), over = cross(side, along);
    if (over.y < 0.0) over = -over;
    vec3 p = corner == 0 ? along * way.x * size.x : corner == 1 ? over * way.y * size.y : side * way.z * size.z;
    vec3 n = normalize(along * way.x / max(size.x, 1e-3) + over * way.y / max(size.y, 1e-3) + side * way.z / max(size.z, 1e-3));
    vec3 middle = seen(a.xyz - along * 0.3), q = seen(a.xyz - along * 0.3 + p);
    if (edge > 0.5) q = vec3((q.xy / q.z + normalize(q.xy / q.z - middle.xy / middle.z + 1e-6) * 1.5 / lens.x) * (middle.z + 2.0), middle.z + 2.0);
    light = max(0.0, dot(turned(n), SUN)) + 0.25 * ink.w;
    colour = ink.rgb;
    gl_Position = middle.z < 2.5 || there <= 0.0 ? vec4(2.0, 2.0, 2.0, 1.0) : put(q);
}"""

CUT = SHADES + """
flat in vec3 colour; flat in float light;
uniform float edge;
out vec4 made;
void main() {
    made = vec4(edge > 0.5 ? vec3(0.0) : ramp(colour, clamp(floor(1.6 + light * 4.0), 2.0, 5.0)), 1.0);
}"""

ROCK = SEEN + """
layout(location = 0) in vec4 a;         // a corner, and how far over the floor snow lies on its face
layout(location = 1) in vec4 b;         // the way the face is turned, and which range it is in
out float high; out float light; flat out float snow; flat out float range;
void main() {
    light = max(0.0, dot(turned(b.xyz), SUN)) * (0.85 + 0.05 * a.y) + 0.010 * a.y;        // lighter towards its top
    high = a.y; snow = a.w; range = b.w;
    gl_Position = put(snap(seen(a.xyz)));
}"""

STONE = SHADES + """
in float high; in float light; flat in float snow; flat in float range;
uniform vec4 time; uniform vec3 tint;
out vec4 made;
void main() {
    float t = turn(gl_FragCoord.xy) - 0.5, l = clamp(floor(light * 6.0 + 0.5 + t * 0.8) / 6.0, 0.0, 1.0);
    vec3 far = mix(tint, vec3(1.0, 0.72, 0.62), 0.3), rock = mix(tint * 0.16 + vec3(0.01, 0.01, 0.05), far * 0.30 + vec3(0.03, 0.01, 0.06), range * 0.5);
    vec3 c = high > snow ? mix(tint, vec3(1.0), 0.5) * (0.30 + 0.55 * l) : rock * (0.42 + 1.65 * l);
    float mist = clamp(1.0 - high / (0.9 + 2.0 * range), 0.0, 1.0);
    made = vec4(mix(c, floor_(tint, time.y, HAZE), floor(mist * 5.0 + 0.5 + t * 0.9) / 5.0), 1.0);
}"""

ALL = """#version 410 core
void main() { gl_Position = vec4(vec2((gl_VertexID & 1) * 2, gl_VertexID & 2) * 2.0 - 1.0, 0.0, 1.0); }"""

AIR = SHADES + """
uniform vec4 view; uniform vec4 lens; uniform vec4 time; uniform vec3 tint;    // time: the beat, how near the camera is, its bearing, how many lamps
uniform vec4 kicks[4];                  // the beat of each, and how loud
uniform vec4 lamps[24]; uniform vec4 inks[24];          // where each dart is over the floor, and how bright; its colour
out vec4 made;
const float FOOT = 62.0, END = 170.0;   // how far off the sky is measured from, and the floor ends: behind the mountains
float bayer, unit, round_;              // where between two shades this dot turns; dots to the sky's measure, and all the way round it

float chance(vec2 p) {
    vec3 k = fract(vec3(p.xyx) * 0.1031);
    k += dot(k, k.yzx + 33.33);
    return fract((k.x + k.y) * k.z);
}
float cloud(vec2 p, float cells) {      // smooth chance, the same again after `cells` of it
    vec2 i = floor(p), q = fract(p);
    q = q * q * (3.0 - 2.0 * q);
    vec2 x = mod(vec2(i.x, i.x + 1.0), cells);
    return mix(mix(chance(vec2(x.x, i.y)), chance(vec2(x.y, i.y)), q.x), mix(chance(vec2(x.x, i.y + 1.0)), chance(vec2(x.y, i.y + 1.0)), q.x), q.y);
}
float step_(float v, float shades) { return floor(v * shades + 0.5 + (bayer - 0.5) * 0.8) / shades; }

vec3 dusk(float t) {                    // from the foot of the sky (0) to its top (1)
    vec3 low = mix(tint, vec3(1.0, 0.72, 0.62), 0.38) * 0.56, mid = tint * 0.36 + vec3(0.02, 0.0, 0.05);
    vec3 high = tint * 0.13 + vec3(0.035, 0.012, 0.10), night = vec3(0.012, 0.008, 0.045);
    return t < 0.22 ? mix(low, mid, t / 0.22) : t < 0.55 ? mix(mid, high, (t - 0.22) / 0.33) : mix(high, night, min(1.0, (t - 0.55) / 0.45));
}
// A world in the sky, lit from one side: its shade, or -1 outside it.
float globe(vec2 p, float r, vec2 sun) {
    vec2 n = p / r;
    float d = dot(n, n);
    return d > 1.0 ? -1.0 : clamp(dot(vec3(n, sqrt(1.0 - d)), normalize(vec3(sun, 0.55))), 0.0, 1.0);
}
float across(float u, float at) { float x = u - floor(at * round_); return x - round_ * floor(x / round_ + 0.5); }

vec3 heavens(float u, float e, float top, float rise) {
    float t = clamp((e - rise) / (top - rise), 0.0, 1.0), lit = 0.82 + 0.30 * time.y;
    vec3 c = dusk(clamp(step_(t, 11.0), 0.0, 1.0)) * lit;
    // clouds of light among the stars, thicker along a slanting band
    float cells = floor(round_ / (46.0 * unit)), x = u / round_ * cells, y = e / (20.0 * unit);
    float n = 0.55 * cloud(vec2(x, y), cells) + 0.30 * cloud(vec2(x * 2.0, y * 2.0 + 9.0), cells * 2.0) + 0.15 * cloud(vec2(x * 5.0, y * 5.0 + 31.0), cells * 5.0);
    float veil = step_(smoothstep(0.50, 0.78, n) * smoothstep(0.18, 0.55, t), 4.0);
    c += (mix(tint, vec3(0.85, 0.35, 0.95), 0.45) * 0.26) * veil;
    // stars: many faint ones, some bright, and a few that are crosses and come and go
    float s = chance(vec2(mod(u, round_), e));
    if (t > 0.25) {
        if (s > 0.9978 - 0.004 * veil) c = mix(c, vec3(0.62, 0.66, 0.85), 0.65);
        if (s > 0.9993) c = vec3(0.95, 0.95, 1.0);
        vec2 cell = vec2(floor(mod(u, round_) / 32.0), floor(e / 24.0)), in_ = vec2(mod(mod(u, round_), 32.0), mod(e, 24.0));
        float pick = chance(cell + 51.0);
        vec2 o = in_ - floor(vec2(4.0 + 24.0 * chance(cell + 3.0), 4.0 + 16.0 * chance(cell + 17.0)));
        float beam = 1.0 + floor(1.99 * (0.5 + 0.5 * sin(time.x * 0.8 + pick * 90.0)));
        if (pick > 0.72 && min(abs(o.x), abs(o.y)) < 0.5 && abs(o.x) + abs(o.y) < beam + 0.5) c = abs(o.x) + abs(o.y) < 0.5 ? vec3(1.0) : mix(tint, vec3(1.0), 0.45) * 0.75;
    }
    // three worlds, a third of the way round from each other, so that there is mostly one to be seen
    vec3 warm = mix(tint, vec3(1.0, 0.70, 0.52), 0.55);
    vec2 p = vec2(across(u, 0.13), e - floor(0.50 * top));
    float whole = min(top, 92.0 * unit), r = floor(0.36 * whole), g = globe(p, r, vec2(-0.75, 0.55));
    if (g >= 0.0) {                     // a large one with belts of weather
        float belt = cloud(vec2(1.0 + p.x / r * 1.2, (p.y + 0.22 * p.x) / r * 5.0 + 40.0), 64.0);
        c = mix(vec3(0.05, 0.03, 0.12), warm * (0.70 + 0.45 * step_(belt, 3.0)), step_(g, 5.0) * 0.92 + 0.04);
    }
    p = vec2(across(u, 0.47), e - floor(0.60 * top));
    r = floor(0.17 * whole);
    g = globe(p, r, vec2(0.7, 0.5));
    vec2 q = vec2(p.x * 0.94 + p.y * 0.34, (p.y * 0.94 - p.x * 0.34) * 3.6);
    float ring = length(q) / r;
    vec3 cold = mix(tint, vec3(0.62, 0.80, 1.0), 0.5);
    if (g >= 0.0) c = mix(vec3(0.04, 0.03, 0.12), cold, step_(g, 4.0) * 0.9 + 0.05);
    if (ring > 1.35 && ring < 2.2 && abs(ring - 1.85) > 0.06 && (g < 0.0 || q.y < 0.0)) c = mix(warm, vec3(1.0), 0.15) * (ring < 1.85 ? 0.85 : 0.55);
    p = vec2(across(u, 0.80), e - floor(0.64 * top));
    r = floor(0.13 * whole);
    if (length(p) <= r && length(p - vec2(0.42, 0.22) * r) > 0.92 * r) c = mix(tint, vec3(1.0, 0.97, 0.86), 0.75);   // a new moon
    else if (length(p) <= r) c *= 0.8;
    // thin clouds low down, in long flat strips
    float strip = cloud(vec2(u / round_ * cells, floor(e / (3.0 * unit)) * 1.7 + 70.0), cells);
    if (t > 0.10 && t < 0.50) c = mix(c, dusk(max(0.0, t - 0.20)) * lit * 1.18, step_(smoothstep(0.66, 0.80, strip), 2.0) * 0.75);
    return c;
}
void main() {
    vec2 dot_ = floor(gl_FragCoord.xy);
    bayer = turn(dot_);
    unit = lens.x / 230.0;
    round_ = floor(6.2831853 * lens.x);
    float up = gl_FragCoord.y - (lens.w - lens.y);                  // dots above the height of the eye
    float foot = floor(lens.w - lens.y - view.w * lens.x / FOOT), end = floor(lens.w - lens.y - view.w * lens.x / END);
    float u = dot_.x - floor(lens.z * 0.5) + floor(time.z * lens.x), pulse = 0.0;
    vec3 c;
    for (int i = 0; i < 4; i++) pulse += time.x >= kicks[i].x ? kicks[i].y * exp(-2.2 * (time.x - kicks[i].x)) : 0.0;
    if (dot_.y >= end) c = heavens(u, dot_.y - foot, lens.w - foot, end - foot) * (1.0 + 0.10 * min(pulse, 1.0));
    else {
        float z = view.w * lens.x / -up, x = (gl_FragCoord.x - lens.z * 0.5) * z / lens.x;
        vec2 g = vec2(x * view.x + (z - view.z) * view.y, -x * view.y + (z - view.z) * view.x);
        vec2 tile = floor(g / 2.0), centre = tile * 2.0 + 1.0;
        float away = length(centre), plain = smoothstep(21.0, 44.0, z);      // plain haze before the tiles are too small to be drawn
        float light = HAZE + ((mod(tile.x + tile.y, 2.0) < 0.5 ? 3.0 : 1.0) / 14.0 - HAZE) * smoothstep(32.0, 16.0, away);
        vec3 glow = vec3(0.0);
        for (int i = 0; i < 4; i++) {                   // a kick lights the tiles, a ring of them at a time
            float age = time.x - kicks[i].x;
            if (age >= 0.0 && age < 4.0) {
                float ring = (away - age * 11.0) / 2.0;
                light += kicks[i].y * 0.5 * exp(-ring * ring - 0.9 * age);
            }
        }
        for (int i = 0; i < int(time.w); i++) {         // and a dart the tiles round it, in its own colour
            vec2 o = centre - lamps[i].xz;
            glow += inks[i].rgb * lamps[i].w * 0.42 * exp(-dot(o, o) / 5.0) / (0.7 + 0.3 * lamps[i].y);
        }
        light = mix(light, HAZE, plain);
        c = floor_(tint, time.y, floor(light * 14.0 + 0.5 + (bayer - 0.5) * 0.8) / 14.0);       // few shades, with dots of two only where they meet
        c += floor(min(glow, 0.5) * (1.0 - 0.6 * plain) * 12.0 + 0.5 + (bayer - 0.5) * 0.8) / 12.0;
    }
    made = vec4(c, 1.0);
}"""

LAST = """#version 410 core
uniform sampler2D picture; uniform vec4 lens;
out vec4 made;
void main() {                           // each dot a square of the screen's own, in one of 32 768 colours
    vec3 c = texelFetch(picture, ivec2(gl_FragCoord.xy / lens.x), 0).rgb;
    made = vec4(floor(clamp(c, 0.0, 1.0) * 31.0 + 0.5) / 31.0, 1.0);
}"""


def land():
    """The mountains, all the way round: for each corner of each face, where it is, how high snow lies there, the way the face is
    turned, and which range it is in. The same ones each time."""
    made, any_ = array("f"), random.Random(5)
    for range_, (away, many, wide, tall) in enumerate(RANGES):
        for i in range(many):
            turn = (i + any_.uniform(-0.35, 0.35)) * 2 * math.pi / many
            size = any_.random() ** 1.3 * 0.68 + 0.32
            r, high, far = wide * (0.55 + 0.45 * size), tall * size, away * any_.uniform(0.95, 1.06)
            x, z = far * math.sin(turn), far * math.cos(turn)
            top, first = (x + r * any_.uniform(-0.1, 0.1), high, z + r * any_.uniform(-0.1, 0.1)), any_.random()
            rings = []
            for part, up, rough in ((0.46, 0.52, 0.28), (1.0, 0.0, 0.12)):          # its shoulders, and its foot
                ring = []
                for k in range(6):
                    a, far = (k + first + any_.uniform(-0.2, 0.2)) * math.pi / 3, r * part * any_.uniform(1 - rough, 1 + rough)
                    ring.append((x + far * math.sin(a), high * up * any_.uniform(0.75, 1.25), z + far * math.cos(a)))
                rings.append(ring)
            inner, outer = rings
            for k in range(6):
                n = (k + 1) % 6
                for face in ((top, inner[k], inner[n]), (inner[k], outer[k], inner[n]), (inner[n], outer[k], outer[n])):
                    a, b, c = face
                    u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
                    way = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
                    long_ = math.copysign(math.hypot(*way) or 1.0, way[1] or 1.0)       # up, and not down
                    snow = (0.70 + any_.uniform(-0.10, 0.10)) * high if high > 6.0 else NEVER
                    for corner in face:
                        made.extend((*corner, snow, *(q / long_ for q in way), range_))
    return made


FLOAT, TRIANGLES, STRIP = 0x1406, 0x0004, 0x0005


def wanted():
    """The kind of drawing asked of the graphics card."""
    f = QSurfaceFormat()
    f.setVersion(4, 1)
    f.setProfile(QSurfaceFormat.CoreProfile)
    f.setSwapInterval(1)
    return f


def prepare():
    """Before the application starts: have every window ask for the same kind of drawing. A Mac does not let two kinds share
    what they have drawn, and a pane of another kind than its window is black."""
    QSurfaceFormat.setDefaultFormat(wanted())


def dots(w, h):
    """How many of the screen's dots make one of the picture's, up and across: about 225 of those fill its shorter side."""
    return max(1, round(min(w, h) / 225))


class Light:
    """Draws trails with whichever context is current. Everything it makes belongs to that context."""
    PROGRAMS = dict(piece=(PIECE, INK), side=(SIDE, PAINT), dart=(DART, CUT), land=(ROCK, STONE), air=(ALL, AIR), last=(ALL, LAST))
    BUFFERS = ("pieces", "heads")

    def __init__(self):
        from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram, QOpenGLVertexArrayObject
        self.gl = QOpenGLContext.currentContext().extraFunctions()
        self.given = None               # whose pieces the card has
        self.small = None               # the picture in its own few dots, before they are made large
        self.programs, self.places = {}, {}
        for name, (stands, inks) in self.PROGRAMS.items():
            made = QOpenGLShaderProgram()
            if not (made.addShaderFromSourceCode(QOpenGLShader.Vertex, stands) and
                    made.addShaderFromSourceCode(QOpenGLShader.Fragment, inks) and made.link()):
                raise RuntimeError(f"the stage's {name} would not compile: {made.log()}")
            self.programs[name] = made
        self.empty = QOpenGLVertexArrayObject()
        self.empty.create()
        self.kept = {}
        for name in self.BUFFERS:
            room = ROOM if name == "pieces" else HEADS
            array_, buffer = QOpenGLVertexArrayObject(), QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
            array_.create()
            array_.bind()
            buffer.create()
            buffer.setUsagePattern(QOpenGLBuffer.DynamicDraw)
            buffer.bind()
            buffer.allocate(room * SIZE * 4)
            for i in range(4):
                self.programs["piece"].enableAttributeArray(i)
                self.programs["piece"].setAttributeBuffer(i, FLOAT, i * 16, 4, SIZE * 4)
                self.gl.glVertexAttribDivisor(i, 1)
            array_.release()
            self.kept[name] = array_, buffer
        hills = land()
        array_, buffer = QOpenGLVertexArrayObject(), QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        array_.create()
        array_.bind()
        buffer.create()
        buffer.bind()
        buffer.allocate(hills.tobytes(), len(hills) * 4)
        for i in range(2):
            self.programs["land"].enableAttributeArray(i)
            self.programs["land"].setAttributeBuffer(i, FLOAT, i * 16, 4, 32)
        array_.release()
        self.hills, self.corners = (array_, buffer), len(hills) // 8

    def hand(self, name, at, numbers):
        buffer = self.kept[name][1]
        buffer.bind()
        data = numbers.tobytes()
        buffer.write(at * SIZE * 4, data, len(data))
        buffer.release()

    def uniform(self, program, name, *numbers):
        where = self.places.get((program, name))
        if where is None:
            where = self.places[program, name] = self.programs[program].uniformLocation(name)
        getattr(self.gl, f"glUniform{len(numbers)}f")(where, *numbers)

    def room(self, w, h):
        from PySide6.QtOpenGL import QOpenGLFramebufferObject
        if not self.small or (self.small.width(), self.small.height()) != (w, h):
            self.small = QOpenGLFramebufferObject(w, h, QOpenGLFramebufferObject.Depth)
        return self.small

    def take(self, trails):
        """Hand over what has changed: (the ends of the lines that sound, the numbers the card has for them)."""
        if self.given is not trails or trails.whole:
            self.hand("pieces", 0, trails.data)
            self.given, trails.whole = trails, False
        else:
            for slot in trails.fresh:
                self.hand("pieces", slot, trails.data[slot * SIZE:(slot + 1) * SIZE])
        trails.fresh.clear()
        ends, heads = array("f"), trails.heads()[:HEADS]
        for line, place, bright in heads:
            i = line.pieces[-1].slot * SIZE
            ends.extend((*place, 0, *trails.heading(line), 0, *trails.data[i + 8:i + 11], bright, NEVER, 0, 0, 0))
        if ends:
            self.hand("heads", 0, ends)
        return heads, ends

    def lights(self, trails, heads, ends):
        """What lights the floor: the ends of the lines, and the last few kicks."""
        for i in range(min(LAMPS, len(heads))):
            self.uniform("air", f"lamps[{i}]", *heads[i][1], heads[i][2])
            self.uniform("air", f"inks[{i}]", *ends[i * SIZE + 8:i * SIZE + 11], 0.0)
        self.strokes(trails)

    def strokes(self, trails):
        for i in range(4):
            beat, loud = trails.kicks[i] if i < len(trails.kicks) else (-NEVER, 0.0)
            self.uniform("air", f"kicks[{i}]", beat, loud, 0.0, 0.0)

    def draw(self, trails, w, h, onto):
        """Draw them as they are now, w by h dots of the screen, in the framebuffer numbered `onto`."""
        gl, p = self.gl, self.programs
        heads, ends = self.take(trails)
        big = dots(w, h)
        wide, tall = -(-w // big), -(-h // big)
        small = self.room(wide, tall)
        c, s, away, high, f, middle = trails.camera(wide, tall)
        now = trails.now if trails.now is not None else 0.0
        gl.glDisable(0x0C11)
        gl.glDisable(0x0B44)
        gl.glDisable(0x0BE2)            # nothing is seen through: what is nearer hides what is behind it
        gl.glDisable(0x0B71)
        small.bind()
        gl.glViewport(0, 0, wide, tall)
        p["air"].bind()
        self.empty.bind()
        self.uniform("air", "view", c, s, away, high)
        self.uniform("air", "lens", f, middle, wide, tall)
        self.uniform("air", "tint", *trails.glow)
        self.uniform("air", "time", now, trails.near, trails.angle % (2 * math.pi), min(LAMPS, len(heads)))
        self.lights(trails, heads, ends)
        gl.glDrawArrays(TRIANGLES, 0, 3)
        self.empty.release()
        gl.glEnable(0x0B71)
        gl.glDepthFunc(0x0203)
        gl.glDepthMask(1)
        gl.glClear(0x0100)
        for name in ("land", "side", "piece", "dart"):
            p[name].bind()
            self.uniform(name, "view", c, s, away, high)
            self.uniform(name, "lens", f, middle, wide, tall)
            self.uniform(name, "time", now, trails.near, 0.0, 0.0)

        def put(name, kept, many, *more):
            p[name].bind()
            for which, number in more:
                self.uniform(name, which, number)
            self.kept[kept][0].bind()
            gl.glDrawArraysInstanced(TRIANGLES if name == "dart" else STRIP, 0, 24 if name == "dart" else 4, many)
            self.kept[kept][0].release()
        p["land"].bind()
        self.uniform("land", "tint", *trails.glow)
        self.hills[0].bind()
        gl.glDrawArrays(TRIANGLES, 0, self.corners)
        self.hills[0].release()
        gl.glClear(0x0100)
        if trails.top:
            put("side", "pieces", trails.top, ("tall", WALL))
            put("piece", "pieces", trails.top)
        gl.glClear(0x0100)              # darts are seen whole, whatever is in front of them
        if heads:
            put("dart", "heads", len(heads), ("edge", 0.0))
            put("dart", "heads", len(heads), ("edge", 1.0))
        gl.glDisable(0x0B71)
        gl.glBindFramebuffer(0x8D40, onto)
        gl.glViewport(0, 0, w, h)
        p["last"].bind()
        self.empty.bind()
        gl.glActiveTexture(0x84C0)
        gl.glBindTexture(0x0DE1, small.texture())
        gl.glUniform1i(p["last"].uniformLocation("picture"), 0)
        self.uniform("last", "lens", big, 0.0, 0.0, 0.0)
        gl.glDrawArrays(TRIANGLES, 0, 3)
        gl.glBindTexture(0x0DE1, 0)
        p["last"].release()
        self.empty.release()


def lit(lights, look, trails):
    """What draws the stage as it is to look, of those a context has: made the first time it is asked for."""
    if look not in lights:
        from .laser import Laser
        lights[look] = Laser() if look == "laser" else Light()
    if lights.get("last") != look:
        lights["last"], trails.whole = look, True           # while another was drawing, this one was told nothing
    return lights[look]


class Darkroom:
    """Draws trails as a picture, with no window: for a video."""

    def __init__(self):
        self.context, self.surface = QOpenGLContext(), QOffscreenSurface()
        self.context.setFormat(wanted())
        if not self.context.create():
            raise RuntimeError("there is no graphics card to draw with")
        self.surface.setFormat(self.context.format())
        self.surface.create()
        if not self.context.makeCurrent(self.surface):
            raise RuntimeError("there is no graphics card to draw with")
        self.lights, self.last = {}, None

    def picture(self, trails, w, h, look="depth"):
        from PySide6.QtOpenGL import QOpenGLFramebufferObject
        self.context.makeCurrent(self.surface)
        if not self.last or (self.last.width(), self.last.height()) != (w, h):
            self.last = QOpenGLFramebufferObject(w, h)
        lit(self.lights, look, trails).draw(trails, w, h, self.last.handle())
        return self.last.toImage().convertToFormat(QImage.Format_RGB32)


def window(stage):
    """A pane that fills the stage and draws there on the graphics card, or None where there is none."""
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.platformName() in ("offscreen", "minimal"):
        return None
    from PySide6.QtOpenGLWidgets import QOpenGLWidget

    class Pane(QOpenGLWidget):
        def __init__(self):
            super().__init__(stage)
            self.setFormat(wanted())
            self.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.setFocusPolicy(Qt.NoFocus)
            self.lights, self.failed = {}, None

        def initializeGL(self):
            self.lights = {}
            try:
                lit(self.lights, stage.shows, stage.trails_in_depth)
            except Exception as e:              # an older card: the stage draws it plainly
                self.failed = str(e)

        def paintGL(self):
            fine = self.devicePixelRatioF()
            if not self.failed:
                try:
                    lit(self.lights, stage.shows, stage.trails_in_depth).draw(stage.trails_in_depth, round(self.width() * fine), round(self.height() * fine),
                                                                          self.defaultFramebufferObject())
                except RuntimeError as e:
                    self.failed = str(e)
            p = QPainter(self)
            try:
                if self.failed:
                    stage.sketch_depth(p)
                stage.draw_depth_words(p)
            finally:
                p.end()
    return Pane()


# -- the words, in dots as the picture is ------------------------------------------------------
LETTER, LINE = 6, 14            # how wide a letter is, and how tall a line of them, in dots


def lettering():
    font = QFont()
    font.setFamilies(["Monaco", "Menlo", "DejaVu Sans Mono", "Courier New"])
    font.setStyleHint(QFont.Monospace)
    font.setPixelSize(10)
    font.setStyleStrategy(QFont.NoAntialias)
    return font


def breadth(text, fm):
    return sum(max(LETTER, math.ceil(fm.horizontalAdvance(ch) - 0.1)) for ch in text)


def write(p, x, text, ink, edge=True):
    """Letters with their left at x, in a line LINE dots tall, each on whole dots, with a dark edge to be read over anything."""
    fm = p.fontMetrics()
    for ch in text:
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)) if edge else ():
            p.setPen(QColor("#000000"))
            p.drawText(x + dx, 10 + dy, ch)
        p.setPen(ink)
        p.drawText(x, 10, ch)
        x += breadth(ch, fm)
    return x


def line(wide, draw):
    """A strip of letters: draw(p) with p ready to write on it."""
    strip = QPixmap(max(1, wide), LINE)
    strip.fill(Qt.transparent)
    p = QPainter(strip)
    try:
        p.setRenderHint(QPainter.TextAntialiasing, False)
        p.setFont(lettering())
        draw(p)
    finally:
        p.end()
    return strip


def captions(scene, wide, ink, quiet):
    """The line along the top and the one along the foot, each `wide` dots across."""
    def cut(text, room, fm):
        if breadth(text, fm) <= room:
            return text
        while text and breadth(text + "…", fm) > room:
            text = text[:-1]
        return text + "…"

    def top(p):
        write(p, 8, cut(scene.title, wide - 16, p.fontMetrics()), quiet)

    def foot(p):
        fm = p.fontMetrics()
        p.fillRect(0, 0, wide, LINE, QBrush(QColor("#000000"), Qt.Dense4Pattern))       # every other dot, as the trails run under it
        right = wide - 8 - breadth(scene.where, fm)
        write(p, right, scene.where, ink)
        x = 8
        for i, (name, playing) in enumerate(scene.form):
            long_ = breadth(name, fm)
            if x + long_ + (2 * LETTER if i < len(scene.form) - 1 else 0) > right - 2 * LETTER:
                write(p, x, "…", quiet)
                break
            if playing:
                p.fillRect(x - 3, 0, long_ + 5, LINE - 1, ink)
            x = write(p, x, name, QColor("#000000") if playing else quiet, not playing)
            if i < len(scene.form) - 1:
                x = write(p, x + LETTER // 2, "·", quiet) + LETTER // 2
    return line(wide, top), line(wide, foot)


def tag(name, ink):
    """A track's name as a picture."""
    fm = QFontMetricsF(lettering())
    return line(breadth(name, fm) + 3, lambda p: write(p, 1, name, ink))
