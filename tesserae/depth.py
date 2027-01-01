"""The stage in depth: the light cycles' trails in a space with a camera going slowly round it, with glow and haze.

Each track has a line of its own (each note of a chord has one, up to VOICES), and every note it plays draws the next piece:
a longer note runs further, a tune that turns turns its line, and a louder note is brighter. A line does not run through
another that is still alight: where there is no way round it climbs over. The floor is in the section's colour, and each
stroke of a kick spreads out over it. The louder the song, the nearer the camera.

Trails is what there is to show, worked out from the notes and nothing else, so a song draws the same each time. Light draws
it, on the graphics card: a piece of a line is handed over once, with the beats it is drawn between, and from then on only
the time changes, so a picture costs the program next to nothing. Where there is no graphics card, sketch( ) draws it plainly."""
import math
from array import array
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QOffscreenSurface, QOpenGLContext, QPainter, QPen, QSurfaceFormat

REACH = 16              # how far from the middle a line may go, in tiles
RISE = 1.25             # how high it climbs to go over another
FLOORS = 7              # how many times over it may
OFF = 0.3               # how far over the floor the lowest run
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
    """The same picture drawn plainly, without the graphics card: no glow, and no haze but for the far lines being dim."""
    p.fillRect(QRectF(0, 0, w, h), QColor("#000000"))
    camera = trails.camera(w, h)
    p.setRenderHint(QPainter.Antialiasing)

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
            stroke(piece.a, end, QColor.fromRgbF(d[i + 8], d[i + 9], d[i + 10]), 0.35 + 0.3 * piece.loud + 0.35 * lit, 0.07)
    for _, place, bright in trails.heads():
        stroke(place, place, QColor("#ffffff"), 2.0 * bright, 0.28)


# -- on the graphics card --------------------------------------------------------------------

PIECE = """#version 410 core
layout(location = 0) in vec4 a;         // where it starts, and the beat it does
layout(location = 1) in vec4 b;         // where it ends, and the beat it does
layout(location = 2) in vec4 ink;       // its colour, and how loud
layout(location = 3) in vec4 more;      // the beat it began to go out; 0 a line, 1 the floor, 2 the head of a line
uniform vec4 view;                      // the camera's bearing (cos, sin), how far off, how high
uniform vec4 lens;                      // pixels to a tile one tile away, the middle's height, the picture's width and height
uniform vec4 time;                      // the beat now, the distance that is sharp, -1 to draw it mirrored in the floor, how bright all is
uniform vec3 tint;
out vec3 colour;
out vec2 at;                            // along and across, in pixels
out vec2 size;                          // how long and how wide, in pixels
out vec3 ground;                        // where on the floor, and whether it is the floor
out float white;

vec3 seen(vec3 p) {
    p.y *= time.z;
    return vec3(p.x * view.x - p.z * view.y, p.y - view.w, p.x * view.y + p.z * view.x + view.z);
}
void main() {
    float now = time.x, grow = clamp((now - a.w) / max(b.w - a.w, 1e-5), 0.0, 1.0);
    vec3 from = a.xyz, to = more.y > 0.5 ? b.xyz : mix(a.xyz, b.xyz, grow);
    vec3 p = seen(from), q = seen(to);
    const float near = 0.9;
    float last = now - max(b.w, a.w), lit = 0.0, bright;
    if (more.y > 1.5) bright = 2.6 * ink.w;
    else if (more.y > 0.5) bright = 1.0;
    else {
        lit = exp(-0.55 * max(last, 0.0)) * (0.35 + 1.1 * ink.w);
        bright = (0.26 + 0.42 * ink.w) * mix(0.5, 1.0, exp(-max(last, 0.0) / 40.0)) + lit;
        bright *= clamp(1.0 - (now - more.x) / 6.0, 0.0, 1.0) * step(a.w, now);
    }
    if ((p.z < near && q.z < near) || bright < 0.004) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
    if (p.z < near) { float k = (near - p.z) / (q.z - p.z); p = mix(p, q, k); from = mix(from, to, k); }
    if (q.z < near) { float k = (near - q.z) / (p.z - q.z); q = mix(q, p, k); to = mix(to, from, k); }
    vec2 s = p.xy * lens.x / p.z, e = q.xy * lens.x / q.z;
    bool end = (gl_VertexID & 1) == 1;
    float side = (gl_VertexID & 2) == 2 ? 1.0 : -1.0, z = end ? q.z : p.z;
    float thick = more.y > 1.5 ? 0.115 : more.y > 0.5 ? 0.014 : 0.042 + 0.02 * ink.w;
    float sharp = max(thick * lens.x / z, 0.00085 * lens.w);
    float blur = lens.x * 0.055 * abs(1.0 / z - 1.0 / time.y) * 9.0 / 5.0;      // out of focus, near or far
    float wide = sqrt(sharp * sharp + blur * blur);
    float haze = exp(-pow(max(z - 9.0, 0.0) / 25.0, 1.6)) * smoothstep(near, 3.5, z);
    bright *= haze * pow(sharp / wide, more.y > 1.5 ? 1.35 : 0.85) * time.w;
    float length_ = length(e - s);
    vec2 along = length_ > 1e-3 ? (e - s) / length_ : vec2(1.0, 0.0), across = vec2(-along.y, along.x);
    float out_ = wide * 2.6;
    vec2 place = (end ? e + along * out_ : s - along * out_) + across * side * out_;
    at = vec2(end ? length_ + out_ : -out_, side * out_);
    size = vec2(length_, wide);
    colour = (more.y > 0.5 && more.y < 1.5 ? tint : ink.rgb) * bright;
    white = more.y > 1.5 ? 1.0 : clamp(lit * 0.35, 0.0, 0.6);
    ground = vec3(end ? to.xz : from.xz, more.y > 0.5 && more.y < 1.5 ? 1.0 : 0.0);
    gl_Position = vec4(place.x / (lens.z * 0.5), (place.y + lens.w * 0.5 - lens.y) / (lens.w * 0.5), 0.0, 1.0);
}"""

INK = """#version 410 core
in vec3 colour; in vec2 at; in vec2 size; in vec3 ground; in float white;
uniform vec4 time;
uniform vec4 kicks[4];                  // the beat of each, and how loud
out vec4 made;
void main() {
    float off = length(vec2(at.x - clamp(at.x, 0.0, size.x), at.y)) / size.y;
    float light = exp(-off * off * 1.4);
    vec3 c = colour;
    if (ground.z > 0.5) {
        float more = 0.34;
        for (int i = 0; i < 4; i++) {
            float age = time.x - kicks[i].x;
            if (age >= 0.0 && age < 6.0) {
                float ring = (length(ground.xy) - age * 11.0) / 1.7;
                more += kicks[i].y * (0.22 * exp(-3.2 * age) + 1.1 * exp(-ring * ring - 1.1 * age));
            }
        }
        c *= more * smoothstep(17.5, 9.0, length(ground.xy));
    }
    made = vec4(mix(c, vec3(max(c.r, max(c.g, c.b))), white * light) * light, 1.0);
}"""

ALL = """#version 410 core
out vec2 uv;
void main() { uv = vec2((gl_VertexID & 1) * 2, (gl_VertexID & 2)); gl_Position = vec4(uv * 2.0 - 1.0, 0.0, 1.0); }"""

AIR = """#version 410 core
in vec2 uv; uniform vec4 lens; uniform vec3 tint; uniform vec4 time;
out vec4 made;
void main() {                           // haze in the section's colour, thickest where the floor meets the dark
    float up = uv.y - (1.0 - lens.y / lens.w);
    float side = uv.x - 0.5;
    float h = exp(-pow(abs(up - 0.02) / (up > 0.0 ? 0.10 : 0.30), 1.2)) * exp(-side * side * 5.0);
    made = vec4(tint * h * time.w, 1.0);
}"""

SPREAD = """#version 410 core
in vec2 uv; uniform sampler2D picture; uniform vec4 step_;
out vec4 made;
void main() {
    vec3 c = vec3(0.0); float all = 0.0;
    for (int i = -8; i <= 8; i++) {
        float w = exp(-float(i * i) / 26.0);
        c += min(texture(picture, uv + step_.xy * float(i)).rgb, vec3(6.0)) * w; all += w;
    }
    made = vec4(c / all, 1.0);
}"""

LAST = """#version 410 core
in vec2 uv; uniform sampler2D picture; uniform sampler2D near_; uniform sampler2D wide;
out vec4 made;
void main() {
    vec3 c = texture(picture, uv).rgb + texture(near_, uv).rgb * 0.75 + texture(wide, uv).rgb * 0.9;
    vec2 q = uv - 0.5;
    c *= 1.0 - dot(q, q) * 0.7;
    c = 1.0 - exp(-c * 1.75);           // the brightest run towards white, and never past it
    float grain = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
    made = vec4(c + (grain - 0.5) / 255.0, 1.0);
}"""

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


class Light:
    """Draws trails with whichever context is current. Everything it makes belongs to that context."""

    def __init__(self):
        from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram, QOpenGLVertexArrayObject
        self.gl = QOpenGLContext.currentContext().extraFunctions()
        self.given = None               # whose pieces the card has
        self.pictures = {}              # the pictures on the way to the last one, and their size
        self.programs, self.places = {}, {}
        for name, (stands, inks) in dict(piece=(PIECE, INK), air=(ALL, AIR), spread=(ALL, SPREAD), last=(ALL, LAST)).items():
            made = QOpenGLShaderProgram()
            if not (made.addShaderFromSourceCode(QOpenGLShader.Vertex, stands) and
                    made.addShaderFromSourceCode(QOpenGLShader.Fragment, inks) and made.link()):
                raise RuntimeError(f"the stage's {name} would not compile: {made.log()}")
            self.programs[name] = made
        self.empty = QOpenGLVertexArrayObject()
        self.empty.create()
        self.kept = {}
        for name, room in (("pieces", ROOM), ("heads", 128), ("floor", 1200)):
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
        floor = array("f")
        for g in range(-18, 19, 2):
            for k in range(-18, 18, 2):
                for a, b in (((g, 0, k), (g, 0, k + 2)), ((k, 0, g), (k + 2, 0, g))):
                    floor.extend((*a, 0, *b, 0, 1, 1, 1, 1, NEVER, 1, 0, 0))
        self.tiles = len(floor) // SIZE
        self.hand("floor", 0, floor)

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
        from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
        if self.pictures.get("size") != (w, h):
            kind = QOpenGLFramebufferObjectFormat()
            kind.setInternalTextureFormat(0x881A)       # light beyond white is kept until the end
            made = lambda by: QOpenGLFramebufferObject(max(1, w // by), max(1, h // by), kind)
            self.pictures = dict(size=(w, h), whole=made(1), near=made(4), near2=made(4), wide=made(16), wide2=made(16))
            for name, picture in self.pictures.items():
                if name != "size":                      # smooth between its dots, and nothing comes round from the other side
                    self.gl.glBindTexture(0x0DE1, picture.texture())
                    for key, value in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
                        self.gl.glTexParameteri(0x0DE1, key, value)
        return self.pictures

    def draw(self, trails, w, h, onto):
        """Draw them as they are now, w by h dots, in the framebuffer numbered `onto`."""
        gl, p = self.gl, self.programs
        if self.given is not trails or trails.whole:
            self.hand("pieces", 0, trails.data)
            self.given, trails.whole = trails, False
        else:
            for slot in trails.fresh:
                self.hand("pieces", slot, trails.data[slot * SIZE:(slot + 1) * SIZE])
        trails.fresh.clear()
        ends = array("f")
        for line, place, bright in trails.heads()[:128]:
            ends.extend((*place, 0, *place, 0, 1, 1, 1, bright, NEVER, 2, 0, 0))
        if ends:
            self.hand("heads", 0, ends)
        pictures = self.room(w, h)
        c, s, away, high, f, middle = trails.camera(w, h)
        now = trails.now if trails.now is not None else 0.0
        gl.glDisable(0x0B71)            # no depth test: light adds up, whichever is in front
        gl.glDisable(0x0C11)
        gl.glDisable(0x0B44)
        pictures["whole"].bind()
        gl.glViewport(0, 0, w, h)
        gl.glClearColor(0.0, 0.0, 0.0, 1.0)
        gl.glClear(0x4000)
        gl.glEnable(0x0BE2)
        gl.glBlendFunc(1, 1)
        p["air"].bind()
        self.empty.bind()
        self.uniform("air", "lens", f, middle, w, h)
        self.uniform("air", "tint", *trails.glow)
        self.uniform("air", "time", now, 0.0, 1.0, 0.03 + 0.05 * trails.near)
        gl.glDrawArrays(TRIANGLES, 0, 3)
        self.empty.release()
        p["piece"].bind()
        self.uniform("piece", "view", c, s, away, high)
        self.uniform("piece", "lens", f, middle, w, h)
        self.uniform("piece", "tint", *trails.glow)
        for i in range(4):
            beat, loud = trails.kicks[i] if i < len(trails.kicks) else (-NEVER, 0.0)
            self.uniform("piece", f"kicks[{i}]", beat, loud, 0.0, 0.0)
        sharp = away - 5.0
        for mirror, strong in ((-1.0, 0.17), (1.0, 1.0)):
            self.uniform("piece", "time", now, sharp, mirror, strong)
            for name, many in (("floor", self.tiles if mirror > 0 else 0), ("pieces", trails.top), ("heads", len(ends) // SIZE)):
                if many:
                    self.kept[name][0].bind()
                    gl.glDrawArraysInstanced(STRIP, 0, 4, many)
                    self.kept[name][0].release()
        gl.glDisable(0x0BE2)
        self.empty.bind()
        p["spread"].bind()
        gl.glActiveTexture(0x84C0)
        gl.glUniform1i(p["spread"].uniformLocation("picture"), 0)
        for one, two, over in (("whole", "near", (1, 0)), ("near", "near2", (0, 1)), ("near2", "wide", (1, 0)), ("wide", "wide2", (0, 1))):
            target = pictures[two]
            target.bind()
            gl.glViewport(0, 0, target.width(), target.height())
            gl.glBindTexture(0x0DE1, pictures[one].texture())
            self.uniform("spread", "step_", over[0] / target.width(), over[1] / target.height(), 0.0, 0.0)
            gl.glDrawArrays(TRIANGLES, 0, 3)
        gl.glBindFramebuffer(0x8D40, onto)
        gl.glViewport(0, 0, w, h)
        p["last"].bind()
        for i, (name, picture) in enumerate((("picture", "whole"), ("near_", "near2"), ("wide", "wide2"))):
            gl.glActiveTexture(0x84C0 + i)
            gl.glBindTexture(0x0DE1, pictures[picture].texture())
            gl.glUniform1i(p["last"].uniformLocation(name), i)
        gl.glDrawArrays(TRIANGLES, 0, 3)
        gl.glActiveTexture(0x84C0)
        gl.glBindTexture(0x0DE1, 0)
        p["last"].release()
        self.empty.release()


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
        self.light, self.last = Light(), None

    def picture(self, trails, w, h):
        from PySide6.QtOpenGL import QOpenGLFramebufferObject
        self.context.makeCurrent(self.surface)
        if not self.last or (self.last.width(), self.last.height()) != (w, h):
            self.last = QOpenGLFramebufferObject(w, h)
        self.light.draw(trails, w, h, self.last.handle())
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
            self.light, self.failed = None, None

        def initializeGL(self):
            try:
                self.light = Light()
                stage.trails_in_depth.whole = True
            except Exception as e:              # an older card: the stage draws it plainly
                self.failed = str(e)

        def paintGL(self):
            fine = self.devicePixelRatioF()
            if self.light:
                self.light.draw(stage.trails_in_depth, round(self.width() * fine), round(self.height() * fine), self.defaultFramebufferObject())
            p = QPainter(self)
            try:
                if not self.light:
                    sketch(p, self.width(), self.height(), stage.trails_in_depth)
                stage.draw_depth_words(p)
            finally:
                p.end()
    return Pane()


def words(p, w, h, trails, rows, hue, font, size):
    """The names of the tracks that have just come in."""
    shade = QLinearGradient(0, h - size * 5, 0, h)      # the line of words along the foot is to be read, whatever runs under it
    shade.setColorAt(0, QColor(0, 0, 0, 0))
    shade.setColorAt(0.75, QColor(0, 0, 0, 190))
    shade.setColorAt(1, QColor(0, 0, 0, 210))
    p.fillRect(QRectF(0, h - size * 5, w, size * 5), shade)
    if trails.now is None:
        return
    p.setFont(font)
    for x, y, name, row, bright in trails.names(w, h, rows, size):
        ink = QColor(0, 0, 0)
        ink.setAlphaF(0.55 * bright)
        p.setPen(ink)
        p.drawText(QPointF(x + 1, y + 1), name)
        ink = hue(rows[row].colour).lighter(125)
        ink.setAlphaF(bright)
        p.setPen(ink)
        p.drawText(QPointF(x, y), name)
