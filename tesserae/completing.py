"""What could be typed next in some code: the names that fit where the cursor is, and what each is for.

It works from the text before the cursor alone, never by running it, because code that is being typed is seldom whole."""

import re
from dataclasses import dataclass, field

from . import finding, lang
from .lang import CARLOS, DEF, HEAD, LABEL, SCALES

# What each name is called with: the values that go in order, the settings that are named, and what it is for.
CALLS = {
    # instructions
    "note": ("degree", "step hold hits chance", "play a note, a chord in [ ], or the sound's own pitch"),
    "emit": ("degree", "step hold hits chance", "play a note without moving on"),
    "chord": ("degree", "voices inversion step hold hits chance", "stack a chord on a step of the scale"),
    "cloud": ("density around spread", "density around spread beats grain low high shape from weights hold", "fill the time with notes by chance"),
    "bracket": ("", "start end step grain", "a note that begins and ends inside two windows of time"),
    "rest": ("beats", "", "silence, for a step or so many beats"),
    "wait": ("beats", "", "the same as rest"),
    "set": ("", "step hold", "settings for every note from here"),
    "scale": ("name root period", "root period", "what the numbers of notes mean"),
    "transpose": ("", "", "move what is in { } by semitones"),
    "gain": ("to beats", "beats", "turn the track up or down, in decibels"),
    "accent": ("weights step", "step", "how loud each beat of the bar is"),
    "metre": ("", "", "bars of this track's own"),
    "swing": ("amount step", "step", "the second of each pair falls late"),
    "loose": ("amount", "", "chance moves each note a little"),
    "echo": ("", "fade", "each note again, later and quieter"),
    "fx": ("name to", "to", "pass the sound through an effect"),
    "bus": ("name", "", "play the whole track into a bus"),
    "record": ("name beats", "beats", "keep some beats of what the song sounds"),
    "replay": ("name", "step hold hits speed slice slices start end reverse amp pan pitch order", "play a recording or a sound file"),
    "play": ("phrase beats", "beats chance", "play a phrase; in the form, a section"),
    "voice": ("name", "", "play the whole track again with other values"),
    "tempo": ("to beats", "beats", "beats a minute, at once or gliding there"),
    "turn": ("direction", "", "head another way"),
    "branch": ("", "", "one way if something is true, another if not"),
    "if": ("", "", "do one thing or another"),
    "mask": ("", "rotate", "do what is in { } only when something is true"),
    "flow": ("from direction beats", "direction beats", "visit a named place for so many beats"),
    "jump": ("to direction", "direction", "go to a named place"),
    "fork": ("direction", "", "send a second playhead off"),
    "stop": ("", "", "this playhead ends"),
    "pace": ("step", "", "every cell a playhead enters takes this long"),
    "lattice": ("across up", "", "position sets pitch"),
    "edges": ("kind", "", "what happens at the edges of the grid"),
    "meet": ("", "", "do what is in { } only in company"),
    "whenMet": ("", "", "what to do first wherever playheads meet"),
    "take": ("number", "", "draw chance afresh"),
    "after": ("", "", "what a section hands to the next"),
    "formula": ("tune sections bars", "bars", "a section for each note of a tune"),
    "proportion": ("series sections bars", "bars", "sections in given proportions"),
    # what gives a phrase, a note or a number
    "steps": ("notes step", "step hold hits", "a phrase from a list of notes"),
    "phrase": ("", "beats column step hold hits", "a phrase from notes at their beats"),
    "arp": ("notes shape", "step octaves hold hits", "a chord spelt out a note at a time"),
    "from": ("track", "", "what another track plays here"),
    "chain": ("states weights", "start or learn order", "a Markov chain"),
    "deal": ("items", "", "every one once, in an order left to chance"),
    "walk": ("", "min max step spread start", "wander up and down by chance"),
    "cell": ("x y", "", "a cell of this grid"),
    "count": ("track", "", "how many notes a track played"),
    "times": ("section", "", "how often a section has played"),
    "tempoStep": ("steps", "of", "a tempo so many twelfths of the way to double"),
    "beating": ("note rate", "", "a note that beats against another"),
    "choose": ("items", "weights", "one of a list, by chance"),
    "pick": ("", "", "one of these, by chance"),
    "seq": ("", "", "take the next of these at each count"),
    "rand": ("", "", "a whole number below this, by chance"),
    "chance": ("", "", "true so many times in a hundred"),
    "uniform": ("", "", "a number between two, by chance"),
    "gauss": ("", "", "a number mostly near one"),
    "cauchy": ("", "", "near one, with rare leaps"),
    "linear": ("", "", "mostly near the first"),
    "expo": ("", "", "a waiting time"),
    "poisson": ("", "", "a count, by its average"),
    "round": ("", "", "to the nearest whole, or grain"),
    "curve": ("", "", "a shape across hits or a phrase"),
    "over": ("", "", "a control that moves while the note sounds"),
    "wow": ("", "", "a control that wavers"),
    "drift": ("", "", "wanders between -1 and 1 by chance"),
    "sway": ("", "", "swings between -1 and 1"),
    "harmonics": ("", "", "a scale from a harmonic series"),
    "equal": ("", "", "a scale of equal steps, in cents"),
    "ratios": ("", "", "a scale of just intervals"),
    "sieve": ("", "", "a scale from every so many semitones"),
    "group": ("", "", "which group a count falls in"),
    "within": ("", "", "how far into its group a count is"),
    "euclid": ("", "", "so many hits spread evenly over a size"),
    "every": ("", "", "true once in so many"),
    "bit": ("", "", "one bit of a number"),
    "rot": ("", "", "turn the bits of a number round"),
    "bounce": ("", "", "count up and back down"),
    "ramp": ("", "", "from one number to another over a count"),
    "min": ("", "", "the lowest"),
    "max": ("", "", "the highest"),
    "abs": ("", "", "without its sign"),
    "floor": ("", "", "the whole number below"),
    "sin": ("", "", "the sine"),
    "clamp": ("", "", "keep between two numbers"),
    "wrap": ("", "", "go round between two numbers"),
    "fold": ("", "", "turn back between two numbers"),
}
GIVEN = {
    "t": "quarter-beats so far", "beat": "beats so far", "sectionBeat": "beats into the section", "n": "notes so far",
    "x": "this cell's column", "y": "this cell's row", "tone": "the pitch of this place on the lattice",
    "met": "how many playheads are here", "was": "the section played last", "bar": "which bar this is",
    "beatsPerBar": "beats to the bar", "section": "which section this is", "track": "which track this is",
    "tempo": "beats a minute now", "visit": "times this section played before", "sectionLength": "beats in the section",
    "sectionProgress": "how far through the section, 0 to 1", "flowStep": "steps into the flow",
    "flowProgress": "how far through the flow, 0 to 1", "here": "this cell", "world": "the grid", "true": "1", "false": "0",
    "pi": "3.14159", "last": "what this cell played the time before"}
KEYS = {
    "step": "beats until the next", "hold": "beats it sounds", "hits": "how many times it strikes",
    "chance": "how often it sounds, in a hundred", "glide": "beats to slide from the note before", "late": "beats behind the beat",
    "rush": "how much faster the hits end", "bend": "semitones sharp", "accent": "how loud each hit is",
    "voices": "how many notes", "inversion": "how many go up an octave", "density": "notes a beat", "around": "the middle pitch",
    "spread": "how far either side", "beats": "how long, in beats", "grain": "keep times to a grid of", "low": "the lowest pitch",
    "high": "the highest pitch", "shape": "how the pitches lie", "from": "keep to these notes", "weights": "how likely each is",
    "root": "the note that 0 is", "period": "semitones before it repeats", "fade": "how much quieter each is", "rotate": "start so many steps in",
    "to": "a bus, or \\all", "speed": "2 is an octave up, -1 backwards", "slice": "which slice, from 0", "slices": "how many to cut it into",
    "start": "where it begins", "end": "where it ends", "reverse": "1 for backwards", "amp": "how loud", "pan": "-1 left to 1 right",
    "pitch": "semitones up", "order": "the slices to play, in turn", "direction": "which way to head", "column": "beats a column",
    "octaves": "how many octaves", "min": "the lowest", "max": "the highest", "of": "from this tempo", "bars": "how many bars",
    "or": "a phrase to learn from if there is none", "learn": "what to take from the phrase", "only": "just these tracks",
    "mute": "not these tracks", "transpose": "semitones up"}
OWN_KEYS = {("chain", "order"): "how many notes back it remembers", ("fx", "beats"): "its time, in beats", ("walk", "step"): "how far each move is",
            ("walk", "spread"): "how far a move may be", ("bracket", "start"): "when it may begin: [from, to]",
            ("bracket", "end"): "when it may end: [from, to]", ("tempo", "beats"): "beats to glide over", ("gain", "beats"): "beats to fade over",
            ("chain", "start"): "the first state"}
PHRASES = {
    "transpose": "semitones up", "shift": "steps of the scale up", "mirror": "back to front", "reverse": "back to front",
    "rotate": "start so many columns in", "stretch": "so many times as long", "expand": "every interval so many times as wide",
    "with": "add a note, or another phrase", "without": "leave out the note on a beat", "then": "one phrase after another",
    "morph": "part of the way to another phrase", "share": "one player's part of it", "at": "its k-th note", "build": "so many of its notes, in place",
    "first": "only the first so many notes", "last": "only the last so many notes", "pad": "a silence after", "phase": "slide over so many beats",
    "top": "the highest line", "bottom": "the lowest line", "cut": "slices in another order", "stutter": "one slice, again and again",
    "warp": "bend its time", "keep": "each note by chance", "shuffle": "its pitches in another order", "wander": "each pitch by chance",
    "displace": "other octaves by chance"}
CELLS = {"set": "change a setting of its note", "get": "read a setting of its note", "replace": "put another instruction there",
         "transpose": "semitones up"}
EFFECTS = {
    "bandpass": "keep one band", "carve": "make room for another track", "chorus": "thicken", "compress": "even out the loud and quiet",
    "crush": "fewer bits", "delay": "echoes", "drive": "distort", "duck": "dip when another track plays", "eq": "turn parts of the sound up or down",
    "freeze": "hold an instant", "hall": "a large room", "highpass": "take away the low end", "imprint": "play through one of your sounds",
    "lowpass": "take away the high end", "morph": "part of the way to another track", "pan": "move from side to side", "phaser": "sweeping notches",
    "ping": "echoes from side to side", "reverb": "a room", "ring": "ring modulation", "shift": "move the pitch", "smear": "blur into a cloud",
    "transfer": "shaped by another track, smoothly", "tremolo": "waver in level", "vocode": "shaped by another track", "width": "wider or narrower"}

SOUNDING = {"note", "emit", "chord", "cloud", "set", "play", "steps", "phrase", "arp"}      # these take the instrument's own controls too
LANGUAGE = ("glide", "late", "rush", "bend", "accent")
TURNING = {"turn": 0, "fork": 0, "jump": 1, "flow": 1, "branch": 1}      # what takes a direction, from which value on
FORM_ONLY = {"after", "formula", "proportion", "times", "was"}
CELL_ONLY = lang.NOTES | {"fx", "bus", "record", "replay", "voice", "from", "last", "visit", "beating", "tone", "met", "meet", "whenMet", "accent"}
SECTION_KEYS = ("bars", "only", "mute", "transpose")
WORD = re.compile(r"(?<!\w)(\\?)([A-Za-z_]\w*)?\Z")
NAMED = re.compile(r"(?<![\\\w.])([A-Za-z_]\w*)\s*:(?!:)")


@dataclass(frozen=True)
class Choice:
    name: str           # as it is listed
    text: str           # what is put in the code
    about: str = ""
    kind: str = "call"  # call, given, key, symbol or keyword: the colours of the code


@dataclass
class Scene:
    """What there is to name, where the code is being written."""
    form: bool = False
    place: str = "cell"         # setup, form, section, track or cell
    track: str = ""             # whose code it is, in a track or a cell
    sections: tuple = ()        # that the form can play
    tracks: tuple = ()
    buses: tuple = ()
    effects: dict = field(default_factory=dict)     # name -> {control: default}
    controls: dict = field(default_factory=dict)    # the instrument's
    sounds: tuple = ()          # the project's sound files
    recordings: tuple = ()      # the names record( ) keeps
    own: dict = field(default_factory=dict)         # the names this code made: name -> (its blanks or None, what it is)


def names_in(code):
    """{name: (its blanks or None, what it is)} for what some code gives a name to."""
    found = {}
    for _, _, text in lang.logical_lines(code):
        m = DEF.match(text)
        if m:
            blanks = [p.strip() for p in m.group(3).split(",") if p.strip()] if m.group(2) else None
            found[m.group(1)] = (blanks, "def " + " ".join(text[m.start(1):].split()))
            continue
        for _, cell in lang.split_cells(text):
            m = LABEL.match(cell)
            if m and m.group(1) not in lang.RESERVED:
                found[m.group(1)] = (None, "a named place")
        for m in re.finditer(r"(?:^|[|{])\s*([A-Za-z_]\w*)\s*=(?!=)", text):
            found[m.group(1)] = (None, "set in this code")
    return found


def handed(code, only=None):
    """The names of values passed on: by a form to its sections, or by voice( ) to a track."""
    clean = re.sub(r"//[^\n]*", "", code)
    parts = [clean] if only is None else [m.group(1) for m in re.finditer(rf"\b{only}\(([^()]*)\)", clean)]
    return {k for part in parts for k in NAMED.findall(part) if k not in lang.RESERVED and k not in KEYS}


def scene(project, place, effects, library, sections):
    """The Scene for one place in a song, named as in finding.py."""
    p, kind = project, place[0]
    track = next((t for t in p.tracks if kind in ("track", "cell") and t.id == place[1]), None)
    section = next((s for s in p.sections if kind in ("section", "cell") and s.id == place[-1]), None)
    every = [code for _, code in finding.places(p)]

    def symbols(call):
        return tuple(sorted({n for code in every for n in re.findall(rf"\b{call}\(\s*\\([A-Za-z_]\w*)", re.sub(r"//[^\n]*", "", code))}))
    own = {}
    if kind != "form" and p.form:
        own.update({k: (None, "passed by the form") for k in handed(p.form)})
        own.update({k: (None, "passed by the form") for call, k in (("formula", "centre"), ("proportion", "unit")) if call in p.form})
    if track:
        own.update({k: (None, "passed by a voice") for k in handed(track.code, "voice")})
    for code in (p.setup, section and section.code, track and track.code, p.form if kind == "form" else None,
                 p.cell(track, section) if kind == "cell" and track and section else None):
        own.update(names_in(code or ""))
    controls = {}
    for t in [track] if track else p.tracks if kind != "form" else ():
        inst = library.get(t.instrument)
        controls.update(inst.params if inst else {})
    word = str.isidentifier
    return Scene(kind == "form", kind, track.name if track else "", tuple(sections), tuple(t.name for t in p.tracks if word(t.name)), symbols("bus"), effects, controls,
                 tuple(sorted(n for n in p.sounds if word(n))), symbols("record"), own)


@dataclass
class Frame:
    """A bracket the cursor is inside, or the cell when there is none."""
    kind: str = ""
    name: str = ""          # what is called, for ( )
    start: int = 0          # where its insides begin
    part: int = 0           # where the value the cursor is in begins
    index: int = 0          # which value that is


def look(clean):
    """The brackets the end of some code is inside, outermost first. The first is the cell itself."""
    stack, i = [Frame()], 0
    while i < len(clean):
        c, top = clean[i], stack[-1]
        if c in lang.OPEN:
            m = re.search(r"([A-Za-z_]\w*)\Z", clean[:i]) if c == "(" else None
            stack.append(Frame(c, m.group(1) if m else "", i + 1, i + 1))
        elif c in lang.CLOSE:
            if len(stack) > 1:
                stack.pop()
        elif c == "," and top.kind:
            top.part, top.index = i + 1, top.index + 1
        elif len(stack) == 1 and clean[i:i + 2] == "||":
            i += 1
        elif len(stack) == 1 and c in "|\n":
            top.part, top.index = i + 1, 0 if c == "\n" else top.index + 1
            if c == "\n":
                top.start = i + 1
        i += 1
    return stack


def directions():
    return [(d, "a way to head" if d in lang.DIRECTIONS else "from its own heading") for d in (*lang.DIRECTIONS, *lang.RELATIVE)]


def symbols(stack, clean, s):
    """What a backslash could name here, as [(name, about)], going out through the brackets to what it is a setting of."""
    tracks, sections = [(t, "track") for t in s.tracks], [(x, "section") for x in s.sections]
    for f in reversed(stack[1:]):
        if f.kind == "{":
            break
        if f.kind != "(":
            continue
        args = clean[f.start:]
        key = NAMED.match(clean[f.part:].lstrip())
        key, i, name = key.group(1) if key else None, f.index, f.name
        before = clean[:f.start - len(name) - 1].rstrip()
        if before.endswith("."):                    # cell(1, 0).get(\degree)
            if name in ("get", "set") and i == 0:
                return [(k, KEYS.get(k, "the pitch")) for k in ("degree", "step", "hold", "hits")] + [(k, "control") for k in s.controls]
            continue
        if name == "fx":
            effect = re.match(r"\s*\\(\w+)", args)
            if key is None and i == 0:
                return [(n, EFFECTS.get(n, "effect")) for n in sorted(s.effects)]
            if key == "to":
                return [("all", "the whole song")] + [(b, "bus") for b in s.buses]
            if key == "by":
                return [(t, about) for t, about in tracks if t != s.track]      # a track cannot shape itself
            if key == "sound" and effect:
                return [(n, "sound file") for n in s.sounds]
        elif name == "bus":
            return [(b, "bus") for b in s.buses]
        elif name == "scale" and key is None and i == 0:
            return [("midi", "piano-key numbers")] + [(n, "scale") for n in SCALES] + [(n, "Carlos's equal steps") for n in CARLOS]
        elif name == "edges":
            return [("wrap", "come back in on the other side"), ("bounce", "turn back"), ("cross", "go on to the next track's board")]
        elif name in TURNING and (key == "direction" or key is None and i >= TURNING[name]):
            return directions()
        elif name == "cloud" and key == "shape":
            return [("gauss", "mostly near the middle"), ("uniform", "evenly"), ("cauchy", "near, with rare leaps")]
        elif name == "arp" and (key == "shape" or key is None and i == 1):
            return [(n, "arpeggio") for n in lang.Machine.ARPS]
        elif name == "chain" and key == "learn":
            return [(n, "learn this from the phrase") for n in lang.Machine.LEARN]
        elif name == "replay" and key == "speed":
            return [("fit", "fill its step")]
        elif name in ("replay", "record") and key is None and i == 0:
            return [(n, "recording") for n in s.recordings] + ([(n, "sound file") for n in s.sounds] if name == "replay" else [])
        elif name in ("from", "count") or key in ("only", "mute"):
            return tracks
        elif name in ("times", "after"):
            return sections
        elif s.own.get(name, (None,))[0]:           # a def's blank takes what the def does with it
            blanks, body = s.own[name]
            blank = key if key in blanks else blanks[i] if key is None and i < len(blanks) else None
            m = re.search(rf"\b(\w+)\([^()]*?(?<!\w){blank}\b", body[body.find(")"):]) if blank else None
            if m and m.group(1) != name:
                use = body[body.find(")"):][m.start():m.end() - len(blank)]
                got = symbols([Frame()] + look(use)[1:], use, s)
                if got:
                    return got
    return sections if s.form else []


def settings(f, clean, s, outer=None):
    """The settings what is called here could still be given, as [(name, about)]. `outer` is what a list is given to."""
    if f.kind == "[":                               # one note of a phrase: [3/2, 4, hold: 1]
        if f.index == 0 or not outer or outer.name not in ("phrase", "with"):
            return []
        return [(k, KEYS[k]) for k in ("hold", "hits")] + of_the_sound(s)
    name, args = f.name, clean[f.start:f.part]
    if s.form and name in s.sections:
        return [(k, KEYS[k]) for k in SECTION_KEYS]
    if name in s.own:
        return [(k, f"a blank of {name}") for k in s.own[name][0] or ()]
    if name not in CALLS:
        return []
    found = [(k, OWN_KEYS.get((name, k), KEYS.get(k, ""))) for k in CALLS[name][1].split()]
    if s.form and name == "play":
        found = [(k, KEYS[k]) for k in SECTION_KEYS]
    elif name in SOUNDING and not s.form:
        found += of_the_sound(s)
    elif name == "tempo" and s.place in ("track", "cell"):
        found = []                                  # only the song's own tempo glides
    elif name == "fx":
        effect = re.match(r"\s*\\(\w+)", args)
        own = s.effects.get(effect.group(1), {}) if effect else {}
        special = {"by": "the track it listens to", "sound": "one of the project's sounds"}
        found = [(k, special.get(k) or f"{v:.4g} unless set") for k, v in own.items()] + found
        found += [("beats", OWN_KEYS["fx", "beats"])] if "time" in own else []
    return found


def of_the_sound(s):
    return [(k, KEYS.get(k, "control") + f", {v:.4g} unless set") for k, v in s.controls.items()] + [(k, KEYS[k]) for k in LANGUAGE]


def suggest(before, s, asked=False, after=""):
    """(how many characters of the word are typed, [Choice]) for the code before the cursor. `after` is the one character
    that follows it. Unless it was asked for, nothing is offered before there is a little to go on, nor for a word that is
    already whole."""
    none = 0, []
    line = before[before.rfind("\n") + 1:]
    if "//" in line or re.match(r"\w", after):
        return none
    m = WORD.search(before)
    if not m:
        return none
    slash, word = m.group(1), m.group(2) or ""
    clean = re.sub(r"//[^\n]*", lambda c: " " * len(c.group()), before[:m.start()])
    stack = look(clean)
    f, form = stack[-1], s.form
    piece = clean[f.part:].strip()
    dotted = clean.rstrip(" ").endswith(".")
    early = not asked and not slash and not dotted and len(word) == 1 and f.kind in ("(", "[") and not piece     # one letter is enough for a setting
    if not asked and not early and not (slash and (word or f.kind) or dotted or len(word) >= 2):
        return none
    top = not f.kind
    row = clean[f.start:] if top else clean[stack[0].start:]
    if top and (HEAD.match(row + "0 0") or re.match(r"\s*head\b", row) or re.match(r"\s*def\b", row) and not DEF.match(row)):
        return none
    if f.kind == "(" and re.search(r"\bdef\s+\w+\($", clean[:f.start]):
        return none                                 # the blanks of a def are named here, not used
    if top and DEF.match(row):
        piece = row[DEF.match(row).end():].strip()
        opening = False
    else:
        if top or f.kind == "{":
            piece = re.sub(r"^[A-Za-z_]\w*\s*:(?!:)", "", piece).strip() if top else piece
        opening = (top or f.kind == "{") and not piece

    def calls(name):
        return Choice(name, name if after == "(" else name + "(", CALLS[name][2])
    found = []
    if slash:
        found = [Choice("\\" + n, "\\" + n, about, "symbol") for n, about in symbols(stack, clean, s)]
    elif dotted:
        body = clean.rstrip(" ")[:-1]
        if not re.search(r"[A-Za-z_)\]]\w*\Z", body):
            return none                             # the point of a number, or an empty cell
        what = re.search(r"([A-Za-z_]\w*)\Z", body)
        what = what.group(1) if what else called(body)
        if what in ("here", "world"):
            name, about = ("offset", "a cell so many columns and rows away") if what == "here" else ("cell", "a cell by its column and row")
            some = {name: about}
        elif what in ("cell", "offset") or s.own.get(what, ("", ""))[1] == "a named place":
            some = CELLS
        else:
            some = PHRASES
        found = [Choice(n, n if after == "(" else n + "(", some[n]) for n in sorted(some)]
    elif re.search(r"[\w)\]]\Z", piece):
        return none                                 # after a value comes a sign, not another name
    else:
        away = CELL_ONLY if form else FORM_ONLY
        if s.place not in ("track", "setup"):
            away = away | {"voice", "bus"}
        if f.kind in ("(", "[") and not piece:
            given = set(NAMED.findall(inside(clean[f.start:])))
            seen = set()
            for k, about in settings(f, clean, s, stack[-2] if len(stack) > 1 else None):
                if k not in given and k not in seen:
                    seen.add(k)
                    found.append(Choice(k + ":", k if after == ":" else k + ": ", about, "key"))
        if form and opening:
            found += [Choice(n, n, "section", "given") for n in s.sections]
        made = dict(s.own)
        d = DEF.match(clean[stack[0].start:])
        if d and d.group(2):
            made.update({k.strip(): (None, f"a blank of {d.group(1)}") for k in d.group(3).split(",") if k.strip()})
        found += [Choice(n, n + "(" if blanks and after != "(" else n, about, "call" if blanks else "given")
                  for n, (blanks, about) in sorted(made.items())]
        if opening:
            names = lang.INSTRUCTIONS | {"cell"}
            found += [calls(n) for n in sorted(names - away)] + [Choice("here", "here", GIVEN["here"], "given")]
            if top and not row.strip():
                found += [Choice("def", "def ", "give something a name", "keyword"), Choice("head", "head ", "where a playhead starts", "keyword")]
        else:
            names = [n for n in CALLS if n not in lang.INSTRUCTIONS and n not in away]
            found += sorted([calls(n) for n in names] + [Choice(n, n, about, "given") for n, about in GIVEN.items() if n not in away],
                            key=lambda c: c.name.lower())
    if early:
        found = [c for c in found if c.kind == "key"]
    typed = slash + word
    whole = {c.text for c in found}                 # note is not whole, since it still needs its bracket
    if not asked and word and typed in whole:       # it may be all that is meant, but a setting could still be on its way
        found = [c for c in found if c.kind == "key"]
    fits, seen = [], set()
    for c in found:
        if c.name.lower().startswith(typed.lower()) and c.name not in seen:
            seen.add(c.name)
            fits.append(c)
    return len(typed), fits


def called(body):
    """What is called by the brackets that some code ends with: cell, for `cell(1, 0)`."""
    depth = 0
    for i in range(len(body) - 1, -1, -1):
        depth += (body[i] in lang.CLOSE) - (body[i] in lang.OPEN)
        if depth == 0:
            m = re.search(r"([A-Za-z_]\w*)\Z", body[:i])
            return m.group(1) if m else ""
    return ""


def inside(args):
    """The values given to a call, without what is in further brackets."""
    out, depth = [], 0
    for c in args:
        if c in lang.OPEN:
            depth += 1
        out.append(c if depth == 0 else " ")
        if c in lang.CLOSE:
            depth -= 1
    return "".join(out)
