"""Finding words in a song's code, and putting others in their place.

A song's code is in many places: the setup, the form, each section's and track's own, and every cell. Each place is known by
what the window calls it when it is selected: ("setup",), ("form",), ("section", id), ("track", id) or ("cell", track, section)."""

import re
from dataclasses import dataclass


def places(project):
    """[(place, its code)] for everywhere there is any, in the order it is on screen: what is over the grid, and then each
    track's own code and its cells."""
    p = project
    found = [(("setup",), p.setup), (("form",), p.form)]
    found += [(("section", s.id), s.code) for s in p.sections]
    for t in p.tracks:
        found.append((("track", t.id), t.code))
        found += [(("cell", t.id, s.id), p.cell(t, s)) for s in p.sections]
    return [(place, code) for place, code in found if code]


def put(project, place, code):
    """Give a place other code."""
    kind = place[0]
    if kind in ("setup", "form"):
        setattr(project, kind, code)
    elif kind == "cell":
        track, section = (next(x for x in some if x.id == i) for some, i in zip((project.tracks, project.sections), place[1:]))
        project.set_cell(track, section, code)
    else:
        next(x for x in (project.tracks if kind == "track" else project.sections) if x.id == place[1]).code = code


@dataclass(frozen=True)
class Query:
    """What is looked for."""
    text: str
    case: bool = False      # whether capitals have to be the same
    words: bool = False     # whether it has to be whole words: amp, and not ampl

    @property
    def pattern(self):
        said = re.escape(self.text)
        if self.words:          # \kick is the word kick with a mark before it, so only an end that is a letter has to stop there
            said = (r"(?<!\w)" if re.match(r"\w", self.text) else "") + said + (r"(?!\w)" if re.search(r"\w\Z", self.text) else "")
        return re.compile(said, 0 if self.case else re.IGNORECASE)

    def spans(self, code):
        """[(start, end)] of each in some code. They never overlap."""
        return [m.span() for m in self.pattern.finditer(code)] if self.text else []

    def everywhere(self, project, only=None):
        """[(place, start, end)] for each in the song, or in one place of it, in order."""
        return [(place, a, b) for place, code in places(project) if only is None or place == only for a, b in self.spans(code)]

    def replace(self, project, new, only=None):
        """Put `new`, just as it is written, in place of every one. Returns (how many, in how many places)."""
        many, changed = 0, 0
        for place, code in places(project):
            if self.text and (only is None or place == only):
                code, n = self.pattern.subn(lambda _: new, code)
                if n:
                    put(project, place, code)
                    many, changed = many + n, changed + 1
        return many, changed


def wide(code, at):
    """A place in some code as Qt counts it, where a character outside the usual ones, such as an emoji, is two."""
    return at + sum(ord(c) > 0xFFFF for c in code[:at])
