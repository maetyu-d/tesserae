"""The stage in depth drawn with lasers: the same trails, floor and camera as depth.py has, in as many dots as the screen has.

Each line is a beam with a white core, which cools to a thread once its note has gone, and a point of light where a
track that is sounding has got to. The floor is dark glass with a grid on it, and gives the beams back; the mountains and the worlds in the sky are drawn in lines as well. All light adds up, so nothing hides anything but the
mountains, and what is bright glows."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter

from .depth import GIVEN, ROCK, SEEN, STRIP, TRIANGLES, ALL, Light, sketch_small

LEVELS = 5                      # how many smaller pictures its glow is spread in: a quarter of its size, and each half the last

BEAM = SEEN + GIVEN + """
uniform float flip;                     // -1 for what the floor gives back
out vec2 at; out float off;             // along and across, in dots; 1 over how far off
flat out float long_; flat out float bright; flat out vec3 colour;
float thick(float z) { return max(0.75, 0.024 * lens.x / z); }
void main() {
    float now = time.x, grow = clamp((now - a.w) / max(b.w - a.w, 1e-5), 0.0, 1.0), last = max(0.0, now - max(b.w, a.w));
    float gone = clamp((now - more.x) / 6.0, 0.0, 1.0);
    vec3 p = a.xyz, q = mix(a.xyz, b.xyz, grow);
    p.y *= flip; q.y *= flip;
    p = seen(p); q = seen(q);
    const float near = 0.9;
    bright = (0.09 + 0.20 * ink.w) * (0.35 + 0.65 * exp(-last / 20.0)) * (1.0 - 0.55 * time.w) + (0.5 + 1.7 * ink.w) * exp(-0.6 * last);
    bright *= (1.0 - gone) * (1.0 - gone);
    if ((p.z < near && q.z < near) || now < a.w || b.w <= a.w || bright < 0.002 || (flip < 0.0 && bright < 0.05)) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
    if (p.z < near) p = mix(p, q, (near - p.z) / (q.z - p.z));
    if (q.z < near) q = mix(q, p, (near - q.z) / (p.z - q.z));
    vec2 s = p.xy * lens.x / p.z, e = q.xy * lens.x / q.z;
    bool end = (gl_VertexID & 1) == 1;
    float side = (gl_VertexID & 2) == 2 ? 1.0 : -1.0, z = end ? q.z : p.z;
    long_ = length(e - s);
    vec2 along = long_ > 1e-3 ? (e - s) / long_ : vec2(1.0, 0.0), across = vec2(-along.y, along.x);
    float out_ = mix(6.0, 13.0, smoothstep(0.15, 0.8, bright)) * thick(min(p.z, q.z)) + 2.0;
    vec2 place = (end ? e + along * out_ : s - along * out_) + across * side * out_;
    at = vec2(end ? long_ + out_ : -out_, side * out_);
    off = mix(1.0 / p.z, 1.0 / q.z, at.x / max(long_, 1e-3));
    off = clamp(off, min(1.0 / p.z, 1.0 / q.z), max(1.0 / p.z, 1.0 / q.z));
    colour = pow(ink.rgb, vec3(2.2));
    gl_Position = vec4(place.x / (lens.z * 0.5), (place.y + lens.w * 0.5 - lens.y) / (lens.w * 0.5), 0.0, 1.0);
}"""

GLOW = """#version 410 core
in vec2 at; in float off; flat in float long_; flat in float bright; flat in vec3 colour;
uniform vec4 lens; uniform float flip;
out vec4 made;
void main() {
    float z = 1.0 / off, real = 0.024 * lens.x / z, s = max(0.75, real);
    float d = length(vec2(max(0.0, max(-at.x, at.x - long_)), at.y)) / s;
    float fade = exp(-max(z - 14.0, 0.0) / 30.0) * min(1.0, 0.35 + 0.65 * real / s);
    float halo = max(0.0, exp(-d / 2.6) - mix(0.0995, 0.0067, smoothstep(0.15, 0.8, bright))), core = exp(-d * d);
    vec3 c = flip < 0.0 ? colour * halo * 0.16 : colour * (core * 1.5 + halo * 0.34) + vec3(core * core * 0.55 * min(bright * bright, 1.3));
    made = vec4(c * bright * fade, 1.0);
}"""

SHEET = SEEN + GIVEN + """
out float down; flat out float bright; flat out vec3 colour;
void main() {                           // light falling from a line that has just been drawn, down to the floor
    float now = time.x, grow = clamp((now - a.w) / max(b.w - a.w, 1e-5), 0.0, 1.0);
    bright = (0.2 + ink.w) * exp(-1.1 * max(0.0, now - max(b.w, a.w))) * (now < more.x ? 1.0 : 0.0);
    if (now < a.w || b.w <= a.w || bright < 0.02) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
    vec3 p = (gl_VertexID & 1) == 1 ? mix(a.xyz, b.xyz, grow) : a.xyz;
    down = (gl_VertexID & 2) == 2 ? 1.0 : 0.0;
    colour = pow(ink.rgb, vec3(2.2));
    gl_Position = put(seen(vec3(p.x, p.y * (1.0 - down), p.z)));
}"""

FALL = """#version 410 core
in float down; flat in float bright; flat in vec3 colour;
out vec4 made;
void main() { made = vec4(colour * bright * 0.16 * (1.0 - down) * (1.0 - down), 1.0); }"""

SPARK = SEEN + GIVEN + """
out vec2 at; flat out float bright; flat out vec3 colour;
void main() {
    vec3 p = seen(a.xyz);
    at = vec2((gl_VertexID & 1) * 2 - 1, (gl_VertexID & 2) - 1);
    bright = ink.w; colour = pow(ink.rgb, vec3(2.2));
    float size = max(9.0, (0.55 + 0.75 * ink.w) * lens.x / p.z);
    gl_Position = p.z < 1.5 ? vec4(2.0, 2.0, 2.0, 1.0) : put(p) + vec4(at * size * p.z / (lens.zw * 0.5), 0.0, 0.0);
}"""

FLASH = """#version 410 core
in vec2 at; flat in float bright; flat in vec3 colour;
out vec4 made;
void main() {                           // where a line has got to: a point, and four fine spikes of light
    float d = length(at), edge = max(0.0, 1.0 - d);
    float spikes = (exp(-abs(at.y) * 60.0) + exp(-abs(at.x) * 60.0)) * edge * edge * edge;
    made = vec4((vec3(1.0) * exp(-d * d * 190.0) * 3.0 + colour * (0.5 * exp(-d * 9.0) * edge + 0.55 * spikes)) * bright, 1.0);
}"""

PEAK = ROCK.replace("void main() {", "out vec3 corner; out float far;\nvoid main() {\n    corner = vec3(gl_VertexID % 3 == 0, gl_VertexID % 3 == 1, gl_VertexID % 3 == 2);").replace(
    "put(snap(seen(a.xyz)));", "put(seen(a.xyz)); far = gl_Position.w;")

WIRE = """#version 410 core
in float high; in float light; flat in float snow; flat in float range; in vec3 corner; in float far;
uniform vec4 time; uniform vec3 tint;
out vec4 made;
void main() {                           // dark faces, with their edges drawn
    vec3 d = corner / max(fwidth(corner), vec3(1e-5));
    float line = exp(-pow(min(d.x, min(d.y, d.z)) / 0.85, 2.0)), up = smoothstep(0.0, 1.5 + 2.0 * range, high);
    vec3 edge = mix(tint, vec3(1.0), high > snow ? 0.45 : 0.05);
    vec3 c = tint * 0.014 * light * up + vec3(0.0015, 0.0012, 0.005) + edge * line * up * (0.26 + 0.22 * light) * (1.0 - 0.15 * range) * (0.8 + 0.5 * time.y);
    made = vec4(c, 1.0);
}"""

THREAD = """
float thread(float v, float wide) { float d = abs(fract(v - 0.5) - 0.5) / max(wide, 1e-5); return exp(-d * d * 1.6) * min(1.0, 0.45 / max(wide, 1e-5)); }   // a line at each whole number; wide: one dot, in them
"""

POOL = SEEN + GIVEN + """
out vec3 at; flat out float bright; flat out vec3 colour;       // where on the floor from under the line's end, and how far off
out vec2 g;
void main() {
    vec2 o = vec2((gl_VertexID & 1) * 2 - 1, (gl_VertexID & 2) - 1) * 5.5;
    vec3 p = vec3(a.x + o.x, 0.0, a.z + o.y), q = seen(p);
    at = vec3(o, q.z); g = p.xz;
    bright = ink.w / (0.8 + 0.35 * a.y); colour = pow(ink.rgb, vec3(2.2));
    gl_Position = put(q);
}"""

LIT = "#version 410 core" + THREAD + """
in vec3 at; flat in float bright; flat in vec3 colour; in vec2 g;
out vec4 made;
void main() {                           // light round where a line has got to, caught by the grid
    vec2 dots_ = vec2(length(vec2(dFdx(g.x), dFdy(g.x))), length(vec2(dFdx(g.y), dFdy(g.y)))) * 0.5;
    float grid = max(thread(g.x * 0.5, dots_.x), thread(g.y * 0.5, dots_.y));
    made = vec4(colour * bright * max(0.0, exp(-dot(at.xy, at.xy) / 5.0) - 0.0024) * (0.05 + 0.6 * grid) * exp(-max(0.0, at.z - 12.0) / 26.0), 1.0);
}"""

FURTHEST = ALL.replace("0.0, 1.0); }", "1.0, 1.0); }")      # behind everything
NIGHT = "#version 410 core" + THREAD + """
uniform vec4 view; uniform vec4 lens; uniform vec4 time; uniform vec3 tint;    // time: the beat, how near the camera is, its bearing
uniform vec4 kicks[4];
out vec4 made;
const float TAU = 6.2831853;
float chance(vec2 p) { vec3 k = fract(vec3(p.xyx) * 0.1031); k += dot(k, k.yzx + 33.33); return fract((k.x + k.y) * k.z); }
float cloud(vec2 p, float cells) {
    vec2 i = floor(p), q = fract(p); q = q * q * (3.0 - 2.0 * q);
    vec2 x = mod(vec2(i.x, i.x + 1.0), cells);
    return mix(mix(chance(vec2(x.x, i.y)), chance(vec2(x.y, i.y)), q.x), mix(chance(vec2(x.x, i.y + 1.0)), chance(vec2(x.y, i.y + 1.0)), q.x), q.y);
}
float across(float u, float at) { float x = u / TAU - at; return (x - floor(x + 0.5)) * TAU; }
// a world drawn in lines round and lines from pole to pole, turning
vec3 world(vec2 p, float r, vec3 ink, float lean, float dot_) {
    vec2 n = p / r;
    float d = dot(n, n), rim = exp(-pow((sqrt(d) - 1.0) * r / dot_ / 0.9, 2.0));
    vec3 c = ink * rim * 0.55;
    if (d < 1.0) {
        vec3 q = vec3(n, sqrt(1.0 - d));
        q.xy = vec2(q.x * cos(lean) - q.y * sin(lean), q.x * sin(lean) + q.y * cos(lean));
        float grain = dot_ / r / max(q.z, 0.08), lat = asin(clamp(q.y, -1.0, 1.0)) / TAU * 24.0, lon = atan(q.x, q.z) / TAU * 24.0 + time.x * 0.03;
        float round_ = thread(lat, grain * 24.0 / TAU), pole = thread(lon, grain * 24.0 / TAU / max(sqrt(1.0 - q.y * q.y), 0.05)) * smoothstep(0.995, 0.95, abs(q.y));
        c += ink * max(round_, pole) * (0.10 + 0.32 * max(0.0, dot(vec3(n, sqrt(1.0 - d)), normalize(vec3(-0.7, 0.5, 0.4)))));
    }
    return c;
}
void main() {
    float up = gl_FragCoord.y - (lens.w - lens.y), pulse = 0.0;
    for (int i = 0; i < 4; i++) pulse += time.x >= kicks[i].x ? kicks[i].y * exp(-2.2 * (time.x - kicks[i].x)) : 0.0;
    float lift = 0.8 + 0.5 * time.y;
    vec3 c = vec3(0.0015, 0.0012, 0.005);
    float u = (gl_FragCoord.x - lens.z * 0.5) / lens.x + time.z, e = up / lens.x, dot_ = 1.0 / lens.x;
    float z = view.w * lens.x / max(-up, 1e-3), x = (gl_FragCoord.x - lens.z * 0.5) * z / lens.x;
    vec2 g = vec2(x * view.x + (z - view.z) * view.y, -x * view.y + (z - view.z) * view.x);
    if (up >= 0.0 || z > 170.0) {
        e = max(e, 0.0);
        c += tint * (0.040 * exp(-e * 26.0) + 0.010 * exp(-e * 6.0)) * lift * (1.0 + 0.5 * min(pulse, 1.0));
        float veil = cloud(vec2(u / TAU * 14.0, e * 3.0), 14.0) * 0.6 + cloud(vec2(u / TAU * 42.0, e * 9.0 + 7.0), 42.0) * 0.4;
        c += mix(tint, vec3(0.5, 0.2, 1.0), 0.4) * 0.022 * smoothstep(0.45, 0.9, veil);
        for (int k = 0; k < 2; k++) {                   // stars: points, not squares
            float cells = k == 0 ? 150.0 : 420.0;
            vec2 q = vec2(u / TAU * cells, e / TAU * cells), cell = floor(q);
            cell.x = mod(cell.x, cells);
            float pick = chance(cell + 31.0 * float(k));
            if (pick > 0.86) {
                vec2 o = (fract(q) - 0.5 - 0.6 * (vec2(chance(cell + 3.0), chance(cell + 17.0)) - 0.5)) * TAU / cells * lens.x / max(1.0, min(lens.z, lens.w) / 1000.0);
                c += mix(vec3(0.8, 0.88, 1.0), tint, 0.3) * exp(-dot(o, o) * 1.1) * (k == 0 ? 1.1 : 0.45) * (0.6 + 0.4 * sin(time.x * 0.7 + pick * 900.0)) * smoothstep(0.0, 0.08, e);
            }
        }
        float whole = min(0.36, 0.9 * lens.y / lens.x);
        c += world(vec2(across(u, 0.13), e - 0.46 * whole), 0.36 * whole, mix(tint, vec3(1.0, 0.75, 0.6), 0.4), 0.35, dot_) * lift;
        vec2 p = vec2(across(u, 0.52), e - 0.62 * whole);
        float r = 0.16 * whole;
        vec3 cold = mix(tint, vec3(0.6, 0.8, 1.0), 0.5);
        c += world(p, r, cold, -0.3, dot_) * lift;
        vec2 q = vec2(p.x * 0.94 + p.y * 0.34, (p.y * 0.94 - p.x * 0.34) * 3.6);
        float ring = length(q) / r;                     // and three rings round the smaller
        if (ring > 1.3 && ring < 2.3 && (dot(p, p) > r * r || q.y < 0.0)) c += cold * thread((ring - 1.45) * 4.0, fwidth(ring * 4.0)) * 0.4 * lift;
        c += world(vec2(across(u, 0.81), e - 0.66 * whole), 0.09 * whole, mix(tint, vec3(1.0), 0.6), 0.1, dot_) * lift;
    } else {
        float away = length(g), haze = exp(-max(0.0, z - 12.0) / 26.0);
        vec2 dots_ = vec2(length(vec2(dFdx(g.x), dFdy(g.x))), length(vec2(dFdx(g.y), dFdy(g.y)))) * 0.5;
        float grid = 0.0, lit = 0.16 * lift;
        float field = smoothstep(46.0, 17.0, away);
        if (field > 0.0) grid = max(thread(g.x * 0.5, dots_.x), thread(g.y * 0.5, dots_.y));
        for (int i = 0; i < 4 && z < 60.0; i++) {       // a kick runs out over the grid as a ring
            float age = time.x - kicks[i].x;
            if (age >= 0.0 && age < 5.0) {
                float o = away - age * 11.0, strong = kicks[i].y * exp(-0.9 * age);
                lit += 0.75 * strong * exp(-o * o / 6.0);
                c += tint * strong * 0.45 * exp(-pow(o / max(0.05, z * dot_ * 1.2 * z / view.w), 2.0)) * haze;
            }
        }
        c += tint * (grid * lit + 0.007) * haze * field;
        c += tint * 0.050 * exp(-view.w / z * 9.0) * lift * (1.0 + 0.5 * min(pulse, 1.0)) * (1.0 - field * 0.5) * smoothstep(20.0, 120.0, z);
    }
    made = vec4(c, 1.0);
}"""

HALVE = """#version 410 core
uniform sampler2D picture; uniform vec4 lens;           // lens: 1 over the size of what is read, and of what is made
out vec4 made;
void main() {
    vec2 p = gl_FragCoord.xy * lens.zw, d = lens.xy;
    made = vec4(min((texture(picture, p).rgb * 4.0 + texture(picture, p + d).rgb + texture(picture, p - d).rgb +
                     texture(picture, p + vec2(d.x, -d.y)).rgb + texture(picture, p - vec2(d.x, -d.y)).rgb) / 8.0, vec3(6.0)), 1.0);
}"""
QUARTER = HALVE.replace("made = vec4(min((texture(picture, p).rgb * 4.0 + ", "made = vec4(min((").replace(" / 8.0", " / 4.0")
SPREAD = """#version 410 core
uniform sampler2D picture; uniform vec4 lens;
out vec4 made;
void main() {
    vec2 p = gl_FragCoord.xy * lens.zw, d = lens.xy * 0.5;
    made = vec4((texture(picture, p + vec2(-d.x * 2.0, 0.0)).rgb + texture(picture, p + vec2(d.x * 2.0, 0.0)).rgb + texture(picture, p + vec2(0.0, d.y * 2.0)).rgb +
                 texture(picture, p - vec2(0.0, d.y * 2.0)).rgb + (texture(picture, p + d).rgb + texture(picture, p - d).rgb + texture(picture, p + vec2(d.x, -d.y)).rgb +
                 texture(picture, p - vec2(d.x, -d.y)).rgb) * 2.0) / 12.0 * 0.85, 1.0);
}"""
SHOWN = """#version 410 core
uniform sampler2D picture; uniform sampler2D glow; uniform vec4 lens;
out vec4 made;
void main() {
    vec2 p = gl_FragCoord.xy / lens.zw, o = p - 0.5;
    vec3 c = texelFetch(picture, ivec2(gl_FragCoord.xy), 0).rgb + texture(glow, p).rgb * 0.16;
    c *= 1.25 * (1.0 - 0.55 * dot(o, o));
    c = c * (2.51 * c + 0.03) / (c * (2.43 * c + 0.59) + 0.14);
    c = pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.0));
    float grain = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));     // so that dark shades run into each other
    made = vec4(c + (grain - 0.5) / 255.0, 1.0);
}"""


class Laser(Light):
    """Draws trails with whichever context is current, as Light does."""
    PROGRAMS = dict(piece=(BEAM, GLOW), sheet=(SHEET, FALL), spark=(SPARK, FLASH), pool=(POOL, LIT), land=(PEAK, WIRE), air=(FURTHEST, NIGHT),
                    quarter=(ALL, QUARTER), halve=(ALL, HALVE), spread=(ALL, SPREAD), last=(ALL, SHOWN))

    def room(self, w, h):
        """The picture, in light of any strength, and the smaller and smaller ones that its glow is spread in."""
        from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
        if self.small and (self.small[0].width(), self.small[0].height()) == (w, h):
            return self.small
        self.small = []
        for i in range(LEVELS + 1):
            kind = QOpenGLFramebufferObjectFormat()
            kind.setInternalTextureFormat(0x8C3A)              # floating point, of 11 bits: enough for light, and half as much to move
            if not i:
                kind.setAttachment(QOpenGLFramebufferObject.Depth)
            made = QOpenGLFramebufferObject(max(1, w >> (i + 1 if i else 0)), max(1, h >> (i + 1 if i else 0)), kind)
            self.gl.glBindTexture(0x0DE1, made.texture())
            for what, value in ((0x2800, 0x2601), (0x2801, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):       # smoothed, and not repeated
                self.gl.glTexParameteri(0x0DE1, what, value)
            self.small.append(made)
        self.gl.glBindTexture(0x0DE1, 0)
        return self.small

    def copy(self, name, source, onto):
        """Read one picture whole and draw it, as a program has it, onto another."""
        gl = self.gl
        onto.bind()
        gl.glViewport(0, 0, onto.width(), onto.height())
        if name != "spread":
            gl.glClear(0x4000)
        self.programs[name].bind()
        gl.glBindTexture(0x0DE1, source.texture())
        self.uniform(name, "lens", 1.0 / source.width(), 1.0 / source.height(), 1.0 / onto.width(), 1.0 / onto.height())
        gl.glDrawArrays(TRIANGLES, 0, 3)

    def draw(self, trails, w, h, onto):
        gl, p = self.gl, self.programs
        heads, _ = self.take(trails)
        now = trails.now if trails.now is not None else 0.0
        tint = [v ** 2.2 for v in trails.glow]          # light is added up as light is, and made into a screen's numbers at the end
        pictures = self.room(w, h)
        c, s, away, high, f, middle = trails.camera(w, h)
        for off in (0x0C11, 0x0B44, 0x0BE2, 0x0B71):
            gl.glDisable(off)
        pictures[0].bind()
        gl.glViewport(0, 0, w, h)
        for name in ("air", "land", "sheet", "piece", "spark", "pool"):
            p[name].bind()
            self.uniform(name, "view", c, s, away, high)
            self.uniform(name, "lens", f, middle, w, h)
            self.uniform(name, "time", now, trails.near, trails.angle % (2 * math.pi), 0.0)
        alight = sum(len(line.pieces) for line in trails.lines.values())
        p["piece"].bind()               # the more lines there are, the further back the old ones stand
        self.uniform("piece", "time", now, trails.near, 0.0, min(1.0, max(0.0, (alight - 300) / 900)))
        gl.glEnable(0x0B71)
        gl.glDepthFunc(0x0203)
        gl.glDepthMask(1)
        gl.glClear(0x4100)              # all of it, which spares the card reading back the last one
        p["land"].bind()
        self.uniform("land", "tint", *tint)
        self.hills[0].bind()
        gl.glDrawArrays(TRIANGLES, 0, self.corners)
        self.hills[0].release()
        p["air"].bind()
        self.empty.bind()
        self.uniform("air", "tint", *tint)
        self.strokes(trails)
        gl.glDrawArrays(TRIANGLES, 0, 3)
        self.empty.release()
        gl.glDisable(0x0B71)
        gl.glEnable(0x0BE2)
        gl.glBlendFunc(1, 1)            # light is added to light

        def put(name, kept, many, *more):
            p[name].bind()
            for which, number in more:
                self.uniform(name, which, number)
            self.kept[kept][0].bind()
            gl.glDrawArraysInstanced(STRIP, 0, 4, many)
            self.kept[kept][0].release()
        if heads:
            put("pool", "heads", len(heads))
        if trails.top:
            put("piece", "pieces", trails.top, ("flip", -1.0))
            put("sheet", "pieces", trails.top)
            put("piece", "pieces", trails.top, ("flip", 1.0))
        if heads:
            put("spark", "heads", len(heads))
        gl.glDisable(0x0BE2)
        self.empty.bind()
        gl.glActiveTexture(0x84C0)
        for a, b in zip(pictures, pictures[1:]):
            self.copy("quarter" if a is pictures[0] else "halve", a, b)
        gl.glEnable(0x0BE2)
        for a, b in zip(pictures[:1:-1], pictures[-2:0:-1]):
            self.copy("spread", a, b)
        gl.glDisable(0x0BE2)
        gl.glBindFramebuffer(0x8D40, onto)
        gl.glViewport(0, 0, w, h)
        p["last"].bind()
        gl.glActiveTexture(0x84C1)
        gl.glBindTexture(0x0DE1, pictures[1].texture())
        gl.glActiveTexture(0x84C0)
        gl.glBindTexture(0x0DE1, pictures[0].texture())
        gl.glUniform1i(p["last"].uniformLocation("picture"), 0)
        gl.glUniform1i(p["last"].uniformLocation("glow"), 1)
        self.uniform("last", "lens", 0.0, 0.0, w, h)
        gl.glDrawArrays(TRIANGLES, 0, 3)
        gl.glActiveTexture(0x84C1)
        gl.glBindTexture(0x0DE1, 0)
        gl.glActiveTexture(0x84C0)
        gl.glBindTexture(0x0DE1, 0)
        p["last"].release()
        self.empty.release()


def sketch(p, w, h, trails):
    """The same picture drawn plainly, without the graphics card."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    sketch_small(p, w, h, trails)
    p.restore()


def words(p, w, h, scene, trails, size, hue, ink, quiet):
    """Over the picture: the lines of words, and the names of tracks that have just come in, in smooth thin letters."""
    font = QFont()
    font.setFamilies(["Menlo", "DejaVu Sans Mono", "Courier New"])
    font.setStyleHint(QFont.Monospace)
    font.setPixelSize(max(8, round(size)))
    fm, edge = QFontMetricsF(font), size * 1.3
    p.setFont(font)
    p.setRenderHint(QPainter.TextAntialiasing)

    def put(x, y, text, colour, alpha=1.0):
        dark, light = QColor(0, 0, 0, round(150 * alpha)), QColor(colour)
        light.setAlphaF(light.alphaF() * alpha)
        p.setPen(dark)
        p.drawText(QPointF(x + 1, y + 1), text)
        p.setPen(light)
        p.drawText(QPointF(x, y), text)
        return x + fm.horizontalAdvance(text)
    put(edge, edge + fm.ascent(), fm.elidedText(scene.title, Qt.ElideRight, w - 2 * edge), quiet)
    foot = h - edge - fm.descent()
    right = w - edge - fm.horizontalAdvance(scene.where)
    put(right, foot, scene.where, ink)
    x = edge
    for i, (name, playing) in enumerate(scene.form):
        long_ = fm.horizontalAdvance(name)
        if x + long_ > right - 2 * size:
            put(x, foot, "…", quiet)
            break
        put(x, foot, name, ink if playing else quiet, 1.0 if playing else 0.7)
        if playing:                     # a line of light under the section that is playing
            p.fillRect(QRectF(x, foot + fm.descent() + 1, long_, max(1.0, size / 12)), hue(scene.tint))
        x += long_ + size * 1.4
    for x, y, name, row, bright in trails.names(w, h, scene.rows, size):
        put(x, y, name, hue(scene.rows[row].colour).lighter(135), bright)
