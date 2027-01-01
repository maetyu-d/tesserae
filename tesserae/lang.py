"""The cell language: a small grid of instructions that playheads travel through.

The notation and instructions follow boustro; the pattern functions and the
mirror, skip and random-turn glyphs come from HELIX. A cell's playheads start at
the beginning of its section and circulate until the section ends.
"""

import bisect
import difflib
import dataclasses
import functools
import heapq
import math
import random
import re
from dataclasses import dataclass, field
from fractions import Fraction

MAX_WORK = 200_000       # evaluated terms in one cell, plus some for each beat of its length
MAX_EVENTS = 20_000
MAX_IDLE = 4096          # instructions in a row that take no time
MAX_DEPTH = 80
MAX_FLOWS = 32
MAX_HEADS = 32
MAX_VOICES = 8
MAX_PLAYS = 512          # sections one form may play

SCALES = {
    "major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10),
    "dorian": (0, 2, 3, 5, 7, 9, 10), "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11), "mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "locrian": (0, 1, 3, 5, 6, 8, 10), "harmonicMinor": (0, 2, 3, 5, 7, 8, 11),
    "majorPentatonic": (0, 2, 4, 7, 9), "minorPentatonic": (0, 3, 5, 7, 10),
    "wholeTone": (0, 2, 4, 6, 8, 10), "chromatic": tuple(range(12)),
}
CHROMATIC = SCALES["chromatic"]
PITCH_NAMES = ("C", "Cs", "D", "Eb", "E", "F", "Fs", "G", "Ab", "A", "Bb", "B")
RIGHT, LEFT, UP, DOWN = (1, 0), (-1, 0), (0, -1), (0, 1)
ARROWS = {">": RIGHT, "<": LEFT, "^": UP, "v": DOWN}
DIRECTIONS = {"right": RIGHT, "left": LEFT, "up": UP, "down": DOWN,
              "upRight": (1, -1), "upLeft": (-1, -1), "downRight": (1, 1), "downLeft": (-1, 1)}
GLYPHS = {".", "@", "/", "\\", "#", "?"}
TURNS = {"L": "anticlockwise", "R": "clockwise", "U": "back"}      # cells that turn the playhead from its own heading
RELATIVE = {"ahead": lambda dx, dy: (dx, dy), "back": lambda dx, dy: (-dx, -dy),
            "clockwise": lambda dx, dy: (-dy, dx), "anticlockwise": lambda dx, dy: (dy, -dx)}


class CellError(Exception):
    def __init__(self, message, source="cell", line=None, cell=None):
        super().__init__(message)
        self.message, self.source, self.line = message, source, line
        self.cell = cell       # (column, row) in the cell's grid, when known

    def __str__(self):
        where = self.source + (f", line {self.line}" if self.line else "")
        return f"{where}: {self.message}"


class Problem(Exception):
    """A mistake in the code, before its place is known."""


class Beyond(Problem):
    """A pitch outside 0 to 127: a mistake, unless chance chose it."""


@dataclass
class Event:
    beat: float            # from the start of the cell
    hold: float            # beats the gate stays open
    pitch: object          # MIDI number, or None for the instrument's own pitch
    controls: dict = field(default_factory=dict)
    glide: tuple = None    # (the pitch it slides from, over how many beats), or None
    moves: tuple = None    # ((control, its shape while the note sounds), ...), or None
    sample: tuple = None   # ("record", name), or ("replay", name, from, to, speed or "fit"): the song's own sound, not a note


@dataclass
class Result:
    events: list = field(default_factory=list)
    error: object = None   # CellError
    stale: bool = False    # events are from the last version that worked
    gains: list = field(default_factory=list)   # (beat, target dB, beats to get there)
    # A form's sections: (beat, name, beats, only, mute, semitones, {name: value passed to its cells}).
    plays: list = field(default_factory=list)
    rule: bool = False                          # the cell was empty, and its track's rule played
    reads: list = field(default_factory=list)   # what it read: track names, and "last"
    beats: object = 0                           # how long the cell ran for, in the song's beats
    voices: list = field(default_factory=list)  # a track's voice( ) lines: (name, {name: value})
    tempos: list = field(default_factory=list)  # a form's tempo changes: (beat, bpm, beats to get there)
    section_tempo: tuple = None                 # (bpm, beats to get there) asked for by a section's code
    rate: object = 1                            # this cell's own tempo, as a multiple of the song's
    # Timed instructions: (beat, until, head, start and end in the text, column, row).
    trace: list = field(default_factory=list)
    # Time spent on other tracks' boards: (beat, until, head, that track's name, column, row).
    visits: list = field(default_factory=list)
    # Times a playhead found company on its cell: (beat, head, the board's track or None at home, column, row).
    meetings: list = field(default_factory=list)
    hosts: list = field(default_factory=list)   # tracks whose own playheads it looked for while on their boards
    # Effects asked for: (beat, None for this track or the name of a bus or "all", the effect, ((control, value), ...)).
    effects: list = field(default_factory=list)
    bus: str = ""                               # the bus a track's code sends the whole track to
    # A metre of its own, each time one is set: (beat, the lengths of its bars in beats, going round; () is the section's,
    # the playhead that set it).
    metres: list = field(default_factory=list)
    when: tuple = field(default=(None, None), repr=False, compare=False)       # the events and their beats, for span( )

    def span(self, start, end):
        """Which events can start in [start, end) beats: none outside events[a:b] does."""
        if self.when[0] is not self.events or len(self.when[1]) != len(self.events):
            self.when = self.events, [e.beat for e in self.events]
            if self.when[1] != sorted(self.when[1]):        # a cell that went wrong can leave them in any order
                self.when = self.events, [None] * len(self.events)
        beats = self.when[1]
        if not beats or beats[0] is None:
            return 0, len(beats)
        return bisect.bisect_left(beats, start - 1e-6), bisect.bisect_right(beats, end + 1e-6)


@dataclass
class Context:
    length: int                # beats in this cell
    beats_per_bar: int = 4
    metres: dict = None        # in the form: beats to the bar for each section that has a metre of its own
    tempo: float = 120.0
    section: int = 0
    section_name: str = ""
    track: int = 0
    track_name: str = ""
    seed: int = 1
    key: str = ""              # names this cell for chance, so moving it keeps its draws
    pitched: bool = True
    gated: bool = True
    params: dict = None        # the instrument's controls, or None to accept any
    effects: dict = None       # the effects there are: name -> {control: default}, or None to accept any
    visit: int = 0             # how many times the form has played this section before
    sections: dict = None      # for the form: the sections it can play, name -> beats
    given: dict = None         # values the form passed to this playing of the section
    # read("from", track name) or read("last", None) gives that cell's Result, or None.
    # In the form, read("count", track name or None, (which play, the result so far)) gives a number.
    read: object = None
    taken: frozenset = None    # names a voice cannot take: the other tracks'
    shapers: dict = None       # every track an effect can listen to with by: -> "", or why it cannot; None to accept any
    voice: str = None          # when this is a voice of the track: its name
    # For edges(\cross): every track's code for this section, top to bottom, as (name, sources), and which is this one.
    boards: tuple = None
    at: int = 0
    sounds: frozenset = frozenset()     # the project's named sounds, which cannot be recorded over


# -- values ---------------------------------------------------------------------

class Pitch:
    """A named note such as D3: a fixed pitch whatever scale is set. Holds a MIDI number."""
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        return isinstance(other, Pitch) and other.value == self.value

    def __hash__(self):
        return hash(("pitch", self.value))

    def __repr__(self):
        v = self.value
        return f"{PITCH_NAMES[v % 12]}{v // 12 - 1}" if isinstance(v, int) else f"pitch {float(v):g}"


class Symbol(str):
    pass


class Blank:
    """`_`, a rest: inside a phrase, as a note's pitch, or what a chain gives when it has nothing to learn from."""


class Tone:
    """A note a chain learnt whole: its pitch, the time it takes and, where that is shorter, how long it sounds."""
    __slots__ = ("degree", "step", "hold")

    def __init__(self, degree, step, hold):
        self.degree, self.step, self.hold = degree, step, hold


class Dice(random.Random):
    """A playhead's own chance. It marks when it has been thrown, so that a note whose pitch was left to chance
    can be left out when the draw lands beyond the range of pitch, rather than turn the cell into a mistake."""
    thrown = False

    def random(self):
        self.thrown = True
        return super().random()

    def getrandbits(self, k):
        self.thrown = True
        return super().getrandbits(k)

    def gauss(self, mu, sigma):         # every second one comes from a store, without a throw of its own
        self.thrown = True
        return super().gauss(mu, sigma)




BLANK = Blank()


@dataclass
class Items:
    """A list that carries settings, as in [2, 7, hold: 1]."""
    values: list
    named: dict


@dataclass
class Quote:
    instruction: tuple
    env: dict


@dataclass
class Address:
    x: int
    y: int


@dataclass
class Phrase:
    notes: list            # dicts: beat, degree, step, hold, hits, controls, semitones
    length: Fraction
    column: Fraction


def describe(v):
    if isinstance(v, Pitch):
        return f"the note {v!r}"
    if isinstance(v, Symbol):
        return "\\" + v
    if isinstance(v, (int, float)):
        return str(int(v) if isinstance(v, int) else round(v, 6))
    if isinstance(v, Fraction):
        return str(v)
    return {list: "a list", Items: "a list with settings", Quote: "an instruction in { }", Address: "a cell",
            Phrase: "a phrase", Blank: "_", Tone: "a note from a chain"}.get(type(v), "nothing")


PLAIN = frozenset((int, float, Fraction))      # asked of the type itself: isinstance on a Fraction is slow


def is_number(v):
    return type(v) in PLAIN or isinstance(v, (int, float, Fraction))


def earlier(a, b):
    """a < b. Exact numbers are compared by cross-multiplying, which is much quicker than Fraction's own way."""
    try:
        return a.numerator * b.denominator < b.numerator * a.denominator
    except AttributeError:      # a decimal
        return a < b


def same(a, b):
    """a == b, for moments in time; exact numbers are kept in lowest terms, so their parts can be compared."""
    if a is b:
        return True
    try:
        return a.numerator == b.numerator and a.denominator == b.denominator
    except AttributeError:
        return a == b


def number(v, what="this"):
    if not is_number(v):
        raise Problem(f"{what} needs a number, not {describe(v)}")
    return v


LARGEST = 1 << 63


def tidy_number(v):
    """Keep numbers small enough to compute with: whole, exact ratio or decimal."""
    kind = type(v)
    if kind is int:
        if -LARGEST < v < LARGEST:
            return v
        raise Problem("a number grew too large")
    if kind is float:
        if math.isfinite(v):
            return v
        raise Problem("a number grew too large")
    if kind is Fraction or isinstance(v, Fraction):
        if v.denominator == 1:
            v = v.numerator
        elif v.denominator.bit_length() > 48 or v.numerator.bit_length() > 62:
            v = float(v)
    if isinstance(v, int) and v.bit_length() > 63:
        raise Problem("a number grew too large")
    if isinstance(v, float) and not math.isfinite(v):
        raise Problem("a number grew too large")
    return v


def whole(v, what="this"):
    number(v, what)
    if v != int(v):
        raise Problem(f"{what} needs a whole number, not {describe(v)}")
    return int(v)


SHORTEST = Fraction(1, 480)     # of a beat: the shortest time chance may draw


def beats(v, what, zero=False):
    number(v, what)
    v = Fraction(v).limit_denominator(9600) if isinstance(v, float) else Fraction(v)
    if v < 0 or (v == 0 and not zero):
        raise Problem(f"{what} must be longer than zero")
    return v


def direction(v, heading):
    """An absolute direction, or a turn from the way the playhead is heading."""
    if isinstance(v, Symbol) and v in DIRECTIONS:
        return DIRECTIONS[v]
    if isinstance(v, Symbol) and v in RELATIVE:
        return RELATIVE[v](*heading)
    raise Problem("a direction is \\right, \\left, \\up or \\down, a diagonal such as \\downRight, "
                  "or a turn: \\clockwise, \\anticlockwise, "
                  f"\\back or \\ahead; not {describe(v)}")


NOTE_NAME = re.compile(r"^([A-G])([sb]?)(\d)$")
SEMITONE = dict(C=0, D=2, E=4, F=5, G=7, A=9, B=11)


def note_name(name):
    m = NOTE_NAME.match(name)
    if not m:
        return None
    letter, mark, octave = m.groups()
    return Pitch(SEMITONE[letter] + {"s": 1, "b": -1, "": 0}[mark] + 12 * (int(octave) + 1))


# -- reading ----------------------------------------------------------------------

TOKEN = re.compile(r"""\s*(?:(?P<num>0x[0-9a-fA-F]+|\d+\.\d+|\.\d+|\d+)|(?P<sym>\\[A-Za-z_]\w*)|(?P<name>[A-Za-z_]\w*)
    |(?P<op>&&|\|\||==|!=|<=|>=|<<|>>|[-+*/%<>=!~&|^?:.,()\[\]{}@#\\]))""", re.X)
LEVELS = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6, "<": 7, "<=": 7, ">": 7, ">=": 7,
          "<<": 8, ">>": 8, "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}
OPEN, CLOSE = "([{", ")]}"


class Parser:
    def __init__(self, text):
        self.toks, pos = [], 0
        while text[pos:].strip():
            m = TOKEN.match(text, pos)
            if not m:
                raise Problem(f"'{text[pos:].strip()[0]}' does not belong here")
            self.toks.append((m.lastgroup, m.group(m.lastgroup)))
            pos = m.end()
        self.i = 0

    def peek(self, k=0):
        return self.toks[self.i + k] if self.i + k < len(self.toks) else ("end", "")

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def accept(self, text):
        if self.peek() == ("op", text):
            self.i += 1
            return True
        return False

    def expect(self, text):
        if not self.accept(text):
            got = self.peek()[1]
            if not got:
                raise Problem("a bracket is left open" if text in ",)]}" else f"'{text}' is missing at the end")
            raise Problem(f"expected '{text}' before '{got}'")

    def done(self):
        if self.peek()[0] != "end":
            raise Problem(f"'{self.peek()[1]}' is left over; put | between cells")

    def instruction(self):
        kind, text = self.peek()
        if kind == "end" or text == "}":
            return None                       # an empty cell, or { }
        ends = self.peek(1)[1] in ("", "}")
        if text in GLYPHS and kind == "op" and ends:
            self.next()
            return ("glyph", text) if text != "." else None
        if text in ARROWS and ends:
            self.next()
            return ("turn", ARROWS[text])
        if text in TURNS and kind == "name" and ends:
            self.next()
            return ("glyph", text)
        if kind == "name" and self.peek(1) == ("op", "="):
            self.i += 2
            return ("assign", text, self.expression())
        return ("do", self.expression())

    def expression(self, level=0):
        left = self.unary()
        while True:
            kind, op = self.peek()
            if kind == "op" and LEVELS.get(op, 0) > level:
                self.next()
                left = ("bin", op, left, self.expression(LEVELS[op]))
            elif level == 0 and self.accept("?"):
                yes = self.expression()
                self.expect(":")
                return ("pick", left, yes, self.expression())
            else:
                return left

    def unary(self):
        kind, op = self.peek()
        if kind == "op" and op in "-!~+":
            self.next()
            return ("un", op, self.unary())
        node = self.primary()
        while True:
            if self.accept("["):
                node = ("index", node, self.expression())
                self.expect("]")
            elif self.accept("."):
                kind, name = self.next()
                if kind != "name":
                    raise Problem("a name should follow the dot")
                if node == ("name", "world") and name == "cell":
                    node = ("name", "cell")
                    continue
                self.expect("(")
                node = ("method", node, name, *self.arguments(")"))
            elif node[0] == "name" and self.accept("("):
                node = ("call", node[1], *self.arguments(")"))
            else:
                return node

    def primary(self):
        kind, text = self.next()
        if kind == "num":
            return ("lit", int(text, 16) if text.startswith("0x") else tidy_number(Fraction(text)))
        if kind == "sym":
            return ("lit", Symbol(text[1:]))
        if kind == "name":
            return ("lit", BLANK) if text == "_" else ("name", text)
        if text == "(":
            node = self.expression()
            self.expect(")")
            return node
        if text == "[":
            return ("list", *self.arguments("]"))
        if text == "{":
            node = self.instruction()
            self.expect("}")
            return ("quote", node)
        raise Problem(f"'{text}' does not belong here" if text else "something is missing at the end")

    def arguments(self, close):
        args, named = [], {}
        if self.accept(close):
            return args, named
        while True:
            if self.peek()[0] == "name" and self.peek(1) == ("op", ":"):
                key = self.next()[1]
                self.next()
                if key in named:
                    raise Problem(f"'{key}:' is given twice")
                named[key] = self.expression()
            elif named:
                raise Problem("plain values come before named settings")
            else:
                args.append(self.expression())
            if self.accept(close):
                return args, named
            self.expect(",")


def logical_lines(code):
    """(line number, start, text) with comments blanked; open brackets join lines."""
    clean = re.sub(r"//[^\n]*", lambda m: " " * len(m.group()), code)
    out, depth, start, first, line = [], 0, 0, 1, 1
    for i, c in enumerate(clean + "\n"):
        if c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth = max(0, depth - 1)
        elif c == "\n":
            if depth == 0 or i >= len(clean):
                if clean[start:i].strip():
                    out.append((first, start, clean[start:i]))
                start, first = i + 1, line + 1
            line += 1
    return out


def split_cells(text):
    """[(offset, source)] between top-level single bars."""
    cells, depth, start, i = [], 0, 0, 0
    while i < len(text):
        c = text[i]
        if c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth -= 1
        elif c == "|" and depth <= 0:
            if text[i:i + 2] == "||":
                i += 2
                continue
            cells.append((start, text[start:i]))
            start = i + 1
        i += 1
    cells.append((start, text[start:]))
    if len(cells) > 1 and not cells[-1][1].strip():
        cells.pop()
    return cells


DEF = re.compile(r"\s*def\s+([A-Za-z_]\w*)\s*(\(([^()]*)\))?\s*(=|(?=\{))")
HEAD = re.compile(r"\s*head\s+(\d+)\s+(\d+)\s*([<>]?[\^v]?)\s*$")       # `>v` heads down and right


def heading(arrows):
    """The direction a `head` line gives: one arrow, or two for a diagonal."""
    return (sum(ARROWS[c][0] for c in arrows), sum(ARROWS[c][1] for c in arrows)) if arrows else RIGHT
LABEL = re.compile(r"\s*([A-Za-z_]\w*)\s*:(?!:)")


@dataclass
class Slot:
    instruction: object
    line: int
    start: int
    end: int
    source: str = "cell"
    x: int = None          # column and row in the cell's grid
    y: int = None


EMPTY = Slot(None, None, 0, 0)


@dataclass
class Program:
    defs: dict = field(default_factory=dict)       # name -> (params or None, node, label, line)
    rows: list = field(default_factory=list)
    heads: list = field(default_factory=list)
    places: dict = field(default_factory=dict)


def read_cell(text):
    p = Parser(text)
    node = p.instruction()
    p.done()
    return node


def read(code, label):
    prog = Program()
    for line, start, text in logical_lines(code):
        try:
            m = DEF.match(text)
            if m:
                name, params = m.group(1), m.group(3)
                if name in RESERVED or note_name(name):
                    raise Problem(f"'{name}' already means something")
                names = None
                if m.group(2):
                    names = [p.strip() for p in params.split(",") if p.strip()]
                    for p in names:
                        if not p.isidentifier() or p in RESERVED or note_name(p):
                            raise Problem(f"'{p}' cannot name a blank in '{name}'")
                p = Parser(text[m.end():])
                node = p.expression()
                p.done()
                prog.defs[name] = (names, node, label, line)
                continue
            if re.match(r"\s*def\b", text):
                raise Problem("write def name = value, or def name(a, b) { instruction }")
            m = HEAD.match(text)
            if m:
                prog.heads.append((int(m.group(1)), int(m.group(2)), heading(m.group(3)), line))
                continue
            row = []
            for offset, cell in split_cells(text):
                m = LABEL.match(cell)
                if m:
                    if m.group(1) in RESERVED or m.group(1) in prog.places:
                        raise Problem(f"'{m.group(1)}' is already taken")
                    prog.places[m.group(1)] = (len(row), len(prog.rows))
                    offset, cell = offset + m.end(), cell[m.end():]
                lead = len(cell) - len(cell.lstrip())
                at = line + text[:offset + lead].count("\n")
                try:
                    instruction = read_cell(cell)
                except Problem as e:
                    raise CellError(str(e), label, at, (len(row), len(prog.rows)))
                row.append(Slot(instruction, at, start + offset + lead,
                                start + offset + len(cell.rstrip()), label, len(row), len(prog.rows)))
            prog.rows.append(row)
        except Problem as e:
            raise CellError(str(e), label, line)
        except RecursionError:
            raise CellError("brackets are nested too deeply", label, line)
    return prog


def tidy(code):
    """Line up the columns of the grid rows. Other lines are left alone."""
    lines = code.split("\n")
    rows = {}
    for number, _, text in logical_lines(code):
        raw = lines[number - 1]
        if "\n" in text or "//" in raw or DEF.match(text) or HEAD.match(text):
            continue
        rows[number - 1] = [c.strip() for _, c in split_cells(raw)]
    widths = {}
    for cells in rows.values():
        for i, c in enumerate(cells):
            widths[i] = max(widths.get(i, 1), len(c))
    for i, cells in rows.items():
        lines[i] = " | ".join(c.ljust(widths[k]) for k, c in enumerate(cells)).rstrip()
    return "\n".join(lines)


# -- the grid as rows of text, for an editor ------------------------------------------

def grid_rows(code):
    """[(first line, last line, [cell text])] for the lines that are grid rows; lines count from 0."""
    rows = []
    for number, _, text in logical_lines(code):
        if DEF.match(text) or HEAD.match(text) or re.match(r"\s*def\b", text):
            continue
        cells = [re.sub(r"\s+", " ", c).strip() for _, c in split_cells(text)]
        rows.append((number - 1, number - 1 + text.count("\n"), ["" if c == "." else c for c in cells]))
    return rows


def layout(code):
    """(rows of cell text, playhead starts as (column, row, arrow)). No `head` line means one at 0 0."""
    heads = [(int(m.group(1)), int(m.group(2)), m.group(3) or ">")
             for m in (HEAD.match(text) for _, _, text in logical_lines(code)) if m]
    return [cells for _, _, cells in grid_rows(code)], heads or [(0, 0, ">")]


@functools.lru_cache(maxsize=2048)
def board(track_code, cell_code):
    """What a cell's playheads walk, for drawing: (rows of cell text, playhead starts as (column, row, arrows)).
    A cell left empty on a track with a rule shows the rule."""
    if cell_code.strip():
        rows, heads = layout(cell_code)
    else:
        try:
            prog = read(track_code, "track")
        except (CellError, Problem):
            return (), ()
        start = next((y for y, row in enumerate(prog.rows) if not all(prepares(s) for s in row)), None)
        if start is None:
            return (), ()
        rows, heads = layout(track_code)
        rows = rows[start:]
    return tuple(tuple(r) for r in rows), tuple(heads)


def format_rows(rows):
    """Rows of cell text as aligned lines. Empty cells become dots, so the grid keeps its shape."""
    rows = [[c.strip() for c in row] for row in rows]
    rows = [["" if c == "." else c for c in row] for row in rows]
    widths = {}
    for row in rows:
        for i, c in enumerate(row):
            widths[i] = max(widths.get(i, 1), len(c))
    return [" | ".join((c or ".").ljust(widths[i]) for i, c in enumerate(row or [""])).rstrip() for row in rows]


def with_rows(code, rows):
    """The code with its grid rows replaced. Defs, head lines and comments stay where they are."""
    lines, new = code.split("\n"), format_rows(rows)
    spans = {first: (last, k) for k, (first, last, _) in enumerate(grid_rows(code))}
    out, i, after = [], 0, None
    while i < len(lines):
        if i in spans:
            last, k = spans[i]
            if k < len(new):
                comment = re.search(r"//.*$", lines[i])
                out.append(new[k] + ("  " + comment.group() if comment else ""))
                after = len(out)
            i = last + 1
        else:
            out.append(lines[i])
            i += 1
    if after is None:       # no rows yet: put them under any opening comments and head lines
        after = 0
        for i, line in enumerate(out):
            if line.lstrip().startswith("//") or HEAD.match(line):
                after = i + 1
            elif line.strip():
                break
        if not any(line.strip() for line in out):
            out = []
    out[after:after] = new[len(spans):]
    return "\n".join(out)


def with_rule_rows(code, rows):
    """A track's code with the rows of its rule replaced; the lines that prepare stay as they are written."""
    try:
        prog = read(code, "track")
    except (CellError, Problem):
        return code
    start = next((y for y, row in enumerate(prog.rows) if not all(prepares(s) for s in row)), None)
    spans = grid_rows(code)
    if start is None or start >= len(spans):
        return code
    lines, first = code.split("\n"), spans[start][0]
    return "\n".join(lines[:first] + [with_rows("\n".join(lines[first:]), rows)])


def with_heads(code, heads):
    """The code with its `head` lines replaced by these (column, row, arrow) starts."""
    old = code.split("\n")
    is_head = [bool(HEAD.match(re.sub(r"//.*$", "", line))) for line in old]
    lines = [line for line, head in zip(old, is_head) if not head]
    at = is_head.index(True) - sum(is_head[:is_head.index(True)]) if any(is_head) else 0
    heads = [] if list(heads) == [(0, 0, ">")] else heads
    lines[at:at] = [f"head {x} {y}" + (f" {d}" if d != ">" else "") for x, y, d in heads]
    return "\n".join(lines)


# -- running ----------------------------------------------------------------------

class Head:
    def __init__(self, ident, x, y, d, seed):
        self.id, self.x, self.y, self.d = ident, x, y, d
        self.time = Fraction(0)
        self.vars, self.defaults = {}, {}
        self.step, self.hold = Fraction(1, 4), None
        self.scale = (SCALES["major"], 60)
        self.depth, self.moved = 0, False
        self.walks, self.seen = {}, set()
        self.semitones = 0
        self.notes = self.steps = self.idle = 0
        self.muted = self.stopped = False
        self.deadline, self.flows = None, []
        self.sounding = None    # the time of the one note being set, inside a cloud
        self.key = f"{seed}/{ident}"
        self.rng = Dice(self.key)
        self.voiced = None      # the pitches it sounded last, for the next to glide from
        self.echoes = []        # (how many, how far apart, how much quieter): each note it plays comes again
        self.accent = None      # (how loud each slot of the bar is, against the track's level; the length of a slot)
        self.metre = None       # (the lengths of its own bars in beats, going round; their sum), or None for the section's
        self.swing = None       # (how far through each pair of steps the second falls, the length of a step)
        self.loose = 0.0        # how far, in beats, chance may move each note either way
        self.drifts = {}        # the points a drift has passed through, so each is drawn once
        self.drawn = set()      # the names whose values were left to chance
        self.slot = EMPTY
        self.played = None      # in the form: which of the plays this playhead made last
        self.pace = None        # with a pace, every cell entered takes this long unless it steers or sets
        self.lattice = None     # (steps a column, steps a row up): a bare note( ) plays the pitch of its place
        self.edges = "wrap"     # or "bounce", or "cross": over the top and bottom lie the neighbouring tracks' boards
        self.board = None       # which track's board it stands on; None is its own
        self.known = set()      # boards whose track's starting values it has picked up
        self.reaction = None    # what it does first on any cell where it finds company: whenMet({ })
        self.reacted = None     # the moment it last did, so that one moment brings one reaction
        self.landed = None      # (the cell, the moment) it last stepped onto, even if it has since been moved on
        self.at = None          # the cell the machine's map has it on
        self.noted = (None, set())      # the moment, and the cells where it has found company in it
        self.phase = 0          # 1 once it has arrived on a cell and waits for the others due at the same moment


INSTRUCTIONS = {"fx", "bus", "record", "replay", "accent", "metre", "swing", "loose", "echo", "note", "emit", "chord", "rest", "wait", "set", "scale", "turn", "branch", "if", "mask",
                "transpose", "flow", "jump", "stop", "play", "gain", "fork", "tempo", "voice", "pace", "lattice", "edges", "meet", "whenMet", "take",
                "cloud", "bracket", "proportion", "after", "formula"}
NOTES = {"note", "emit", "chord", "cloud", "bracket"}       # what makes sound, so has no place in the form
# Under a pace these take no time: they steer the playhead or set something up. Every other cell is a step.
FREE = {"set", "scale", "turn", "branch", "jump", "stop", "gain", "fork", "tempo", "voice", "pace", "lattice", "edges", "whenMet", "take", "after", "swing", "loose", "accent", "metre", "record", "fx", "bus"}
MEETS = re.compile(r"\b(?:met|meet|whenMet)\b")     # code that looks for meetings, so playheads arrive before any of them acts
VALUES = {"was", "met", "tone", "visit", "t", "beat", "n", "x", "y", "bar", "beatsPerBar", "section", "track", "tempo", "sectionLength",
          "sectionBeat", "sectionProgress", "flowStep", "flowProgress", "here", "world", "true", "false", "pi"}
FUNCTIONS = {}
CALLED = {"cell", "steps", "phrase", "walk", "chain", "deal", "from", "count", "times", "tempoStep", "arp", "beating"}      # names that give a value when called
RESERVED = INSTRUCTIONS | VALUES | set(TURNS) | {"cell", "def", "head", "v", "steps", "phrase", "walk", "chain", "deal", "from", "last", "count", "times", "tempoStep", "arp", "beating"}


def function(name, low, high=None):
    def add(f):
        FUNCTIONS[name] = (f, low, low if high is None else high)
        RESERVED.add(name)
        return f
    return add


MANY = 1024


@function("rand", 1)
def _rand(h, count):
    count = whole(count, "rand")
    if count < 1:
        raise Problem("rand needs a number above zero")
    return h.rng.randrange(count)


@function("chance", 1)
def _chance(h, percent):
    return int(h.rng.random() * 100 < number(percent, "chance"))


# Chance with a shape, after Xenakis: where the numbers fall, not only whether they do.
@function("uniform", 2)
def _uniform(h, low, high):
    low, high = float(number(low, "uniform")), float(number(high, "uniform"))
    return low + (high - low) * h.rng.random()


@function("gauss", 2)
def _gauss(h, centre, spread):
    """Mostly near the centre: two in three fall within one spread of it."""
    spread = float(number(spread, "gauss"))
    if spread < 0:
        raise Problem("gauss needs a spread of zero or more, as in gauss(4, 2)")
    return float(number(centre, "gauss")) + (h.rng.gauss(0, spread) if spread else 0.0)


@function("cauchy", 2)
def _cauchy(h, centre, spread):
    """Mostly very near the centre, with now and then a long leap. Leaps stop at a hundred spreads."""
    spread = float(number(spread, "cauchy"))
    if spread < 0:
        raise Problem("cauchy needs a spread of zero or more, as in cauchy(4, 1)")
    leap = math.tan(math.pi * (h.rng.random() - 0.5))
    return float(number(centre, "cauchy")) + spread * max(-100.0, min(100.0, leap))


@function("linear", 2)
def _linear(h, near, far):
    """Between two numbers, most often close to the first and ever more rarely towards the second."""
    near, far = float(number(near, "linear")), float(number(far, "linear"))
    return near + (far - near) * (1 - math.sqrt(1 - h.rng.random()))


@function("expo", 1)
def _expo(h, mean):
    """A waiting time: usually shorter than the mean, sometimes much longer. Never more than twenty times it."""
    mean = float(number(mean, "expo"))
    if mean <= 0:
        raise Problem("expo needs a mean above zero, as in expo(1/2)")
    return min(h.rng.expovariate(1 / mean), 20 * mean)


@function("poisson", 1)
def _poisson(h, mean):
    """How many things happen when on average `mean` do: a whole number."""
    mean = float(number(mean, "poisson"))
    if not 0 <= mean <= 1000:
        raise Problem("poisson needs a mean from 0 to 1000")
    if mean > 50:
        return max(0, int(round(h.rng.gauss(mean, math.sqrt(mean)))))
    count, product, limit = 0, h.rng.random(), math.exp(-mean)
    while product > limit:
        count, product = count + 1, product * h.rng.random()
    return count


@function("round", 1, 2)
def _round(h, value, grain=1):
    """The nearest whole number, or the nearest multiple of a grain: round(expo(1/2), 1/4)."""
    number(value, "round")
    grain = Fraction(number(grain, "round")).limit_denominator(9600)
    if grain <= 0:
        raise Problem("round needs a grain above zero, as in round(x, 1/4)")
    return tidy_number(math.floor(Fraction(value) / grain + Fraction(1, 2)) * grain)


class Sieve(list):
    """Steps made by sieve( ): they repeat every `period` semitones, which need not be 12."""
    period = 12


class Curve(list):
    """Made by curve( ): a control's shape from start to end, read along the hits of a note or the length of a phrase."""


def along(points, place):
    """Where a shape stands, from 0 at its start to 1 at its end."""
    if len(points) == 1:
        return points[0]
    place = min(max(place, 0), 1) * (len(points) - 1)
    i = min(int(place), len(points) - 2)
    return points[i] + (points[i + 1] - points[i]) * (place - i)


@function("curve", 1)
def _curve(h, points):
    """A shape for a control: curve([0, 0.3, 0]) swells and falls across the hits of a note, or across a phrase."""
    if not isinstance(points, list) or not 1 <= len(points) <= 64:
        raise Problem("curve takes up to 64 numbers for its shape from start to end, as in amp: curve([0, 0.3, 0])")
    return Curve(float(number(v, "curve")) for v in points)


class Over(list):
    """Made by over( ): a control's shape while one note sounds, from its start to the end of its hold."""


@function("over", 1)
def _over(h, points):
    """A control that moves while the note sounds: amp: over([0, 0.2, 0]) swells and dies inside one long note."""
    if not isinstance(points, list) or not 2 <= len(points) <= 64:
        raise Problem("over takes 2 to 64 numbers, the control's shape while the note sounds, as in amp: over([0, 0.2, 0])")
    return Over(float(number(v, "over")) for v in points)


@dataclass(frozen=True)
class Wow:
    """Made by wow( ): a control that swings round a centre while a note sounds, so many beats to a cycle."""
    depth: float
    period: float
    centre: float


@function("wow", 2, 3)
def _wow(h, depth, period, centre=0):
    """bend: wow(0.2, 3) wavers the pitch a fifth of a semitone either way every three beats, like a worn tape;
    cutoff: wow(400, 2, 1200) does the same to any control, round 1200."""
    depth, period, centre = float(number(depth, "wow")), float(number(period, "wow")), float(number(centre, "wow"))
    if period <= 0:
        raise Problem("wow comes round every so many beats, more than zero, as in bend: wow(0.2, 3)")
    return Wow(depth, period, centre)


class Tuning(list):
    """Steps made by harmonics( ): the notes of a harmonic series, which fall between the keys of a piano."""
    period = 12


class Steps(tuple):
    """A scale's steps that repeat at some distance other than an octave."""
    period = 12

    def __eq__(self, other):
        return tuple.__eq__(self, other) and getattr(other, "period", 12) == self.period

    def __ne__(self, other):
        return not self == other

    __hash__ = tuple.__hash__


@function("harmonics", 1)
def _harmonics(h, partials):
    """A scale from the harmonic series of one low note, as in Stockhausen's Stimmung. harmonics(8) is the eighth to the
    fifteenth partials, eight notes to the octave; harmonics([2, 3, 4, 5, 7, 9]) is those partials, counted from the first."""
    if is_number(partials):
        first = whole(partials, "harmonics")
        if not 1 <= first <= 32:
            raise Problem("harmonics(8) starts from a partial between 1 and 32")
        partials = list(range(first, 2 * first))
    if not isinstance(partials, list) or not partials:
        raise Problem("harmonics needs a partial to start from or a list of them, as in harmonics(8) or harmonics([2, 3, 4, 5, 7, 9])")
    partials = sorted({whole(k, "harmonics") for k in flat(partials)})
    if partials[0] < 1 or partials[-1] > 64 or partials[-1] > 128 * partials[0]:
        raise Problem("partials go from 1 to 64, within seven octaves")
    scale = Tuning(12 * math.log2(k / partials[0]) for k in partials)
    scale.period = 12 * (int(math.log2(partials[-1] / partials[0])) + 1)      # the octave above the highest of them
    return scale


CARLOS = {"alpha": 77.965, "beta": 63.833, "gamma": 35.099}     # Wendy Carlos's scales: cents to a step, no octave


def even(cents):
    scale = Tuning([0.0])
    scale.period = cents / 100
    return scale


@function("equal", 1)
def _equal(h, cents):
    """A scale of equal steps of so many cents, which need not fit the octave: equal(78) is close to Carlos's alpha."""
    cents = float(number(cents, "equal"))
    if not 5 <= cents <= 1200:
        raise Problem("equal(78) takes the size of a step in cents, from 5 to 1200; a semitone is 100")
    return even(cents)


@function("ratios", 1)
def _ratios(h, ratios):
    """A scale in just intonation: ratios([1, 9/8, 5/4, 4/3, 3/2, 5/3, 15/8]) counts each step from the root.
    It comes round at the octave above the highest, or at the last ratio itself if that is an octave of the first."""
    example = "ratios([1, 9/8, 5/4, 4/3, 3/2, 5/3, 15/8])"
    if not isinstance(ratios, list) or not ratios:
        raise Problem(f"ratios needs a list of them, as in {example}")
    found = sorted({number(r, "ratios") for r in flat(ratios)})
    if found[0] <= 0 or len(found) > 64 or found[-1] > 128 * found[0]:
        raise Problem(f"ratios are above zero, up to 64 of them within seven octaves, as in {example}")
    span = math.log2(found[-1] / found[0])
    if len(found) > 1 and abs(span - round(span)) < 1e-9:      # the last is the octave: there it comes round
        found, octaves = found[:-1], int(round(span))
    else:
        octaves = int(span) + 1
    scale = Tuning(12 * math.log2(r / found[0]) for r in found)
    scale.period = 12 * octaves
    return scale


@function("drift", 1, 2)
def _drift(h, period, which=0):
    """A value that wanders smoothly between -1 and 1 by chance, reaching somewhere new every `period` beats,
    as the Buchla's Source of Uncertainty does. A second number gives another drift, apart from the first."""
    period = float(number(period, "drift"))
    if period <= 0:
        raise Problem("drift reaches somewhere new every so many beats, more than zero")
    now = float(h.time if h.sounding is None else h.sounding) / period
    i = math.floor(now)
    def point(j):
        spot = (h.key, which, j)
        if spot not in h.drifts:
            if len(h.drifts) > 4096:
                h.drifts.clear()
            h.drifts[spot] = random.Random(f"{h.key}/drift {shown(which)}/{j}").uniform(-1, 1)
        return h.drifts[spot]
    number(which, "drift")
    a, b = point(i), point(i + 1)
    h.rng.thrown = True
    return a + (b - a) * (1 - math.cos(math.pi * (now - i))) / 2


@function("sway", 1, 2)
def _sway(h, period, phase=0):
    """A value that swings smoothly between -1 and 1 and comes round every `period` beats: for pan, or any control."""
    period = float(number(period, "sway"))
    if period <= 0:
        raise Problem("sway comes round every so many beats, more than zero")
    now = h.time if h.sounding is None else h.sounding
    return math.sin(2 * math.pi * (float(now) / period + float(number(phase, "sway"))))


def grouped(n, sizes, what):
    """Where a count falls among groups of the given sizes, which come round again: (which group, how far into it)."""
    if not isinstance(sizes, list) or not sizes or len(sizes) > 64:
        raise Problem(f"{what} needs a count and a list of 1 to 64 sizes, as in {what}(bar, [3, 2, 4])")
    sizes = [number(v, what) for v in sizes]
    if min(sizes) <= 0:
        raise Problem(f"the sizes {what} counts in are more than zero")
    at = number(n, what) % sum(sizes)
    for i, size in enumerate(sizes):
        if at < size:
            return i, at
        at -= size
    return len(sizes) - 1, at       # only by a rounding of decimals


@function("group", 2)
def _group(h, n, sizes):
    """Which of some groups a count falls in: group(bar, [3, 2, 4]) is 0 0 0 1 1 2 2 2 2 and round again."""
    return grouped(n, sizes, "group")[0]


@function("within", 2)
def _within(h, n, sizes):
    """How far into its group a count is: within(bar, [3, 2, 4]) is 0 1 2 0 1 0 1 2 3 and round again."""
    return grouped(n, sizes, "within")[1]


@function("sieve", 1, MANY)
def _sieve(h, *classes):
    """Xenakis's sieves: every semitone that falls in any of the classes [every, from]. sieve([3, 0], [4, 1]) is every
    third semitone from 0 together with every fourth from 1; the pattern repeats where the classes line up again."""
    pairs = []
    for c in classes:
        c = c if isinstance(c, list) else [c, 0]
        if len(c) != 2:
            raise Problem("a sieve is made of classes [every, from], as in sieve([3, 0], [4, 1])")
        every, start = whole(c[0], "sieve"), whole(c[1], "sieve")
        if not 1 <= every <= 48:
            raise Problem("in a sieve, 'every' goes from 1 to 48")
        pairs.append((every, start % every))
    period = 1
    for every, _ in pairs:
        period = period * every // math.gcd(period, every)
    if period > 96:
        raise Problem(f"that sieve only repeats every {period} semitones; choose classes that line up within 96")
    out = Sieve(i for i in range(period) if any(i % every == start for every, start in pairs))
    out.period = period
    return out


@function("choose", 1)
def _choose(h, items):
    if not isinstance(items, list) or not items:
        raise Problem("choose needs a list")
    return items[h.rng.randrange(len(items))]


@function("pick", 1, MANY)
def _pick(h, *items):
    return items[h.rng.randrange(len(items))]


@function("seq", 2, MANY)
def _seq(h, i, *items):
    if len(items) == 1 and isinstance(items[0], list):
        items = items[0]
    if not items:
        raise Problem("seq needs values to step through")
    return items[math.floor(number(i, "seq")) % len(items)]


@function("euclid", 2, 3)
def _euclid(h, hits, size, i=None):
    hits, size = whole(hits, "euclid"), whole(size, "euclid")
    if not 1 <= size <= 256:
        raise Problem("euclid takes 1 to 256 steps")
    hits = max(0, min(hits, size))
    if i is None:
        return [int(k * hits % size < hits) for k in range(size)]
    return int(whole(i, "euclid") % size * hits % size < hits)


@function("every", 2)
def _every(h, size, i):
    size = whole(size, "every")
    return int(size >= 1 and whole(i, "every") % size == 0)


@function("bit", 2)
def _bit(h, value, i):
    i = whole(i, "bit")
    return whole(value, "bit") >> i & 1 if 0 <= i < 64 else 0


@function("rot", 3)
def _rot(h, value, by, width):
    width = max(1, min(whole(width, "rot"), 32))
    value, by = whole(value, "rot") & (1 << width) - 1, whole(by, "rot") % width
    return (value << by | value >> (width - by)) & (1 << width) - 1


@function("min", 2, MANY)
def _min(h, *v):
    return min(number(a, "min") for a in v)


@function("max", 2, MANY)
def _max(h, *v):
    return max(number(a, "max") for a in v)


@function("abs", 1)
def _abs(h, v):
    return abs(number(v, "abs"))


@function("floor", 1)
def _floor(h, v):
    return math.floor(number(v, "floor"))


@function("sin", 1)
def _sin(h, v):
    return math.sin(number(v, "sin"))


@function("clamp", 3)
def _clamp(h, v, low, high):
    return min(max(number(v, "clamp"), number(low, "clamp")), number(high, "clamp"))


@function("wrap", 3)
def _wrap(h, v, low, high):
    v, low, high = (whole(a, "wrap") for a in (v, low, high))
    return low if high < low else low + (v - low) % (high - low + 1)


@function("fold", 3)
def _fold(h, v, low, high):
    v, low, high = (whole(a, "fold") for a in (v, low, high))
    return low if high <= low else low + _bounce(h, v - low, high - low + 1)


@function("bounce", 2)
def _bounce(h, i, size):
    i, size = whole(i, "bounce"), whole(size, "bounce")
    if size < 2:
        return 0
    i %= 2 * size - 2
    return min(i, 2 * size - 2 - i)


@function("ramp", 4)
def _ramp(h, i, size, a, b):
    i, size = whole(i, "ramp"), whole(size, "ramp")
    number(a, "ramp"), number(b, "ramp")
    return a if size < 2 else a + (b - a) * Fraction(i % size, size - 1)


def sum_of(op, a, b):
    """Arithmetic on two plain numbers."""
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/" or op == "%":
        if b == 0:
            raise Problem("division by zero")
        if op == "%":
            return a % b
        return a / b if type(a) is float or type(b) is float else Fraction(a) / Fraction(b)
    if op == "==":
        return int(a == b)
    if op == "!=":
        return int(a != b)
    if op == "<":
        return int(a < b)
    if op == "<=":
        return int(a <= b)
    if op == ">":
        return int(a > b)
    if op == ">=":
        return int(a >= b)
    return None


def arithmetic(op, a, b):
    if type(a) in PLAIN and type(b) in PLAIN:       # the usual case, before the rarer kinds are asked after
        v = sum_of(op, a, b)
        if v is not None:
            return v
    if (a is BLANK or b is BLANK) and op in ("+", "-", "*", "/", "%"):
        return BLANK                                # a rest moved up or down is still a rest
    if isinstance(a, Tone) and op in ("+", "-") and not isinstance(b, Tone):
        return Tone(arithmetic(op, a.degree, b), a.step, a.hold)     # a learnt note moved up or down keeps its time
    if isinstance(b, Tone) and op == "+" and not isinstance(a, Tone):
        return Tone(arithmetic(op, a, b.degree), b.step, b.hold)
    if isinstance(a, list) or isinstance(b, list):
        if isinstance(a, list) and isinstance(b, list):
            raise Problem(f"'{op}' cannot join two lists")
        return [arithmetic(op, i, b) if a is not None and isinstance(a, list) else arithmetic(op, a, i)
                for i in flat(a if isinstance(a, list) else b)]
    if isinstance(a, Pitch) or isinstance(b, Pitch):
        both = isinstance(a, Pitch) and isinstance(b, Pitch)
        av, bv = (v.value if isinstance(v, Pitch) else v for v in (a, b))
        if both and op in ("-", "==", "!=", "<", "<=", ">", ">="):
            return arithmetic(op, av, bv)             # an interval, or a comparison
        if not both and (op == "+" or op == "-" and isinstance(a, Pitch)):
            return Pitch(tidy_number(arithmetic(op, av, bv)))   # a note moved by semitones is still a note
        raise Problem(f"'{op}' does not work on a note name here; move one by semitones, as in D3 + 7")
    if op in ("==", "!=") and isinstance(a, Symbol) and isinstance(b, Symbol):
        return int((a == b) == (op == "=="))
    number(a, f"'{op}'"), number(b, f"'{op}'")
    if op in ("&", "|", "^", "<<", ">>"):
        a, b = whole(a, f"'{op}'"), whole(b, f"'{op}'")
        if op in ("<<", ">>") and not 0 <= b < 64:
            raise Problem("a shift goes from 0 to 63 places")
        return {"&": lambda: a & b, "|": lambda: a | b, "^": lambda: a ^ b,
                "<<": lambda: a << b, ">>": lambda: a >> b}[op]()
    if op in ("/", "%"):
        if b == 0:
            raise Problem("division by zero")
        if op == "/":
            return a / b if isinstance(a, float) or isinstance(b, float) else Fraction(a) / Fraction(b)
        return a % b
    return {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b, "==": lambda: int(a == b),
            "!=": lambda: int(a != b), "<": lambda: int(a < b), "<=": lambda: int(a <= b),
            ">": lambda: int(a > b), ">=": lambda: int(a >= b)}[op]()


def flat(items):
    for i in items:
        if isinstance(i, (list, Items)):
            raise Problem("a list inside a list does not work here")
    return items


class PassBy(Exception):
    """A cell a visiting playhead leaves alone, as if it were empty."""


class Machine:
    def __init__(self, ctx, header, program, defs):
        self.ctx, self.header, self.defs = ctx, header, defs
        self.width = max((len(r) for r in program.rows), default=0)
        self.height = len(program.rows)
        self.grid = [list(r) + [EMPTY] * (self.width - len(r)) for r in program.rows]
        self.places = program.places
        self.home = (self.grid, self.width, self.height, self.places, self.defs)
        self.away = {}          # other tracks' boards, read when a playhead first crosses to them
        self.tables = {}        # what chains have learnt from tunes, by the tune
        self.scales = {}        # the scales with a period of their own that the cell has set
        self.handed = {}        # in the form: what each section hands to whichever is played after it
        self.out = Result()
        self.metre_said = {}    # playhead -> the bars it last set as its own metre
        self.work = self.depth = 0
        self.budget = min(MAX_WORK + 1500 * int(ctx.length), 3 * MAX_WORK)
        self.paced = 0          # silent steps taken under a pace
        self.meets = False      # whether the code looks for meetings (set by run)
        self.on = {name[3:]: getattr(self, name) for name in dir(type(self)) if name.startswith("on_")}
        self.residents = {}     # per board crossed: {(column, row): [(from, until, playhead)]} of the track that lives there
        self.occupied = {}      # where meetings matter: (column, row, board) -> how many playheads stand there
        self.landings = {}      # and -> {playhead: the moment it stepped onto that cell}
        self.where, self.spot = ("cell", None), None
        self.queue = []
        self.seed = f"{ctx.seed}/{ctx.key or (ctx.track, ctx.section)}"
        self.length = Fraction(ctx.length)
        self.tempo_now = ctx.tempo
        self.fixed = set()
        self.heads = []
        for i, (x, y, d, line) in enumerate(program.heads or [(0, 0, RIGHT, None)]):
            if self.grid and not (x < self.width and y < self.height):
                raise CellError(f"head {x} {y} is outside the grid ({self.width} by {self.height})", "cell", line)
            self.heads.append(Head(i, x, y, d, self.seed))

    # -- the run ------------------------------------------------------------------
    def run(self):
        queue = self.queue
        given = self.ctx.given or {}
        for h in list(self.heads):
            h.vars.update(given)
            self.fixed = set(given)         # names whose starting values have been replaced
            for slot in self.header:
                if slot.instruction[0] == "assign" and slot.instruction[1] in self.fixed:
                    continue                # the form's value stands in for this default
                self.enter(h, slot)
                for _ in self.perform(slot.instruction, h, {}):
                    pass
            if self.grid:
                heapq.heappush(queue, (0.0, 0, h.id, h, self.travel(h)))
        meets, pop, push = self.meets, heapq.heappop, heapq.heappush
        if meets:
            for h in self.heads:
                self.land(h)
        # The queue is ordered by the moment as a plain number: comparing exact fractions cost more than all else.
        while queue:
            _, _, ident, h, journey = pop(queue)
            self.stand(h)
            more = next(journey, None)
            if meets:
                self.place(h)
            if more is not None and earlier(h.time, self.length):      # a tempo( ) cell changes the length
                push(queue, (float(h.time), h.phase, ident, h, journey))
        rate = self.out.rate
        self.out.beats = Fraction(self.ctx.length)
        if rate != 1:       # the cell ran at its own tempo: put its times back on the song's beats
            for e in self.out.events:
                e.beat, e.hold = e.beat / rate, e.hold / rate
                if e.glide:
                    e.glide = (e.glide[0], e.glide[1] / rate)
            # A phrase another playhead had already begun may run past an end that the new tempo brought nearer.
            self.out.events = [e for e in self.out.events if e.beat < self.out.beats]
            self.out.gains = [(at / float(rate), to, length / float(rate)) for at, to, length in self.out.gains]
            self.out.effects = [(at / float(rate), to, name, values) for at, to, name, values in self.out.effects]
            self.out.trace = [(a / float(rate), b / float(rate), *rest) for a, b, *rest in self.out.trace]
            self.out.visits = [(a / float(rate), b / float(rate), *rest) for a, b, *rest in self.out.visits]
            self.out.meetings = [(a / float(rate), *rest) for a, *rest in self.out.meetings]
            self.out.metres = [(at / rate, tuple(size / rate for size in bars), head) for at, bars, head in self.out.metres]
        self.out.events.sort(key=lambda e: e.beat)
        self.out.gains.sort(key=lambda g: g[0])
        self.out.trace.sort(key=lambda t: t[0])       # in order of time, so the moment's playheads can be found quickly
        self.out.visits.sort(key=lambda t: t[0])
        self.out.meetings.sort(key=lambda t: t[0])
        return self.out

    def enter(self, h, slot):
        h.slot, self.where, self.spot = slot, (slot.source, slot.line), slot

    def travel(self, h):
        while not h.stopped:
            before = h.time
            yield from self.visit(h)
            if self.meets and not h.stopped and not same(h.time, before):
                yield from self.arrive(h)

    def arrive(self, h):
        """Where meetings matter, a playhead that has just stepped onto a cell waits for the others due at the
        same moment to step onto theirs, so two that land together both find each other."""
        h.phase = 1
        self.land(h)
        yield True
        h.phase = 0

    def place(self, h):
        """Keep the map of where playheads stand in step with one that may have moved or stopped."""
        cell = None if h.stopped else (h.x, h.y, h.board)
        if cell != h.at:
            occupied = self.occupied
            if h.at is not None:
                occupied[h.at] -= 1
            if cell is not None:
                occupied[cell] = occupied.get(cell, 0) + 1
            h.at = cell

    def land(self, h):
        """Note the cell and moment a playhead has just stepped onto."""
        if h.landed is not None:
            self.landings[h.landed[0]].pop(h, None)
        cell = (h.x, h.y, h.board)
        h.landed = (cell, h.time)
        self.landings.setdefault(cell, {})[h] = h.time
        self.place(h)

    def company(self, h):
        """How many other playheads are on this one's cell now: this cell's own, wherever they are, and on
        another track's board the playheads that live there."""
        cell, now = (h.x, h.y, h.board), h.time
        n = self.occupied.get(cell, 0) - (h.at == cell)     # the others standing here; only this one moves in its turn
        landed = self.landings.get(cell)
        if landed:                              # one that landed here this moment counts, though it has gone on
            for g, when in landed.items():
                if g is not h and g.at != cell and when == now:
                    n += 1
        if h.board is not None:
            at = float(h.time / self.out.rate)
            n += len({who for start, until, who in self.living(h.board).get((h.x, h.y), ())
                      if start - 1e-9 <= at < until - 1e-9})
        if n and (h.noted[0] != now or cell not in h.noted[1]):
            if h.noted[0] != now:
                h.noted = (now, set())
            h.noted[1].add(cell)
            self.out.meetings.append((float(h.time), h.id, self.ctx.boards[h.board][0] if h.board is not None else None, h.x, h.y))
        return n

    def living(self, index):
        """Where the playheads of the track that owns a board stand through the section, by cell."""
        if index not in self.residents:
            name = self.ctx.boards[index][0]
            # None when that track is itself waiting on this one (it reads it): then nobody is met there.
            res = self.ctx.read("meet", name) if self.ctx.read else None
            if name not in self.out.hosts:
                self.out.hosts.append(name)
            cells = {}
            for start, until, who, _, _, x, y in (res.trace if res is not None else ()):
                if x is not None:
                    cells.setdefault((x, y), []).append((start, until, who))
            self.residents[index] = cells
        return self.residents[index]

    def visit(self, h):
        slot = self.grid[h.y][h.x]
        if slot.line is not None:
            self.enter(h, slot)
        h.idle += 1
        h.seen.add((h.x, h.y))
        if h.idle > MAX_IDLE:
            rows, columns = {y for _, y in h.seen}, {x for x, _ in h.seen}
            where = (f" row {min(rows)}" if len(rows) == 1 and self.height > 1
                     else f" column {min(columns)}" if len(columns) == 1 and self.width > 1 else "")
            raise Problem(f"a playhead goes round{where} without playing or resting; give its path a note or rest"
                          + (", or turn it towards one" if where else ""))
        h.moved = False
        before, x, y = h.time, h.x, h.y
        if h.reaction is not None and h.reacted != h.time and self.company(h):
            h.reacted = h.time          # whenMet: done first wherever there is company, once a moment
            yield from self.perform(h.reaction.instruction, h, h.reaction.env)
        if slot.instruction is not None and not h.moved and not h.stopped:
            try:
                yield from self.perform(slot.instruction, h, {})
            except PassBy:
                pass
        if h.pace and not h.stopped and not h.moved and same(h.time, before) and not self.free(slot.instruction):
            # Travel takes time: a cell that played nothing is a rest of one step.
            self.paced += 1
            if self.paced > MAX_EVENTS:
                raise Problem(f"more than {MAX_EVENTS} steps in one cell; try a longer pace")
            yield from self.pass_time(h, h.pace, slot if slot.x is not None else Slot(None, None, 0, 0, "cell", x, y))
        if not h.moved:
            self.move(h)

    @staticmethod
    def free(ins):
        """Whether a cell only steers the playhead or sets something up, so that a pace does not count it."""
        if ins is None:
            return False
        if ins[0] in ("turn", "assign"):
            return True
        if ins[0] == "glyph":
            return True                     # mirrors, turns, skip, random turn and stop; `.` is no instruction at all
        node = ins[1]
        return node[0] == "method" or node[0] == "call" and node[1] in FREE

    def onward(self, x, y, d, edges):
        """One cell on from (x, y): the new place and heading. Edges wrap round, or turn the playhead back."""
        dx, dy = d
        if edges == "bounce":
            if not 0 <= x + dx < self.width:
                dx = -dx
            if not 0 <= y + dy < self.height:
                dy = -dy
            nx, ny = x + dx, y + dy             # a grid one cell across has nowhere to go: stay on that line
            return (nx if 0 <= nx < self.width else x), (ny if 0 <= ny < self.height else y), (dx, dy)
        return (x + dx) % self.width, (y + dy) % self.height, d

    def move(self, h, by=1):
        for _ in range(by):
            if h.edges == "cross" and not 0 <= h.y + h.d[1] < self.height:
                self.cross(h)
            else:
                h.x, h.y, h.d = self.onward(h.x, h.y, h.d, h.edges)

    # -- other tracks' boards -------------------------------------------------------
    def stand(self, h):
        """Make the board this playhead stands on the one the machine reads."""
        if h.board is None:
            self.grid, self.width, self.height, self.places, self.defs = self.home
        else:
            self.grid, self.width, self.height, self.places, self.defs, _ = self.away[h.board]

    def cross(self, h):
        """Leave over the top or bottom edge, onto the next track's board: same column, nearest row."""
        boards = self.ctx.boards
        if not boards or len(boards) < 2:
            raise Problem("edges(\\cross) leads to the tracks above and below, and there are none here" if boards
                          else "edges(\\cross) is for tracks: the form has no neighbours to cross to" if self.ctx.sections is not None
                          else "write edges(\\cross) out in the track's code or the cell's, so the other tracks can be found")
        dx, dy = h.d
        to = self.ctx.at if h.board is None else h.board
        for _ in boards:                    # the next track that has a board; one with nothing there is passed over
            to = (to + dy) % len(boards)
            if to != self.ctx.at and to not in self.away:
                self.away[to] = self.fetch(to)
            if to == self.ctx.at or self.away[to][0]:
                break
        h.board = None if to == self.ctx.at else to
        self.stand(h)
        h.x, h.y = (h.x + dx) % self.width, 0 if dy > 0 else self.height - 1
        if h.board is not None and to not in h.known:
            # It keeps its own settings; a value the other track's code starts with fills in only where it has none.
            h.known.add(to)
            for slot in self.away[to][5]:
                if slot.instruction[0] == "assign" and slot.instruction[1] not in h.vars:
                    try:
                        h.vars[slot.instruction[1]] = self.value(slot.instruction[2], h, {})
                    except PassBy:          # a value made by reading the visitor itself: left unset
                        pass

    def fetch(self, index):
        name, sources = self.ctx.boards[index]
        label = f"{name}'s cell"
        try:
            header, defs, cell, _ = assemble([*sources[:-1], (label, sources[-1][1])])
        except (CellError, Problem) as e:
            raise Problem(f"a playhead cannot cross {name}'s board while it has a mistake ({e})")
        width = max((len(r) for r in cell.rows), default=0)
        grid = [list(r) + [EMPTY] * (width - len(r)) for r in cell.rows]
        return grid, width, len(grid), cell.places, defs, header

    def tone(self, h):
        """The lattice's pitch where the playhead stands, in steps of the scale; 0 with no lattice."""
        if h.lattice is None:
            return 0
        return h.lattice[0] * h.x - h.lattice[1] * h.y

    def pass_time(self, h, duration, slot=None):
        """Move a playhead's clock on, stopping at the end of the flow it is in."""
        slot = slot or h.slot
        until = h.time + duration
        if h.deadline is not None:
            until = min(until, h.deadline)
        if h.board is None:
            self.out.trace.append((float(h.time), float(until), h.id, slot.start, slot.end, slot.x, slot.y))
        else:
            self.out.visits.append((float(h.time), float(until), h.id, self.ctx.boards[h.board][0], h.x, h.y))
        h.time, h.idle = until, 0
        h.seen.clear()
        h.steps += 1
        yield True
        self.where, self.spot = (h.slot.source, h.slot.line), h.slot

    # -- instructions ---------------------------------------------------------------
    def perform(self, ins, h, env):
        kind = ins[0] if ins else None
        if kind is None:
            return
        elif kind == "turn":
            h.d = ins[1]
        elif kind == "assign":
            name = ins[1]
            if name in RESERVED or name in self.defs or name in self.places or note_name(name):
                raise Problem(f"'{name}' already means something; choose another name")
            before, h.rng.thrown = h.rng.thrown, False
            h.vars[name] = self.value(ins[2], h, env)
            (h.drawn.add if h.rng.thrown else h.drawn.discard)(name)
            h.rng.thrown = h.rng.thrown or before
        elif kind == "glyph":
            self.glyph(ins[1], h)
        else:
            node = ins[1]
            if node[0] == "call" and node[1] in ("tempo", "gain", "voice") and h.board is not None:
                pass                # on another track's board: its tempo, fades and voices are its own business
            elif node[0] == "call" and node[1] in INSTRUCTIONS:
                if node[1] in NOTES and self.ctx.sections is not None and self.where[0] == "form":
                    raise Problem(f"the form plays sections, not notes: {node[1]}( ) belongs in a cell; "
                                  "for a silence here, write rest(4)")
                h.rng.thrown = False        # from here, whether this instruction's values were left to chance
                yield from getattr(self, "do_" + node[1])(h, env, node[2], node[3])
            elif node[0] == "method":
                self.rewrite(node, h, env)
            elif (self.ctx.sections and node[0] in ("name", "call") and node[1] in self.ctx.sections
                  and node[1] not in env and node[1] not in h.vars and node[1] not in self.defs):
                yield from self.do_section(h, env, node[1], *(node[2:] if node[0] == "call" else ([], {})))
            else:
                v = self.value(node, h, env)
                if isinstance(v, Phrase):
                    raise Problem("this cell names a phrase; put play( ) around it")
                if not isinstance(v, Quote):
                    raise Problem(f"this cell gives {describe(v)} but does nothing with it; try note( )")
                h.depth += 1        # counted for each playhead: one may pause here while others run
                if h.depth > MAX_DEPTH:
                    raise Problem("a def uses itself")
                yield from self.perform(v.instruction, h, v.env)
                h.depth -= 1

    def glyph(self, g, h):
        dx, dy = h.d
        if g == "@":
            self.halt(h)
        elif g == "/":
            h.d = (-dy, -dx)
        elif g == "\\":
            h.d = (dy, dx)
        elif g == "?":
            h.d = h.rng.choice((RIGHT, LEFT, UP, DOWN))
        elif g in TURNS:
            h.d = RELATIVE[TURNS[g]](dx, dy)
        elif g == "#":
            self.move(h, 2)
            h.moved = True

    def halt(self, h):
        if h.deadline is not None:
            h.time = h.deadline
        else:
            h.stopped = True

    def take(self, h, env, args, named, names, needed=0):
        """Evaluate arguments into {name: value}; the rest of `named` stays separate."""
        if len(args) > len(names):
            raise Problem(f"too many values; it takes {len(names) or 'none'}")
        got = {}
        for name, node in zip(names, args):
            got[name] = self.value(node, h, env)
        extra = {}
        for name, node in named.items():
            if name in got:
                raise Problem(f"'{name}' is given twice")
            (got if name in names else extra)[name] = self.value(node, h, env)
        for name in names[:needed]:
            if name not in got:
                raise Problem(f"it needs a value for '{name}'")
        return got, extra

    def only(self, h, env, args, named, names, needed=0):
        got, extra = self.take(h, env, args, named, names, needed)
        if extra:
            raise Problem(f"there is no setting '{next(iter(extra))}' here")
        return got

    def check_controls(self, controls):
        for k, v in controls.items():
            if isinstance(v, Wow) and (k == "bend" or self.ctx.params is None or k in self.ctx.params):
                continue
            if k == "bend" and isinstance(v, Over):
                continue
            if k in ("glide", "late", "rush", "bend", "accent"):      # the language's own, not the instrument's
                for one in flat(v) if isinstance(v, list) else [v]:
                    number(one, k)
                continue
            if self.ctx.params is not None and k not in self.ctx.params:
                known = ", ".join(sorted(self.ctx.params)) or "none"
                raise Problem(f"{self.ctx.track_name or 'this instrument'} has no control '{k}' (it has: {known})")
            for one in flat(v) if isinstance(v, list) else [v]:
                number(one, k)
            if isinstance(v, list) and not v:
                raise Problem(f"{k} has an empty list")
        return controls

    def midi(self, h, degree):
        if degree is None or not self.ctx.pitched:
            return None
        steps, root = h.scale
        fixed = isinstance(degree, Pitch) or steps == CHROMATIC
        if isinstance(degree, Pitch):
            pitch = degree.value
        elif steps == CHROMATIC:
            pitch = root + number(degree, "a pitch")       # semitones can be fractions
        else:
            octave, i = divmod(whole(number(degree, "a pitch"), "a scale step"), len(steps))
            pitch = root + getattr(steps, "period", 12) * octave + steps[i]
        pitch = float(pitch) + h.semitones
        if not 0 <= pitch <= 127:
            raise Beyond(f"that is pitch {pitch:g}, outside 0 to 127" + (
                "" if fixed else "; numbers count steps of the scale, so for piano-key numbers write scale(\\midi) first"))
        return int(pitch) if pitch == int(pitch) else pitch

    def pitches(self, h, degree):
        """The piano keys of a note or chord. One that chance put beyond the range of pitch is left out:
        chance never makes a mistake. One that was written there is a mistake, and says so."""
        found = []
        for d in flat(degree) if isinstance(degree, list) else [degree]:
            if isinstance(d, Blank):
                continue
            d = d.degree if isinstance(d, Tone) else d
            try:
                found.append(self.midi(h, d))
            except Beyond:
                if not h.rng.thrown:
                    raise
        return found

    def sound(self, h, onset, degree, step, hold, hits, controls, semitones=0, odds=None):
        """Strokes of one note or chord, evenly dividing its step. With odds, each stroke sounds that often in a hundred."""
        if h.muted:
            return
        end = self.length if h.deadline is None else min(self.length, h.deadline)
        stroke = step / hits if hits != 1 or type(step) is int else step
        h.semitones += semitones
        try:
            pitches = self.pitches(h, degree)
        finally:
            h.semitones -= semitones
        merged = {**h.defaults, **controls}
        glide, late, rush = merged.pop("glide", None), merged.pop("late", None), merged.pop("rush", None)
        bend = merged.pop("bend", None)             # the pitch moved off its note, in semitones
        bend = bend[0] if isinstance(bend, list) and bend and not isinstance(bend, Over) else bend
        wavers = {c: v for c, v in merged.items() if isinstance(v, Wow)}
        late = late[0] if isinstance(late, list) and late else late
        rush = rush[0] if isinstance(rush, list) and rush else rush
        starts = None
        if is_number(rush) and rush > 0 and rush != 1 and hits > 1:     # a roll that ends so many times as fast as it starts
            ratio = min(max(float(rush), 1 / 64), 64.0) ** (-1 / (hits - 1))
            gaps = [ratio ** i for i in range(hits)]
            scale = float(step) / sum(gaps)
            gaps = [g * scale for g in gaps]
            starts = [sum(gaps[:i]) for i in range(hits)]
        for k in range(hits):
            at = onset + (starts[k] if starts else k * stroke) if k else onset
            if not earlier(at, end):
                break
            if odds is not None and not h.rng.random() * 100 < odds:
                continue
            values = {c: float(0 if isinstance(v, Wow) else v[0] if isinstance(v, Over) else along(v, k / (hits - 1) if hits > 1 else 0) if isinstance(v, Curve)
                               else v[k % len(v)] if isinstance(v, list) else v) for c, v in merged.items()}
            stress = values.pop("accent", 1.0)       # louder or softer than the track's own level, not instead of it
            if h.accent:                            # and by where in the bar the note falls
                weights, unit = h.accent
                into = float(at) - float(self.bar_at(h, at)[1]) if h.metre else float(at) % self.ctx.beats_per_bar
                stress *= weights[int(into / unit + 1e-9) % len(weights)]
            if stress != 1:
                level = values.get("amp", self.ctx.params.get("amp") if isinstance(self.ctx.params, dict) else None)
                if level is not None:
                    values["amp"] = level * min(max(stress, 0.0), 8.0)
            moves = [(c, tuple(v)) for c, v in merged.items() if isinstance(v, Over) and c != "accent"]
            length = float((max(round(gaps[k] * 1920), 1) / 1920 if starts else stroke) if hold is None else hold)

            def waver(w):                           # its shape across this note, in step with the song and not the note
                points = max(3, min(512, int(length / w.period * 12) + 2))
                return tuple(w.centre + w.depth * math.sin(2 * math.pi * (float(at) + length * i / (points - 1)) / w.period)
                             for i in range(points))
            for c, w in wavers.items():
                shape = waver(w)
                values[c] = shape[0]
                moves.append((c, shape))
            lift = 0.0
            if isinstance(bend, Wow):
                moves.append(("bend", waver(bend)))
            elif isinstance(bend, Over):
                moves.append(("bend", tuple(bend)))
            elif is_number(bend):
                lift = float(bend)
            moves = tuple(moves) or None
            when = float(at)
            if h.swing and not (starts and k):      # the second of each pair of steps falls later; a roll keeps its own shape
                share, unit = h.swing
                place = when % (2 * unit)
                when += (place * share / 0.5 if place < unit else 2 * unit * share + (place - unit) * (1 - share) / 0.5) - place
            if is_number(late):
                when += float(late)
            if h.loose:
                when += h.rng.uniform(-h.loose, h.loose)
            if when != float(at) or starts:         # kept on a fine grid, and inside the cell
                when = min(max(round(when * 1920) / 1920, 0.0), float(end) - 1 / 1920)
            over = glide[k % len(glide)] if isinstance(glide, list) and glide else glide
            over = min(max(float(over), 0.0), length) if is_number(over) else 0.0
            for i, p in enumerate(pitches):
                if len(self.out.events) >= MAX_EVENTS:
                    raise Problem(f"more than {MAX_EVENTS} notes in one cell")
                source = h.voiced[min(i, len(h.voiced) - 1)] if over and h.voiced and p is not None else None
                bend = (source, over) if source is not None and source != p else None
                if lift and p is not None:
                    p = min(max(p + lift, 0), 127)
                made = [Event(when, length, p, values, bend, moves)]
                for count, gap, fade in h.echoes:       # each comes again, later and quieter
                    for e in list(made):
                        level = e.controls.get("amp", (self.ctx.params or {}).get("amp") if isinstance(self.ctx.params, dict) else None)
                        for n in range(1, count + 1):
                            if e.beat + n * gap < end:
                                quieter = e.controls if level is None else {**e.controls, "amp": level * fade ** n}
                                made.append(dataclasses.replace(e, beat=e.beat + n * gap, controls=quieter))
                if len(self.out.events) + len(made) > MAX_EVENTS:
                    raise Problem(f"more than {MAX_EVENTS} notes in one cell")
                self.out.events += made
            if pitches and pitches[0] is not None:
                h.voiced = pitches

    def span(self, h, v, what, zero=False):
        """A length of time. One that chance draws too short takes the shortest there is, a 480th of a beat:
        chance never makes a mistake. One written too short is a mistake, and says so."""
        if h.rng.thrown and is_number(v) and v < SHORTEST:
            return Fraction(0) if zero and v <= 0 else SHORTEST
        return beats(v, what, zero)

    def timing(self, h, got):
        step = self.span(h, got["step"], "step") if "step" in got else h.step
        hold = self.span(h, got["hold"], "hold", zero=True) if "hold" in got else h.hold
        hits = whole(got.get("hits", 1), "hits")
        if not 1 <= hits <= 256:
            raise Problem("hits goes from 1 to 256")
        return step, hold, hits

    def strike(self, h, degree, got, extra, advance=True):
        step, hold, hits = self.timing(h, got)
        odds = number(got["chance"], "chance") if "chance" in got else None
        self.sound(h, h.time, degree, step, hold, hits, self.check_controls(extra), odds=odds)
        if not h.muted and not isinstance(degree, Blank):
            h.notes += 1
        if advance:
            yield from self.pass_time(h, step)

    def do_note(self, h, env, args, named, advance=True):
        got, extra = self.take(h, env, args[:4], named, ["degree", "step", "hold", "hits", "chance"])
        if len(args) > 1:
            raise Problem("a note takes one pitch; put a chord in [ ] and name the rest, as in step: 1/2")
        degree = got.get("degree")
        if isinstance(degree, Tone):        # a note a chain learnt whole brings its own time, unless one is given here
            got.setdefault("step", degree.step)
            if degree.hold is not None:
                got.setdefault("hold", degree.hold)
            degree = degree.degree
        if degree is None and h.lattice is not None:
            degree = self.tone(h)           # no pitch given: the place it stands on gives it
        yield from self.strike(h, degree, got, extra, advance)

    def do_emit(self, h, env, args, named):
        yield from self.do_note(h, env, args, named, advance=False)

    def do_chord(self, h, env, args, named):
        got, extra = self.take(h, env, args, named, ["degree", "voices", "inversion", "step", "hold", "hits", "chance"], 1)
        if h.scale[0] == CHROMATIC:
            raise Problem("chord stacks steps of a scale; with \\midi or \\chromatic write the notes, as in note([60, 64, 67])")
        root, voices = whole(got["degree"], "chord"), whole(got.get("voices", 3), "voices")
        inversion = whole(got.get("inversion", 0), "inversion")
        if not 1 <= voices <= 12 or not 0 <= inversion < voices:
            raise Problem("a chord has 1 to 12 voices, and fewer inversions than voices")
        size = len(h.scale[0])
        tones = [root + 2 * i + (size if i < inversion else 0) for i in range(voices)]
        yield from self.strike(h, tones, got, extra)

    CLOUD = ["density", "around", "spread", "beats", "grain", "low", "high", "shape", "from", "weights"]

    LEARN = ("pitch", "rhythm", "both")

    def learnt(self, h, tune, kind, order):
        """What a chain learns from a tune: its states, and for each how often each other one follows it.
        By pitch it follows the single notes; by rhythm, the time from each onset to the next; by both, each single
        note with the time to the next. With an order above one a state is a run of that many, so it remembers more."""
        notes = sorted(tune.notes, key=lambda n: n["beat"])
        def plain(v):           # whole numbers stand for a fraction here: they are far quicker to tell apart
            return (v.numerator, v.denominator) if type(v) is Fraction else v
        key = (kind, order, plain(tune.length), id(h.scale[0]), h.scale[1], h.semitones,
               tuple((plain(n["beat"]), plain(d) if type(d) in (int, Fraction) else frozen_or_none(d), plain(n["step"]),
                      plain(n["hold"]), n.get("semitones", 0)) for n in notes for d in [n["degree"]]))
        if key in self.tables:
            return self.tables[key]

        def grid(v):
            return Fraction(round(Fraction(v) * 480), 480)

        def gaps(beats):
            """From each onset to the next; from the last, round to the first again."""
            ends = beats[1:] + [beats[0] + max(Fraction(tune.length), beats[-1] - beats[0] + SHORTEST)]
            return [max(grid(b - a), SHORTEST) for a, b in zip(beats, ends)]

        single = []
        for n in notes if kind != "rhythm" else ():
            d, lift = n["degree"], n.get("semitones", 0)
            if isinstance(d, list) or not (isinstance(d, Pitch) or is_number(d)):
                continue                            # chords and rests are passed over: it follows the single notes
            d = d if not lift else Pitch(d.value + lift) if isinstance(d, Pitch) else Pitch(self.midi(h, d) + lift)
            if kind == "pitch" or not single or grid(n["beat"]) > grid(single[-1][0]["beat"]):
                single.append((n, d))
        if kind == "pitch":
            outs = [d for _, d in single]
            keys = [frozen(d) for d in outs]
        elif kind == "rhythm":
            outs = keys = gaps(sorted({grid(n["beat"]) for n in notes})) if notes else []
        else:
            outs, keys = [], []
            for (n, d), gap in zip(single, gaps([grid(n["beat"]) for n, _ in single]) if single else ()):
                sounds = grid(n["hold"] if n["hold"] is not None else n["step"])
                hold = sounds if sounds < gap else None             # shorter than its time: the silence after is kept
                outs.append(Tone(d, gap, hold))
                keys.append((frozen(d), gap, hold))
        table = None
        if keys:
            size = len(keys)
            runs = [tuple(keys[(i - order + 1 + k) % size] for k in range(order)) for i in range(size)]
            known = list(dict.fromkeys(runs))
            if len(known) > 256:
                raise Problem("a chain learns up to 256 different " + ("notes" if order == 1 else f"runs of {order} notes")
                              + "; this tune has more, so give it a shorter one" + (" or a lower order" if order > 1 else ""))
            place = {run: i for i, run in enumerate(known)}
            rows = [[0.0] * len(known) for _ in known]
            for i, run in enumerate(runs):                          # the last leads back to the first, so it never ends
                rows[place[run]][place[runs[(i + 1) % size]]] += 1
            table = ([outs[runs.index(run)] for run in known], rows)
        if len(self.tables) >= 32:
            self.tables.clear()
        self.tables[key] = table
        return table

    def chain(self, node, h, env, args, named):
        """A Markov chain: one of some states each time it is read, chosen by weights that depend on the state before.
        Each chain in the code remembers where it is."""
        got = self.only(h, env, args, named, ["states", "weights", "start", "or", "learn", "order"], 1)
        states, rows = got["states"], got.get("weights")
        example = "as in chain([\\A, \\B], [[1, 3], [2, 1]]): after A, B three times in four; after B, A twice in three"
        tuned = isinstance(states, Phrase)
        for name, use in (("or", "the tune a chain learns from when its own has no notes, as in chain(last, or: tune)"),
                          ("learn", "what a chain takes from a tune, as in chain(tune, learn: \\rhythm)"),
                          ("order", "how many notes back a chain learnt from a tune remembers, as in chain(tune, order: 2)")):
            if name in got and not tuned:
                raise Problem(f"{name}: is {use}")
        if tuned:                                   # learnt from a tune: how often each of its notes follows each other one
            if rows is not None:
                raise Problem("a chain made from a tune counts its own weights; give the tune alone, as in chain(tune)")
            if "or" in got and not isinstance(got["or"], Phrase):
                raise Problem(f"or: needs a tune, not {describe(got['or'])}")
            kind = got.get("learn", Symbol("pitch"))
            if not isinstance(kind, Symbol) or str(kind) not in self.LEARN:
                raise Problem(f"learn: is \\pitch, \\rhythm or \\both, not {describe(kind)}")
            order = whole(got.get("order", 1), "order")
            if not 1 <= order <= 4:
                raise Problem("order goes from 1 to 4: how many notes back the chain remembers")
            table = self.learnt(h, states, str(kind), order)
            if table is None and "or" in got:       # its own tune has nothing to learn from: the one named instead
                table = self.learnt(h, got["or"], str(kind), order)
            if table is None:                       # nothing at all, as with last on a first playing: it rests
                return h.step if kind == "rhythm" else BLANK
            states, rows = table
        elif rows is None:
            raise Problem("a chain needs a row of weights for each state, " + example + "; or a tune to learn from, as in chain(tune)")
        elif not isinstance(states, list) or not 1 <= len(states) <= 64:
            raise Problem("a chain needs a list of 1 to 64 states and a row of weights for each, " + example)
        elif not isinstance(rows, list) or len(rows) != len(states) or not all(isinstance(r, list) and len(r) == len(states) for r in rows):
            raise Problem(f"a chain of {len(states)} states needs {len(states)} rows of {len(states)} weights, " + example)
        now = h.walks.get(id(node))
        if now is None or now >= len(states):       # its first reading: where it starts
            now = 0
            if "start" in got:
                want = frozen_or_none(got["start"])
                now = next((i for i, state in enumerate(states)
                            if frozen_or_none(state.degree if isinstance(state, Tone) else state) == want), None)
                if now is None:
                    raise Problem(f"a chain starts on one of its states, and {describe(got['start'])} is not one")
        else:
            weights = rows[now] if tuned else [float(number(w, "a weight")) for w in rows[now]]
            if min(weights) < 0:
                raise Problem("weights are zero or more")
            if sum(weights) <= 0:
                raise Problem(f"the chain has nowhere to go from {describe(states[now])}: its row of weights is all zero")
            now = h.rng.choices(range(len(states)), weights)[0]
        h.walks[id(node)] = now
        return states[now]

    def deal(self, node, h, env, args, named):
        """One of a list each time it is read, like cards dealt from a shuffled pack: every one comes once, in an
        order left to chance, before any comes again. Each deal in the code keeps its own pack."""
        items = self.only(h, env, args, named, ["items"], 1)["items"]
        if not isinstance(items, list) or not 1 <= len(items) <= 256:
            raise Problem("deal needs a list of 1 to 256 things to deal from, as in deal([0, 2, 4, 7])")
        order, place = h.walks.get(id(node)) or ((), 0)
        if len(order) != len(items) or place >= len(order):         # a fresh pack, shuffled
            last = order[-1] if len(order) == len(items) else None
            order = list(range(len(items)))
            h.rng.shuffle(order)
            if order[0] == last and len(order) > 1:                 # never the same one twice running
                order[0], order[1] = order[1], order[0]
            place = 0
        h.walks[id(node)] = (order, place + 1)
        return items[order[place]]

    def window(self, v, what):
        """A stretch of time something may fall in: [earliest, latest] in beats, or one time for no freedom."""
        v = v if isinstance(v, list) else [v, v]
        if len(v) != 2:
            raise Problem(f"{what}: is a window [earliest, latest] in beats, as in {what}: [0, 4]")
        low, high = (beats(one, what, zero=True) for one in v)
        if high < low:
            raise Problem(f"{what}: goes from the earlier time to the later, as in {what}: [0, 4]")
        return low, high

    def do_bracket(self, h, env, args, named):
        """A time bracket: its instruction begins somewhere in one window and ends somewhere in another, counted in
        beats from where the playhead stands. Within them the times are left to chance."""
        example = "bracket({ note(0) }, start: [0, 4], end: [6, 10])"
        if len(args) != 1 or "end" not in named:
            raise Problem(f"write {example}: what sounds, when it may begin and when it may end")
        q = self.quoted(args[0], h, env)
        got = self.only(h, env, [], named, ["start", "end", "step", "grain"])
        (a, b), (c, d) = self.window(got.get("start", 0), "start"), self.window(got["end"], "end")
        grain = beats(got["grain"], "grain") if "grain" in got else SHORTEST
        if d - a < grain:
            raise Problem("a bracket ends after it may begin: the end window closes later than the start window opens")
        step = beats(got["step"], "step") if "step" in got else d   # when the playhead moves on: by default, when the bracket closes

        def draw(low, high):
            slots = int((high - low) / grain)
            return low + grain * h.rng.randint(0, slots) if slots > 0 else low
        onset = draw(a, min(b, d - grain))
        onset = (onset // grain) * grain if "grain" in got else onset
        close = draw(max(c, onset + grain), d)
        close = max((close // grain) * grain, onset + grain) if "grain" in got else close
        # The instruction is done as from the drawn beginning, with the drawn length as its step and hold;
        # then the playhead's own clock is put back, and moves on by the bracket's step.
        saved = h.time, h.step, h.hold, h.steps, len(self.out.trace), len(self.out.visits)
        h.time, h.step, h.hold = h.time + onset, close - onset, close - onset
        try:
            for _ in self.perform(q.instruction, h, q.env):
                pass
        finally:
            h.time, h.step, h.hold, h.steps = saved[:4]
            del self.out.trace[saved[4]:], self.out.visits[saved[5]:]
        self.where, self.spot = (h.slot.source, h.slot.line), h.slot
        yield from self.pass_time(h, step)

    def do_cloud(self, h, env, args, named):
        """A mass of notes described by how many there are and where they tend to lie, not one by one."""
        if len(args) > 3:
            raise Problem("too many values; a cloud takes density, around and spread, and names the rest")
        # hold and the instrument's controls are read afresh for every note, so each can be drawn by chance
        each = {k: node for k, node in named.items() if k not in self.CLOUD}
        got = self.only(h, env, args, {k: node for k, node in named.items() if k in self.CLOUD}, self.CLOUD)
        self.check_controls({k: 0 for k in each if k != "hold"})
        length = beats(got["beats"], "a cloud") if "beats" in got else Fraction(self.bar_at(h, h.time)[2])

        def shape_of(v, what):
            """A setting that may change across the cloud: one number, or a list of where it stands from start to end,
            evenly spaced: [2, 8] rises, [0, 9, 2] swells and falls."""
            v = v if isinstance(v, list) else [v]
            if not 1 <= len(v) <= 64:
                raise Problem(f"{what} is one number, or up to 64 for its shape from start to end, as in {what}: [0, 9, 2]")
            return tuple(float(number(i, what)) for i in v)

        def level(points, along):
            if len(points) == 1:
                return points[0]
            place = along * (len(points) - 1)
            i = min(int(place), len(points) - 2)
            return points[i] + (points[i + 1] - points[i]) * (place - i)
        mass = shape_of(got.get("density", 4), "density")
        centre = shape_of(got.get("around", self.tone(h)), "around")
        width = shape_of(got.get("spread", 2), "spread")
        if not (0 <= min(mass) and max(mass) <= 64):
            raise Problem("density counts notes a beat, from 0 to 64")
        if min(width) < 0:
            raise Problem("spread is zero or more")
        grain = beats(got["grain"], "grain") if "grain" in got else None
        steady = h.hold if h.hold is not None else grain or Fraction(1, 4)
        floor = shape_of(got["low"], "low") if "low" in got else None       # the walls may move, as everything else may
        roof = shape_of(got["high"], "high") if "high" in got else None
        if floor and roof and any(level(roof, i / 64) < level(floor, i / 64) for i in range(65)):
            raise Problem("a cloud's high is at or above its low")
        walls = [None, None]            # where they stand for the note being made
        shape = got.get("shape", Symbol("gauss"))
        shape = str(shape) if isinstance(shape, Symbol) and shape in ("gauss", "uniform", "cauchy") else None
        if shape is None:
            raise Problem("a cloud's shape is \\gauss, \\uniform or \\cauchy")

        def leap():
            return max(-100.0, min(100.0, math.tan(math.pi * (h.rng.random() - 0.5))))

        def inside(d):
            return (walls[0] is None or d >= walls[0]) and (walls[1] is None or d <= walls[1])

        size, allowed, heard, sounding = len(h.scale[0]), None, None, [None, None]
        classes = {}

        def key_of(d):
            """The piano key a step of this cloud's own scale lands on."""
            if d not in classes:
                steps, root = h.scale
                octave, i = divmod(d, len(steps))
                classes[d] = root + getattr(steps, "period", 12) * octave + steps[i] + h.semitones
            return classes[d]

        def pitch_class(d):
            return int(round(key_of(d))) % 12
        if isinstance(got.get("from"), Phrase):     # the notes sounding in a phrase, or on another track, at that moment
            if "weights" in got:
                raise Problem("weights: goes with a list of steps, as in from: [0, 2, 4], weights: [3, 1, 2]")
            phrase, marks = got["from"], []
            for n in phrase.notes:
                for d in flat(n["degree"]) if isinstance(n["degree"], list) else [n["degree"]]:
                    if isinstance(d, Pitch) or is_number(d):
                        note = int(round(d.value + n.get("semitones", 0))) % 12 if isinstance(d, Pitch) else \
                            (pitch_class(int(round(d))) + int(round(n.get("semitones", 0)))) % 12
                        start = float(n["beat"])
                        marks += [(start, 1, note), (start + max(float(n.get("hold") or n["step"]), 1 / 64), -1, note)]
            marks.sort()
            times, sets, live, i = [], [], {}, 0
            while i < len(marks):                   # the notes sounding from each moment that one starts or stops
                moment = marks[i][0]
                while i < len(marks) and marks[i][0] == moment:
                    live[marks[i][2]] = live.get(marks[i][2], 0) + marks[i][1]
                    i += 1
                now = frozenset(k for k, v in live.items() if v > 0)
                times.append(moment)
                sets.append(now or (sets[-1] if sets else None))     # in a silence, the notes last heard
            first = next((x for x in sets if x), None)
            if first:
                heard = (times, [x or first for x in sets], float(phrase.length))
        elif "from" in got:             # only these steps of the scale, in any octave: a cloud that keeps to a chord
            notes = got["from"]
            weights = got.get("weights", [1] * len(notes) if isinstance(notes, list) else None)
            if not isinstance(notes, list) or not notes or not isinstance(weights, list) or len(weights) != len(notes):
                raise Problem("from: lists the scale steps a cloud may play, with as many weights if any, "
                              "as in from: [0, 2, 4], weights: [3, 1, 2]; or it is a phrase or another track, as in from: from(\\pad)")
            allowed = {}
            for note, weight in zip(notes, weights):
                weight = float(number(weight, "a weight"))
                if weight < 0:
                    raise Problem("weights are zero or more, and not all zero")
                allowed[whole(note, "from") % size] = allowed.get(whole(note, "from") % size, 0.0) + weight
            allowed = {k: v for k, v in allowed.items() if v > 0}
            if not allowed:
                raise Problem("weights are zero or more, and not all zero")
            if floor and roof and len(floor) == 1 and len(roof) == 1 and not any(
                    d % size in allowed for d in range(int(floor[0]), min(int(roof[0]), int(floor[0]) + size) + 1)):
                raise Problem("none of the notes in from: lies between low and high")
        elif "weights" in got:
            raise Problem("weights: goes with from:, as in from: [0, 2, 4], weights: [3, 1, 2]")

        def permit(d):
            """How welcome a step is: nothing if the cloud may not play it."""
            return allowed.get(d % size, 0.0) if allowed else float(pitch_class(d) in sounding[1])

        def nearest(c):
            """The allowed note closest to a pitch, inside the walls."""
            c = c if walls[0] is None else max(walls[0], c)
            c = int(round(c if walls[1] is None else min(walls[1], c)))
            for k in range(2 * max(size, 12) + 1):
                for d in (c - k, c + k):
                    if permit(d) and inside(d):
                        return d
            return c

        tables = {}

        def chosen(c, w):
            """One of the allowed notes, likelier the closer it lies to the centre, as the shape has it."""
            key = (c, w, walls[0], walls[1], sounding[0])
            table = tables.get(key)
            if table is None:
                reach = max(size, min(48, math.ceil({"gauss": 4, "uniform": 1, "cauchy": 30}[shape] * w)))
                table, total = [], 0.0
                for d in range(math.floor(c - reach), math.ceil(c + reach) + 1):
                    if inside(d) and permit(d) and 0 <= key_of(d) <= 127:
                        far = abs(d - c)
                        near = (far <= w) if shape == "uniform" else 0.0 if not w else \
                            math.exp(-far * far / (2 * w * w)) if shape == "gauss" else 1 / (1 + (far / w) ** 2)
                        if near > 0:
                            total += near * permit(d)
                            table.append((total, d))
                if len(tables) < 64:
                    tables[key] = table
            if not table:
                return nearest(c)
            pick = h.rng.random() * table[-1][0]
            return next((d for upto, d in table if pick < upto), table[-1][1])

        def drawn(c, w):
            low, high = walls
            degree = int(round(c + (h.rng.gauss(0, w) if w else 0) if shape == "gauss" else
                               c + w * (2 * h.rng.random() - 1) if shape == "uniform" else c + w * leap()))
            for _ in range(64):                 # low and high throw it back, as a walk's walls do
                if high is not None and degree > high:
                    degree = 2 * high - degree
                elif low is not None and degree < low:
                    degree = 2 * low - degree
                else:
                    break
            return max(low, min(high, degree)) if low is not None and high is not None else degree

        span, top, t, seen, made = float(length), max(mass), 0.0, set(), 0
        while top > 0:                           # notes arrive at random at the densest rate; where it is thinner, some are dropped
            t += h.rng.expovariate(top)
            if t >= span:
                break
            along = t / span
            if h.rng.random() * top >= level(mass, along):
                continue
            c, w = level(centre, along), level(width, along)
            walls[0] = None if floor is None else int(round(level(floor, along)))
            walls[1] = None if roof is None else int(round(level(roof, along)))
            if heard:                           # what the other part is playing now
                times, sets, cycle = heard
                when = float(h.time) + t
                slot = bisect.bisect_right(times, when % cycle if cycle > 0 else when) - 1
                sounding[0], sounding[1] = slot, sets[max(slot, 0)]
            degree = chosen(c, w) if allowed or heard else drawn(c, w)
            if self.ctx.pitched and not 0 <= key_of(degree) <= 127:
                continue                        # a leap beyond the range of pitch is not heard: chance never makes a mistake
            at = Fraction(int(t * 480), 480)        # free time, on a grid too fine to hear, so that Bake can write it down
            if grain:
                at = (at // grain) * grain
                if (at, degree) in seen:
                    continue
                seen.add((at, degree))
            mine = {}
            h.sounding = h.time + at            # so that a control which moves with time is read at this note's own
            for k, node in each.items():        # this note's own hold and controls
                h.rng.thrown = False            # whether this one setting is left to chance, apart from the cloud's own
                mine[k] = level(shape_of(self.value(node, h, env), k), along)
                if k == "hold":
                    mine[k] = self.span(h, mine[k], "hold")
            h.rng.thrown, h.sounding = True, None
            hold = max(Fraction(round(mine.pop("hold") * 480), 480), SHORTEST) if "hold" in mine else steady
            self.sound(h, h.time + at, degree, hold, hold, 1, mine)
            made += 1
        if made and not h.muted:
            h.notes += 1
        yield from self.pass_time(h, length)

    def do_rest(self, h, env, args, named):
        got = self.only(h, env, args, named, ["beats"])
        yield from self.pass_time(h, self.span(h, got["beats"], "a rest") if "beats" in got else h.step)

    do_wait = do_rest

    def do_set(self, h, env, args, named):
        got, extra = self.take(h, env, args, named, ["step", "hold"])
        if args:
            raise Problem("name each setting, as in set(step: 1/4)")
        if "step" in got:
            h.step = self.span(h, got["step"], "step")
        if "hold" in got:
            h.hold = self.span(h, got["hold"], "hold", zero=True)
        if h.slot.source.split(" ")[0] in ("setup", "section") and self.ctx.params is not None:
            # Shared code covers many sounds; each takes the settings it has.
            extra = {k: v for k, v in extra.items() if k in self.ctx.params}
        h.defaults.update(self.check_controls(extra))
        return
        yield

    def elsewhere(self):
        """Whether a space setting is being made for the form by shared code: the setup covers every cell,
        but the form keeps its own time and edges unless its own code says otherwise."""
        return self.ctx.sections is not None and self.where[0] != "form"

    # -- effects: SynthDefs the sound passes through ------------------------------
    def do_fx(self, h, env, args, named):
        """fx(\\reverb, mix: 0.3): from here the track's sound passes through an effect, for as long as this code plays.
        In a track's code that is the whole track; in a cell, that cell. to: \\drums puts it on a bus instead, and
        to: \\all on the whole song. Asked for again, an effect takes its new settings from that beat."""
        got, extra = self.take(h, env, args, named, ["name", "to"], 1)
        if self.ctx.sections is not None:
            raise Problem("fx works on sound, so it belongs in a cell, a track or a section, and not in the form")
        name, known = got["name"], self.ctx.effects
        if not isinstance(name, Symbol):
            raise Problem("fx needs the name of an effect, as in fx(\\reverb, mix: 0.3)")
        if known is not None and name not in known:
            raise Problem(f"there is no effect '{name}' (there are: {', '.join(sorted(known)) or 'none'})")
        to = got.get("to")
        if to is not None and not isinstance(to, Symbol):
            raise Problem("to: is the name of a bus, as in fx(\\reverb, to: \\drums), or \\all for the whole song")
        own = None if known is None else known[name]
        values = []
        if own is not None and "by" in own and "by" not in extra:
            raise Problem(f"{name} needs the track that shapes the sound, as in fx(\\{name}, by: \\drums)")
        if own is not None and own.get("sound") == -1 and "sound" not in extra:
            raise Problem(f"{name} needs one of the project's own sounds, as in fx(\\{name}, sound: \\piano); drop a sound file on the window to add one")
        for k, v in extra.items():
            if k == "sound" and own is not None and own.get("sound") == -1:
                if not isinstance(v, Symbol):
                    raise Problem(f"sound: is the name of one of the project's own sounds, as in fx(\\{name}, sound: \\piano)")
                if v not in self.ctx.sounds:
                    raise Problem(f"sound: the project has no sound file called {v} "
                                  + (f"(it has: {', '.join(sorted(self.ctx.sounds))})" if self.ctx.sounds else "(it has none: drop one on the window)")
                                  + "; one made by record( ) cannot be used here")
                values.append((k, str(v)))
                continue
            if k == "by" and (own is None or k in own):
                values.append((k, self.shaper(v, name)))
                continue
            if own is not None and k not in own and not (k == "beats" and "time" in own):
                raise Problem(f"{name} has no control '{k}' (it has: {', '.join(sorted(own)) or 'none'})")
            if isinstance(v, Over):
                values.append((k, tuple(v)))
            else:
                values.append((k, float(number(v, k))))
        values = tuple(sorted(values))
        target = str(to) if to is not None else None
        if "by" in dict(values) and target is None and self.ctx.shapers is not None:
            me = self.ctx.track_name
            why = "by: names another track; one cannot shape itself" if dict(values)["by"] == me else self.ctx.shapers.get(me)
            if why and h.slot.source.split(" ")[0] in ("section", "setup"):
                return              # asked of every track at once: those it cannot work on are passed by
            if why:
                raise Problem(why)
        latest = next((e for e in reversed(self.out.effects) if e[1] == target and e[2] == str(name)), None)
        if latest is None or latest[3] != values:      # a cell that goes round asks again and again: once is enough
            if len(self.out.effects) >= 64:
                raise Problem("more than 64 effect settings in one cell")
            self.out.effects.append((float(h.time), target, str(name), values))
        return
        yield

    def shaper(self, v, name):
        """The track named by by:, whose sound an effect listens to."""
        if not isinstance(v, Symbol):
            raise Problem(f"by: is the name of a track, as in fx(\\{name}, by: \\drums)")
        there = self.ctx.shapers
        if there is not None:
            if v not in there:
                raise Problem(f"by: there is no track called {v} (there are: {', '.join(there)})")
            if there[v]:
                raise Problem(f"by: {there[v]}")
        return str(v)

    def do_bus(self, h, env, args, named):
        """bus(\\drums) in a track's code: the whole track plays into the bus named, with every other track that says
        the same. fx(\\compress, to: \\drums) then works on them together."""
        got = self.only(h, env, args, named, ["name"], 1)
        if not isinstance(got["name"], Symbol) or got["name"] == "all":
            raise Problem("bus needs a name for the bus, as in bus(\\drums); \\all is the whole song already")
        if self.ctx.sections is None and h.slot.source.split(" ")[0] not in ("track", "setup"):
            raise Problem("bus says where a whole track plays, so it belongs in the track's code")
        self.out.bus = str(got["name"])
        return
        yield

    # -- live sampling: the song records its own sound and plays it back --------
    def take_name(self, v, what):
        if self.ctx.sections is not None:
            raise Problem(f"{what} works on sound, so it belongs in a cell and not in the form")
        if not isinstance(v, Symbol):
            raise Problem(f"{what} needs the name of a recording, as in {what}(\\loop)")
        return str(v)

    def do_record(self, h, env, args, named):
        """record(\\loop, beats: 4): from this beat, keep four beats of everything the song sounds, under a name.
        It takes no time itself, so the notes to be caught go after it, or on other tracks."""
        got = self.only(h, env, args, named, ["name", "beats"], 1)
        name = self.take_name(got["name"], "record")
        if name in self.ctx.sounds:
            raise Problem(f"\\{name} is the name of a sound kept in this project, so it cannot be recorded: use another name")
        length = self.span(h, got["beats"], "a recording") if "beats" in got else Fraction(self.bar_at(h, h.time)[2])
        if length > 256:
            raise Problem("a recording is 256 beats at most")
        if not h.muted and earlier(h.time, self.length):
            if len(self.out.events) >= MAX_EVENTS:
                raise Problem(f"more than {MAX_EVENTS} notes in one cell")
            self.out.events.append(Event(float(h.time), float(length), None, {}, sample=("record", name)))
        return
        yield

    def selection(self, got, what):
        """The part of a recording to play, as two places from 0 to 1, and how fast."""
        parts = whole(got.get("slices", 1), "slices")
        if not 1 <= parts <= 4096:
            raise Problem("slices goes from 1 to 4096")
        speed = got.get("speed", 1)
        if isinstance(speed, Symbol) and speed == "fit":
            speed = "fit"                           # as fast as fills the time it is given
        else:
            speed = float(number(speed, "speed"))
            if speed == 0 or abs(speed) > 64:
                raise Problem("speed is how many times as fast: 2 is an octave up, 1/2 an octave down, -1 backwards, \\fit to fill its time")
        backwards = bool(number(got.get("reverse", 0), "reverse"))

        def part(i):
            i = whole(i, "slice")
            if not 0 <= i < parts:
                raise Problem(f"slice {i} is outside 0 to {parts - 1}: slices count from 0")
            a = float(number(got["start"], "start")) if "start" in got else i / parts
            b = float(number(got["end"], "end")) if "end" in got else (i + 1) / parts
            if not 0 <= a < b <= 1:
                raise Problem(f"start: and end: are places in the recording from 0 to 1, start before end, as in {what}(\\loop, start: 1/4, end: 1/2)")
            return a, b
        return part, speed, backwards

    def strokes(self, h, name, pieces, hold, speed, backwards, got):
        """Each piece is (when, how long its turn is, start, end)."""
        def each(k, i):                             # a list goes round the strokes, and a curve runs across them
            v = got[k]
            v = along(v, i / (len(pieces) - 1) if len(pieces) > 1 else 0) if isinstance(v, Curve) else v[i % len(v)] if isinstance(v, list) and v else v
            v = float(number(v, k))
            if k == "pitch":
                if abs(v) > 60:
                    raise Problem("a replay's pitch: is semitones from as it was recorded, from -60 to 60")
                return v
            if not (0 <= v <= 8 if k == "amp" else -1 <= v <= 1):
                raise Problem("a replay's amp: goes from 0 to 8, where 1 is as it was recorded, and pan: from -1 to 1")
            return v
        if "pitch" in got and speed == "fit":
            raise Problem("pitch: sets how fast a replay runs, and so does speed: \\fit; use one of them")
        levels = [{k: each(k, i) for k in ("amp", "pan") if k in got} for i in range(len(pieces))]
        tuned = [2 ** (each("pitch", i) / 12) if "pitch" in got else 1 for i in range(len(pieces))]
        if h.muted:
            return
        for (when, turn, a, b), level, tune in zip(pieces, levels, tuned):
            if not earlier(when, self.length if h.deadline is None else h.deadline):
                break
            if len(self.out.events) >= MAX_EVENTS:
                raise Problem(f"more than {MAX_EVENTS} notes in one cell")
            rate = speed if speed == "fit" else (-speed if backwards else speed) * tune
            self.out.events.append(Event(float(when), float(turn if hold is None else hold), None, level,
                                         sample=("replay", name, a, b, rate, backwards and speed == "fit")))

    def do_replay(self, h, env, args, named):
        """replay(\\loop): play a recording back, as a note would sound: for its step, cut off if that is shorter.
        speed: 2 is an octave up in half the time, -1 backwards, \\fit fills the step whatever its length.
        pitch: 7 is seven semitones up, and so faster; pitch: [0, 3, 7] goes round the strokes.
        slice: 3, slices: 16 plays the fourth sixteenth of it; start: and end: any part; hits: repeats it.
        slices: 8, order: [0, 1, 2, 2, 5, 4, 7, 6] plays its eight slices in that order, one to a step; _ is a rest."""
        got = self.only(h, env, args, named, ["name", "step", "hold", "hits", "speed", "slice", "slices", "start", "end",
                                               "reverse", "amp", "pan", "pitch", "order"], 1)
        name = self.take_name(got["name"], "replay")
        step, hold, hits = self.timing(h, {k: got[k] for k in ("step", "hold", "hits") if k in got})
        part, speed, backwards = self.selection(got, "replay")
        if "order" in got:
            order = got["order"]
            if not isinstance(order, list) or not 1 <= len(order) <= 256 or set(got) & {"slice", "start", "end", "hits"}:
                raise Problem("order: is the slices to play, one to a step, as in replay(\\loop, slices: 8, order: [0, 1, 2, 2, 5, 4, 7, 6])")
            pieces = [(h.time + k * step, step, *part(i)) for k, i in enumerate(order) if not isinstance(i, Blank)]
            self.strokes(h, name, pieces, hold if "hold" in got else None, speed, backwards, got)
            if not h.muted:
                h.notes += 1
            yield from self.pass_time(h, step * len(order))
            return
        a, b = part(got.get("slice", 0))
        stroke = step / hits
        self.strokes(h, name, [(h.time + k * stroke, stroke, a, b) for k in range(hits)],
                     hold if "hold" in got else None, speed, backwards, got)
        if not h.muted:
            h.notes += 1
        yield from self.pass_time(h, step)

    def do_accent(self, h, env, args, named):
        """accent([1, 0.5, 0.7, 0.5]): how loud each beat of the bar is, against the track's own level; the list goes round
        within the bar and starts again at each bar line. accent([1, 0.6], 1/2) counts half-beats; accent(1) is even again."""
        got = self.only(h, env, args, named, ["weights", "step"], 1)
        weights = got["weights"] if isinstance(got["weights"], list) else [got["weights"]]
        if not 1 <= len(weights) <= 64:
            raise Problem("accent takes how loud each beat of the bar is, as in accent([1, 0.5, 0.7, 0.5])")
        weights = tuple(float(number(w, "accent")) for w in weights)
        if any(not 0 <= w <= 8 for w in weights):
            raise Problem("an accent goes from 0 to 8: 1 is the track's own level, 0.5 half of it, 1.5 half as loud again")
        unit = float(beats(got["step"], "accent")) if "step" in got else 1.0
        if not self.elsewhere():
            h.accent = None if all(w == 1 for w in weights) else (weights, unit)
        return
        yield

    def bar_at(self, h, at):
        """(which bar, the beat it starts on, its length) at a moment of the cell: by the playhead's own metre if it has
        one, and the section's if not. Bars are counted from the start of the cell."""
        if not h.metre:
            size = self.ctx.beats_per_bar
            n = math.floor(at / size)
            return n, n * size, size
        bars, lap = h.metre
        if isinstance(at, float):
            at += 1e-9
        laps = math.floor(at / lap)
        start = laps * lap
        for i, size in enumerate(bars):
            if at < start + size or i == len(bars) - 1:
                return laps * len(bars) + i, start, size
            start += size

    def do_metre(self, h, env, args, named):
        """metre(7/8, 5/8, 3/4): from here this playhead keeps bars of its own, written as time signatures and going round
        one bar at a time. bar, beatsPerBar and accent( ) follow them; the section's length and the other tracks do not
        change. In a track's code that is the whole track. metre( ) with nothing is the section's metre again."""
        if named:
            raise Problem(f"there is no setting '{next(iter(named))}' here")
        values = [self.value(node, h, env) for node in args]
        if len(values) == 1 and isinstance(values[0], list):
            values = flat(values[0])
        if len(values) > 64:
            raise Problem("metre takes 64 bars at most")
        bars = []
        for v in values:
            if isinstance(v, list):
                raise Problem("metre takes time signatures, as in metre(7/8, 5/8, 3/4)")
            size = beats(v, "a bar") * 4            # a signature is a share of a whole note, and a beat is a quarter of one
            if size > 16:
                raise Problem(f"a bar is 16 beats at most; write a bar as a time signature, as in metre({shown(v)}/4) for {shown(v)} beats")
            if size < Fraction(1, 4):
                raise Problem("a bar is a quarter of a beat at least, as in metre(1/16)")
            bars.append(size)
        if not self.elsewhere():
            h.metre = (tuple(bars), sum(bars)) if bars else None
            if self.metre_said.get(h.id, ()) != tuple(bars):       # a looping row says it again every lap
                self.metre_said[h.id] = tuple(bars)
                self.out.metres.append((h.time, tuple(bars), h.id))
        return
        yield

    def do_swing(self, h, env, args, named):
        """swing(60): of every two half-beats the second falls 60 hundredths of the way through, not half way.
        swing(60, 1/4) swings the quarter-beats; swing(50) is straight again."""
        got = self.only(h, env, args, named, ["amount", "step"], 1)
        amount = float(number(got["amount"], "swing"))
        unit = float(beats(got["step"], "swing")) if "step" in got else 0.5
        if not 10 <= amount <= 90:
            raise Problem("swing goes from 10 to 90: 50 is straight, 67 is a triplet feel, below 50 pushes ahead")
        if not self.elsewhere():
            h.swing = None if amount == 50 else (amount / 100, unit)
        return
        yield

    def do_loose(self, h, env, args, named):
        """loose(1/32): chance moves each note up to a 32nd of a beat either way; loose(0) is exact again."""
        got = self.only(h, env, args, named, ["amount"], 1)
        amount = float(number(got["amount"], "loose"))
        if not 0 <= amount <= 1:
            raise Problem("loose takes how far a note may move, from 0 to 1 beat, as in loose(1/32)")
        if not self.elsewhere():
            h.loose = amount
        return
        yield

    def do_pace(self, h, env, args, named):
        """Travel takes time: every cell entered lasts this long, unless it plays, rests, steers or sets."""
        got = self.only(h, env, args, named, ["step"], 1)
        if self.elsewhere():
            return
        h.pace = beats(got["step"], "pace", zero=True) or None
        if h.pace:
            h.step = h.pace         # notes and rests that give no length of their own keep in step
        return
        yield

    def do_lattice(self, h, env, args, named):
        """Position sets pitch: a note( ) with no pitch plays so many scale steps for each column and row."""
        got = self.only(h, env, args, named, ["across", "up"])
        if self.elsewhere():
            return
        if not got:
            h.lattice = None
        else:
            h.lattice = (whole(got.get("across", 0), "lattice"), whole(got.get("up", 0), "lattice"))
        return
        yield

    def do_edges(self, h, env, args, named):
        kind = self.only(h, env, args, named, ["kind"], 1)["kind"]
        if not isinstance(kind, Symbol) or kind not in ("wrap", "bounce", "cross"):
            raise Problem("edges are \\wrap, where a playhead comes back in on the other side, \\bounce, where it turns back, "
                          "or \\cross, where the top and bottom lead onto the next track's board")
        if not self.elsewhere():
            h.edges = str(kind)
        return
        yield

    def do_scale(self, h, env, args, named):
        got = self.only(h, env, args, named, ["name", "root", "period"], 1)
        name = got["name"]
        if isinstance(name, Symbol) and name in CARLOS:
            name = even(CARLOS[name])
        period = whole(got["period"], "period") if "period" in got else getattr(name, "period", 12)
        if not isinstance(name, Tuning) and not 1 <= period <= 96:
            raise Problem("a scale repeats every 1 to 96 semitones")
        if period != 12 and not isinstance(name, list):
            raise Problem("period: goes with a scale written as a list, as in scale([0, 3, 7, 10], period: 14)")
        root = got.get("root", Pitch(0 if name == "midi" else 60))
        root = root.value if isinstance(root, Pitch) else number(root, "root")
        if name == "midi":
            steps = CHROMATIC
        elif name == []:
            raise Problem("a scale needs at least one step, as in scale([0, 2, 7], root: C3)")
        elif isinstance(name, Tuning):
            if "period" in got:
                raise Problem("a scale made by harmonics, ratios or equal has its own period; leave period: out")
            steps = self.steps(name, period)
        elif isinstance(name, list):
            steps = tuple(whole(s, "a scale") for s in flat(name))
            if period != 12:
                steps = self.steps(steps, period)
        elif isinstance(name, Symbol) and name in SCALES:
            steps = SCALES[name]
        else:
            raise Problem(f"no scale {describe(name)}; there is \\midi, \\" + ", \\".join([*SCALES, *CARLOS]))
        h.scale = (steps, root)
        return
        yield

    def steps(self, steps, period):
        """A scale with a period of its own. The same scale is always the same object, kept for as long as the cell runs:
        what a chain has learnt is filed under it."""
        key = (tuple(steps), period)
        if key not in self.scales:
            if len(self.scales) >= 256:
                self.scales.clear()
                self.tables.clear()
            made = Steps(steps)
            made.period = period
            self.scales[key] = made
        return self.scales[key]

    def was(self, h):
        """In the form: the section this playhead played last, as a name, or \\none before its first."""
        if self.ctx.sections is None:
            raise Problem("was is the section the form played last, so it belongs in the form")
        return Symbol(self.out.plays[h.played][1] if h.played is not None else "none")

    def do_section(self, h, env, name, args, named):
        """In the form: play a section from here, for its length or for `bars`."""
        got, passed = self.take(h, env, args, named, ["bars", "only", "mute", "transpose"])
        for key, v in passed.items():       # anything else is a value for the section's cells to read
            self.passable(key, v)
        length = Fraction(self.ctx.sections[name])
        if "bars" in got:
            length = beats(got["bars"], "a section") * self.bar_of(name)

        def tracks(key):
            v = got.get(key)
            v = [v] if isinstance(v, Symbol) else v
            if v is not None and not (isinstance(v, list) and all(isinstance(i, Symbol) for i in v)):
                raise Problem(f"{key}: takes track names, as in {key}: [\\kick, \\hat]")
            return None if v is None else tuple(str(i) for i in v)
        semitones = whole(got.get("transpose", 0), "transpose")
        yield from self.play_section(h, name, length, tracks("only"), tracks("mute"), semitones, passed)

    def play_section(self, h, name, length, only=None, mute=None, semitones=0, passed=None):
        if len(self.out.plays) >= MAX_PLAYS:
            raise Problem(f"the form plays more than {MAX_PLAYS} sections")
        length = min(length, self.length - h.time)
        before = self.out.plays[h.played][1] if h.played is not None else None
        passed = {**self.handed.get(before, {}), **(passed or {})}     # what the one before hands on, unless said here
        self.out.plays.append((h.time, name, length, only, mute, semitones, passed))
        h.played = len(self.out.plays) - 1
        h.notes += 1
        yield from self.pass_time(h, length)

    def bar_of(self, name):
        """In the form: beats to the bar in a section, which may have a metre of its own."""
        return (self.ctx.metres or {}).get(name, self.ctx.beats_per_bar)

    def passable(self, key, v):
        if key in RESERVED or key in FUNCTIONS or key in self.defs or key in self.ctx.sections or note_name(key):
            raise Problem(f"'{key}' already means something; pass the value under another name")
        frozen(v, key)

    def do_after(self, h, env, args, named):
        """In the form: what a section hands on. after(\\A, loud: 0.2) passes loud: 0.2 to whichever section is played
        next after A, as each fragment of Stockhausen's Klavierstück XI says how the next is to be played."""
        example = "after(\\Verse, loud: 0.2)"
        if self.ctx.sections is None:
            raise Problem(f"after( ) belongs in the form: it says what one section hands to the next, as in {example}")
        if len(args) != 1:
            raise Problem(f"after takes a section and the values it hands on, as in {example}")
        name = self.value(args[0], h, env)
        if not isinstance(name, Symbol) or str(name) not in self.ctx.sections:
            raise Problem(f"after needs a section's name with a backslash, as in {example}, not {describe(name)}")
        values = {k: self.value(node, h, env) for k, node in named.items()}
        for key, v in values.items():
            self.passable(key, v)
        self.handed[str(name)] = values
        return
        yield

    def do_formula(self, h, env, args, named):
        """In the form: one tune sets the whole, as in Stockhausen's formula pieces. formula(tune, [\\A, \\B]) plays a section
        for each note of the tune, as long in bars as the note is in beats, and passes it the note as `centre`
        and its number as `unit`."""
        example = "formula(tune, [\\A, \\B])"
        if self.ctx.sections is None:
            raise Problem(f"formula( ) belongs in the form: it plays a section for each note of a tune, as in {example}")
        got = self.only(h, env, args, named, ["tune", "sections", "bars"], 2)
        tune, names = got.get("tune"), got.get("sections")
        names = [names] if isinstance(names, Symbol) else names
        if not isinstance(tune, Phrase) or not isinstance(names, list) or not names:
            raise Problem(f"formula needs a tune and the sections to play, as in {example}")
        for name in names:
            if not isinstance(name, Symbol) or str(name) not in self.ctx.sections:
                raise Problem(f"formula plays sections named with a backslash, as in {example}; there is no section {describe(name)}")
        for key in ("centre", "unit"):
            if key in self.defs or key in self.ctx.sections:
                raise Problem(f"formula passes each section '{key}', which already means something here")
        single = []
        for n in sorted(tune.notes, key=lambda n: n["beat"]):
            d, lift = n["degree"], n.get("semitones", 0)
            if isinstance(d, list) or not (isinstance(d, Pitch) or is_number(d)):
                continue                            # chords are passed over: it follows the single notes
            d = d if not lift else Pitch(d.value + lift) if isinstance(d, Pitch) else Pitch(self.midi(h, d) + lift)
            if not single or n["beat"] > single[-1][0]:
                single.append((n["beat"], d))
        if not 1 <= len(single) <= 64:
            raise Problem("a formula is a tune of 1 to 64 single notes")
        scale = beats(got["bars"], "bars") if "bars" in got else 1          # bars for each beat of the tune
        ends = [beat for beat, _ in single[1:]] + [max(Fraction(tune.length), single[-1][0] + SHORTEST)]
        for unit, ((beat, d), end) in enumerate(zip(single, ends)):
            if not earlier(h.time, self.length):
                return
            name = str(names[unit % len(names)])
            yield from self.play_section(h, name, (end - beat) * scale * self.bar_of(name), passed={"centre": d, "unit": unit})

    def do_proportion(self, h, env, args, named):
        """In the form: one series of numbers sets the lengths of the whole. proportion([3, 2, 4], [\\A, \\B, \\C]) plays
        nine units, each nine bars long: three of A, two of B, four of C. Each is passed `unit`, its number from 0,
        so that cells can phrase their nine bars by the same series with group(bar, …) and within(bar, …)."""
        example = "proportion([3, 2, 4], [\\A, \\B, \\C])"
        if self.ctx.sections is None:
            raise Problem(f"proportion( ) belongs in the form: it plays sections, as in {example}")
        got = self.only(h, env, args, named, ["series", "sections", "bars"], 2)
        series, names = got.get("series"), got.get("sections")
        names = [names] if isinstance(names, Symbol) else names
        if not isinstance(series, list) or not 1 <= len(series) <= 32 or not isinstance(names, list) or not names:
            raise Problem(f"proportion needs a series of numbers and the sections to play, as in {example}")
        series = [whole(v, "proportion") for v in series]
        if min(series) < 1 or sum(series) > 64:
            raise Problem("a proportion's numbers are 1 or more, and add up to 64 at most")
        for name in names:
            if not isinstance(name, Symbol) or str(name) not in self.ctx.sections:
                raise Problem(f"proportion plays sections named with a backslash, as in {example}; there is no section "
                              f"{describe(name)}")
        if "unit" in self.defs or "unit" in self.ctx.sections:
            raise Problem("proportion passes each section its number as 'unit', which already means something here")
        bars = beats(got["bars"], "bars") if "bars" in got else sum(series)        # the square: as many bars as units
        unit = 0
        for i, count in enumerate(series):
            for _ in range(count):
                if not earlier(h.time, self.length):
                    return
                name = str(names[i % len(names)])
                yield from self.play_section(h, name, bars * self.bar_of(name), passed={"unit": unit})
                unit += 1

    def do_tempo(self, h, env, args, named):
        """The song's tempo from the form or a section's code; a track's or cell's own tempo elsewhere."""
        got = self.only(h, env, args, named, ["to", "beats"], 1)
        bpm = number(got["to"], "tempo")
        if not 10 <= bpm <= 1000:
            raise Problem("tempo counts beats a minute, from 10 to 1000")
        glide = beats(got["beats"], "a tempo change") if "beats" in got else 0
        source = self.where[0]
        if self.ctx.sections is not None:
            if source == "form":
                self.out.tempos.append((h.time, float(bpm), glide))
                self.tempo_now = bpm
        elif source.startswith("section "):
            self.out.section_tempo = (float(bpm), glide)
        elif source == "setup":
            raise Problem("the project's tempo is set in the toolbar; tempo( ) goes in the form, a section, a track or a cell")
        else:
            if glide:
                raise Problem("a track's own tempo cannot glide; glide the song's tempo in the form or a section")
            rate = (Fraction(bpm) / Fraction(self.ctx.tempo)).limit_denominator(9600)
            if h.time != 0 and rate != self.out.rate:      # coming round to the same tempo again is fine
                raise Problem("tempo( ) here sets the whole cell's tempo, so it goes before the first note; "
                              "to change tempo during the song use the form or a section's code")
            self.out.rate = rate
            self.length = Fraction(self.ctx.length) * rate
        return
        yield

    def do_gain(self, h, env, args, named):
        got = self.only(h, env, args, named, ["to", "beats"], 1)
        to = number(got["to"], "gain")
        if not -160 <= to <= 60:
            raise Problem("gain counts in decibels, from -160 (silent) through 0 (unchanged) to 60")
        length = beats(got["beats"], "a fade") if "beats" in got else 0
        self.out.gains.append((float(h.time), float(to), float(length)))
        return
        yield

    def do_voice(self, h, env, args, named):
        """In a track's code: play the whole track again as another voice, with these values passed to it."""
        got, passed = self.take(h, env, args, named, ["name"], 1)
        name = got["name"]
        if not self.where[0].startswith("track "):
            raise Problem("voice( ) belongs in a track's code: it plays the whole track again with other values")
        if not isinstance(name, Symbol):
            raise Problem("voice needs a name for the voice, as in voice(\\high, lift: 7)")
        for key, v in passed.items():
            if key in RESERVED or key in FUNCTIONS or key in self.defs or note_name(key):
                raise Problem(f"'{key}' already means something; pass the value under another name")
            frozen(v, key)
        if h.id == 0:           # every playhead runs the track's code; the voices are listed once
            if name in (self.ctx.taken or ()) or self.where[0] == "track " + name:
                raise Problem(f"there is already a track called {name}")
            if any(name == n for n, _ in self.out.voices):
                raise Problem(f"there are two voices called {name}")
            if len(self.out.voices) >= MAX_VOICES:
                raise Problem(f"a track can have {MAX_VOICES} voices")
            self.out.voices.append((str(name), passed))
        if name == self.ctx.voice:      # this is that voice: its values take over from here on
            h.vars.update(passed)
            self.fixed |= set(passed)
        return
        yield

    def do_turn(self, h, env, args, named):
        h.d = direction(self.only(h, env, args, named, ["direction"], 1)["direction"], h.d)
        return
        yield

    def do_fork(self, h, env, args, named):
        """A second playhead leaves this cell in the given direction; this one carries on."""
        d = direction(self.only(h, env, args, named, ["direction"], 1)["direction"], h.d)
        if len(self.heads) >= MAX_HEADS:
            raise Problem(f"more than {MAX_HEADS} playheads; a fork on a loop makes another every lap, "
                          "so guard it, as in if(beat == 0, { fork(\\down) })")
        child = Head(len(self.heads), h.x, h.y, d, f"{self.seed}/fork{h.rng.random()}")
        child.pace, child.lattice, child.edges = h.pace, h.lattice, h.edges
        child.board, child.known, child.reaction = h.board, set(h.known), h.reaction
        child.time, child.step, child.hold, child.scale = h.time, h.step, h.hold, h.scale
        child.vars, child.defaults = dict(h.vars), dict(h.defaults)
        child.voiced = h.voiced
        child.swing, child.loose, child.accent, child.metre = h.swing, h.loose, h.accent, h.metre
        if h.metre:
            self.metre_said[child.id] = h.metre[0]
            self.out.metres.append((h.time, h.metre[0], child.id))
        child.drawn = set(h.drawn)
        child.semitones, child.notes, child.steps = h.semitones, h.notes, h.steps
        child.played = h.played
        self.move(child)        # one cell on, which may be over an edge
        if self.meets:
            self.land(child)
        child.d = d if child.edges != "bounce" else child.d
        self.stand(h)
        self.heads.append(child)
        heapq.heappush(self.queue, (float(child.time), 1 if self.meets else 0, child.id, child, self.travel(child)))
        return
        yield

    def do_stop(self, h, env, args, named):
        self.only(h, env, args, named, [])
        self.halt(h)
        return
        yield

    def exactly(self, args, named, low, high, form):
        if named or not low <= len(args) <= high:
            raise Problem("write " + form)

    def true(self, node, h, env):
        return number(self.value(node, h, env), "a question") != 0

    def do_branch(self, h, env, args, named):
        self.exactly(args, named, 3, 3, "branch(question, \\down, \\right)")
        h.d = direction(self.value(args[1 if self.true(args[0], h, env) else 2], h, env), h.d)
        return
        yield

    def quoted(self, node, h, env):
        v = self.value(node, h, env)
        if not isinstance(v, Quote):
            raise Problem(f"put the instruction in {{ }}, not {describe(v)}")
        return v

    def do_meet(self, h, env, args, named):
        """Do the first instruction when another playhead is on this cell now, and the second, if there is one, when alone."""
        self.exactly(args, named, 1, 2, "meet({ instruction }, { otherwise })")
        for node in (args[0:1] if self.company(h) else args[1:2]):
            q = self.quoted(node, h, env)
            yield from self.perform(q.instruction, h, q.env)

    def do_take(self, h, env, args, named):
        """Another take: from here this playhead's chance starts afresh, one way for each number.
        take(visit) gives a section different draws each time the form plays it."""
        got = self.only(h, env, args, named, ["number"], 1)
        if not self.elsewhere():
            h.key = f"{self.seed}/{h.id}/take {shown(number(got['number'], 'take'))}"
            h.rng = Dice(h.key)
        return
        yield

    def do_whenMet(self, h, env, args, named):
        """From here on, the playhead does this first on any cell where it finds company; with nothing, it stops."""
        self.exactly(args, named, 0, 1, "whenMet({ instruction }), or whenMet( ) to turn it off")
        if not self.elsewhere():
            h.reaction = self.quoted(args[0], h, env) if args else None
        return
        yield

    def do_if(self, h, env, args, named):
        self.exactly(args, named, 2, 3, "if(question, { instruction }, { other })")
        chosen = args[1:2] if self.true(args[0], h, env) else args[2:3]
        for node in chosen:
            q = self.quoted(node, h, env)
            yield from self.perform(q.instruction, h, q.env)

    def do_mask(self, h, env, args, named):
        if len(args) != 2 or set(named) - {"rotate"}:
            raise Problem("write mask([1, 0, 1], { instruction }, rotate: 0)")
        pattern = self.value(args[0], h, env)
        if not isinstance(pattern, list) or not pattern:
            raise Problem("mask needs a list of 1s and 0s")
        turn = whole(self.value(named["rotate"], h, env), "rotate") if "rotate" in named else 0
        q, was = self.quoted(args[1], h, env), h.muted
        h.muted = was or not number(pattern[(h.steps - turn) % len(pattern)], "mask")
        yield from self.perform(q.instruction, h, q.env)
        h.muted = was

    def do_echo(self, h, env, args, named):
        """echo(3, 3/4, { play(tune) }): every note in the block comes again three times, three quarters of a beat apart,
        each quieter than the last. It is an echo made of notes, so it can be seen, rolled and baked like any others."""
        example = "echo(3, 3/4, { play(tune) })"
        if len(args) != 3 or set(named) - {"fade"}:
            raise Problem(f"echo takes how many, how far apart in beats, and what to play, with fade: if you like, as in {example}")
        count, gap = whole(self.value(args[0], h, env), "echo"), self.span(h, self.value(args[1], h, env), "echo")
        fade = float(number(self.value(named["fade"], h, env), "fade")) if "fade" in named else 0.6
        if not 1 <= count <= 16 or not 0 <= fade <= 1:
            raise Problem("an echo comes 1 to 16 times, and fade: goes from 0 to 1")
        if len(h.echoes) >= 3:
            raise Problem("echoes go three deep")
        q = self.quoted(args[2], h, env)
        h.echoes.append((count, float(gap), fade))
        try:
            yield from self.perform(q.instruction, h, q.env)
        finally:
            h.echoes.pop()

    def do_transpose(self, h, env, args, named):
        self.exactly(args, named, 2, 2, "transpose(semitones, { instruction })")
        by, q = number(self.value(args[0], h, env), "transpose"), self.quoted(args[1], h, env)
        h.semitones += by
        yield from self.perform(q.instruction, h, q.env)
        h.semitones -= by

    def address(self, v):
        if not isinstance(v, Address):
            raise Problem(f"this needs a cell or a place name, not {describe(v)}")
        if not (0 <= v.x < self.width and 0 <= v.y < self.height):     # worked out on another track's board
            raise Problem(f"cell({v.x}, {v.y}) is outside this board ({self.width} by {self.height}); "
                          "a place belongs to the board it was named on")
        return v

    def do_jump(self, h, env, args, named):
        got = self.only(h, env, args, named, ["to", "direction"], 1)
        to = self.address(got["to"])
        if "direction" in got:
            h.d = direction(got["direction"], h.d)
        h.x, h.y, h.moved = to.x, to.y, True
        return
        yield

    def do_flow(self, h, env, args, named):
        if len(args) == 2 and "direction" not in named and "beats" not in named:
            args, named = args[:1], {**named, "beats": args[1]}
        got = self.only(h, env, args, named, ["from", "direction", "beats"], 1)
        if "beats" not in got:
            raise Problem("a flow needs a length, as in flow(fill, beats: 4)")
        to, length = self.address(got["from"]), beats(got["beats"], "a flow")
        if len(h.flows) >= MAX_FLOWS:
            raise Problem("too many flows inside flows")
        saved = h.x, h.y, h.d, h.deadline, h.steps, h.slot
        board = h.board
        end = h.time + length if h.deadline is None else min(h.time + length, h.deadline)
        h.flows.append((h.time, end))
        h.x, h.y, h.deadline, h.steps = to.x, to.y, end, 0
        h.d = direction(got["direction"], h.d) if "direction" in got else h.d
        while h.time < end:
            before = h.time
            yield from self.visit(h)
            if self.meets and before != h.time < end:
                yield from self.arrive(h)
        h.flows.pop()
        h.x, h.y, h.d, h.deadline, h.steps, h.slot = saved
        h.board = board
        self.stand(h)
        h.steps += 1
        h.moved = False
        self.where, self.spot = (h.slot.source, h.slot.line), h.slot

    # -- phrases ----------------------------------------------------------------------
    def do_play(self, h, env, args, named):
        if self.ctx.sections is not None:       # in the form: the section a value names, so that it can be chosen
            if not args:
                raise Problem("play needs a section's name, as in play(\\Verse)")
            name = self.value(args[0], h, env)
            if isinstance(name, Symbol) and str(name) not in self.ctx.sections:
                raise Problem(f"there is no section called {name}; there " + (
                    "are " + ", ".join(self.ctx.sections) if self.ctx.sections else "are none yet"))
            if not isinstance(name, Symbol):
                raise Problem(f"play needs a section's name with a backslash, as in play(\\{next(iter(self.ctx.sections), 'Verse')}), "
                              f"not {describe(name)}")
            yield from self.do_section(h, env, str(name), args[1:], named)
            return
        got, extra = self.take(h, env, args, named, ["phrase", "beats", "chance"], 1)
        phrase, odds = got["phrase"], number(got["chance"], "chance") if "chance" in got else None
        if not isinstance(phrase, Phrase):
            raise Problem(f"play needs a phrase, not {describe(phrase)}")
        self.check_controls(extra)
        total = beats(got["beats"], "beats") if "beats" in got else phrase.length
        limit = min(total, (self.length if h.deadline is None else h.deadline) - h.time)
        start = Fraction(0)
        shaped = [k for k, v in extra.items() if isinstance(v, Curve)]     # these follow their shape across the playing
        turns = [k for k, v in extra.items() if isinstance(v, list) and v and not isinstance(v, (Over, Curve))]   # these go round, a value a note
        count = 0
        while start < limit:
            for note in phrase.notes:
                self.work += 1
                if start + note["beat"] < limit:
                    here = {**extra, **{k: along(extra[k], float((start + note["beat"]) / total)) for k in shaped}} if shaped else extra
                    if turns:
                        here = {**here, **{k: extra[k][count % len(extra[k])] for k in turns}}
                        count += 1
                    self.sound(h, h.time + start + note["beat"], note["degree"], note["step"],
                               note["hold"] if note["hold"] is not None else h.hold, note["hits"],
                               {**self.check_controls(note["controls"]), **here}, note["semitones"], odds)
            start += phrase.length
            self.spend()
        if not h.muted:
            h.notes += 1
        yield from self.pass_time(h, total)

    def heard(self, kind, name):
        """What another track plays in this section, or what this cell played the time before, as a phrase."""
        if self.ctx.sections is not None:
            raise Problem("the form plays sections; from( ) and last read notes, so they belong in cells and rules")
        if kind == "from" and name == self.ctx.track_name and self.grid is not self.home[0]:
            raise PassBy()      # on another track's board, a cell that reads this very track: nothing for it to hear
        label = name or "last"
        if label not in self.out.reads:
            self.out.reads.append(label)
        res = self.ctx.read(kind, name) if self.ctx.read else None
        rate = self.out.rate                # this cell's own beats for each of the song's
        notes = []
        if res is not None:
            if res.error and not res.events:
                again = "read each other" in res.error.message or "reads itself" in res.error.message
                raise Problem(res.error.message if again else
                              f"{name or 'the time before'} has a mistake, so there is nothing to read")
            for e in res.events:
                beat = Fraction(e.beat).limit_denominator(1920) * rate
                hold = max(Fraction(e.hold).limit_denominator(1920) * rate, Fraction(1, 64))
                degree = Pitch(e.pitch) if e.pitch is not None else 0       # a sound without pitch reads as the root
                notes.append({"beat": beat, "degree": degree, "step": hold, "hold": hold, "hits": 1, "semitones": 0, "controls": {}})
        length = Fraction(res.beats) * rate if res is not None and res.beats else self.length
        return Phrase([n for n in notes if n["beat"] < length], length, Fraction(1, 4))

    def make_note(self, h, beat, degree, step, named):
        named = {k: v for k, v in named.items() if not isinstance(v, Blank)}
        _, hold, hits = self.timing(h, {**named, "step": step})
        return {"beat": beat, "degree": degree, "step": step, "hold": hold if "hold" in named else None,
                "hits": hits, "semitones": 0,
                "controls": {k: v for k, v in named.items() if k not in ("step", "hold", "hits")}}

    def make_steps(self, h, env, args, named):
        got, extra = self.take(h, env, args, named, ["notes", "step"], 1)
        items = got["notes"]
        if not isinstance(items, list) or not items:
            raise Problem("steps needs a list, as in steps([0, _, 4], step: 1/2)")
        step = got.get("step", h.step)
        if isinstance(step, list):                  # each step its own length, going round the list
            if not step:
                raise Problem("step: takes a length, or a list of them to go round, as in step: [3/8, 3/8, 1/4]")
            sizes = [beats(s, "step") for s in step]
        else:
            sizes = [beats(step, "step")]
        notes, count, at = [], 0, Fraction(0)
        for i, item in enumerate(items):
            size = sizes[i % len(sizes)]
            if not isinstance(item, Blank):
                each = {k: v[count % len(v)] if isinstance(v, list) and v and not isinstance(v, Over) else v for k, v in extra.items()}
                notes.append(self.make_note(h, at, item, size, each))
                count += 1
            at += size
        return Phrase(notes, at, sizes[0])

    ARPS = ("up", "down", "updown", "downup", "converge")

    def make_arp(self, h, env, args, named):
        """A chord spelt out a note at a time, as a phrase: arp([0, 2, 4], \\updown, step: 1/4, octaves: 2)."""
        example = "arp([0, 2, 4], \\updown, step: 1/4)"
        got, extra = self.take(h, env, args, named, ["notes", "shape", "step", "octaves"], 1)
        tones = got["notes"]
        if not isinstance(tones, list) or not tones:
            raise Problem(f"arp needs the notes of a chord in a list, as in {example}")
        tones = [t for t in flat(tones) if not isinstance(t, Blank)]
        if not tones or not all(isinstance(t, Pitch) or is_number(t) for t in tones):
            raise Problem(f"arp spells out notes, as in {example}")
        shape = got.get("shape", Symbol("up"))
        if not isinstance(shape, Symbol) or str(shape) not in self.ARPS:
            raise Problem("an arpeggio goes \\" + ", \\".join(self.ARPS))
        octaves = whole(got.get("octaves", 1), "octaves")
        if not 1 <= octaves <= 6:
            raise Problem("octaves goes from 1 to 6")
        span = len(h.scale[0])
        up = [Pitch(t.value + 12 * o) if isinstance(t, Pitch) else t + span * o for o in range(octaves) for t in tones]
        if len(up) > 256:
            raise Problem("an arpeggio has up to 256 notes")
        down = up[::-1]
        line = {"up": up, "down": down, "updown": up + down[1:-1], "downup": down + up[1:-1],
                "converge": [x for pair in zip(up, down) for x in pair][:len(up)]}[str(shape)]
        step = beats(got["step"], "step") if "step" in got else h.step
        notes = [self.make_note(h, i * step, t, step, {k: v[i % len(v)] if isinstance(v, list) and v and not isinstance(v, (Curve, Over))
                                                      else v for k, v in extra.items()}) for i, t in enumerate(line)]
        return Phrase(notes, len(line) * step, step)

    def pair(self, h, item, step):
        values, named = (item.values, item.named) if isinstance(item, Items) else (item, {})
        if not isinstance(values, list) or not 1 <= len(values) <= 2:
            raise Problem("each note is [beat, pitch], as in [3/2, 4]")
        return beats(values[0], "a beat", zero=True), values[1:], named

    def make_phrase(self, h, env, args, named):
        names = ["beats", "column", "step"]
        got, extra = self.take(h, env, [], named, names)
        if "beats" not in got:
            raise Problem("a phrase needs its length, as in beats: 4")
        length, notes = beats(got["beats"], "beats"), []
        step = beats(got["step"], "step") if "step" in got else h.step
        for node in args:
            beat, degree, own = self.pair(h, self.value(node, h, env), step)
            if beat >= length:
                raise Problem("a note starts after the phrase ends")
            notes.append(self.make_note(h, beat, degree[0] if degree else None, step, {**extra, **own}))
        notes.sort(key=lambda n: n["beat"])
        return Phrase(notes, length, beats(got.get("column", Fraction(1, 4)), "column"))

    def vary(self, phrase, name, args, named, h):
        notes = [dict(n) for n in phrase.notes]
        if name == "transpose" and len(args) == 1:
            for n in notes:
                n["semitones"] += number(args[0], "transpose")
        elif name in ("mirror", "reverse") and not args:
            col = phrase.column
            for n in notes:
                i = n["beat"] // col
                n["beat"] = max(phrase.length - (i + 1) * col, Fraction(0)) + n["beat"] % col
        elif name == "without" and args:
            gone = [beats(a, "a beat", zero=True) for a in args]
            notes = [n for n in notes if n["beat"] not in gone]
        elif name == "with" and args and all(isinstance(a, Phrase) for a in args):
            for other in args:                          # two lines as one: what the players make between them
                notes += [dict(n) for n in other.notes]
            if len(notes) > MAX_EVENTS:
                raise Problem(f"more than {MAX_EVENTS} notes in one phrase")
            notes.sort(key=lambda n: n["beat"])
            return Phrase(notes, max([phrase.length] + [o.length for o in args]), phrase.column)
        elif name in ("top", "bottom") and not args:
            def height(d, lift):
                if isinstance(d, Pitch):
                    return d.value + lift
                try:
                    return self.midi(h, d) + lift if is_number(d) else None
                except Problem:
                    return None
            best = {}
            for n in notes:                             # of all that start together, the highest or the lowest
                for d in flat(n["degree"]) if isinstance(n["degree"], list) else [n["degree"]]:
                    at = height(d, n["semitones"])
                    if at is not None and (n["beat"] not in best or (at > best[n["beat"]][0]) == (name == "top")
                                           and at != best[n["beat"]][0]):
                        best[n["beat"]] = (at, {**n, "degree": d})
            notes = [n for _, n in best.values()]
        elif name == "build" and 1 <= len(args) <= 2:
            order = sorted(notes, key=lambda n: n["beat"])
            if len(args) == 2:                          # the order they come in, by their place in the phrase
                if not isinstance(args[1], list):
                    raise Problem("build takes how many notes, and the order they come in, as in build(3, [4, 0, 2, 5, 1, 3])")
                places = [whole(i, "build") for i in flat(args[1])]
                if any(not 0 <= i < len(order) for i in places):
                    raise Problem(f"this phrase has notes 0 to {len(order) - 1}")
            else:                                       # or spread through it, so that it fills evenly
                places = sorted(range(len(order)), key=lambda i: (i * 0.6180339887498949) % 1)
            count = min(max(math.floor(number(args[0], "build")), 0), len(places))
            notes = [order[i] for i in dict.fromkeys(places[:count])]
        elif name in ("first", "last") and len(args) == 1:
            onsets = sorted({n["beat"] for n in notes})
            if onsets:                                  # so many of its notes, and only as long as they are
                count = min(max(math.floor(number(args[0], name)), 1), len(onsets))
                if name == "first":
                    cut = onsets[count] if count < len(onsets) else phrase.length
                    return Phrase([n for n in notes if n["beat"] < cut], cut, phrase.column)
                cut = onsets[-count]
                for n in notes:
                    n["beat"] -= cut
                return Phrase([n for n in notes if n["beat"] >= 0], max(phrase.length - cut, SHORTEST), phrase.column)
        elif name == "pad" and len(args) == 1:
            more = number(args[0], "pad")               # a silence after it
            if h.rng.thrown and more < 0:
                more = 0
            if not 0 <= more <= 64:
                raise Problem("pad adds a silence of 0 to 64 beats after a phrase")
            return Phrase(notes, phrase.length + Fraction(more).limit_denominator(1920), phrase.column)
        elif name == "phase" and len(args) == 2:
            by, over = number(args[0], "phase"), number(args[1], "phase")
            if over <= 0:
                raise Problem("phase(1/2, 32) slides a phrase by half a beat over 32 beats, more than zero")
            done = min(Fraction(h.time) / Fraction(over).limit_denominator(1920), 1)       # then it holds
            by = (Fraction(by).limit_denominator(1920) * done).limit_denominator(480)
            for n in notes:
                n["beat"] = (n["beat"] + by) % phrase.length
        elif name == "displace" and len(args) == 1:
            reach = whole(args[0], "displace")          # each note up to that many octaves away, by chance
            if not 0 <= reach <= 4:
                raise Problem("displace moves notes up to 4 octaves")
            span = len(h.scale[0])
            for n in notes:
                o = h.rng.randint(-reach, reach)
                move = lambda d: Pitch(d.value + 12 * o) if isinstance(d, Pitch) else d + span * o if is_number(d) else d
                n["degree"] = [move(d) for d in n["degree"]] if isinstance(n["degree"], list) else move(n["degree"])
        elif name == "with" and args:
            for item in args:
                beat, degree, own = self.pair(h, item, phrase.column)
                if beat >= phrase.length:
                    raise Problem("that beat is after the phrase ends")
                old = next((n for n in notes if n["beat"] == beat), None)
                if not degree and old is None:
                    raise Problem(f"there is no note on beat {beat}")
                new = self.make_note(h, beat, degree[0] if degree else old["degree"], phrase.column, own)
                if old:
                    new["controls"] = {**old["controls"], **new["controls"]}
                    new["semitones"], new["step"] = old["semitones"], old["step"]
                    new["hold"] = old["hold"] if "hold" not in own else new["hold"]
                    new["hits"] = old["hits"] if "hits" not in own else new["hits"]
                    notes.remove(old)
                notes.append(new)
        elif name == "rotate" and len(args) == 1:
            by = Fraction(number(args[0], "rotate")).limit_denominator(1920)
            for n in notes:
                n["beat"] = (n["beat"] + by) % phrase.length
        elif name == "stretch" and len(args) == 1:
            by = Fraction(number(args[0], "stretch")).limit_denominator(1920)
            if not Fraction(1, 64) <= by <= 64:
                raise Problem("stretch makes a phrase from 1/64 to 64 times as long")
            for n in notes:
                n["beat"], n["step"] = n["beat"] * by, n["step"] * by
                n["hold"] = None if n["hold"] is None else n["hold"] * by
            return Phrase(notes, phrase.length * by, phrase.column * by)
        elif name == "then" and args and all(isinstance(a, Phrase) for a in args):
            length = phrase.length                      # one after another
            for other in args:
                notes += [{**n, "beat": n["beat"] + length} for n in other.notes]
                length += other.length
            if len(notes) > MAX_EVENTS or length > 4096:
                raise Problem("that makes a phrase too long to play")
            return Phrase(notes, length, phrase.column)
        elif name == "morph" and len(args) == 2 and isinstance(args[0], Phrase):
            other, far = args[0], min(max(float(number(args[1], "morph")), 0.0), 1.0)      # somewhere between the two
            mine, theirs = (sorted(x, key=lambda n: n["beat"]) for x in (notes, [dict(n) for n in other.notes]))
            near = Fraction(far).limit_denominator(480)
            mix = lambda a, b: (a + (b - a) * near).limit_denominator(480)

            def between(a, b):
                if isinstance(a, Pitch) and isinstance(b, Pitch) and a.value == int(a.value) and b.value == int(b.value):
                    return Pitch(int(round(a.value + (b.value - a.value) * far)))
                if is_number(a) and is_number(b):
                    return int(round(a + (b - a) * far))
                return a if far < 0.5 else b
            notes = [{**(a if far < 0.5 else b), "beat": mix(Fraction(a["beat"]), Fraction(b["beat"])),
                      "degree": between(a["degree"], b["degree"])} for a, b in zip(mine, theirs)]
            longer = mine if far < 0.5 else theirs      # the notes only one of them has stay while it is the nearer
            notes += longer[len(notes):]
            length = max(mix(Fraction(phrase.length), Fraction(other.length)), SHORTEST)
            return Phrase([n for n in notes if n["beat"] < length], length, phrase.column)
        elif name == "shift" and len(args) == 1:
            by = whole(args[0], "shift")                # so many steps of the scale, where transpose counts semitones
            steps, root = h.scale
            period, size = getattr(steps, "period", 12), len(steps)

            def step_of(d):                             # a named note takes the nearest step of the scale
                if not isinstance(d, Pitch):
                    return d
                octave = math.floor((d.value - root) / period)
                near = min(range(size + 1), key=lambda i: abs(root + period * octave + (steps[i] if i < size else period) - d.value))
                return octave * size + near

            def moved(d):
                return [moved(one) for one in d] if isinstance(d, list) else step_of(d) + by if isinstance(d, Pitch) or is_number(d) else d
            if steps == CHROMATIC:
                for n in notes:
                    n["semitones"] += by
            else:
                for n in notes:
                    n["degree"] = moved(n["degree"])
        elif name == "warp" and len(args) == 1:
            shape = args[0]                             # where the phrase has got to, from its start to its end
            if not isinstance(shape, list) or not 2 <= len(shape) <= 64:
                raise Problem("warp takes where the phrase has got to along the way, as in warp([0, 0.7, 1]): early notes spread, late ones crowd")
            points = [float(number(v, "warp")) for v in shape]
            if any(b < a for a, b in zip(points, points[1:])) or points[-1] <= points[0]:
                raise Problem("warp's numbers go upwards, as in warp([0, 0.7, 1]): time may bend but not run backwards")
            whole_length = float(phrase.length)
            for n in notes:
                place = (along(points, float(n["beat"]) / whole_length) - points[0]) / (points[-1] - points[0])
                n["beat"] = min(Fraction(round(place * whole_length * 1920), 1920), phrase.length - SHORTEST)
        elif name in ("cut", "stutter") and 1 <= len(args) <= 3:
            pieces = whole(args[0], name)               # so many equal slices, played in another order
            if not 1 <= pieces <= 256:
                raise Problem(f"{name} slices a phrase into 1 to 256 pieces")
            if name == "stutter":
                if len(args) != 3:
                    raise Problem("stutter(8, 3, 4) slices a phrase into 8 and plays slice 3 four times in a row; they count from 0")
                which, times = whole(args[1], "stutter"), whole(args[2], "stutter")
                if not 0 <= which < pieces or times < 1:
                    raise Problem(f"this phrase has slices 0 to {pieces - 1}, and a slice plays at least once")
                order = [which if which <= i < which + times else i for i in range(pieces)]
            elif len(args) == 2:
                order = args[1] if isinstance(args[1], list) else [args[1]]
                order = [None if isinstance(i, Blank) else whole(i, "cut") for i in order]
                if not order or len(order) > 1024 or any(i is not None and not 0 <= i < pieces for i in order):
                    raise Problem(f"cut({pieces}, [...]) takes slices 0 to {pieces - 1} in the order to play them, with _ for a silence")
            else:
                order = list(range(pieces))             # with no order given, chance deals one
                h.rng.shuffle(order)
            size = phrase.length / pieces
            taken = []
            for place, which in enumerate(order):
                if which is not None:
                    taken += [{**n, "beat": n["beat"] - which * size + place * size}
                              for n in notes if which * size <= n["beat"] < (which + 1) * size]
            if len(taken) > MAX_EVENTS:
                raise Problem(f"more than {MAX_EVENTS} notes in one phrase")
            return Phrase(sorted(taken, key=lambda n: n["beat"]), size * len(order), phrase.column)
        elif name == "share" and len(args) == 2:
            among, which = whole(args[0], "share"), whole(args[1], "share")     # one line passed between several players
            if not 1 <= among <= 64 or not 0 <= which < among:
                raise Problem("share(3, 0) is the first of three players' part of the phrase; they count from 0")
            order = sorted(notes, key=lambda n: n["beat"])
            notes = [n for i, n in enumerate(order) if i % among == which]
        elif name == "at" and len(args) == 1:
            order = sorted(notes, key=lambda n: n["beat"])                      # any note of it, called up by number
            if not order:
                return BLANK
            n = order[math.floor(number(args[0], "at")) % len(order)]
            d, lift = n["degree"], n.get("semitones", 0)
            if lift and not isinstance(d, list):
                d = Pitch(d.value + lift) if isinstance(d, Pitch) else Pitch(self.midi(h, d) + lift) if is_number(d) else d
            return d
        elif name == "expand" and len(args) == 1:
            by = number(args[0], "expand")              # every interval from the first note, so many times as wide
            first = next((n["degree"] for n in notes if isinstance(n["degree"], Pitch) or is_number(n["degree"])), None)

            def wider(d):
                if isinstance(d, list):
                    return [wider(one) for one in d]
                if isinstance(first, Pitch) and isinstance(d, Pitch):
                    return Pitch(first.value + int(round((d.value - first.value) * by)))
                if is_number(first) and is_number(d):
                    return first + int(round((d - first) * by))
                return d
            for n in notes:
                n["degree"] = wider(n["degree"])
        elif name == "keep" and len(args) == 1:
            odds = number(args[0], "keep")              # each note stays this often in a hundred
            notes = [n for n in notes if h.rng.random() * 100 < odds]
        elif name == "shuffle" and not args:
            pitches = [(n["degree"], n["semitones"]) for n in notes]    # the same rhythm, its pitches dealt out afresh
            h.rng.shuffle(pitches)
            for n, (degree, semitones) in zip(notes, pitches):
                n["degree"], n["semitones"] = degree, semitones
        elif name == "wander" and 1 <= len(args) <= 2:
            reach = whole(args[0], "wander")
            odds = number(args[1], "wander") if len(args) == 2 else 100
            if not 0 <= reach <= 127:
                raise Problem("wander goes from 0 to 127 steps")
            for n in notes:                             # each pitch may move up to that many steps either way
                if h.rng.random() * 100 < odds:
                    n["degree"] = arithmetic("+", n["degree"], h.rng.randint(-reach, reach))
        else:
            raise Problem("a phrase has transpose(12), mirror(), rotate(1), stretch(2), expand(2), share(2, 0), at(3), "
                          "build(3), first(3), last(3), pad(1), phase(1/2, 32), top(), bottom(), shift(2), cut(8), stutter(8, 3, 4), warp([0, 0.7, 1]), with([beat, pitch]), "
                          "with(phrase), then(phrase), morph(phrase, 1/2), without(beat), and by chance keep(50), shuffle(), wander(2) and displace(1)")
        notes.sort(key=lambda n: n["beat"])
        return Phrase(notes, phrase.length, phrase.column)

    # -- rewriting the grid --------------------------------------------------------------
    def note_in(self, instruction):
        """The note call inside an instruction, looking through transpose."""
        node = instruction[1] if instruction and instruction[0] == "do" else None
        if node and node[0] == "call":
            if node[1] == "transpose" and node[2][1][0] == "quote":
                return self.note_in(node[2][1][1])
            return node
        raise Problem("that cell has no settings to read or change")

    def rewrite(self, node, h, env):
        _, target, name, args, named = node
        to = self.address(self.value(target, h, env))
        slot = self.grid[to.y][to.x]
        if name == "replace" and len(args) == 1:
            q = self.quoted(args[0], h, env)
            new = q.instruction
        elif name == "transpose" and slot.instruction:
            got = self.only(h, env, args, named, ["semitones"], 1)
            by, old = number(got["semitones"], "transpose"), slot.instruction
            if old[0] == "do" and old[1][0] == "call" and old[1][1] == "transpose" and old[1][2][0][0] == "lit":
                by, old = by + old[1][2][0][1], old[1][2][1][1]
            new = ("do", ("call", "transpose", [("lit", by), ("quote", old)], {}))
        elif name == "set" and len(args) == 2:
            key, value = self.value(args[0], h, env), self.value(args[1], h, env)
            if not isinstance(key, Symbol):
                raise Problem("name the setting, as in cell(1, 0).set(\\degree, 4)")
            new = self.changed(slot.instruction, key, ("lit", value))
        else:
            raise Problem("a cell has set(\\degree, 4), replace({ note(4) }), transpose(12) and get(\\degree)")
        self.grid[to.y][to.x] = Slot(new, slot.line or h.slot.line, slot.start, slot.end,
                                     "cell" if h.board is None else h.slot.source, to.x, to.y)

    def changed(self, instruction, key, value):
        call = self.note_in(instruction)
        if instruction[1] is not call:      # inside transpose
            by, inner = instruction[1][2]
            return ("do", ("call", "transpose", [by, ("quote", self.changed(inner[1], key, value))], {}))
        args, named = list(call[2]), dict(call[3])
        if key == "degree":
            named.pop("degree", None)
            args[:1] = [value]
        else:
            named[str(key)] = value
        return ("do", ("call", call[1], args, named))

    # -- expressions ----------------------------------------------------------------------
    def spend(self):
        self.work += 1
        if self.work > self.budget:
            raise Problem("this cell does too much work; try longer steps or a simpler path")

    def value(self, node, h, env):
        self.spend()
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Problem("this goes round in a circle: a def that uses itself, or a cell reading its own setting")
        on = self.on.get(node[0])
        v = on(node, h, env) if on else getattr(self, "on_" + node[0])(node, h, env)
        self.depth -= 1
        return tidy_number(v) if type(v) in PLAIN or isinstance(v, (Fraction, int, float)) else v

    def on_lit(self, node, h, env):
        return node[1]

    def on_quote(self, node, h, env):
        return Quote(node[1], env)

    def on_list(self, node, h, env):
        values = [self.value(n, h, env) for n in node[1]]
        named = {k: self.value(n, h, env) for k, n in node[2].items()}
        return Items(values, named) if named else values

    def on_index(self, node, h, env):
        items, i = self.value(node[1], h, env), self.value(node[2], h, env)
        if not isinstance(items, list) or not items:
            raise Problem(f"[ ] picks from a list, not {describe(items)}")
        i = whole(i, "[ ]")
        if not 0 <= i < len(items):
            raise Problem(f"the list has places 0 to {len(items) - 1}, not {i}; % {len(items)} keeps it inside")
        return items[i]

    def on_un(self, node, h, env):
        v = self.value(node[2], h, env)
        if node[1] == "!":
            return int(number(v, "!") == 0)
        if node[1] == "~":
            return ~whole(v, "~")
        if isinstance(v, list):
            return arithmetic("*", v, -1) if node[1] == "-" else v
        return -number(v, "-") if node[1] == "-" else number(v, "+")

    def on_bin(self, node, h, env):
        op = node[1]
        if op in ("&&", "||"):
            left = self.true(node[2], h, env)
            return int(left if left == (op == "||") else self.true(node[3], h, env))
        return arithmetic(op, self.value(node[2], h, env), self.value(node[3], h, env))

    def on_pick(self, node, h, env):
        return self.value(node[2 if self.true(node[1], h, env) else 3], h, env)

    def on_name(self, node, h, env):
        name = node[1]
        if name in env:
            return env[name]
        if name == "last":
            return self.heard("last", None)
        if name in VALUES:
            return self.given(name, h)
        if name in h.vars:
            if name in h.drawn:
                h.rng.thrown = True
            return h.vars[name]
        if name in self.places:
            return Address(*self.places[name])
        if name in self.defs:
            params, body, _, _ = self.defs[name]
            if params:
                raise Problem(f"{name} needs {len(params)} value{'s' * (len(params) != 1)}, as in {name}({', '.join(params)})")
            return self.value(body, h, {})
        pitch = note_name(name)
        if pitch is not None:
            return pitch
        raise self.unknown(name, h)

    def given(self, name, h):
        c = self.ctx
        if name == "flowStep" or name == "flowProgress":
            if not h.flows:
                raise Problem(f"{name} only works inside a flow")
            start, end = h.flows[-1]
            return h.steps if name == "flowStep" else (h.time - start) / (end - start)
        if name in ("here", "world"):
            raise Problem(f"write {name}.{'offset(1, 0)' if name == 'here' else 'cell(0, 0)'}")
        return self.GIVEN[name](self, h, c)

    # The values the language gives by name: each from (the machine, the playhead, the context).
    GIVEN = {"t": lambda m, h, c: math.floor(h.time * 4), "beat": lambda m, h, c: h.time, "sectionBeat": lambda m, h, c: h.time,
             "n": lambda m, h, c: h.notes, "x": lambda m, h, c: h.x, "y": lambda m, h, c: h.y,
             "tone": lambda m, h, c: m.tone(h), "met": lambda m, h, c: m.company(h), "was": lambda m, h, c: m.was(h),
             "bar": lambda m, h, c: m.bar_at(h, h.time)[0] if h.metre else math.floor(h.time / c.beats_per_bar),
             "beatsPerBar": lambda m, h, c: m.bar_at(h, h.time)[2] if h.metre else c.beats_per_bar,
             "section": lambda m, h, c: c.section, "track": lambda m, h, c: c.track, "tempo": lambda m, h, c: m.tempo_now,
             "visit": lambda m, h, c: c.visit, "sectionLength": lambda m, h, c: m.length,
             "sectionProgress": lambda m, h, c: h.time / m.length,
             "true": lambda m, h, c: 1, "false": lambda m, h, c: 0, "pi": lambda m, h, c: math.pi}

    def on_call(self, node, h, env):
        _, name, args, named = node
        if name in INSTRUCTIONS:
            raise Problem(f"{name}( ) is an instruction; give it a cell of its own or put it in {{ }}")
        if name == "cell":
            got = self.only(h, env, args, named, ["x", "y"], 2)
            return self.inside(whole(got["x"], "cell"), whole(got["y"], "cell"))
        if name == "from":
            got = self.only(h, env, args, named, ["track"], 1)
            if not isinstance(got["track"], Symbol):
                raise Problem("from needs a track's name, as in from(\\bass)")
            return self.heard("from", str(got["track"]))
        if name == "count":
            got = self.only(h, env, args, named, ["track"])
            who = got.get("track")
            if who is not None and not isinstance(who, Symbol):
                raise Problem("count takes a track's name, as in count(\\arp)")
            if self.ctx.sections is None:       # in a cell: how many notes that track plays here
                if who is None:
                    raise Problem("in a cell, count needs a track's name, as in count(\\arp)")
                return len(self.heard("from", str(who)).notes)
            if "count" not in self.out.reads:
                self.out.reads.append("count")
            if h.played is None or not self.ctx.read:
                return 0                        # nothing played yet
            return self.ctx.read("count", None if who is None else str(who), (h.played, self.out))
        if name == "steps":
            return self.make_steps(h, env, args, named)
        if name == "phrase":
            return self.make_phrase(h, env, args, named)
        if name == "arp":
            return self.make_arp(h, env, args, named)
        if name == "beating":
            got = self.only(h, env, args, named, ["note", "rate"], 2)
            rate = float(number(got["rate"], "beating"))
            if not -64 <= rate <= 64:
                raise Problem("beating(0, 2) is a note that beats against note 0 twice a second; up to 64 a second, either side")
            key = self.midi(h, got["note"])     # where it sounds, under any transposition, since beats are counted there
            if key is None:
                return got["note"]              # an instrument with no pitch has nothing to beat
            hertz = 440.0 * 2 ** ((key - 69) / 12)
            return Pitch(69 + 12 * math.log2(max(hertz + rate, 1.0) / 440.0) - h.semitones)
        if name == "walk":
            got = self.only(h, env, args, named, ["min", "max", "step", "spread", "start"])
            low, high = whole(got.get("min", 0), "walk"), whole(got.get("max", 7), "walk")
            size = whole(got.get("step", 1), "walk")
            spread = float(number(got["spread"], "spread")) if "spread" in got else None
            if high < low or size < 1 or (spread is not None and spread < 0):
                raise Problem("walk needs max at or above min, a step of 1 or more, and a spread of zero or more")
            if "spread" in got and "step" in got:
                raise Problem("a walk takes step: (always that far) or spread: (mostly short moves, some long), not both")
            at = h.walks.get(id(node))         # each walk in the code keeps its own place
            if at is None:
                at = max(low, min(high, whole(got["start"], "start"))) if "start" in got else low
            elif spread is not None:            # a move drawn from a bell curve: Brownian, between two walls
                at += int(round(h.rng.gauss(0, spread)))
            else:
                at += size * h.rng.choice((-1, 1))
            for _ in range(64):                 # the walls throw it back
                if at > high:
                    at = 2 * high - at
                elif at < low:
                    at = 2 * low - at
                else:
                    break
            at = max(low, min(high, at))
            h.walks[id(node)] = at
            return at
        if name == "chain":
            return self.chain(node, h, env, args, named)
        if name == "deal":
            return self.deal(node, h, env, args, named)
        if name == "times":
            got = self.only(h, env, args, named, ["section"], 1)
            if self.ctx.sections is None:
                raise Problem("times is how often the form has played a section, so it belongs in the form")
            if not isinstance(got["section"], Symbol) or str(got["section"]) not in self.ctx.sections:
                raise Problem(f"times needs a section's name with a backslash, as in times(\\{next(iter(self.ctx.sections), 'Verse')}), "
                              f"not {describe(got['section'])}")
            return sum(1 for play in self.out.plays if play[1] == str(got["section"]))
        if name == "tempoStep":
            got = self.only(h, env, args, named, ["steps", "of"])
            if "steps" not in got:
                raise Problem("tempoStep needs how many steps up, as in tempo(tempoStep(7)); twelve steps double the tempo")
            base = float(number(got["of"], "tempoStep")) if "of" in got else float(self.ctx.tempo)
            steps = float(number(got["steps"], "tempoStep"))
            if not -96 <= steps <= 96 or not 0 < base <= 100000:
                raise Problem("tempoStep goes up to 96 steps either way, from a tempo above zero")
            return base * 2 ** (steps / 12)
        if name == "choose" and named:
            got = self.only(h, env, args, named, ["items", "weights"], 1)
            items, weights = got["items"], got.get("weights")
            if not isinstance(items, list) or not isinstance(weights, list) or len(items) != len(weights) or not items:
                raise Problem("choose needs a list and as many weights, as in choose([0, 4], weights: [3, 1])")
            weights = [float(number(w, "a weight")) for w in weights]
            if min(weights) < 0 or sum(weights) <= 0:
                raise Problem("weights are zero or more, and not all zero")
            return h.rng.choices(items, weights)[0]
        if name in FUNCTIONS:
            f, low, high = FUNCTIONS[name]
            if named or not low <= len(args) <= high:
                raise Problem(f"{name} takes {low if low == high else f'at least {low}' if high == MANY else f'{low} or {high}'}"
                              f" value{'s' * (high != 1)}")
            return f(h, *(self.value(a, h, env) for a in args))
        if name in self.defs:
            params, body, _, _ = self.defs[name]
            params = params or []
            given = dict(zip(params, args))
            for k, v in named.items():
                if k not in params or k in given:
                    raise Problem(f"{name} has no free blank called '{k}'")
                given[k] = v
            if len(args) > len(params) or len(given) != len(params):
                raise Problem(f"{name} takes {len(params)} value{'s' * (len(params) != 1)}")
            # Each value is worked out once, here, however often the def uses it.
            return self.value(body, h, {k: self.value(v, h, env) for k, v in given.items()})
        raise self.unknown(name, h)

    def unknown(self, name, h):
        if name in INSTRUCTIONS or name in FUNCTIONS or name in CALLED:       # there is such a name, but it was written bare
            return Problem(f"{name} needs brackets after it: {name}( )")
        if name in VALUES or name == "last" or name in self.places or name in h.vars:
            return Problem(f"{name} takes no brackets; write {name} by itself")
        c = self.ctx
        if any(name in some for some in (SCALES, CARLOS, DIRECTIONS, RELATIVE, ("midi",), c.effects or (), c.sounds, c.sections or (), c.shapers or ())):
            return Problem(f"nothing is called '{name}'; did you mean \\{name}, with a backslash?")
        known = INSTRUCTIONS | VALUES | set(FUNCTIONS) | set(self.defs) | set(self.places) | set(h.vars) \
            | {"cell", "steps", "phrase", "walk", "chain", "deal", "from", "last", "count", "times", "tempoStep", "arp", "beating"}
        close = difflib.get_close_matches(name, sorted(known), 1, 0.7)
        return Problem(f"nothing is called '{name}'" + (f"; did you mean {close[0]}?" if close else ""))

    def inside(self, x, y):
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise Problem(f"cell({x}, {y}) is outside the grid ({self.width} by {self.height})")
        return Address(x, y)

    def on_method(self, node, h, env):
        _, target, name, args, named = node
        if target == ("name", "here"):
            if name != "offset":
                raise Problem("write here.offset(1, 0)")
            got = self.only(h, env, args, named, ["dx", "dy"], 2)
            return self.inside(h.x + whole(got["dx"], "offset"), h.y + whole(got["dy"], "offset"))
        v = self.value(target, h, env)
        if isinstance(v, Phrase):
            return self.vary(v, name, [self.value(a, h, env) for a in args], named, h)
        if name == "get" and isinstance(v, Address) and len(args) == 1:
            key = self.value(args[0], h, env)
            if not isinstance(key, Symbol):
                raise Problem("name the setting, as in cell(1, 0).get(\\degree)")
            v = self.address(v)
            call = self.note_in(self.grid[v.y][v.x].instruction)
            found = call[2][0] if key == "degree" and call[2] else call[3].get(key)
            if found is None:
                raise Problem(f"that cell does not set {describe(key)}")
            return self.value(found, h, env)
        raise Problem(f"{describe(v)} has no {name}( ) to use here")


def frozen_or_none(v):
    """A value as something that can be compared with another, whatever it is."""
    try:
        return frozen(v)
    except Problem:
        return ("other", id(v))


def frozen(v, name="a value"):
    """A passed value as something that can be compared: numbers, note names, \\names and lists of them."""
    if isinstance(v, bool) or isinstance(v, (int, float, Fraction)):
        return v
    if isinstance(v, Pitch):
        return ("pitch", v.value)
    if isinstance(v, Symbol):
        return ("name", str(v))
    if isinstance(v, list):
        return tuple(frozen(i, name) for i in v)
    raise Problem(f"{name}: a section can be passed numbers, note names, \\names and lists of them")


def shown(v):
    """A passed value in a few characters, for labels."""
    if isinstance(v, Pitch):
        return ["C", "Cs", "D", "Ds", "E", "F", "Fs", "G", "Gs", "A", "As", "B"][int(v.value) % 12] + str(int(v.value) // 12 - 1)
    if isinstance(v, Symbol):
        return "\\" + str(v)
    if isinstance(v, list):
        return "[" + ", ".join(shown(i) for i in v) + "]"
    if isinstance(v, Fraction) and Fraction(f"{float(v):g}") != v:
        return f"{v.numerator}/{v.denominator}"         # a third stays a third
    return f"{float(v):g}"


def bar_lines(metres, length):
    """The beats where a cell's own bars begin, after its first, for every playhead that set a metre: [] for a cell that
    set none. `metres` is a Result's. Bars are counted from the start of the cell, as bar counts them; a stretch that has
    gone back to the section's metre has no lines of its own."""
    lines, length, heads = set(), float(length), {}
    for at, bars, head in metres:
        heads.setdefault(head, []).append((float(at), [float(b) for b in bars]))
    for changes in heads.values():
        for i, (since, bars) in enumerate(changes):
            until = min(changes[i + 1][0] if i + 1 < len(changes) else length, length)
            at, k = 0.0, 0
            while bars and at < until - 1e-9 and len(lines) < 4096:
                if at >= since - 1e-9 and at > 1e-9:
                    lines.add(round(at, 6))
                at += bars[k % len(bars)]
                k += 1
    return sorted(lines)


def prepares(slot):
    ins = slot.instruction
    return (not ins or ins[0] == "assign"
            or ins[0] == "do" and ins[1][0] == "call" and ins[1][1] in ("set", "scale", "gain", "tempo", "voice", "pace", "lattice", "edges", "whenMet", "take", "swing", "loose", "accent", "metre", "fx", "bus"))


def split_rule(prog, label):
    """A track's code as (the slots that prepare, its rule or None). The rule is the grid that starts
    at the first line that plays or steers; a cell left empty on that track plays it."""
    start = next((y for y, row in enumerate(prog.rows) if not all(prepares(s) for s in row)), None)
    header = [s for row in prog.rows[:start] for s in row if s.instruction]
    if start is None:
        if prog.heads or prog.places:
            raise CellError("playheads and place names belong with notes: in a cell, or in a track's rule", label)
        return header, None
    places = {}
    for name, (x, y) in prog.places.items():
        if y < start:
            raise CellError(f"'{name}:' names a place, so it belongs on the rule's rows, below the lines that prepare", label)
        places[name] = (x, y - start)
    rows = [[dataclasses.replace(s, y=s.y - start) if s.y is not None else s for s in row] for row in prog.rows[start:]]
    return header, Program(rows=rows, heads=prog.heads, places=places)


@functools.lru_cache(maxsize=512)
def has_rule(code):
    """Whether a track's code holds a rule. Code that cannot be read counts, so its mistake is shown."""
    if not code.strip():
        return False
    try:
        return split_rule(read(code, "track"), "track")[1] is not None
    except (CellError, Problem):
        return True


def assemble(sources, header_only=False):
    """Read [(label, code), ...], the last being the cell: (the slots that prepare, the defs, the grid to walk,
    whether that grid is the track's rule)."""
    defs, header, rule = {}, [], None
    for label, code in sources[:-1]:
        prog = read(code, label)
        defs.update(prog.defs)
        if label.startswith("track "):
            slots, rule = split_rule(prog, label)
            header += slots
            continue
        if prog.heads or prog.places:
            raise CellError("playheads and place names belong in cells", label)
        for slot in (s for row in prog.rows for s in row if s.instruction):
            if not prepares(slot):
                raise CellError("this code can only prepare: def lines, set( ), scale( ), gain( ), tempo( ) and name = value. "
                                "Put notes and turns in cells, or in a track's code as its rule", label, slot.line)
            header.append(slot)
    cell = read(sources[-1][1], sources[-1][0])
    ruled = rule is not None and not sources[-1][1].strip() and not header_only
    if header_only:
        cell = Program()
    if ruled:
        cell = rule
    defs.update(cell.defs)
    for name in cell.places:
        if name in defs:
            raise CellError(f"'{name}' names both a place and a def", "cell")
    return header, defs, cell, ruled


def run(sources, ctx, header_only=False):
    """Evaluate [(label, code), ...]; the last one is the cell. Returns a Result.
    header_only runs just the code before the cell, for what it sets up.
    A source labelled "track ..." may end in a rule, which plays when the cell is empty."""
    machine = None

    def where():
        spot = machine.spot if machine else None
        cell = (spot.x, spot.y) if spot and spot.source == sources[-1][0] and spot.x is not None else None
        return (*(machine.where if machine else ("cell", None)), cell)

    def failed(error):          # what it read still matters: mending that cell may mend this one
        return Result(error=error, reads=list(machine.out.reads) if machine else [],
                      hosts=list(machine.out.hosts) if machine else [])
    try:
        header, defs, cell, ruled = assemble(sources, header_only)
        machine = Machine(ctx, header, cell, defs)
        machine.out.rule = ruled
        machine.meets = any(MEETS.search(text) for _, text in sources) or any(
            MEETS.search(text) for _, board in ctx.boards or () for _, text in board)
        return machine.run()
    except CellError as e:
        return failed(e)
    except Problem as e:
        return failed(CellError(str(e), *where()))
    except RecursionError:
        return failed(CellError("this is nested too deeply; a def that uses itself, or flows inside flows?", *where()))
    except Exception as e:      # a fault in tesserae itself should not take the window down
        return failed(CellError(f"this cannot be worked out ({type(e).__name__}: {e})", *where()))
