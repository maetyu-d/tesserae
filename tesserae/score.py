"""Turn the project into timed notes: the form says which sections play when, the cells say what."""

import bisect
import contextlib
import dataclasses
import math
import re
from dataclasses import dataclass
from fractions import Fraction

from . import frozen, instruments, lang

FORM_BARS = 256        # a form that never stops is played this far


NONE = []               # a song without a replay in it


@dataclass(frozen=True)
class Part:
    """One playing of a section."""
    start: Fraction
    beats: Fraction
    section: object
    visit: int = 0             # how many times it has played before
    only: tuple = None         # track names, or None for all
    mute: tuple = None
    transpose: int = 0
    given: tuple = ()          # (name, value) pairs the form passed, for the section's cells to read

    @property
    def key(self):
        return tuple((name, lang.frozen(v)) for name, v in self.given)

    @property
    def end(self):
        return self.start + self.beats

    def plays(self, track):
        """Whether a track, or a voice of one, sounds. A voice goes by its own name or its track's."""
        if self.only is None and not self.mute:
            return True
        names = {track.name} | ({track.parent.name} if isinstance(track, Voice) else set())
        return (self.only is None or bool(names & set(self.only))) and not (self.mute and names & set(self.mute))


@dataclass(frozen=True, eq=False)
class Voice:
    """A track played again with other values: the same code, cells, sound and channel."""
    id: str
    name: str
    parent: object

    instrument = property(lambda self: self.parent.instrument)
    code = property(lambda self: self.parent.code)


class TempoMap:
    """Beats to seconds and back, through steps and glides of tempo."""

    def __init__(self, tempo, changes=()):
        """changes: (beat, bpm, beats to get there), in order of beat."""
        segments, at, bpm = [], 0.0, float(tempo)          # (start beat, end beat, bpm at start, bpm at end)
        target, until = bpm, 0.0                           # the glide in progress, if any

        def value(beat):
            return target if beat >= until else bpm + (target - bpm) * (beat - at) / (until - at)
        for beat, to, glide in changes:
            beat, glide = max(float(beat), at), float(glide)
            now = value(beat)
            if beat > at:
                if until > at:
                    segments.append((at, min(beat, until), bpm, value(min(beat, until))))
                if beat > max(until, at):
                    segments.append((max(until, at), beat, target, target))
            at, bpm, target, until = beat, (now if glide else float(to)), float(to), beat + glide
        if until > at:
            segments.append((at, until, bpm, target))
        segments.append((max(at, until), math.inf, target, target))
        self.segments = segments
        self.starts = [seg[0] for seg in segments]
        self.times, t = [], 0.0
        for seg in segments:
            self.times.append(t)
            t += self.span(seg, seg[1]) if seg[1] != math.inf else 0.0

    @staticmethod
    def span(seg, beat):
        """Seconds from the start of a segment to a beat inside it."""
        b0, b1, a, c = seg
        if a == c:
            return (beat - b0) * 60.0 / a
        here = a + (c - a) * (beat - b0) / (b1 - b0)
        return 60.0 * (b1 - b0) / (c - a) * math.log(here / a)

    def seconds(self, beat):
        beat = max(0.0, float(beat))
        i = bisect.bisect_right(self.starts, beat) - 1
        return self.times[i] + self.span(self.segments[i], beat)

    def beat(self, seconds):
        seconds = max(0.0, seconds)
        i = bisect.bisect_right(self.times, seconds) - 1
        b0, b1, a, c = self.segments[i]
        t = seconds - self.times[i]
        if a == c:
            return b0 + t * a / 60.0
        here = a * math.exp(t * (c - a) / (60.0 * (b1 - b0)))
        return b0 + (here - a) * (b1 - b0) / (c - a)

    def bpm(self, beat):
        beat = max(0.0, float(beat))
        b0, b1, a, c = self.segments[bisect.bisect_right(self.starts, beat) - 1]
        return a if a == c else a + (c - a) * (beat - b0) / (b1 - b0)


class Score:
    def __init__(self, project, library, effects=None):
        self.project, self.library = project, library
        self.files = None          # where the sound files of cells rendered to audio are found: a frozen.Store
        self.matched = {}          # (track id, section id) -> (what it was worked out from, whether its audio is its code's)
        self.gone = {}             # effects that were in use here and have been taken out, until they are closed
        self.effects = {}
        self.set_effects(instruments.effects() if effects is None else effects)
        self.routed = {}           # track id -> (key, the bus its code sends it to)
        self.plan = None           # (stamp, the effects in use over the song)
        self.replayed = None       # (stamp, every replay in the song)
        self.cache = {}
        self.held = None           # the stamp, the form and the tempo map, while one piece of work is under way
        self.settled = (None, None, None, {})      # what every cell came to, for as long as nothing at all is edited: see settle()
        self.reading = []        # the cells being worked out now, outermost first
        self.log = None          # the cache slots filled while one track asks where another's playheads are
        self.form = None           # (key, parts, result)
        self.tempo = None          # (key, TempoMap)
        self.asked = {}            # section id -> (key, the tempo its code asks for)
        self.made = {}             # track id -> (key, its voices)

    def set_effects(self, effects):
        self.gone.update(self.effects)
        self.effects = effects
        self.fx_params = {n: instruments.effect_params(e) for n, e in effects.items()}

    def set_library(self, effects):
        """The instruments or effects to hand have changed: nothing worked out from the old ones is kept."""
        self.set_effects(effects)
        self.cache.clear()
        self.routed.clear()
        self.matched.clear()
        self.made.clear()
        self.asked.clear()
        self.plan = self.form = self.tempo = None
        self.settled = (None, None, None, {})

    # -- the form ------------------------------------------------------------------
    def section_names(self):
        """The sections the form can name: those whose names work as words in code."""
        names = {}
        for s in self.project.sections:
            if s.name.isidentifier() and s.name not in lang.RESERVED and not lang.note_name(s.name):
                names.setdefault(s.name, s)
        return names

    def run_form(self):
        held = self.held
        if held is None:
            return self.find_form()
        if held[1] is None or held[1] is not self.form:
            held[1] = self.find_form()
        return held[1]

    def find_form(self):
        p = self.project
        # The parts hold the sections themselves, so they are made again when undo has put new ones in their place.
        key = (p.form, p.setup, p.beats_per_bar, p.seed, p.tempo, tuple((s.id, s.name, s.bars, s.beats, id(s)) for s in p.sections))
        if self.form and self.form[0] == key and (self.form[3] is None or self.form[3] == self.stamp()):
            return self.form
        parts, res, beat = [], lang.Result(), Fraction(0)
        if p.form.strip():
            names = self.section_names()

            def played(plays, want=None):
                """The plays as parts, in order of time; with `want`, also the part made from that one."""
                found, seen, wanted = [], {}, None
                for i, (start, name, length, only, mute, semitones, passed) in sorted(enumerate(plays), key=lambda x: x[1][0]):
                    if length > 0:
                        found.append(Part(start, length, names[name], seen.get(name, 0), only, mute, semitones,
                                          tuple(sorted(passed.items()))))
                        seen[name] = seen.get(name, 0) + 1
                        if i == want:
                            wanted = found[-1]
                return found if want is None else (found, wanted)

            def read(kind, name, extra):
                """count( ) in the form: the notes in the section a playhead has just played."""
                index, out = extra
                # The song as far as the form has got stands in for the whole, so cells can be worked out.
                so_far, part = played(out.plays, index)
                self.form, self.tempo = (key, so_far, out, None), None
                if part is None:
                    return 0
                who = [t for t in self.players() if (part.plays(t) if name is None else t.name == name)]
                if name is not None and not who:
                    raise lang.Problem(f"there is no track called {name}")
                return sum(len(self.result(t, part.section, part).events) for t in who)

            ctx = lang.Context(length=FORM_BARS * p.beats_per_bar, beats_per_bar=p.beats_per_bar, tempo=p.tempo,
                               seed=p.seed, key="form", sections={n: p.section_beats(s) for n, s in names.items()}, read=read,
                               metres={n: s.beats for n, s in names.items() if s.beats})
            before = self.form
            try:
                res = lang.run([("setup", p.setup), ("form", p.form)], ctx)
                if res.error and res.error.source != "form":
                    res = lang.run([("setup", ""), ("form", p.form)], ctx)      # setup's mistakes are shown on the cells
            finally:
                self.form, self.tempo = before, None
            parts = played(res.plays)
        if not parts or res.error:      # no form, or a broken one: left to right
            parts = []
            for s in p.sections:
                parts.append(Part(beat, Fraction(p.section_beats(s)), s))
                beat += p.section_beats(s)
        # A form that counts notes depends on every cell, not only on its own code.
        self.form = (key, parts, res, None)
        if res.reads:
            self.form = (key, parts, res, self.stamp())
        return self.form

    # -- voices --------------------------------------------------------------------
    def voices(self, track):
        """The voices a track's voice( ) lines make, in order."""
        p = self.project
        if "voice" not in track.code:
            return []
        taken = frozenset(t.name for t in p.tracks if t is not track)
        key = (p.setup, track.code, track.name, taken, p.seed, p.beats_per_bar, p.tempo)
        hit = self.made.get(track.id)
        if not hit or hit[0] != key:
            ctx = lang.Context(length=1, beats_per_bar=p.beats_per_bar, tempo=p.tempo, seed=p.seed, track_name=track.name, taken=taken)
            res = lang.run([("setup", p.setup), ("track " + track.name, track.code), ("cell", "")], ctx, header_only=True)
            found = [] if res.error else [Voice(f"{track.id}:{name}", name, track) for name, _ in res.voices]
            hit = self.made[track.id] = (key, found)
        return hit[1]

    def bus_of(self, track):
        """The bus a track's code sends it to with bus( ), or "" for straight to the song."""
        p = self.project
        if "bus" not in track.code and "bus" not in p.setup:
            return ""
        key = (p.setup, track.code, track.name)
        hit = self.routed.get(track.id)
        if not hit or hit[0] != key:
            ctx = lang.Context(length=1, beats_per_bar=p.beats_per_bar, tempo=p.tempo, seed=p.seed, track_name=track.name,
                               effects=self.fx_params)
            res = lang.run([("setup", p.setup), ("track " + track.name, track.code), ("cell", "")], ctx, header_only=True)
            hit = self.routed[track.id] = (key, "" if res.error else res.bus)
        return hit[1]

    def effect_uses(self):
        """Every effect over the song, as (scope, name, [(start, end, {control: value or shape}), ...]) with the
        stretches in order and touching. scope is ("track", id), ("bus", name) or ("all",). An effect lasts while
        the code that asks for it plays; where two parts in a row ask for the same one, it carries on."""
        with self.steady():
            stamp = self.stamp()
            if self.plan and self.plan[0] == stamp:
                return self.plan[1]
            asked, order = {}, {}
            for part in self.parts:
                at, close = float(part.start), float(part.end)
                for who in self.players():
                    if not part.plays(who):
                        continue
                    track = getattr(who, "parent", who)
                    wanted = self.result(who, part.section, part).effects
                    for i, (beat, to, name, values) in enumerate(wanted):
                        scope = ("track", track.id) if to is None else ("all",) if to == "all" else ("bus", to)
                        later = next((b for b, t, n, _ in wanted[i + 1:] if t == to and n == name), None)
                        start, end = at + beat, min(close, at + later) if later is not None else close
                        if end > start:
                            order.setdefault((scope, name), len(order))
                            asked.setdefault((scope, name), []).append((start, end, dict(values)))
            uses = []
            for key in sorted(asked, key=order.get):
                runs = []
                for start, end, values in sorted(asked[key], key=lambda x: (x[0], x[1])):
                    if runs and start < runs[-1][-1][1] - 1e-9:
                        continue            # asked for twice over the same stretch, by several tracks: once is enough
                    if runs and abs(start - runs[-1][-1][1]) < 1e-9 and values.get("sound") == runs[-1][-1][2].get("sound"):
                        runs[-1].append((start, end, values))
                    else:                   # another recording to play through: the effect starts again, as it was set
                        if runs and abs(start - runs[-1][-1][1]) < 1e-9:
                            values = {**runs[-1][-1][2], **values}
                        runs.append([(start, end, values)])
                uses += [(key[0], key[1], run) for run in runs]
            self.plan = (stamp, uses)
            return uses

    def imprinted(self):
        """The names of the project's sounds that effects play others through."""
        return {values["sound"] for _, _, run in self.effect_uses() for _, _, values in run if isinstance(values.get("sound"), str)}

    def shaped_by(self):
        """{track id: the ids of the tracks its effects listen to with by:}, over the whole song. A bus's effects go
        under ("bus", name), and the song's under ("all",)."""
        ids, found = {t.name: t.id for t in self.project.tracks}, {}
        for scope, _, run in self.effect_uses():
            for _, _, values in run:
                if values.get("by") in ids:
                    found.setdefault(scope[1] if scope[0] == "track" else scope, set()).add(ids[values["by"]])
        return found

    def listening(self):
        """The order in which to work out the tracks' effects, as their ids, so that one another listens to comes before
        it; [] if none does. One order serves the whole song: of two that listen to each other in different sections, the
        one worked out first hears the other as it is before its effects."""
        by = self.shaped_by()
        if not by:
            return []
        order, seen = [], set()

        def visit(ident):
            if ident not in seen:
                seen.add(ident)
                for other in sorted(by.get(ident, ())):
                    visit(other)
                order.append(ident)
        for t in self.project.tracks:
            visit(t.id)
        return order

    def needed_for(self, track):
        """The ids of the other tracks without which one cannot be heard as it is in the song: those that shape it, or
        its bus, or the song, and those that shape them."""
        by, found = self.shaped_by(), set()
        waiting = [track.id, ("bus", self.bus_of(track)), ("all",)]
        while waiting:
            for other in by.get(waiting.pop(), ()):
                if other not in found and other != track.id:
                    found.add(other)
                    waiting.append(other)
        return found

    def effects_in(self, section):
        """The effects running in a section's first playing, for drawing: (its length in beats, [(scope, name,
        [(start, end, {control: value or shape}), ...])]) with beats counted from where it starts."""
        with self.steady():
            part = self.first(section)
            length = float(part.beats if part else self.project.section_beats(section))
            asked = {}
            for who in self.players():
                if part and not part.plays(who):
                    continue
                track = getattr(who, "parent", who)
                wanted = self.result(who, section, part).effects
                for i, (beat, to, name, values) in enumerate(wanted):
                    scope = ("track", track.id) if to is None else ("all",) if to == "all" else ("bus", to)
                    later = next((b for b, t, n, _ in wanted[i + 1:] if t == to and n == name), None)
                    start, end = float(beat), min(length, float(later)) if later is not None else length
                    if end > start:
                        asked.setdefault((scope, name), []).append((start, end, dict(values)))
            uses = []
            for (scope, name), found in asked.items():
                run = []
                for start, end, values in sorted(found, key=lambda x: (x[0], x[1])):
                    if not run or start >= run[-1][1] - 1e-9:        # asked for by several tracks at once: once is enough
                        run.append((start, end, values))
                uses.append((scope, name, run))
            return length, uses

    def voiced(self, track, section, part=None):
        """What a track's voices add to a cell: (their notes, the first mistake among them, their names)."""
        events, error, names = [], None, []
        for v in self.voices(track):
            r = self.result(v, section, part)
            events += r.events
            error = error or r.error
            names.append(v.name)
        return events, error, names

    def players(self):
        """Every track, each followed by its voices."""
        return [who for t in self.project.tracks for who in (t, *self.voices(t))]

    @property
    def parts(self):
        return self.run_form()[1]

    @property
    def form_result(self):
        return self.run_form()[2]

    @property
    def length(self):
        return float(max((part.end for part in self.parts), default=0))

    def where(self, beat):
        """(bars gone by, beats into the bar) at a moment of the song, counting each part in its section's own metre."""
        bars = 0.0
        for part in self.parts:
            metre = self.project.bar_beats(part.section)
            if beat < part.end:
                inside = max(float(beat - part.start), 0.0)
                return bars + int(inside // metre), inside % metre
            bars += float(part.beats) / metre
        return bars, 0.0

    def bars(self):
        """The song's bars in order: (first beat, last, the part it is in, which bar of the part, its number in the song as
        `where` counts). Where parts overlap, the bars are those of the one that `where` goes by."""
        form, p = self.run_form(), self.project
        key = (p.beats_per_bar, tuple(s.beats for s in p.sections))
        kept = getattr(self, "barred", None)
        if kept and kept[0] is form and kept[1] == key:
            return kept[2]
        found, reached, before = [], 0, 0.0
        for part in form[1]:
            metre = self.project.bar_beats(part.section)
            count = -int(-float(part.beats) // metre)
            for i in range(count):
                a, z = max(float(part.start) + i * metre, reached), min(float(part.start) + (i + 1) * metre, float(part.end))
                if z - a > 1e-9:
                    found.append((a, z, part, i, int(before + i) + 1))
            reached, before = max(reached, float(part.end)), before + float(part.beats) / metre
        self.barred = (form, key, found)
        return found

    def first(self, section):
        return next((part for part in self.parts if part.section is section), None)

    def parts_at(self, beat):
        return [part for part in self.parts if part.start <= beat < part.end]

    # -- tempo ---------------------------------------------------------------------
    def section_tempo(self, section):
        """(bpm, beats to get there) if the section's code sets the song's tempo."""
        p = self.project
        if "tempo" not in section.code:
            return None
        key = (p.setup, section.code, p.bar_beats(section), p.seed, p.tempo, section.name)
        hit = self.asked.get(section.id)
        if not hit or hit[0] != key:
            ctx = lang.Context(length=p.section_beats(section), beats_per_bar=p.bar_beats(section), tempo=p.tempo, seed=p.seed,
                               section_name=section.name, key=f"tempo/{section.id}")
            res = lang.run([("setup", p.setup), ("section " + section.name, section.code), ("cell", "")], ctx)
            hit = self.asked[section.id] = (key, res.section_tempo)
        return hit[1]

    @property
    def tempo_map(self):
        p, held, form = self.project, self.held, self.run_form()
        if held is not None and self.tempo and held[2] is self.tempo and held[3] is form:
            return self.tempo[1]
        key = (form[0], tuple(s.code for s in p.sections))
        if not self.tempo or self.tempo[0] != key:
            _, parts, res, _ = self.run_form()
            changes = [] if res.error else [(float(at), bpm, float(glide)) for at, bpm, glide in res.tempos]
            for part in parts:
                asked = self.section_tempo(part.section)
                if asked:
                    changes.append((float(part.start), asked[0], float(asked[1])))
            changes.sort(key=lambda c: c[0])
            self.tempo = (key, TempoMap(p.tempo, changes))
        if held is not None:
            held[2:] = self.tempo, form
        return self.tempo[1]

    # -- the cells -----------------------------------------------------------------
    def sources(self, track, section):
        return [("setup", self.project.setup), ("section " + section.name, section.code),
                ("track " + track.name, track.code), ("cell", self.project.cell(track, section))]

    def result(self, track, section, part=None):
        """The evaluated cell: notes, or the error that stopped it. A part gives its own length and visit."""
        if self.held is None:
            with self.steady():
                return self.result(track, section, part)
        if self.reading or self.log is not None:        # asked for by another cell that is being worked out
            return self.find_result(track, section, part)
        known, slot = self.settle(), (track.id, section.id, id(part))
        got = known.get(slot)
        if got is None or got[0] is not part:
            res = self.find_result(track, section, part)
            known = self.settle()                       # a form that reads cells may have been gone through meanwhile
            got = known[slot] = (part, res)
        return got[1]

    def settle(self):
        """{(track, section, part): (the part, what the cell came to)}, emptied when anything a cell could depend on changes.
        While a song plays the same cells are asked for a hundred times a second, and this is all that it then takes."""
        stamp, form, sounds = self.stamp(), self.run_form(), self.project.sounds.keys()
        was = self.settled
        if was[0] != stamp or was[1] is not form or was[2] != sounds:
            self.settled = (stamp, form, set(sounds), {})
        return self.settled[3]

    def find_result(self, track, section, part):
        res = self.work_out(track, section, part)
        if not self.reading and any(to is None and "by" in dict(values) for _, to, _, values in res.effects):
            return self.unless_circular(res, getattr(track, "parent", track), section, part)
        return res

    def unless_circular(self, res, track, section, part):
        """A cell's result, or where its track and another shape each other in this section, one without those effects
        that says so: neither could be worked out first."""
        def listens_to(t):
            found = [dict(values)["by"] for who in (t, *self.voices(t)) for _, to, _, values in self.work_out(who, section, part).effects
                     if to is None and "by" in dict(values)]
            return [other for other in self.project.tracks if other.name in found]
        for first in listens_to(track):
            seen, waiting = {first.id}, [first]
            while waiting:
                for other in listens_to(waiting.pop()):
                    if other is track:
                        place = next(((where, i) for where, text in reversed(self.sources(track, section))
                                      for i, line in enumerate(text.splitlines(), 1) if re.search(r"\bby\s*:", line)), ("cell", None))
                        return dataclasses.replace(
                            res, effects=[e for e in res.effects if e[1] is not None or "by" not in dict(e[3])],
                            error=res.error or lang.CellError(f"by: {track.name} and {first.name} shape each other, so neither can be "
                                                              "worked out first; take by: out of one of them", *place))
                    if other.id not in seen:
                        seen.add(other.id)
                        waiting.append(other)
        return res

    def work_out(self, voice, section, part):
        p = self.project
        track = voice.parent if isinstance(voice, Voice) else voice     # a voice is its track with other values
        code = p.cell(track, section)
        if not code.strip() and not lang.has_rule(track.code) and not any(
                "fx" in text for text in (p.setup, section.code, track.code)):
            return lang.Result()        # nothing to play, and no effect to keep going while it is silent
        inst = self.library.get(track.instrument)
        length = part.beats if part else p.section_beats(section)
        visit = part.visit if part else 0
        first = part or self.first(section)
        given = first.given if first else ()        # with no part named, the section's first playing
        tempo = self.tempo_map.bpm(first.start) if first else p.tempo      # the song's tempo as the cell starts
        ti, si = p.tracks.index(track), p.sections.index(section)
        # A playhead that crosses onto other tracks' boards depends on what is written there.
        boards = (tuple((t.name, tuple(self.sources(t, section))) for t in p.tracks)
                  if any("\\cross" in text for _, text in self.sources(track, section)) else None)
        shapers = None          # the tracks an effect can listen to, where one is asked to
        if any("by" in text and "fx" in text for _, text in self.sources(track, section)):
            sounds = {t.name: self.library.get(t.instrument) for t in p.tracks}
            shapers = {name: f"{name}'s sound, {i.name}, has no out, so it can neither shape another track nor be shaped" if i and not i.routed else ""
                       for name, i in sounds.items()}
        key = (p.setup, section.code, track.code, code, p.bar_beats(section),
               tempo, p.seed, ti, si, track.name, section.name, track.instrument, boards, p.take(track, section),
               frozenset(p.sounds), tuple(shapers.items()) if shapers else None)
        slot = self.slot(voice, section, part)
        hit = self.cache.get(slot)
        if hit and hit[0] == key and (hit[2] is None or hit[2] == self.stamp()):
            return hit[1]
        if len(self.cache) > 6000:
            self.cache.clear()
        me = (voice.id, section.id, visit)
        others = frozenset(t.name for t in p.tracks if t is not track)
        if inst is None:
            res = lang.Result(error=lang.CellError(f"instrument '{track.instrument}' is not in the library", "track " + track.name))
        else:
            ctx = lang.Context(length=length, beats_per_bar=p.bar_beats(section), tempo=tempo,
                               section=si, section_name=section.name, track=ti, track_name=track.name, visit=visit,
                               seed=p.seed, key=f"{track.id}/{section.id}" + (f"/take {p.take(track, section)}" if p.take(track, section) else ""), pitched=inst.pitched, gated=inst.gated, params=inst.params,
                               effects=self.fx_params, given=dict(given), read=self.reader(voice, section, part), taken=others, shapers=shapers,
                               voice=voice.name if voice is not track else None, boards=boards, at=ti,
                               sounds=frozenset(p.sounds))
            self.reading.append(me)
            try:
                res = lang.run(self.sources(track, section), ctx)
            finally:
                self.reading.pop()
        if res.error and hit and (hit[1].events or hit[1].gains):
            # Keep playing the last version that worked while this one is being fixed.
            res.events, res.gains, res.effects, res.stale = hit[1].events, hit[1].gains, hit[1].effects, True
        # A cell that reads others depends on the whole project, not only on its own code.
        self.cache[slot] = (key, res, self.stamp() if res.reads or res.hosts else None)
        if self.log is not None:
            self.log.append(slot)
        return res

    def known(self, track, section, part):
        hit = self.cache.get(self.slot(track, section, part))
        return bool(hit) and (hit[2] is None or hit[2] == self.stamp())

    def slot(self, track, section, part):
        first = part or self.first(section)
        tempo = self.tempo_map.bpm(first.start) if first else self.project.tempo
        return (track.id, section.id, part.beats if part else self.project.section_beats(section),
                part.visit if part else 0, tempo, first.key if first else ())

    def stamp(self):
        """A number that changes whenever anything a cell could read does."""
        if self.held is None:
            return self.fresh_stamp()
        if self.held[0] is None:
            self.held[0] = self.fresh_stamp()
        return self.held[0]

    @contextlib.contextmanager
    def steady(self):
        """Work the stamp, the form and the tempo out once for everything done inside: nothing is edited meanwhile."""
        if self.held is not None:
            yield
            return
        self.held = [None, None, None, None]
        try:
            yield
        finally:
            self.held = None

    def fresh_stamp(self):
        p = self.project
        return hash((p.form, p.setup, p.tempo, p.seed, p.beats_per_bar, tuple(sorted(p.cells.items())), tuple(sorted(p.takes.items())),
                     tuple((t.id, t.name, t.code, t.instrument) for t in p.tracks),
                     tuple((s.id, s.name, s.code, s.bars, s.beats) for s in p.sections)))

    def reader(self, track, section, part):
        """What a cell uses to read other cells: the same section played by another track, or itself the time before."""
        def read(kind, name, extra=None):
            if kind == "meet":          # where another track's own playheads stand, for one crossing its board
                host = next((t for t in self.project.tracks if t.name == name), None)
                tracks, me = self.project.tracks, track.parent if isinstance(track, Voice) else track
                if host is None or (host.id, section.id, part.visit if part else 0) in self.reading:
                    return None         # that track is waiting on this one, so it cannot be asked
                if tracks.index(host) < tracks.index(me) and any("\\cross" in text for _, text in self.sources(host, section)):
                    return None         # two tracks that both cross: the upper goes first, so the lower cannot ask it
                outer, self.log = self.log, []
                try:
                    res = self.result(host, section, part)
                finally:
                    made, self.log = self.log, outer
                if res.error and "read each other" in res.error.message:
                    for slot in made:   # worked out too early, while this one was unfinished: forget it
                        self.cache.pop(slot, None)
                    return None
                if outer is not None:
                    outer.extend(made)
                return res
            if kind == "last":
                if part is None or part.visit == 0:
                    return None
                # Back to the nearest one already worked out, then forward, so no chain gets deep.
                earlier = sorted((q for q in self.parts if q.section is section and q.visit < part.visit), key=lambda q: -q.visit)
                todo = []
                for q in earlier:
                    todo.append(q)
                    if self.known(track, section, q):
                        break
                found = None
                for q in reversed(todo):
                    found = self.result(track, section, q)
                return found
            other = next((t for t in self.players() if t.name == name), None)
            if other is None:
                raise lang.Problem(f"there is no track called {name}")
            if other is track:
                raise lang.Problem(f"{name} reads itself; last is what it played the time before")
            if (other.id, section.id, part.visit if part else 0) in self.reading:
                # everyone in the circle, in the same words whichever was worked out first
                at = self.reading.index((other.id, section.id, part.visit if part else 0))
                names = {t.name for t in self.players() for slot in self.reading[at:] if t.id == slot[0]} | {track.name, name}
                names = sorted(names)
                raise lang.Problem(f"{', '.join(names[:-1])} and {names[-1]} read each other, so "
                                   f"{'neither' if len(names) == 2 else 'none'} can go first")
            return self.result(other, section, part)
        return read

    def header_error(self, label):
        """The first error that comes from setup, a section's or a track's code."""
        for t in self.project.tracks:
            for s in self.project.sections:
                e = self.result(t, s).error
                if e and e.source == label:
                    return e
        return None

    # -- gain ----------------------------------------------------------------------
    def trims(self, track):
        """A track's gain( ) moves over the whole song: [(start, end, from dB, to dB)], in order.

        The level at any beat follows from what plays before it, so playing from
        the middle or looping gives what playing from the top would.
        """
        moves = []
        for part in self.parts:
            if part.plays(track):
                moves += [(float(part.start) + at, to, length) for at, to, length in self.result(track, part.section, part).gains]
        moves.sort(key=lambda m: m[0])
        segments = []
        for start, to, length in moves:
            segments.append((start, start + length, self.trim_at(segments, start), to))
        return segments

    @staticmethod
    def trim_at(segments, beat):
        """Decibels at a beat. A move that starts later takes over from one still running."""
        level = 0.0
        for start, end, a, b in segments:
            if start > beat:
                break
            level = b if beat >= end else a + (b - a) * (beat - start) / (end - start)
        return level

    def trim_state(self, track, beat):
        """(dB now, dB it is heading for, beats left to get there), or None if the track has no moves."""
        segments = self.trims(track)
        if not segments:
            return None
        running = [s for s in segments if s[0] <= beat]
        if not running:
            return 0.0, 0.0, 0.0
        return self.trim_at(segments, beat), running[-1][3], max(0.0, running[-1][1] - beat)

    def gains_between(self, start, end):
        """Which tracks have a gain( ) starting in [start, end) beats."""
        found = set()
        with self.steady():
            for part in self.parts:
                if part.start < end and part.end > start:
                    for track in self.project.tracks:
                        if part.plays(track) and any(start <= float(part.start) + g[0] < end
                                                     for g in self.result(track, part.section, part).gains):
                            found.add(track.id)
        return found

    # -- notes ---------------------------------------------------------------------
    def between(self, start, end):
        """Notes starting in [start, end) beats: (beat, track, event), in order."""
        return [note[:3] for note in self.placed(start, end)]

    def placed(self, start, end):
        """The same with where the playing each is in starts: (beat, track, event, beat its section started on)."""
        found = []
        with self.steady():
            self.gather(found, start, end)
        found.sort(key=lambda x: x[0])
        return found

    def replays(self):
        """Every replay( ) in the song, as `placed` gives them. It is the same list until something is edited."""
        p = self.project
        if not any("replay" in code for code in (p.setup, *p.cells.values(), *(x.code for x in (*p.tracks, *p.sections)))):
            return NONE
        with self.steady():
            stamp = (self.stamp(), tuple(p.audio))
            if not self.replayed or self.replayed[0] != stamp:
                self.replayed = (stamp, [x for x in self.placed(0, self.length) if x[2].sample and x[2].sample[0] == "replay"])
            return self.replayed[1]

    def sounding(self, track, part):
        """What a cell sounds in one playing, its voices with it, moved as the form asks: events, with beats from its start."""
        found = []
        for who in (track, *self.voices(track)):
            if part.plays(who):
                found += [self.moved(e, part) for e in self.result(who, part.section, part).events]
        return found

    @staticmethod
    def moved(e, part):
        if part.transpose and e.pitch is not None:
            return dataclasses.replace(e, pitch=max(0, min(127, e.pitch + part.transpose)), glide=e.glide and (
                max(0, min(127, e.glide[0] + part.transpose)), e.glide[1]))
        return e

    # -- cells rendered to audio ---------------------------------------------------
    def take_of(self, track, part):
        """The sound file that plays in place of a cell's notes in one playing: (path, seconds, whether
        its track's effects are in it already), or None for its code.
        A file that cannot be found, or a playing the form had not got when it was rendered, is played from code."""
        entry = self.project.audio.get((track.id, part.section.id))
        if not entry or not self.files or part.visit >= len(entry["plays"]) or entry["plays"][part.visit] is None:
            return None
        if not any(part.plays(who) for who in (track, *self.voices(track))):
            return None
        take = entry["takes"][entry["plays"][part.visit]]
        path = self.files.find(take["file"])
        if path is None:
            return None
        # A section made shorter since is let ring for as long as it did past its end, and no longer.
        whole, m = float(take["seconds"]), self.tempo_map
        if float(part.beats) < entry["beats"]:
            whole = min(whole, m.seconds(part.end) - m.seconds(part.start) + 1.0)
        return path, whole, bool(entry.get("wet"))

    def takes_between(self, start, end):
        """The rendered cells sounding in a section that covers any of [start, end) beats: [(part, track, path, seconds, wet)]."""
        found = []
        if self.project.audio:
            for part in self.parts:
                if part.start < end and part.end > start:
                    for track in self.project.tracks:
                        got = self.take_of(track, part)
                        if got:
                            found.append((part, track, *got))
        return found

    def takes_in_use(self):
        return {path for _, _, path, _, _ in self.takes_between(0, self.length)}

    def sounds(self):
        """The project's named sounds that can be found: {name: (path, seconds)}."""
        found = {name: (self.files.find(kept["file"]), float(kept["seconds"])) for name, kept in self.project.sounds.items()} \
            if self.files else {}
        return {name: got for name, got in found.items() if got[0]}

    def files_in_use(self):
        return self.takes_in_use() | {path for path, _ in self.sounds().values()}

    def track_effects(self, track, part):
        """The effects a cell asks of its own track in one playing: [(name, [(start, end, settings), ...])], in the order
        they are asked for, with beats from its start and the stretches of each run touching."""
        asked, length = {}, float(part.beats)
        for who in (track, *self.voices(track)):
            if not part.plays(who):
                continue
            wanted = [x for x in self.result(who, part.section, part).effects if x[1] is None]
            for i, (beat, _, name, values) in enumerate(wanted):
                later = next((b for b, _, n, _ in wanted[i + 1:] if n == name), None)
                start, end = float(beat), min(length, float(later)) if later is not None else length
                if end > start and name in self.effects:
                    asked.setdefault(name, []).append((start, end, dict(values)))
        runs = []
        for name, found in asked.items():
            mine = []
            for start, end, values in sorted(found, key=lambda x: (x[0], x[1])):
                if mine and start < mine[-1][-1][1] - 1e-9:
                    continue
                if mine and abs(start - mine[-1][-1][1]) < 1e-9 and values.get("sound") == mine[-1][-1][2].get("sound"):
                    mine[-1].append((start, end, values))
                else:
                    if mine and abs(start - mine[-1][-1][1]) < 1e-9:
                        values = {**mine[-1][-1][2], **values}
                    mine.append([(start, end, values)])
            runs += [(name, run) for run in mine]
        return runs

    def audio_state(self, track, section):
        """How a cell stands: "" for code, "audio", "old" for audio that its code no longer matches, or "lost" for audio
        whose file cannot be found, so that its code plays."""
        entry = self.project.audio.get((track.id, section.id))
        if not entry:
            return ""
        with self.steady():
            stamp = (self.stamp(), entry["source"], tuple(entry["plays"]), tuple(take["notes"] for take in entry["takes"]), self.project.indeterminate,
                     tuple(sorted((name, kept["file"]) for name, kept in self.project.sounds.items())))
            hit = self.matched.get((track.id, section.id))
            if not hit or hit[0] != stamp:
                hit = self.matched[(track.id, section.id)] = (stamp, self.matches(track, section, entry))
        if not self.files or any(self.files.find(take["file"]) is None for take in entry["takes"]):
            return "lost"
        return "audio" if hit[1] else "old"

    def matches(self, track, section, entry):
        if self.project.indeterminate:          # its notes are meant to differ from the ones rendered
            return entry["source"] == frozen.code_key(self, track, section, entry.get("wet"))
        parts = [part for part in self.parts if part.section is section]
        plays = [None] * (max((part.visit for part in parts), default=-1) + 1)
        for part in parts:
            if any(part.plays(who) for who in (track, *self.voices(track))):
                plays[part.visit] = frozen.notes_key(self, track, part, entry.get("wet"))
        return plays == [n if n is None else entry["takes"][n]["notes"] for n in entry["plays"]]

    def gather(self, found, start, end):
        for part in self.parts:
            if part.start < end and part.end > start:
                at = float(part.start)
                audio = {t.id for t in self.project.tracks if self.take_of(t, part)} if self.project.audio else ()
                for who in self.players():
                    if not part.plays(who):
                        continue
                    track = getattr(who, "parent", who)        # a voice sounds on its track's channel
                    res = self.result(who, part.section, part)
                    first, last = res.span(start - at, end - at)
                    for e in res.events[first:last]:
                        if start <= at + e.beat < end:
                            if track.id in audio and not (e.sample and e.sample[0] == "record"):
                                continue            # its audio plays instead; what it records of the song it still does
                            found.append((at + e.beat, track, self.moved(e, part), at))
