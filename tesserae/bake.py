"""Bake: write what code generates back out as plain code that can be edited by hand.

A cell becomes the notes it plays, as one phrase. The form becomes the sections it
played, in a row. Each is checked against what played before; if the plain version
would not play the same, nothing is changed.
"""

from fractions import Fraction

from . import lang


class Refused(Exception):
    """Why something cannot be baked."""


def ratio(x):
    """A beat or a length as code: 3/2, 0, 4."""
    f = Fraction(x).limit_denominator(1920)
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"


def amount(x):
    """A control's value as code."""
    if float(x) == int(x) and abs(x) < 1e15:
        return repr(int(x))
    text = repr(round(float(x), 9))
    return text if "e" not in text else f"{float(x):.9f}".rstrip("0").rstrip(".") if abs(x) < 1 else text    # the language has no 1e-05


def value(v):
    """A passed value as code that reads back as the same value."""
    if isinstance(v, lang.Pitch):
        return repr(v)
    if isinstance(v, lang.Symbol):
        return "\\" + str(v)
    if isinstance(v, list):
        return "[" + ", ".join(value(i) for i in v) + "]"
    if isinstance(v, Fraction):
        return ratio(v) if Fraction(ratio(v)) == v else repr(float(v))
    return repr(v)


def same_notes(a, b):
    def key(e):
        return (round(e.beat, 6), -1 if e.pitch is None else round(e.pitch, 6), round(e.hold, 6),
                tuple(sorted((k, round(v, 6)) for k, v in e.controls.items())))
    return sorted(map(key, a)) == sorted(map(key, b))


def phrase(events, beats, rate=1):
    """Notes as play(phrase( ... )). `rate` is the cell's own beats for each of the song's."""
    if not events:
        return "// baked: nothing plays here\n"
    for e in events:
        if e.sample:
            raise Refused("a recording or a replay is the song's own sound, not notes, and cannot be written out as them")
        if e.glide:
            raise Refused("a glide depends on the note before it, and cannot be written out note by note")
        if e.moves:
            raise Refused("a control that moves while a note sounds cannot be written out as a number")
        if e.pitch is not None and not (e.pitch == int(e.pitch) and 12 <= e.pitch <= 127):
            raise Refused("a pitch between semitones, or below C0, cannot be written as a note name")
    shared = {}                 # settings every note has: written once
    for name in ["hold"] + sorted({k for e in events for k in e.controls}):
        got = {round(e.hold, 9) if name == "hold" else e.controls.get(name) for e in events}
        if len(got) == 1 and None not in got:
            shared[name] = got.pop()
    lines = []
    for e in sorted(events, key=lambda e: (e.beat, e.pitch or 0)):
        parts = [ratio(Fraction(e.beat).limit_denominator(1920) * rate)]
        if e.pitch is not None:
            parts.append(repr(lang.Pitch(int(e.pitch))))
        if "hold" not in shared:
            parts.append("hold: " + ratio(Fraction(e.hold).limit_denominator(1920) * rate))
        parts += [f"{k}: {amount(v)}" for k, v in sorted(e.controls.items()) if k not in shared]
        note = "[" + ", ".join(parts) + "],"
        if lines and len(lines[-1]) + len(note) < 96:       # several to a line, so a bar or so reads across
            lines[-1] += " " + note
        else:
            lines.append("  " + note)
    tail = [f"beats: {ratio(Fraction(beats) * rate)}"]
    for k, v in shared.items():
        tail.append(f"{k}: " + (ratio(Fraction(v).limit_denominator(1920) * rate) if k == "hold" else amount(v)))
    return "play(phrase(\n" + "\n".join(lines) + "\n  " + ", ".join(tail) + "))\n"


def cell(score, track, section):
    """Replace a cell with the notes it plays in the section's first playing.
    Returns a sentence about what happened. Raises Refused, leaving the cell as it was."""
    p = score.project
    before = score.result(track, section)
    if before.error:
        raise Refused("this cell has a mistake; mend it first")
    old = p.cell(track, section)
    if not before.events and not old.strip() and not before.rule:
        raise Refused("there is nothing here to bake")
    head = lang.run([("setup", p.setup), ("section " + section.name, section.code),
                     ("track " + track.name, track.code), ("cell", "")],
                    lang.Context(length=p.section_beats(section), beats_per_bar=p.bar_beats(section), tempo=p.tempo), header_only=True)
    rate = head.rate if not head.error else 1
    known = len(head.gains) if not head.error else 0
    fades = sorted(before.gains)[known:] if len(before.gains) >= known else []       # the cell's own, after the shared ones
    lead = "".join(f"gain({amount(to)}, beats: {ratio(Fraction(length).limit_denominator(1920) * rate)}) | "
                   for at, to, length in fades if at == 0)
    source = "the track's rule" if before.rule else "its code"
    code = f"// baked from {source}\n" + lead + phrase(before.events, p.section_beats(section), rate)
    p.set_cell(track, section, code)
    after = score.result(track, section)
    if not after.error and not same_notes(before.events, after.events):
        # The notes are written where they fell, so the track's swing, lateness and accents must not change them again.
        code = f"// baked from {source}\n" + lead + "swing(50) | loose(0) | accent(1) | set(late: 0) | " + phrase(
            before.events, p.section_beats(section), rate)
        p.set_cell(track, section, code)
        after = score.result(track, section)
    if not after.error and after.effects != before.effects:
        p.set_cell(track, section, old)
        raise Refused("this cell asks for an effect, which plain notes would lose; move the fx( ) line to the track's code first")
    if after.error or not same_notes(before.events, after.events):
        p.set_cell(track, section, old)
        raise Refused("this cell cannot be written out exactly" + (f" ({after.error.message})" if after.error else ""))
    said = f"Baked {track.name}, {section.name}: {len(before.events)} note{'s' if len(before.events) != 1 else ''}, now plain code"
    if any(at != 0 for at, _, _ in fades):
        said += ". Its fades part-way through were not kept"
    if score.voices(track):
        said += ". Its voices play these same notes with their own values"
    return said


def generated(score, track, section):
    """Whether a cell's notes come from somewhere other than code written in it."""
    r = score.result(track, section)
    return not r.error and (r.rule or bool(r.reads) or bool(r.visits))


def track(score, which):
    """Bake every cell on a track that plays its rule, reads other cells or crosses onto other tracks' boards."""
    done, refused = 0, []
    for s in score.project.sections:
        if generated(score, which, s):
            try:
                cell(score, which, s)
                done += 1
            except Refused as e:
                refused.append(f"{s.name}: {e}")
    if not done and not refused:
        raise Refused(f"{which.name} has no cells that play a rule, read other cells or cross to other tracks")
    said = f"Baked {done} cell{'s' if done != 1 else ''} on {which.name}"
    return said + (". Left alone: " + "; ".join(refused) if refused else "")


def form(score):
    """Replace the form with the sections it played, written out in a row."""
    p = score.project
    parts, res = sorted(score.parts, key=lambda q: q.start), score.form_result
    if res.error:
        raise Refused("the form has a mistake; mend it first")
    if not p.form.strip():
        raise Refused("there is no form to bake: the sections play in order")
    if any(b.start < a.end for a, b in zip(parts, parts[1:])):
        raise Refused("sections sound together here, so the form cannot be written as one row")
    tempos = sorted(res.tempos)
    words, at = [], Fraction(0)

    def changes(until):
        while tempos and (until is None or tempos[0][0] <= until):
            beat, bpm, glide = tempos.pop(0)
            if beat != at:
                raise Refused("a tempo change falls inside a section")
            words.append(f"tempo({amount(bpm)}" + (f", beats: {ratio(glide)}" if glide else "") + ")")
    for q in parts:
        changes(at)
        if q.start > at:
            words.append(f"rest({ratio(q.start - at)})")
            at = q.start
            changes(at)
        named = []
        if q.beats != p.section_beats(q.section):
            named.append("bars: " + ratio(Fraction(q.beats) / p.bar_beats(q.section)))
        for key, names in (("only", q.only), ("mute", q.mute)):
            if names is not None:
                named.append(f"{key}: [" + ", ".join("\\" + n for n in names) + "]")
        if q.transpose:
            named.append(f"transpose: {q.transpose}")
        named += [f"{k}: {value(v)}" for k, v in q.given]
        words.append(q.section.name + (f"({', '.join(named)})" if named else ""))
        at = q.end
    changes(None)
    old, was = p.form, [(q.start, q.beats, q.section.id, q.visit, q.only, q.mute, q.transpose, q.key) for q in parts]
    old_tempos = sorted(res.tempos)
    p.form = "// baked: the song as it played, written out\n" + " | ".join(words + ["@"]) + "\n"
    now = sorted(score.parts, key=lambda q: q.start)
    if (score.form_result.error or sorted(score.form_result.tempos) != old_tempos
            or [(q.start, q.beats, q.section.id, q.visit, q.only, q.mute, q.transpose, q.key) for q in now] != was):
        p.form = old
        raise Refused("this form cannot be written out exactly")
    return f"Baked the form: {len(parts)} part{'s' if len(parts) != 1 else ''}, now written out in a row"
