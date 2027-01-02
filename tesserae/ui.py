"""The window: a grid of code cells above an editor for whatever is selected."""

import base64
import bisect
import concurrent.futures
import functools
import json
import math
import os
import random
import shutil
import tempfile
import re
import sys
import threading
import time
from fractions import Fraction
from pathlib import Path

from PySide6.QtCore import Qt, QEvent, QTimer, QPoint, QRect, QRectF, QSize, QPointF, QRegularExpression, QSettings, QSizeF, Signal
from PySide6.QtGui import (QAccessible, QAccessibleAnnouncementEvent, QAction, QActionGroup, QColor, QPixmap, QFont, QFontMetrics, QFontMetricsF, QKeySequence, QPainter, QPainterPath, QPalette, QPen, QPolygonF, QRegion,
                           QSyntaxHighlighter, QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QSplitter, QTextEdit,
                               QTextBrowser, QVBoxLayout, QWidget)

from . import audio, bake, completing, exporting, film, finding, frozen, importing, instruments, lang, mac, midi, recovery, soundfiles, stage, triggers
from .model import Project, Track
from .score import FORM_BARS, Score, TempoMap

HEADER_W, HEADER_H, ROW_H = 184, 62, 106
RULER_H = 17        # the foot of a section's header, where its bars are numbered
METER_X = 74            # where the faders and meters start in the headers: one column, so levels can be compared down it
LANE_H, BUS_H = 20, 44  # one effect's bar; the least height of a bus's row, or the song's
# Effects are coloured by what kind of thing they do, and always named as well.
FX_FAMILY = {"reverb": "space", "hall": "space", "width": "space", "delay": "time", "ping": "time",
             "lowpass": "filter", "highpass": "filter", "bandpass": "filter", "eq": "filter", "drive": "dirt", "crush": "dirt", "ring": "dirt",
             "chorus": "movement", "phaser": "movement", "tremolo": "movement", "pan": "movement",
             "vocode": "filter", "transfer": "filter", "morph": "filter", "carve": "level", "duck": "level", "smear": "space", "freeze": "time", "imprint": "space",
              "compress": "level", "shift": "pitch"}
FX_COLOURS = {"space": "#5aa9ff", "time": "#b98cff", "filter": "#3fd0b0", "dirt": "#ff7a59", "movement": "#f2c94c",
              "level": "#aab3c2", "pitch": "#ff7fc0", "": "#8a909c"}
BUS_COLOURS = ["#d7dbe4", "#a8e6cf", "#ffd3a8", "#c3b8ff"]
VOICE_H = 56            # a voice's row under its track: read-only, so shorter
EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
LINE_H = 15            # a line of code in an arrangement cell
SECTION_COLOURS = ["#5b8cff", "#c77dff", "#2ee6a6", "#ffb454", "#ff6b8b", "#a6e22e", "#40d9e6", "#ff9e64"]
STAGE_SHOWS = (("both", "Code and Blocks"), ("code", "Code Only"), ("blocks", "Blocks Only"), ("cycles", "Light Cycles Only"),
               ("lines", "Lines Only"), ("depth", "Light Cycles in Depth"), ("laser", "Laser Lines in Depth"))
TRACK_COLOURS = ["#ffb02e", "#38b6ff", "#ff5c8a", "#7ddc4a", "#b07cff", "#ff7a3d", "#2fd6b5", "#f5d93a"]
BG, PANEL, LINE, TEXT, DIM, ACCENT, BAD = "#17181c", "#22242a", "#34363e", "#f0f0f3", "#aeb2be", "#ffd9a0", "#ff6b5e"
BASE, RAISED, FAINT = "#1b1c21", "#2b2d35", "#5c5f6a"

# -- how it looks: all of this can be changed while the window is open ------------------
Z = 1.0                # the size of everything, as a multiple
SCALES = (1.0, 1.15, 1.3, 1.5, 1.75, 2.0)
THEMES = {
    "standard": dict(BG="#17181c", PANEL="#22242a", LINE="#34363e", TEXT="#f0f0f3", DIM="#aeb2be", ACCENT="#ffd9a0",
                     BAD="#ff6b5e", BASE="#1b1c21", RAISED="#2b2d35", FAINT="#5c5f6a",
                     syntax=dict(number="#f78c6c", call="#82b1ff", given="#7fd1c7", keyword="#c792ea", symbol="#c3e88d",
                                 key="#a9adba", bar="#555965", glyph="#ffd9a0", comment="#6b6f7b")),
    "contrast": dict(BG="#000000", PANEL="#101010", LINE="#a0a0a0", TEXT="#ffffff", DIM="#e8e8e8", ACCENT="#ffe14d",
                     BAD="#ff7466", BASE="#000000", RAISED="#1e1e1e", FAINT="#c4c4c4",
                     syntax=dict(number="#ffb38a", call="#9ecbff", given="#8ff0e3", keyword="#e2b6ff", symbol="#d6ff9e",
                                 key="#ececec", bar="#c4c4c4", glyph="#ffe14d", comment="#cdd1db")),
}
PALETTES = {            # (tracks, sections); "safe" keeps apart under the common kinds of colour blindness
    "vivid": (list(TRACK_COLOURS), list(SECTION_COLOURS)),
    "safe": (["#E69F00", "#56B4E9", "#CC79A7", "#009E73", "#F0E442", "#D55E00", "#6a9bd8", "#BBBBBB"],
             ["#56B4E9", "#CC79A7", "#009E73", "#E69F00", "#D55E00", "#F0E442", "#6a9bd8", "#BBBBBB"]),
}
SYNTAX = dict(THEMES["standard"]["syntax"])
BASE_FONT = None       # the application's font before any scaling


def apply_look(theme, palette):
    """Switch theme and palette. Painting reads these names each time, so a repaint shows them."""
    global BG, PANEL, LINE, TEXT, DIM, ACCENT, BAD, BASE, RAISED, FAINT
    t = THEMES.get(theme, THEMES["standard"])
    BG, PANEL, LINE, TEXT, DIM, ACCENT, BAD = (t[k] for k in ("BG", "PANEL", "LINE", "TEXT", "DIM", "ACCENT", "BAD"))
    BASE, RAISED, FAINT = t["BASE"], t["RAISED"], t["FAINT"]
    SYNTAX.clear()
    SYNTAX.update(t["syntax"])
    tracks, sections = PALETTES.get(palette, PALETTES["vivid"])
    TRACK_COLOURS[:] = tracks
    SECTION_COLOURS[:] = sections
    coloured.cache_clear()


def app_settings():
    """The saved choices. TESSERAE_SETTINGS names a file to use instead, which keeps tests off the real ones."""
    path = os.environ.get("TESSERAE_SETTINGS")
    if path:
        return QSettings(path, QSettings.IniFormat)
    return carry_over(QSettings("tessera", "tessera"), QSettings("tesserae", "tesserae"))


def carry_over(old, new):
    """Bring choices saved under the app's earlier name across, once."""
    if not new.value("carried over", False, type=bool):
        for key in ("cells", "reference", *(k for k in old.allKeys() if k.startswith("access/"))):
            if old.contains(key) and not new.contains(key):
                new.setValue(key, old.value(key))
        new.setValue("carried over", True)
    return new

REFERENCE = """
<style>code{color:#ffd9a0} h4{margin:10px 0 2px 0;color:#8b8e99} p{margin:2px 0}</style>
<h4>THE GRID</h4>
<p>Each line is a row; <code>|</code> separates its cells. A playhead starts top left, heads right and
wraps at the edges until the section ends. Only notes and rests take time.</p>
<p><code>&gt; &lt; ^ v</code> turn · <code>/ \\</code> mirrors · <code>#</code> skip a cell ·
<code>?</code> random turn · <code>@</code> stop · <code>.</code> empty</p>
<p><code>L R U</code> turn from the playhead's own heading: anticlockwise, clockwise, back. So do
<code>turn(\\clockwise)</code> and <code>branch(q, \\back, \\ahead)</code>.</p>
<p><code>head 0 1</code> on its own line starts a playhead at column 0, row 1. Add one line per playhead.</p>
<p><code>fork(\\down)</code> sends a second playhead off that way; this one carries on. On a loop, guard it:
<code>if(beat == 0, { fork(\\down) })</code>.</p>
<p>In the cell grid: click a cell and type, Return to finish, arrows to move. Right-click for turns, playhead
starts, rows and columns.</p>
<h4>PLAYING</h4>
<p><code>note(0, step: 1/2, hold: 1, amp: 0.1)</code> · <code>note([0, 2, 4])</code> chord ·
<code>note(0, hits: 3)</code> ratchet · <code>note()</code> the sound's own pitch</p>
<p><code>hold</code> is how long a note sounds; it starts as the step.</p>
<p><code>gain(-6)</code> turns the whole track down 6 dB; <code>gain(-60, beats: 8)</code> fades there. It stays
until the next gain, across sections.</p>
<p><code>rest(1)</code> · <code>emit(0)</code> play without moving on · <code>set(step: 1/2, amp: 0.1)</code></p>
<p>Numbers are steps of the scale: C major from <code>C4</code> until <code>scale(\\minor, root: D3)</code>
says otherwise. <code>scale(\\midi)</code> makes them piano-key numbers. Names such as <code>C4 Fs3 Bb2</code> are
fixed notes; <code>D3 + 7</code> is seven semitones up. <code>chord(0, voices: 4, inversion: 1)</code></p>
<h4>STEERING</h4>
<p><code>branch(t % 8 == 0, \\down, \\right)</code></p>
<p><code>if(chance(30), { note(7) }, { note(0) })</code></p>
<p><code>fill: note(9)</code> names a place · <code>flow(fill, 4)</code> visit for 4 beats · <code>jump(fill)</code></p>
<p><code>mask(euclid(3, 8), { note(0) })</code> · <code>transpose(12, { note(0) })</code></p>
<h4>REWRITING</h4>
<p><code>cell(1, 0).set(\\degree, t % 8)</code> · <code>.replace({ rest(1) })</code> ·
<code>.transpose(12)</code> · <code>here.offset(1, 0)</code></p>
<h4>DEFINITIONS (a line each)</h4>
<p><code>def tune = steps([0, _, 4], step: 1/2)</code> then <code>play(tune)</code>, <code>play(tune.transpose(12))</code>,
<code>.mirror()</code> <code>.rotate(1)</code> <code>.with([1, 7])</code> <code>.without(0)</code></p>
<p><code>def root = seq(bar, 0, 5, 3)</code> worked out afresh at each use</p>
<p><code>def ping(k) { note(k, step: 1) }</code> your own instruction</p>
<h4>NUMBERS</h4>
<p><code>t</code> quarter-beats · <code>beat</code> · <code>bar</code> · <code>n</code> notes so far ·
<code>sectionProgress</code> · <code>sectionLength</code> · <code>k = 3</code> sets a name</p>
<p><code>seq(i, a, b…)</code> <code>pick(a, b…)</code> <code>rand(8)</code> <code>chance(30)</code> <code>choose(list, weights: list)</code> <code>walk(min: 0, max: 7)</code>
<code>every(4, i)</code> <code>euclid(3, 8, i)</code> <code>bit(v, i)</code> <code>rot(v, by, width)</code>
<code>bounce(i, 5)</code> <code>ramp(i, 8, 0, 1)</code> <code>clamp</code> <code>wrap</code> <code>fold</code></p>
<h4>CHANCE WITH A SHAPE</h4>
<p><code>gauss(4, 2)</code> mostly near 4 · <code>cauchy(4, 1)</code> near 4 with rare leaps · <code>linear(0, 8)</code> mostly near 0 ·
<code>uniform(0, 8)</code> · <code>expo(1/2)</code> a waiting time · <code>poisson(3)</code> a count · <code>round(x, 1/4)</code></p>
<p><code>cloud(density: 6, around: 4, spread: 3, beats: 4)</code> fills the time with notes: so many a beat, lying round a pitch.
<code>density: [0, 12, 3]</code> is its shape from start to end; <code>grain: 1/4</code> keeps a grid; <code>low:</code> <code>high:</code> are walls;
<code>shape: \\uniform</code> or <code>\\cauchy</code>. <code>from: [0, 2, 4]</code> keeps it to those steps in any octave
(<code>weights:</code> too); <code>from: from(\\pad)</code> keeps it to what another track is playing then. The walls can move:
<code>low: [7, 0], high: [7, 14]</code>. Each note reads its own settings: <code>amp: uniform(0.02, 0.1)</code>; <code>amp: [0, 0.1, 0]</code> fades in and out.</p>
<p><code>chain([0, 2, 4], [[1, 4, 1], [3, 1, 3], [4, 1, 0]])</code> a Markov chain: one state each reading, by the row of weights
for the state before; in the form, <code>play(chain([\\Verse, \\Chorus], [[1, 4], [4, 1]]))</code>. <code>chain(tune)</code> learns its table from a phrase,
or from another track with <code>chain(from(\\lead))</code>; <code>learn: \\rhythm</code> gives the tune's lengths, <code>learn: \\both</code>
whole notes with their time, and <code>order: 2</code> remembers two notes back; with nothing to learn from it rests, or learns from <code>or: tune</code>,
as in <code>chain(last, or: tune)</code>. A pitch that chance puts out of range is left out,
and a time it draws too short takes the shortest step.</p>
<p><b>R</b> rolls the selected cell again: the next take of its chance. <b>Shift+R</b> goes back. Bake keeps the one you like.</p>
<p><code>walk(min: 0, max: 14, spread: 2)</code> drifts between two walls · <code>scale(sieve([3, 0], [4, 1]))</code> every third semitone
from 0 with every fourth from 1 · <code>scale([0, 3, 7], period: 9)</code></p>
<p><code>deal([0, 2, 4, 7])</code> gives every one once, in an order left to chance, before any comes again.
<code>bracket({ note(0) }, start: [0, 4], end: [6, 10])</code> is a time bracket: the note begins somewhere in the first window and
ends somewhere in the second, in beats from where the playhead stands; <code>step: 8</code> says when the playhead moves on,
<code>grain: 1/2</code> keeps the times to a grid.</p>
<p><code>group(bar, [3, 2, 4])</code> which group a count falls in · <code>within(bar, [3, 2, 4])</code> how far into it.</p>
<p><code>scale(harmonics(8), root: C2)</code> the notes of a harmonic series: partials 8 to 15, or a list of them ·
<code>pan: sway(8)</code> swings between -1 and 1 every 8 beats · <code>tempo(tempoStep(7))</code> seven of twelve steps towards
double the tempo · <code>tune.stretch(2)</code> twice as long · <code>tune.expand(2)</code> every interval twice as wide.</p>
<p><code>scale(\\alpha)</code> <code>\\beta</code> <code>\\gamma</code> Carlos's scales of equal steps with no octave ·
<code>scale(equal(78))</code> steps of 78 cents · <code>scale(ratios([1, 9/8, 5/4, 4/3, 3/2, 5/3, 15/8]))</code> just intonation ·
<code>note(4, glide: 1/2)</code> slides from the note before · <code>tune.share(3, 0)</code> the first of three players' part ·
<code>tune.at(k)</code> its k-th note · <code>drift(8)</code> wanders between -1 and 1 by chance.</p>
<p><code>tune.build(3)</code> three of its notes, each in its place · <code>tune.first(3)</code> <code>tune.last(3)</code> so many notes,
and only as long · <code>tune.pad(1)</code> a silence after · <code>tune.phase(1/2, 32)</code> slides by half a beat over 32 beats ·
<code>a.with(b)</code> two phrases as one · <code>.top()</code> <code>.bottom()</code> the highest or lowest line · <code>tune.displace(1)</code>
other octaves by chance · <code>arp([0, 2, 4], \\updown, step: 1/4, octaves: 2)</code> · <code>amp: curve([0, 0.3, 0])</code> a shape across hits or a phrase.</p>
<p><code>amp: over([0, 0.2, 0])</code> a control that moves while the note sounds · <code>echo(3, 3/4, { play(tune) })</code> each note again,
later and quieter · <code>note([0, beating(0, 2)])</code> a note that beats twice a second against another · <code>a.then(b)</code> one phrase
after another · <code>a.morph(b, 1/2)</code> half way between them · <code>tune.shift(2)</code> up two steps of the scale.</p>
<p><code>swing(60)</code> the second of each pair of half-beats falls late · <code>late: 1/32</code> a note or part behind the beat ·
<code>loose(1/32)</code> chance moves each note a little · <code>note(0, hits: 8, step: 2, rush: 4)</code> a roll that ends four times as fast ·
<code>tune.cut(8, [0, 0, 3, 2, 7, 7, _, 1])</code> slices replayed in another order · <code>tune.cut(8)</code> by chance ·
<code>tune.stutter(8, 3, 4)</code> one slice four times.</p>
<p><code>bend: 0.2</code> a note that much sharp, in semitones · <code>bend: over([0, -0.3, 0])</code> the pitch moves while it sounds ·
<code>bend: wow(0.2, 3)</code> wavers every 3 beats · <code>cutoff: wow(400, 2, 1200)</code> any control, round a centre ·
<code>tune.warp([0, 0.7, 1])</code> time bent: early notes spread, late ones crowd · <code>steps([0, 2, 4], step: [3/8, 3/8, 1/4])</code> uneven steps.</p>
<p><code>accent([1, 0.5, 0.7, 0.5])</code> how loud each beat of the bar is, against the track's own level ·
<code>accent([1, 0.6], 1/2)</code> by half-beats · <code>note(0, hits: 4, accent: [1, 0.5])</code> by note · <code>accent(1)</code> even again.</p>
<p><code>metre(7/8, 5/8, 3/4)</code> bars of this track's own, going round one at a time: <code>bar</code>, <code>beatsPerBar</code> and
<code>accent( )</code> follow them, and the other tracks keep theirs · in a cell, from there on · <code>metre( )</code> the section's again.</p>
<p><code>record(\\loop, beats: 4)</code> keeps four beats of everything the song sounds · <code>replay(\\loop)</code> plays it back ·
<code>speed: 2</code> an octave up, <code>-1</code> backwards, <code>\\fit</code> to fill its step ·
<code>pitch: 7</code> semitones up · <code>slice: 3, slices: 16</code> or
<code>start: 1/4, end: 1/2</code> a part of it · <code>replay(\\loop, slices: 8, order: [0, 1, 2, 2, 5, 4, 7, 6], step: 1/2)</code> its slices in another order ·
your own sound files play in the same way: drop them on the window, or File &gt; Import Audio ·
a MIDI file’s notes come in as code: File &gt; Import MIDI.</p>
<p><code>fx(\\reverb, mix: 0.3)</code> an effect on this track: for the song in a track's code, for a section in its code, for a cell in the cell ·
<code>bus(\\drums)</code> in a track's code plays it into a bus · <code>fx(\\compress, to: \\drums)</code> on the bus ·
<code>to: \\all</code> on the whole song · <code>cutoff: over([200, 4000])</code> sweeps · <code>beats: 3/4</code> for a time in beats.
<code>fx(\\vocode, by: \\talk)</code> shapes this track's sound by the track called talk; <code>\\transfer</code> does it more smoothly.
Mute talk to hear only the result. <code>\\morph</code> goes part of the way to talk, by <code>amount:</code>, and <code>\\carve</code> makes room for it.
<code>fx(\\duck, by: \\kick)</code> dips the whole sound each time the kick plays, by <code>depth:</code> decibels.
<code>fx(\\eq, low: -6, mid: 3, midfreq: 900)</code> turns parts of the sound up or down, in decibels: <code>low</code>, <code>mid</code>,
<code>upper</code> and <code>high</code>, each with its <code>freq</code> ·
<code>fx(\\smear, time: 2)</code> blurs a sound into a cloud · <code>fx(\\freeze)</code> holds the instant it is asked for ·
<code>fx(\\imprint, sound: \\piano)</code> plays it through one of the project's own sounds.
Effects are drawn as bars, named and coloured by kind: under a track's cells, on a row for each bus under its tracks,
and on a row for the whole song. Each section is shown as it first plays. Click a bar to go to the code that asks for it.
In the code, a ring in the margin marks each line that asks for an effect, and fills while that effect is running.
Under the title, the path says what the selection's sound passes through, in order.
View &gt; Signal Flow draws all of it in the arrangement's place: each track through its effects and fader, into its bus or the
song, and out. Effects are lit while they run; click anything to go to its code.
There are: bandpass, chorus, compress, crush, delay, drive, eq, hall, highpass, lowpass, pan, phaser, ping, reverb, ring, shift, tremolo, width.</p>
<p><b>Your own SynthDefs:</b> drop a <code>.scsyndef</code> or <code>.scd</code> file, or a folder of them, on the window, or use File &gt; Import
SynthDefs. Dropped on a track, it becomes that track's sound. One that reads <code>in</code> and writes <code>out</code> is an effect, for
<code>fx( )</code>. They are kept inside the project.</p>
<h4>THE FORM</h4>
<p>A section may have its own beats to the bar: select it and set <b>Beats</b> beside its bars; 3.5 is a bar of seven eighths. <code>bars:</code>, <code>bar</code> and
<code>beatsPerBar</code> then count in that metre.</p>
<p>The form button, top left. A grid like any cell, where a section's name plays that section:
<code>Intro | Verse | Verse(transpose: 5) | Out | @</code></p>
<p><code>Verse(bars: 2, only: [\\kick, \\hat], mute: \\arp, transpose: 5)</code> · <code>n</code> sections played so far ·
two playheads layer their sections · <code>@</code> ends the song.</p>
<p><code>proportion([3, 2, 4], [\\A, \\B, \\C])</code> plays nine units of nine bars: three of A, two of B, four of C,
each passed its number as <code>unit</code>. <code>formula(tune, [\\A, \\B])</code> plays a section for each note of a tune,
as long in bars as the note is in beats, and passes it the note as <code>centre</code>. <code>times(\\A)</code> is how often A has played;
<code>after(\\A, loud: 0.2)</code> hands a value to whichever section follows A. Transport ▸ A New Performance on Every Play draws the chance seed afresh each time.</p>
<p><code>play(choose([\\Verse, \\Chorus], weights: [3, 1]))</code> plays the section a value names ·
<code>was</code> is the section played last, as in <code>weights: w[was == \\Chorus]</code>.</p>
<p>In a cell, <code>visit</code> counts the times the form has played that section before.</p>
<p><code>play(from(\\bass).transpose(12))</code> what the bass plays in this section · <code>play(last.rotate(1))</code> what this cell played the time before</p>
<p>In a track's code, <code>voice(\\high, lift: 7)</code> plays the whole track again with those values.
In the form, <code>count(\\hat)</code> is how many notes it played in the section just played.</p>
<p><code>note(0, chance: 50)</code> sounds half the time · <code>tune.keep(50)</code> <code>tune.shuffle()</code>
<code>tune.wander(2)</code> change a phrase by chance · <code>take(visit)</code> in a track's code draws afresh
each time the form plays the section.</p>
<h4>SPACE</h4>
<p><code>pace(1/4)</code> travel takes time: every cell a playhead enters lasts a quarter-beat, so an empty cell
or <code>.</code> is a rest and the shape of the path is the rhythm. Cells that play or rest keep their own length;
arrows, mirrors, turns, jumps and settings take none.</p>
<p><code>lattice(1, 2)</code> position sets pitch: a <code>note()</code> with no pitch plays one scale step higher for
each column to the right and two higher for each row up, from the top-left cell. <code>tone</code> is that pitch,
as in <code>note(tone + 7)</code>.</p>
<p><code>edges(\\bounce)</code> playheads turn back at the edges instead of coming round. Diagonals:
<code>turn(\\downRight)</code>, <code>head 0 0 &gt;v</code>.</p>
<p><code>edges(\\cross)</code> the top and bottom edges lead onto the next track's board in the same section:
the playhead walks that track's cells and plays them in its own sound, keeping its own settings.</p>
<p><code>meet({ note(tone + 7) })</code> plays only when another playhead is on the same cell at that moment;
<code>met</code> is how many are. <code>whenMet({ turn(\\back) })</code>, in a track's code or a cell, is done first on every cell
where there is company from then on. A playhead on another track's board meets the playheads that live there.</p>
<p>View &gt; Arrangement Cells Show &gt; Board and Notes draws each cell's grid, with its playheads moving.
There, click a tile and the keys work inside the board: arrows move, typing writes the tile, Delete empties it,
Esc leaves (F2 goes back in). One past the last column or row is a new one. Drag a tile to another to change their
places, and drag the small mark where a playhead sets out to move its start. A track's rule, shown in its empty
cells, is edited the same way.</p>
<p><b>Audio in place:</b> Cell &gt; Render to Audio has a cell play as a sound file instead of from its code, which is kept
underneath and can still be edited. The sound is the instrument's alone, so the track's level, effects, <code>gain( )</code> and bus go on
working. If its notes, tempo or instrument change, it is marked out of date and goes on playing the same audio until you choose
Render Again or Back to Code. The Track and Section menus do the same for all their cells at once, and Cell &gt; Render Everything Out of
Date brings the whole song up to date. Render with Its Track's Effects puts the track's own <code>fx( )</code> in the audio as well.</p>
<p><b>Named audio:</b> Cell &gt; Name This Audio keeps a copy under a name, cut to the length of its section, and then
<code>replay(\\drums)</code> plays it in any cell, with all of replay's slices, speeds and orders. File &gt; This Project's Sounds lists them.</p>
<p>Bake, in the Cell, Track and Section menus, writes what a cell, a track's generated cells or the form plays as plain code to edit by hand.</p>
<h4>TEMPO</h4>
<p><code>tempo(90)</code> · <code>tempo(140, beats: 16)</code> glides there. In the form or a section's code it is
the song's tempo, and stays until the next change.</p>
<p>In a track's code or at the start of a cell it is that track's own tempo: the cell fills the same time with more
or fewer beats. <code>tempo(tempo * 3/2)</code> keeps it in ratio with the song.</p>
<h4>SHARED CODE</h4>
<p>Setup (top-left corner), section and track headers run before each cell. They hold <code>def</code> lines,
<code>scale(…)</code>, <code>set(…)</code>, <code>gain(…)</code> and <code>name = value</code>. A <code>gain</code> in a
section's code fades every track there. In setup and section code, a setting the
track's sound lacks is skipped.</p>
"""


def mono(size=12):
    f = QFont("Menlo")
    f.setStyleHint(QFont.Monospace)
    f.setFixedPitch(True)
    f.setPointSizeF(float(size))
    return f


def syntax_rules():
    """(pattern, colour, italic), later ones winning: shared by the editor and the arrangement's cells."""
    names = "|".join(sorted(lang.INSTRUCTIONS | set(lang.FUNCTIONS) | {"cell", "here", "world", "steps", "phrase", "walk", "chain", "deal", "from", "count", "times", "tempoStep", "arp", "beating"}))
    given = "|".join(sorted((lang.VALUES | {"last"}) - {"here", "world"}))
    c = SYNTAX
    return ((r"\b(\d+(\.\d+)?|[A-G][sb]?\d)\b", c["number"], False), (rf"\b({names})\b(?=[(.])", c["call"], False),
            (rf"\b({given})\b", c["given"], False), (r"\b(def|head)\b", c["keyword"], False),
            (r"\\[A-Za-z]\w*", c["symbol"], False), (r"\b[a-z]\w*(?=:)", c["key"], False),
            (r"\|", c["bar"], False), (r"(^|\|)\s*[<>^v@/\\#?LRU]\s*(?=\||$)", c["glyph"], False),
            (r"//.*$", c["comment"], True))


@functools.lru_cache(maxsize=4096)
def coloured(line):
    """A line of code as runs of (text, colour)."""
    colours = [TEXT] * len(line)
    for pattern, colour, _ in syntax_rules():
        for m in re.finditer(pattern, line):
            colours[m.start():m.end()] = [colour] * (m.end() - m.start())
    runs = []
    for ch, colour in zip(line, colours):
        if runs and runs[-1][1] == colour:
            runs[-1][0] += ch
        else:
            runs.append([ch, colour])
    return tuple((text, colour) for text, colour in runs)


class Highlighter(QSyntaxHighlighter):
    def __init__(self, doc):
        super().__init__(doc)

        def fmt(colour, italic=False):
            f = QTextCharFormat()
            f.setForeground(QColor(colour))
            f.setFontItalic(italic)
            return f
        self.fmt = fmt
        self.reload()

    def reload(self):
        self.rules = [(QRegularExpression(pattern), self.fmt(colour, italic)) for pattern, colour, italic in syntax_rules()]
        self.rehighlight()

    def highlightBlock(self, text):
        for rx, f in self.rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), f)


class Handle(QPushButton):
    """An unseen button over something drawn, so that a screen reader can find it, read it and press it.
    It draws nothing, takes no keyboard focus and lets the mouse through to the pane underneath."""

    def __init__(self, parent):
        super().__init__(parent)
        self.press = None
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setUpdatesEnabled(False)          # nothing to draw, so the pane's redraws need not visit it
        self.clicked.connect(lambda: self.press and self.press())

    def paintEvent(self, _):
        pass


class Tick(QCheckBox):
    """The same, for something that is on or off."""

    def __init__(self, parent):
        super().__init__(parent)
        self.press = None
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setUpdatesEnabled(False)          # nothing to draw, so the pane's redraws need not visit it
        self.clicked.connect(lambda: self.press and self.press())

    def paintEvent(self, _):
        pass


class Group(QGroupBox):
    """An unseen, named box round a row of handles."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setUpdatesEnabled(False)

    def paintEvent(self, _):
        pass


def item(key, kind, name, rect, about="", press=None, on=False, kids=()):
    """One thing a pane draws, as a screen reader should meet it. kind is "button", "tick" or "group";
    rect is where it is drawn, in the pane's own unscaled coordinates."""
    return dict(key=key, kind=kind, name=name, rect=rect, about=about, press=press, on=on, kids=list(kids))


def spoken(code, what, limit=400):
    """Code as a description: a line at a time."""
    lines = [ln.strip() for ln in code.strip().split("\n") if ln.strip()]
    text = ". Next line: ".join(lines)
    return f"{what}: {text[:limit]}{'…' if len(text) > limit else ''}" if lines else f"{what}: none"


class Handles:
    """The unseen controls laid over a drawn pane. They are real widgets, so a screen reader explores
    them as it would any others; the pane says what it draws and this keeps them in step with it."""
    KINDS = {"button": Handle, "tick": Tick, "group": Group}
    on = False             # only made when screen reader support is turned on

    def __init__(self, pane):
        self.pane, self.shape, self.made = pane, None, {}

    def sync(self, describe):
        """describe() lists what the pane draws; it is not asked while support is off."""
        if not self.on and self.shape is None:
            return
        items = describe() if self.on else []

        def shape_of(items):
            return tuple((i["key"], i["kind"], shape_of(i["kids"])) for i in items)

        def build(items, parent):
            for i in items:
                w = self.made[i["key"]] = self.KINDS[i["kind"]](parent)
                build(i["kids"], w)
                w.show()

        def place(items, origin):
            for i in items:
                w, r = self.made[i["key"]], i["rect"]
                box = QRect(round((r.x() - origin.x()) * Z), round((r.y() - origin.y()) * Z),
                            max(1, round(r.width() * Z)), max(1, round(r.height() * Z)))
                if w.geometry() != box:
                    w.setGeometry(box)
                if i["kind"] == "group":
                    if w.title() != i["name"]:
                        w.setTitle(i["name"])
                else:
                    w.press = i["press"]
                    if i["kind"] == "tick" and w.isChecked() != bool(i["on"]):
                        w.setChecked(bool(i["on"]))
                if w.accessibleName() != i["name"]:
                    w.setAccessibleName(i["name"])
                if w.accessibleDescription() != i["about"]:
                    w.setAccessibleDescription(i["about"])
                place(i["kids"], r.topLeft())

        shape = shape_of(items)
        if shape != self.shape:              # something was added, removed or reordered: lay them out afresh, in order
            for w in [w for w in self.pane.children() if isinstance(w, (Handle, Tick, Group))]:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            self.made, self.shape = {}, shape
            build(items, self.pane)
        place(items, QPointF(0, 0))
        if not self.on:
            self.shape = None

    def at(self, *key):
        return self.made.get(key)


def meetings_text(res):
    """", 3 meetings" when a cell's playheads found company, else nothing."""
    n = len(res.meetings)
    return f", {n} meeting{'s' if n != 1 else ''}" if n else ""


def crossed_names(res, project):
    """The tracks whose boards a cell's playheads walked, top to bottom, as words: "bells, bass and hat"."""
    order = [t.name for t in project.tracks]
    names = sorted({v[3] for v in res.visits}, key=lambda n: order.index(n) if n in order else len(order))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


# -- meters ----------------------------------------------------------------------
METER_LO, METER_HI = -48.0, 6.0     # the decibels a meter's bar runs between; 0 is full scale
METER_HOLD = 1.5                    # seconds the highest level of late stays marked
LIMIT_DB = 20 * math.log10(audio.LIMIT)


def decibels(amp):
    return 20 * math.log10(amp) if amp and amp > 1e-9 else -180.0


def meter_place(db):
    """Where a level falls along a meter's bar, from 0 to 1."""
    return min(1.0, max(0.0, (db - METER_LO) / (METER_HI - METER_LO)))


def minus(db, places=0):
    return f"{db:.{places}f}".replace("-", "−")


def fader_words(gain):
    """A track's level in decibels, as the meters give theirs."""
    return f"{minus(decibels(gain), 1)} dB" if gain > 0 else "silent"


def meter_ends(level, wide, scale):
    """Where a meter's fill and its tick end, in quarters of a screen pixel. They are drawn at just these places, so two
    that agree look the same and need no redrawing."""
    return tuple(round(wide * meter_place(db) * scale * 4) for db in level) if level else (0, 0)


def draw_meter(p, r, level, mark=0.0, over=None):
    """A level along a bar: filled to where it is now, with a tick where it has been highest of late. The end of the
    bar past `mark` decibels is shaded, as the part to keep out of. level is (decibels now, the highest of late) or None.
    over: the colour of what is past the mark, for a meter where being past it matters. It is used only once the level
    has been there, so that it is not lit while all is well; the place says so too, so it is not colour alone."""
    fine = p.worldTransform().m11() * p.device().devicePixelRatioF()
    round_ = min(2.0, r.height() / 2)
    wide, held = (end / fine / 4 for end in meter_ends(level, r.width(), fine))
    at = r.x() + r.width() * meter_place(mark)
    past = bool(over) and r.x() + max(wide, held) > at
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(LINE))
    p.drawRoundedRect(r, round_, round_)
    zone = QColor(over if past else DIM)
    zone.setAlpha(105 if past else 80)
    p.setBrush(zone)
    p.drawRoundedRect(QRectF(at, r.y(), r.right() - at, r.height()), round_, round_)
    if wide > 0.5:
        fill = QColor(TEXT)
        fill.setAlpha(205)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(r.x(), r.y(), wide, r.height()), round_, round_)
        if over and r.x() + wide > at:
            p.setBrush(QColor(over))
            p.drawRect(QRectF(at, r.y(), r.x() + wide - at, r.height()))
    if held > 0:
        x, out = r.x() + held, 1 if r.height() < 4 else 0       # on a slim bar the tick stands a little proud
        p.setPen(QPen(QColor(over if over and x > at else TEXT), 1.5))
        p.drawLine(QPointF(x, r.y() - out), QPointF(x, r.bottom() + out))


def painted(draw):
    """A paintEvent given its painter, which is ended whatever happens while drawing."""
    @functools.wraps(draw)
    def paintEvent(self, e):
        p = QPainter(self)
        try:
            draw(self, e, p)
        finally:
            p.end()
    return paintEvent


class Numbers(QWidget):
    """The line numbers down the left of the code."""

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    @painted
    def paintEvent(self, e, p):
        ed = self.editor
        p.fillRect(e.rect(), QColor(BG))
        p.setFont(mono(10 * Z))
        block, here = ed.firstVisibleBlock(), ed.textCursor().blockNumber()
        while block.isValid():
            r = ed.blockBoundingGeometry(block).translated(ed.contentOffset())
            if r.top() > e.rect().bottom():
                break
            p.setPen(QColor(BAD if block.blockNumber() + 1 == ed.bad_line else TEXT if block.blockNumber() == here else FAINT))
            p.drawText(QRectF(0, r.top(), self.width() - 8, r.height()), Qt.AlignRight | Qt.AlignVCenter, str(block.blockNumber() + 1))
            mark = ed.fx_marks.get(block.blockNumber())
            if mark:            # this line asks for an effect: a ring in its colour, filled while it is running
                colour = QColor(FX_COLOURS[FX_FAMILY.get(mark[0], "")])
                p.setPen(QPen(colour if mark[1] else colour.darker(140), 1.4 * Z))
                p.setBrush(colour.lighter(120) if mark[1] else Qt.NoBrush)
                p.drawEllipse(QPointF(8 * Z, r.center().y()), 3.2 * Z, 3.2 * Z)
                p.setBrush(Qt.NoBrush)
            block = block.next()


def synthdef_files(data):
    """The SynthDef files and folders among what is being dragged."""
    paths = [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()] if data.hasUrls() else []
    return [p for p in paths if p.is_dir() or p.suffix.lower() in (".scsyndef", ".scd")]


def near(seconds):
    """How far from a sound's length still counts as that length: loops are seldom cut to the very sample."""
    return min(0.06, seconds * 0.03)


def lasting(seconds):
    """A length of time in words: 0.35 seconds, 8 seconds, 2 min 5 s."""
    if seconds < 59.95:
        return f"{seconds:.2g} seconds" if seconds < 1 else f"{seconds:.1f}".removesuffix(".0") + (" second" if round(seconds, 1) == 1 else " seconds")
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min" + (f" {rest} s" if rest else "")


def paced(pace):
    """What running so many times as fast does to a sound, in words: 15× faster, 47 semitones higher."""
    moved = 12 * math.log2(pace)
    much = pace if pace > 1 else 1 / pace
    if much >= 1.5:
        rate = f"{much:.0f}×" if much >= 9.95 else f"{much:.1f}".removesuffix(".0") + "×"
    else:
        rate = f"{max(1, round(abs(pace - 1) * 100))}%"
    steps = round(abs(moved)) if abs(moved) >= 0.95 else 0
    pitch = f"{steps} semitone{'' if steps == 1 else 's'}" if steps else f"{abs(moved) * 100:.0f} cents"
    return f"{rate} {'faster' if pace > 1 else 'slower'}, {pitch} {'higher' if pace > 1 else 'lower'}"


def sound_files(data):
    """The sound files among what is being dragged. What is in a folder is looked for once it is dropped."""
    paths = [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()] if data.hasUrls() else []
    return [p for p in paths if p.suffix.lower() in soundfiles.KINDS and not p.is_dir()]


def midi_files(data):
    paths = [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()] if data.hasUrls() else []
    return [p for p in paths if p.suffix.lower() in midi.KINDS and not p.is_dir()]


class CodeEdit(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.bad_line = None
        self.fx_marks = {}       # line -> (effect, whether it is running now), for the marks in the margin
        self.numbers = Numbers(self)
        self.updateRequest.connect(lambda *_: self.numbers.update())
        self.cursorPositionChanged.connect(self.numbers.update)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.highlighter = Highlighter(self.document())
        self.rescale()

    def canInsertFromMimeData(self, data):
        return not synthdef_files(data) and not sound_files(data) and not midi_files(data) and super().canInsertFromMimeData(data)      # files go to the window, not into the code

    def rescale(self, wide_cursor=False):
        """Follow the interface's size and theme."""
        self.gutter = int(42 * Z)      # room for two digits and an effect's mark
        self.setFont(mono(13 * Z))
        self.viewport().setFont(mono(13 * Z))        # the placeholder is drawn in the viewport's font
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.setViewportMargins(self.gutter, 0, 0, 0)
        self.setCursorWidth(max(1, round((4 if wide_cursor else 1) * Z)))
        r = self.contentsRect()
        self.numbers.setGeometry(r.x(), r.y(), self.gutter, r.height())
        self.highlighter.reload()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        r = self.contentsRect()
        self.numbers.setGeometry(r.x(), r.y(), self.gutter, r.height())

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Tab:
            self.insertPlainText("    ")
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
            line = self.textCursor().block().text()[:self.textCursor().positionInBlock()]
            self.insertPlainText("\n" + re.match(r" *", line).group())
        elif e.key() == Qt.Key_Backspace and not self.textCursor().hasSelection():
            c = self.textCursor()
            before = c.block().text()[:c.positionInBlock()]
            if before and not before.strip() and len(before) % 4 == 0:
                for _ in range(4):
                    c.deletePreviousChar()
            else:
                super().keyPressEvent(e)
        else:
            super().keyPressEvent(e)


def arrow(up, name):
    """A small arrowhead for a number box, as a picture file a style sheet can name. Returns its path."""
    side = int(8 * Z) * 2
    image = QPixmap(side, side)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(DIM), side * 0.16, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    a, b = (0.66, 0.36) if up else (0.34, 0.64)
    p.drawPolyline([QPointF(side * 0.22, side * a), QPointF(side * 0.5, side * b), QPointF(side * 0.78, side * a)])
    p.end()
    path = os.path.join(tempfile.gettempdir(), f"tesserae-tick-{os.getpid()}-{name}.png")
    image.save(path)
    return path


def boxes():
    """The look of the boxes typed into, the number boxes and the sliders: flat, in the theme's own colours, with an edge
    that lights for the one the keyboard is in."""
    r, pad, half = int(5 * Z), int(5 * Z), int(8 * Z)
    edge = f"border:1px solid {LINE}; border-radius:{r}px"
    button = (f"subcontrol-origin:border; width:{int(17 * Z)}px; border:none; border-left:1px solid {LINE}; background:transparent")
    knob, groove = int(13 * Z), max(3, int(4 * Z))
    return (f"QLineEdit, QAbstractSpinBox {{ background:{BASE}; color:{TEXT}; {edge}; padding:{max(1, int(2 * Z))}px {pad}px; min-height:{int(18 * Z)}px; "
            f"selection-background-color:#4a6fa5; selection-color:#ffffff }} "
            f"QLineEdit:focus, QAbstractSpinBox:focus {{ border-color:{ACCENT} }} "
            f"QLineEdit:disabled, QAbstractSpinBox:disabled {{ color:{FAINT} }} "
            f"QAbstractSpinBox {{ padding-right:{int(20 * Z)}px }} "
            f"QAbstractSpinBox::up-button {{ {button}; subcontrol-position:top right; border-top-right-radius:{r}px }} "
            f"QAbstractSpinBox::down-button {{ {button}; subcontrol-position:bottom right; border-bottom-right-radius:{r}px }} "
            f"QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background:{RAISED} }} "
            f"QAbstractSpinBox::up-button:pressed, QAbstractSpinBox::down-button:pressed {{ background:{LINE} }} "
            f"QAbstractSpinBox::up-arrow {{ image:url({arrow(True, 'up')}); width:{half}px; height:{half}px }} "
            f"QAbstractSpinBox::down-arrow {{ image:url({arrow(False, 'down')}); width:{half}px; height:{half}px }} "
            f"QSlider::groove:horizontal {{ height:{groove}px; background:{LINE}; border-radius:{groove // 2}px }} "
            f"QSlider::sub-page:horizontal {{ background:{DIM}; border-radius:{groove // 2}px }} "
            f"QSlider::handle:horizontal {{ background:{TEXT}; width:{knob}px; height:{knob}px; "
            f"margin:{-(knob - groove) // 2}px 0; border-radius:{knob // 2}px }} "
            f"QSlider::handle:horizontal:hover, QSlider::handle:horizontal:pressed {{ background:{ACCENT} }} "
            f"QSlider::sub-page:horizontal:disabled {{ background:{FAINT} }} QSlider::handle:horizontal:disabled {{ background:{FAINT} }}")


def scroll_bars():
    """The look of every scroll bar: a slim rounded handle and nothing else, in the theme's own colours."""
    thick, inset, least = int(11 * Z), max(2, int(2.5 * Z)), int(32 * Z)
    r = (thick - 2 * inset) // 2
    return (f"QScrollBar {{ background:transparent; border:none; margin:0 }} "
            f"QScrollBar:vertical {{ width:{thick}px }} QScrollBar:horizontal {{ height:{thick}px }} "
            f"QScrollBar::handle {{ background:{FAINT}; border-radius:{r}px; margin:{inset}px }} "
            f"QScrollBar::handle:vertical {{ min-height:{least}px }} QScrollBar::handle:horizontal {{ min-width:{least}px }} "
            f"QScrollBar::handle:hover, QScrollBar::handle:pressed {{ background:{DIM} }} "
            f"QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; border:none; background:none }} "
            f"QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent }} "
            f"QAbstractScrollArea::corner {{ background:transparent; border:none }}")


def badge(p, x, y):
    """A mistake's mark, so that it does not rest on red alone."""
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(BAD))
    p.drawRoundedRect(QRectF(x, y, 12, 14), 3, 3)
    f = mono(11)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#101116"))
    p.drawText(QRectF(x, y, 12, 14), Qt.AlignCenter, "!")


class Suggestions(QWidget):
    """The list of what could be typed next, beside the cursor. It never takes the keyboard: the box typed into keeps it, and
    this looks at each key first. Tab puts the lit one in. Return does so only once the arrows have been used to choose,
    so that it can never put in something nobody asked for."""
    ROWS = 8

    def __init__(self, main):
        super().__init__(main)
        self.main, self.box, self.on = main, None, True
        self.choices, self.typed, self.at, self.top = [], 0, 0, 0
        self.chosen = self.wrote = self.asked = False
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("Suggestions")
        self.wait = QTimer(self, interval=0, singleShot=True)       # once the key that was typed has done its work
        self.wait.timeout.connect(self.settle)
        self.hide()

    def watch(self, box, place):
        """Offer suggestions in a box; place() says whose code it holds, as in finding.py."""
        box.installEventFilter(self)
        box.place = place
        box.cursorPositionChanged.connect(self.stirred)
        box.textChanged.connect(self.stirred)
        if isinstance(box, QPlainTextEdit):
            box.viewport().installEventFilter(self)

    def stirred(self, *_):
        if self.wrote or self.isVisible():
            self.wait.start()

    def eventFilter(self, box, e):
        kind = e.type()
        if kind in (QEvent.FocusOut, QEvent.Hide, QEvent.Wheel, QEvent.MouseButtonPress):
            if self.isVisible() and (kind != QEvent.FocusOut or box is self.box):
                self.shut()
        elif kind == QEvent.ShortcutOverride and self.isVisible() and e.key() == Qt.Key_Escape:
            e.accept()
            return True
        elif kind == QEvent.KeyPress and hasattr(box, "place"):
            return self.key(box, e)
        elif kind == QEvent.InputMethod and self.on and hasattr(box, "place"):
            self.box, self.wrote = box, True
            self.wait.start()
        return False

    def key(self, box, e):
        k, mods = e.key(), e.modifiers() & ~(Qt.KeypadModifier | Qt.ShiftModifier)
        if self.isVisible() and box is self.box and not mods:
            if k == Qt.Key_Escape:
                self.shut()
                return True
            if k in (Qt.Key_Up, Qt.Key_Down) and not e.modifiers() & Qt.ShiftModifier:
                self.light((self.at + (1 if k == Qt.Key_Down else -1)) % len(self.choices))
                return True
            if k == Qt.Key_Tab or k in (Qt.Key_Return, Qt.Key_Enter) and self.chosen:
                self.take(self.at)
                return True
        if self.on and not mods and (e.text().isprintable() and e.text().strip() or k == Qt.Key_Backspace and self.isVisible()):
            self.box, self.wrote = box, True
            self.wait.start()
        elif k not in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta):
            self.shut()
        return False

    def ask(self):
        """Suggest now, whether or not it is suggesting by itself."""
        box = QApplication.focusWidget()
        if hasattr(box, "place"):
            self.box, self.wrote, self.asked = box, True, True
            self.settle()
            if not self.isVisible():
                self.main.announce("Nothing to suggest here.", force=True)

    def shut(self):
        self.wait.stop()
        self.wrote = self.asked = self.chosen = False
        self.hide()

    def around(self):
        """(the code before the cursor, the character after it, where the cursor is drawn) in the box typed into."""
        b = self.box
        if isinstance(b, QPlainTextEdit):
            c = b.textCursor()
            at, after = c.position(), b.document().characterAt(c.position())
            c.setPosition(0)
            c.setPosition(at, QTextCursor.KeepAnchor)
            return c.selectedText().replace("\u2029", "\n"), after, b.viewport(), b.cursorRect()
        text, at = b.text(), b.cursorPosition()
        return text[:at], text[at:at + 1], b, b.rect()

    def settle(self):
        wrote, asked, self.wrote = self.wrote, self.asked, False
        b = self.box
        chosen = b.textCursor().hasSelection() if isinstance(b, QPlainTextEdit) else b is not None and b.hasSelectedText()
        if not wrote or b is None or chosen or not b.isVisible() or not b.place():
            return self.shut()
        before, after, where, r = self.around()
        m = self.main
        s = completing.scene(m.project, b.place(), m.score.fx_params, m.library, m.score.section_names())
        self.typed, self.choices = completing.suggest(before, s, asked, after)
        if not self.choices:
            return self.shut()
        self.at = self.top = 0
        self.asked = self.chosen = False
        self.lay(where, r)
        if asked:
            many = len(self.choices)
            m.announce(f"{many} suggestion{'s' * (many != 1)}. {self.said()}")

    def said(self):
        c = self.choices[self.at]
        return f"{c.name}, {c.about}" if c.about else c.name

    def lay(self, where, r):
        """Put the list under the word, or over it where there is no room below, and always inside the window."""
        self.setFont(mono(12 * Z))
        fm = QFontMetrics(self.font())
        self.row = fm.height() + int(5 * Z)
        self.names = max(fm.horizontalAdvance(c.name) for c in self.choices) + int(24 * Z)
        about = max(fm.horizontalAdvance(c.about) for c in self.choices)
        main = self.main
        w = min(self.names + about + int(18 * Z), int(620 * Z), main.width() - 8)
        h = min(len(self.choices), self.ROWS) * self.row + 6
        left = r.left() - self.typed * QFontMetrics(where.font()).horizontalAdvance("m") - int(9 * Z) if where is not self.box else 0
        spot = where.mapTo(main, QPoint(int(left), r.bottom() + 3))
        y = spot.y()
        if y + h > main.height() - 4:
            y = where.mapTo(main, QPoint(0, r.top())).y() - h - 3
        self.setGeometry(max(4, min(spot.x(), main.width() - w - 4)), max(4, y), w, h)
        self.show()
        self.raise_()
        self.update()

    def light(self, i):
        self.at, self.chosen = i, True
        self.top = max(min(self.top, i), i - self.ROWS + 1)
        self.update()
        self.main.announce(self.said())

    def take(self, i):
        """Put one in, in place of what is typed of it."""
        b, new, n = self.box, self.choices[i].text, self.typed
        self.shut()
        if isinstance(b, QPlainTextEdit):
            c = b.textCursor()
            c.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, n)
            c.insertText(new)
            b.setTextCursor(c)
        else:
            at = b.cursorPosition()
            b.setSelection(at - n, n)
            b.insert(new)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(FAINT), 1))
        p.setBrush(QColor(PANEL))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 5 * Z, 5 * Z)
        p.setFont(self.font())
        fm, pad, many = QFontMetrics(self.font()), int(9 * Z), len(self.choices)
        for k, c in enumerate(self.choices[self.top:self.top + self.ROWS]):
            y, i = 3 + k * self.row, self.top + k
            if i == self.at:                        # an edge as well as a shade, so it does not rest on colour alone
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(LINE if BG != "#000000" else RAISED))
                p.drawRoundedRect(QRectF(3, y, self.width() - 6, self.row), 3 * Z, 3 * Z)
                p.setBrush(QColor(ACCENT))
                p.drawRect(QRectF(3, y + 2, 2 * Z, self.row - 4))
            p.setPen(QColor(SYNTAX[c.kind]))
            p.drawText(QRectF(pad, y, self.names, self.row), Qt.AlignVCenter | Qt.AlignLeft, c.name)
            room = self.width() - pad - self.names - int(8 * Z)
            p.setPen(QColor(DIM))
            p.drawText(QRectF(pad + self.names, y, room, self.row), Qt.AlignVCenter | Qt.AlignLeft, fm.elidedText(c.about, Qt.ElideRight, room))
        if many > self.ROWS:                        # there is more than shows
            tall = self.height() - 8
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(FAINT))
            p.drawRoundedRect(QRectF(self.width() - 5, 4 + tall * self.top / many, 2.5, tall * self.ROWS / many), 1, 1)

    def spot(self, e):
        i = self.top + int((e.position().y() - 3) // self.row)
        return i if 0 <= i < len(self.choices) else None

    def mousePressEvent(self, e):
        i = self.spot(e)
        if i is not None and e.button() == Qt.LeftButton:
            self.take(i)

    def mouseMoveEvent(self, e):
        i = self.spot(e)
        if i is not None and i != self.at:          # pointing at one lights it, but only the arrows give Return to the list
            self.at = i
            self.update()

    def wheelEvent(self, e):
        step = -1 if e.angleDelta().y() > 0 else 1
        self.top = max(0, min(len(self.choices) - self.ROWS, self.top + step))
        self.at = max(self.top, min(self.at, self.top + self.ROWS - 1))
        self.update()
        e.accept()


class Entry(QLineEdit):
    """The box typed into over a cell of the cell grid."""

    def __init__(self, cells):
        super().__init__(cells)
        self.cells = cells
        self.setFont(mono(12))
        self.setStyleSheet(f"QLineEdit {{ background:#101116; color:{TEXT}; border:1px solid {ACCENT}; padding:0 4px }}")
        self.hide()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.cells.finish(False)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.cells.finish(True)
        elif e.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self.cells.finish(True, (-1 if e.key() == Qt.Key_Backtab else 1, 0))
        else:
            super().keyPressEvent(e)

    def focusNextPrevChild(self, _):
        return False            # Tab is ours

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.cells.finish(True)


class TileEntry(QLineEdit):
    """The box typed into over a tile of a board in the arrangement."""

    def __init__(self, grid):
        super().__init__(grid)
        self.grid = grid
        self.setAccessibleName("This cell's code")
        self.hide()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.grid.finish_tile(False)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.grid.finish_tile(True)
        elif e.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self.grid.finish_tile(True, (-1 if e.key() == Qt.Key_Backtab else 1, 0))
        elif e.key() in (Qt.Key_Up, Qt.Key_Down):
            self.grid.finish_tile(True, (0, -1 if e.key() == Qt.Key_Up else 1))
        else:
            super().keyPressEvent(e)

    def focusNextPrevChild(self, _):
        return False            # Tab is ours

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.grid.finish_tile(True)


class CellGrid(QWidget):
    """The selected cell's own grid: click a cell and type its instruction.

    The text below stays the source; every edit here rewrites its grid rows.
    """
    edited = Signal(str)
    moved = Signal(str)       # where the cursor now is, in words
    GUTTER_X, GUTTER_Y, ROW, NARROW, WIDE = 26, 18, 30, 46, 250
    ARROWS = {">": (1, 0), "<": (-1, 0), "^": (0, -1), "v": (0, 1)}

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFont(mono(12))
        self.code, self.rows, self.heads = "", [], [(0, 0, ">")]
        self.cur = (0, 0)
        self.lit = {}             # (column, row) -> playhead number, while playing
        self.met = set()          # the cells holding more than one playhead now
        self.bad = None           # the cell an error is in
        self.words = set()        # section names, when this is the form
        self.tints = {}           # and each one's colour
        self.colour = QColor(TRACK_COLOURS[0])
        self.widths = [self.NARROW]
        self.entry = Entry(self)
        self.entry.setAccessibleName("This cell's code")
        self.editing = None
        self.handles = Handles(self)

    # -- contents ----------------------------------------------------------------
    @property
    def size(self):
        return max((len(r) for r in self.rows), default=0), len(self.rows)

    def text(self, x, y):
        return self.rows[y][x] if y < len(self.rows) and x < len(self.rows[y]) else ""

    def load(self, code):
        if self.editing and code != self.code:
            self.finish(False)
        self.code = code
        self.rows, self.heads = lang.layout(code)
        w, h = self.size
        fm = QFontMetricsF(self.font())
        self.widths = [min(self.WIDE, max([self.NARROW] + [fm.horizontalAdvance(self.text(x, y)) + 18 for y in range(h)]))
                       for x in range(w)] + [self.NARROW]
        self.cur = (min(self.cur[0], w), min(self.cur[1], h))
        self.setMinimumSize(int((self.GUTTER_X + sum(self.widths) + 12) * Z), int((self.GUTTER_Y + (h + 1) * self.ROW + 10) * Z))
        self.resize(self.minimumSize())
        self.update()
        self.sync_access()

    def access_items(self):
        w, h = self.size
        rows = []
        for y in range(h + 1):
            kids = [item(("cell", x, y), "button", ("Selected. " if (x, y) == self.cur else "") + self.describe_at(x, y),
                         self.rect(x, y), press=lambda x=x, y=y: self.go_to(x, y)) for x in range(w + 1)]
            rows.append(item(("row", y), "group", f"Row {y}" if y < h else "A new row",
                             QRectF(0, self.GUTTER_Y + y * self.ROW, self.GUTTER_X + sum(self.widths), self.ROW), kids=kids))
        return rows

    def sync_access(self):
        self.handles.sync(self.access_items)

    def go_to(self, x, y):
        """Put the cursor on a cell: what pressing its handle does."""
        self.cur = (x, y)
        self.setFocus()
        self.update()
        self.sync_access()
        self.moved.emit(self.describe())

    def write(self, rows, heads=None):
        code = lang.with_rows(self.code, rows)
        if heads is not None:
            code = lang.with_heads(code, heads)
        if code != self.code:
            self.edited.emit(code)

    def put(self, x, y, text):
        if text.strip() == self.text(x, y):
            return
        rows = [list(r) for r in self.rows]
        if not text.strip() and (y >= len(rows) or x >= len(rows[y])):
            return
        while len(rows) <= y:
            rows.append([])
        rows[y] += [""] * (x + 1 - len(rows[y]))
        rows[y][x] = text.strip()
        self.write(rows)

    def reshape(self, what, x, y):
        """Insert or delete a row or column, taking the playhead starts along."""
        w, h = self.size
        rows = [list(r) + [""] * (w - len(r)) for r in self.rows]
        heads = list(self.heads)
        if what == "row":
            rows.insert(y, [""] * w)
            heads = [(a, b + (b >= y), d) for a, b, d in heads]
        elif what == "column":
            for r in rows:
                r.insert(x, "")
            heads = [(a + (a >= x), b, d) for a, b, d in heads]
        elif what == "no row":
            del rows[y]
            heads = [(a, b - (b > y), d) for a, b, d in heads if b != y]
        elif what == "no column":
            for r in rows:
                del r[x]
            heads = [(a - (a > x), b, d) for a, b, d in heads if a != x]
        self.write(rows, heads)

    def start_head(self, x, y, d):
        w, h = self.size
        heads = [hd for hd in self.heads if hd[:2] != (x, y)]
        if d:
            heads.append((x, y, d))
            if x >= w or y >= h:          # a start needs a cell to stand on
                rows = [list(r) for r in self.rows] + [[] for _ in range(y + 1 - h)]
                rows[y] += [""] * (x + 1 - len(rows[y]))
                return self.write(rows, heads)
        self.write(self.rows, heads)

    # -- geometry ----------------------------------------------------------------
    def rect(self, x, y):
        return QRectF(self.GUTTER_X + sum(self.widths[:x]), self.GUTTER_Y + y * self.ROW, self.widths[x], self.ROW)

    def cell_at(self, pos):
        pos = QPointF(pos) / Z
        w, h = self.size
        y = int((pos.y() - self.GUTTER_Y) // self.ROW)
        if not 0 <= y <= h or pos.x() < self.GUTTER_X:
            return None
        for x in range(w + 1):
            if self.rect(x, y).contains(QPointF(pos)):
                return x, y
        return None

    # -- drawing -----------------------------------------------------------------
    @staticmethod
    def triangle(centre, d, size):
        (dx, dy), c = d, centre
        if dx and dy:                           # a diagonal: the same size as the others
            dx, dy = dx * 0.7071, dy * 0.7071
        tip = QPointF(c.x() + dx * size, c.y() + dy * size)
        return QPolygonF([tip, QPointF(c.x() - dx * size - dy * size, c.y() - dy * size + dx * size),
                          QPointF(c.x() - dx * size + dy * size, c.y() - dy * size - dx * size)])

    @painted
    def paintEvent(self, _, p):
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect_all(), QColor(BASE))
        p.scale(Z, Z)
        w, h = self.size
        small = mono(9)
        p.setFont(small)
        p.setPen(QColor(DIM))
        for x in range(w):
            r = self.rect(x, 0)
            p.drawText(QRectF(r.x(), 0, r.width(), self.GUTTER_Y), Qt.AlignCenter, str(x))
        for y in range(h):
            p.drawText(QRectF(0, self.GUTTER_Y + y * self.ROW, self.GUTTER_X - 4, self.ROW), Qt.AlignVCenter | Qt.AlignRight, str(y))
        for y in range(h + 1):
            for x in range(w + 1):
                r = self.rect(x, y).adjusted(1.5, 1.5, -1.5, -1.5)
                text, real = self.text(x, y), x < w and y < h
                if not real:
                    if (x, y) != self.cur and not (x == w and y == 0) and not (x == 0 and y == h):
                        continue        # only the two cells that would grow the grid are offered
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(LINE), 1, Qt.DashLine))
                    p.drawRoundedRect(r, 4, 4)
                    if (x, y) != self.cur:
                        p.setPen(QColor(FAINT))
                        p.setFont(mono(12))
                        p.drawText(r, Qt.AlignCenter, "+")
                else:
                    word = re.match(r"(?:[A-Za-z_]\w*\s*:\s*)?([A-Za-z_]\w*)", text)
                    plays = word and (word.group(1) in ("note", "emit", "chord", "play", "flow", "steps", "phrase")
                                      or word.group(1) in self.words)
                    fill = QColor(self.tints.get(word.group(1), self.colour) if word else self.colour)
                    fill.setAlpha((150 if word and word.group(1) in self.tints else 95) if plays else 0)
                    p.setBrush(QColor(PANEL))
                    p.setPen(QPen(QColor(LINE), 1))
                    p.drawRoundedRect(r, 4, 4)
                    if plays:
                        p.setBrush(fill)
                        p.drawRoundedRect(r, 4, 4)
                    if (x, y) in self.lit:
                        glow = QColor(TRACK_COLOURS[self.lit[(x, y)] % len(TRACK_COLOURS)])
                        glow.setAlpha(150)
                        p.setBrush(glow)
                        p.setPen(Qt.NoPen)
                        p.drawRoundedRect(r, 4, 4)
                        if (x, y) in self.met:          # two playheads on one cell: a meeting, ringed
                            p.setBrush(Qt.NoBrush)
                            p.setPen(QPen(QColor(255, 255, 255), 2))
                            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 4, 4)
                    if text in self.ARROWS:
                        p.setBrush(QColor(ACCENT))
                        p.setPen(Qt.NoPen)
                        p.drawPolygon(self.triangle(r.center(), self.ARROWS[text], 6))
                    elif not text:
                        p.setBrush(QColor(FAINT))
                        p.setPen(Qt.NoPen)
                        p.drawEllipse(r.center(), 1.5, 1.5)
                    else:
                        glyph = text in lang.GLYPHS or text in lang.TURNS
                        p.setFont(mono(14 if glyph else 12))
                        p.setPen(QColor(ACCENT if glyph else TEXT))
                        fm = QFontMetricsF(p.font())
                        shown = fm.elidedText(text, Qt.ElideRight, r.width() - 12)
                        p.drawText(r.adjusted(7, 0, -5, 0), Qt.AlignVCenter | (Qt.AlignHCenter if glyph else Qt.AlignLeft), shown)
                if (x, y) == self.bad:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(BAD), 1.6))
                    p.drawRoundedRect(r, 4, 4)
                    badge(p, r.right() - 13, r.y() + 2)
        for i, (x, y, d) in enumerate(self.heads):
            if x <= w and y <= h:
                r = self.rect(x, y)
                p.setBrush(QColor(TRACK_COLOURS[i % len(TRACK_COLOURS)]))
                p.setPen(QPen(QColor("#101116"), 1))
                p.drawPolygon(self.triangle(QPointF(r.x() + 8, r.y() + 8), lang.heading(d), 4.5))
        if self.hasFocus() or self.editing:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(ACCENT), 1.6))
            p.drawRoundedRect(self.rect(*self.cur).adjusted(1.5, 1.5, -1.5, -1.5), 4, 4)

    def rect_all(self):
        return QRectF(0, 0, self.width(), self.height())

    # -- typing ------------------------------------------------------------------
    def begin(self, first=None):
        x, y = self.cur
        r = self.rect(x, y)
        self.editing = (x, y)
        self.entry.setText(self.text(x, y) if first is None else first)
        self.entry.setFont(mono(12 * Z))
        self.entry.setStyleSheet(f"QLineEdit {{ background:{BG}; color:{TEXT}; border:1px solid {ACCENT}; padding:0 4px }}")
        self.entry.setGeometry(int(r.x() * Z) + 1, int(r.y() * Z) + 2, int(max(r.width(), 280) * Z) - 2, int(self.ROW * Z) - 4)
        self.setMinimumWidth(max(self.minimumWidth(), self.entry.geometry().right() + 12))
        self.entry.show()
        self.entry.setFocus()
        if first is None:
            self.entry.selectAll()

    def finish(self, keep, step=None):
        if not self.editing:
            return
        (x, y), self.editing = self.editing, None
        text = self.entry.text()
        typing = self.entry.hasFocus()
        self.entry.hide()
        if typing:              # finished by a key; a click elsewhere keeps the focus it took
            self.setFocus()
        if keep:
            self.put(x, y, text)
        if step:
            self.move(*step)
        self.update()

    def move(self, dx, dy):
        w, h = self.size
        self.cur = (max(0, min(w, self.cur[0] + dx)), max(0, min(h, self.cur[1] + dy)))
        self.update()
        self.sync_access()
        self.moved.emit(self.describe())

    def describe(self):
        return self.describe_at(*self.cur)

    def describe_at(self, x, y):
        w, h = self.size
        text = self.text(x, y) or ("a new column" if x >= w else "a new row" if y >= h else "empty")
        words = {">": "turn right", "<": "turn left", "^": "turn up", "v": "turn down", "@": "stop", "#": "skip",
                 "?": "random turn", "/": "mirror", "\\": "mirror", "L": "turn anticlockwise", "R": "turn clockwise", "U": "turn back"}
        start = next((d for a, b, d in self.heads if (a, b) == (x, y)), None)
        ways = {">": "right", "<": "left", "^": "up", "v": "down"}
        return (f"Column {x}, row {y}: {words.get(text, text)}"
                + (f". A playhead starts here, heading {' and '.join(ways[c] for c in reversed(start))}" if start else "")
                + (". This cell has a mistake" if (x, y) == self.bad else ""))

    def focusNextPrevChild(self, _):
        return False

    def focusInEvent(self, e):
        self.update()

    def focusOutEvent(self, e):
        self.update()

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        steps = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1),
                 Qt.Key_Tab: (1, 0), Qt.Key_Backtab: (-1, 0)}
        if k in steps:
            self.move(*steps[k])
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_F2) and not mods & (Qt.ControlModifier | Qt.MetaModifier):
            self.begin()
        elif k == Qt.Key_Menu or (k == Qt.Key_F10 and mods & Qt.ShiftModifier):
            self.menu(self.cur, self.mapToGlobal((self.rect(*self.cur).center() * Z).toPoint()))
        elif k in (Qt.Key_Backspace, Qt.Key_Delete):
            self.put(*self.cur, "")
        elif e.matches(QKeySequence.Copy):
            QApplication.clipboard().setText(self.text(*self.cur))
        elif e.matches(QKeySequence.Cut):
            QApplication.clipboard().setText(self.text(*self.cur))
            self.put(*self.cur, "")
        elif e.matches(QKeySequence.Paste):
            self.put(*self.cur, " ".join(QApplication.clipboard().text().split()))
        elif e.text() and e.text().isprintable() and not mods & (Qt.ControlModifier | Qt.MetaModifier):
            self.begin(e.text())
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        self.setFocus()
        at = self.cell_at(e.position())
        if at is None:
            return
        self.cur = at
        self.update()
        self.sync_access()
        self.moved.emit(self.describe())
        if e.button() == Qt.RightButton:
            self.menu(at, e.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and self.cell_at(e.position()) is not None:
            self.begin()

    def menu(self, at, where):
        (x, y), (w, h) = at, self.size
        real = x < w and y < h
        m = QMenu(self)
        m.addAction("Edit", self.begin)
        put = m.addMenu("Put Here")
        for text, label in ((">", "Turn right  >"), ("<", "Turn left  <"), ("^", "Turn up  ^"), ("v", "Turn down  v"),
                            ("R", "Turn clockwise  R"), ("L", "Turn anticlockwise  L"), ("U", "Turn back  U"),
                            ("/", "Mirror  /"), ("\\", "Mirror  \\"), ("#", "Skip the next cell  #"),
                            ("?", "Random turn  ?"), ("@", "Stop  @")):
            put.addAction(label, lambda text=text: self.put(x, y, text))
        if real and self.text(x, y):
            m.addAction("Clear", lambda: self.put(x, y, ""))
        m.addSeparator()
        start = m.addMenu("Start a Playhead Here")
        for d, label in ((">", "Heading right"), ("<", "Heading left"), ("^", "Heading up"), ("v", "Heading down"),
                         (">v", "Heading down and right"), ("<v", "Heading down and left"),
                         (">^", "Heading up and right"), ("<^", "Heading up and left")):
            start.addAction(label, lambda d=d: self.start_head(x, y, d))
        if any(hd[:2] == (x, y) for hd in self.heads) and len(self.heads) > 1:
            m.addAction("Remove the Playhead Start", lambda: self.start_head(x, y, None))
        if real:
            m.addSeparator()
            m.addAction("Insert Row Above", lambda: self.reshape("row", x, y))
            m.addAction("Insert Row Below", lambda: self.reshape("row", x, y + 1))
            m.addAction("Insert Column Left", lambda: self.reshape("column", x, y))
            m.addAction("Insert Column Right", lambda: self.reshape("column", x + 1, y))
            m.addAction("Delete Row", lambda: self.reshape("no row", x, y))
            m.addAction("Delete Column", lambda: self.reshape("no column", x, y))
        m.exec(where)


class Grid(QWidget):
    """Tracks down, sections across. Headers stay put while the cells scroll."""

    def __init__(self, main, scroll):
        super().__init__()
        self.main, self.scroll = main, scroll
        self.ppb = 74.0          # pixels per bar
        self.drag = None         # (section, start x, start bars) while resizing
        self.level_drag = None   # (what fader( ) calls it, start x, its level then) while a fader's handle is held
        self.tiles, self.tiles_key = {}, {}      # tile widths shared down a section; cleared when anything changes
        self.trim_memo = None    # each track's fades, until something changes
        self.waves = {}          # a kept sound's file -> its outline, for drawing: at full detail, then half that, and so on
        self.drawn_waves = {}    # stretches of those as drawn, since a loop is the same each time round
        self.running_memo = None    # (what it was worked out from, where sounds run on past their cells)
        self.fx_memo = None      # the effects to draw, likewise
        self.extra = ({}, [], None)     # where the effect rows are: see layout()
        self.visitors = {}       # per part: the tracks whose playheads cross to other boards; cleared likewise
        self.folded = set()      # ids of tracks whose voices are drawn in the track's own cells, not on rows
        self.tall = None         # the height last laid out, to notice voices coming and going
        # Board view: where each drawn board's tiles are, {(track id, section id): (x, y, tile width, tile height,
        # columns, rows, whether it is the track's rule, the playhead starts)}, for editing them in place.
        self.boards = {}
        self.tile_drag = None    # (track, section, column, row, whether a playhead's start, where to) while dragging
        self.tile_edit = None    # (track id, section id, column, row) while typing into a tile
        self.tile = None         # (track id, section id, column, row): the cursor, while the keys work inside a board
        # Playing moves only the playhead, the lit tiles and the meters. All the rest is kept as a picture, so that a
        # frame costs little and the meters can keep up with the screen: see frame().
        self.still, self.still_of, self.still_lit = None, None, None    # the picture; what it was drawn for; its lit tiles
        self.moving = False      # whether the next paint is for a frame, with nothing changed but what moves
        self.heads, self.drawn = [], ([], {})       # the playheads to draw; those on screen now, and the meters
        self.shown = None        # the beat they are at
        self.entry = TileEntry(self)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.handles = Handles(self)
        self.settle = QTimer(self, singleShot=True, interval=40)      # once scrolling pauses, not at every step of it
        self.settle.timeout.connect(self.sync_access)
        for bar in (scroll.horizontalScrollBar(), scroll.verticalScrollBar()):
            bar.valueChanged.connect(self.update)
            bar.valueChanged.connect(lambda _: self.settle.start())     # the headers stay put, so their handles move

    # -- geometry --------------------------------------------------------------
    @property
    def project(self):
        return self.main.project

    def offsets(self):
        return self.scroll.horizontalScrollBar().value() / Z, self.scroll.verticalScrollBar().value() / Z

    def section_spans(self):
        x, spans = HEADER_W, []
        for s in self.project.sections:
            w = s.bars * self.ppb
            spans.append((s, x, w))
            x += w
        return spans

    def fx(self):
        """The effects to draw, worked out once per change: ({scope: its effects' names, in order}, {(scope, name):
        [(section id, from, to, settings)]} with from and to as fractions of the section, {bus: its tracks}).
        A scope is ("track", id), ("bus", name) or ("all",). Each section is shown as it first plays."""
        if self.fx_memo is not None and self.fx_memo[3] != [id(t) for t in self.project.tracks]:
            self.fx_memo = None             # the tracks themselves changed: nothing kept may name one that has gone
        if self.fx_memo is None:
            score, proj = self.main.score, self.project
            lanes, bars, buses = {}, {}, {}
            for t in proj.tracks:
                if score.bus_of(t):
                    buses.setdefault(score.bus_of(t), []).append(t)
            for s in proj.sections:
                length, uses = score.effects_in(s)
                for scope, name, run in uses:
                    if name not in lanes.setdefault(scope, []):
                        lanes[scope].append(name)
                    bars.setdefault((scope, name), []).extend((s.id, a / length, b / length, v) for a, b, v in run if length > 0)
                    if scope[0] == "bus":
                        buses.setdefault(scope[1], [])
            self.fx_memo = (lanes, bars, buses, [id(t) for t in proj.tracks])
        return self.fx_memo[:3]

    def layout(self):
        """Where each row is: ([(track, y, [(voice, y), ...])], the y below the last row). It also notes in
        self.extra where effects are drawn: ({track id: y of the band under its cells}, [(bus, y, height)] with
        each bus's row under the last of its tracks, and (y, height) of the song's row or None)."""
        y, rows = HEADER_H, []
        lanes, _, buses = self.fx()
        tracks = self.project.tracks
        band, bus_rows, song = {}, [], None
        place = {id(t): i for i, t in enumerate(tracks)}
        last = {name: max((place[id(t)] for t in members), default=None) for name, members in buses.items()}

        def tall(scope):
            return max(BUS_H, 8 + len(lanes.get(scope, ())) * LANE_H)
        for i, t in enumerate(tracks):
            top, y = y, y + ROW_H
            if ("track", t.id) in lanes:
                band[t.id], y = y, y + len(lanes["track", t.id]) * LANE_H + 4
            voices = []
            if t.id not in self.folded:
                for v in self.main.score.voices(t):
                    voices.append((v, y))
                    y += VOICE_H
            rows.append((t, top, voices))
            for name in buses:
                if last[name] == i:
                    bus_rows.append((name, y, tall(("bus", name))))
                    y += bus_rows[-1][2]
        for name in buses:              # a bus that effects are asked for on, with no track playing into it
            if last[name] is None:
                bus_rows.append((name, y, tall(("bus", name))))
                y += bus_rows[-1][2]
        if ("all",) in lanes:
            song, y = (y, tall(("all",))), y + tall(("all",))
        self.extra = (band, bus_rows, song)
        return rows, y

    def lane_tops(self):
        """Each thing that has effects drawn, as (scope, the y of its first bar, the height they have)."""
        lanes = self.fx()[0]
        band, bus_rows, song = self.extra
        return ([(("track", tid), y + 2, len(lanes["track", tid]) * LANE_H + 2) for tid, y in band.items()]
                + [(("bus", name), y + 4, h - 4) for name, y, h in bus_rows]
                + ([(("all",), song[0] + 4, song[1] - 4)] if song else []))

    def lane_at(self, y):
        """The effect row at a height: (scope, the effect's name or None between bars), or None."""
        lanes = self.fx()[0]
        for scope, top, h in self.lane_tops():
            if top - 4 <= y < top + h:
                names, i = lanes.get(scope, []), int((y - top) // LANE_H)
                return scope, names[i] if 0 <= i < len(names) and y >= top else None
        return None

    def fx_label(self, scope):
        if scope[0] == "track":
            return next((t.name for t in self.project.tracks if t.id == scope[1]), "a track")
        return f"the {scope[1]} bus" if scope[0] == "bus" else "the whole song"

    def fx_source(self, scope, name, section):
        """Where an effect is asked for, as a selection: the nearest code that names it."""
        proj = self.project
        track = next((t for t in proj.tracks if scope == ("track", t.id)), None)
        if not name:
            members = self.fx()[2].get(scope[1], []) if scope[0] == "bus" else []
            return ("track", (track or members[0]).id) if track or members else ("setup",)
        places = []
        if track:
            places += [(("cell", track.id, section.id), proj.cell(track, section)), (("section", section.id), section.code)] if section else []
            places += [(("track", track.id), track.code), (("setup",), proj.setup)]
        else:
            places += [(("section", section.id), section.code)] if section else []
            places += [(("setup",), proj.setup)]
            for t in proj.tracks:
                places += [(("track", t.id), t.code)] + ([(("cell", t.id, section.id), proj.cell(t, section))] if section else [])
        asks = re.compile(r"fx\(\s*\\" + re.escape(name) + r"\b")
        return next((key for key, text in places if asks.search(text)), None)

    def pick_fx(self, scope, name, section):
        """A bar was pressed: go to the code that asks for it, and say what it is."""
        key = self.fx_source(scope, name, section) or self.fx_source(scope, None, section)
        self.main.select(key)
        self.setFocus()
        if name:
            where = {"setup": "the setup", "section": "the section's code", "track": "the track's code", "cell": "the cell"}[key[0]]
            found = self.fx_source(scope, name, section)
            self.main.announce(f"{name} on {self.fx_label(scope)}" + (f", asked for in {where}" if found else ""), force=True)

    def track_y(self, track):
        return next((y for t, y, _ in self.layout()[0] if t is track), HEADER_H)

    def bottom(self):
        return self.layout()[1]

    def fold(self, track):
        """Show a track's voices on rows of their own, or back inside its cells."""
        if not self.main.score.voices(track):
            return
        self.folded ^= {track.id}
        self.resize_to_project()
        self.main.fit()
        self.main.announce(f"{track.name}'s voices are " + ("inside its cells" if track.id in self.folded else "on rows of their own"))

    def check_height(self):
        """Voices come and go as code is edited: keep the rows, and what screen readers reach, in step."""
        self.tiles_key.clear()
        self.visitors.clear()
        self.trim_memo = None
        self.fx_memo = None
        if self.bottom() != self.tall:
            self.resize_to_project()
            self.main.fit()

    def resize_to_project(self):
        self.fx_memo = None             # tracks and sections may have come or gone
        w = HEADER_W + sum(s.bars for s in self.project.sections) * self.ppb + 120
        self.tall = self.bottom()
        h = self.tall + 70
        self.setMinimumSize(int(w * Z), int(h * Z))
        self.update()
        self.sync_access()

    # -- for screen readers ------------------------------------------------------
    def access_items(self):
        """Everything drawn here, row by row: the headers, then each track with its cells."""
        m, proj = self.main, self.project
        ox, oy = self.offsets()
        spans = self.section_spans()
        end = spans[-1][1] + spans[-1][2] if spans else HEADER_W
        width, chosen = end + 120, m.selection

        def mark(*key):
            return "Selected. " if chosen == key else ""

        def go(*key):
            return lambda: (m.select(key), self.setFocus())

        top = [item(("setup",), "button", mark("setup") + f"Setup: {proj.tempo:g} beats a minute, {proj.beats_per_bar} beats to the bar",
                    QRectF(ox, oy, HEADER_W, HEADER_H), spoken(proj.setup, "Code before every cell"), go("setup"))]
        for i, (s, x, w) in enumerate(spans):
            top.append(item(("section", s.id), "button",
                            mark("section", s.id) + f"Section {s.name}, {i + 1} of {len(spans)}: {s.bars} bar{'s' if s.bars != 1 else ''}"
                            + (f" of {s.beats:g} beats" if s.beats else "") + (", " + m.cue_words(s) if m.cue_words(s) else ""),
                            QRectF(x, oy, w, HEADER_H), spoken(s.code, "Code before each cell in this section"), go("section", s.id)))
        top.append(item(("add section",), "button", "Add a section", QRectF(end + 8, oy, 100, HEADER_H), press=m.add_section))
        rows = [item(("sections",), "group", "Setup and sections", QRectF(0, oy, width, HEADER_H), kids=top)]
        rows_at, below = self.layout()
        for i, (t, y, voice_rows) in enumerate(rows_at):
            kids = [item(("track", t.id), "button",
                         mark("track", t.id) + f"Track {t.name}, {i + 1} of {len(proj.tracks)}: sound {t.instrument}"
                         + (", muted" if t.mute else "") + (", solo" if t.solo else ""),
                         QRectF(ox, y, HEADER_W, ROW_H - 32), spoken(t.code, "Code before each of this track's cells"), go("track", t.id)),
                    item(("mute", t.id), "tick", f"Mute {t.name}", QRectF(ox + 12, y + ROW_H - 28, 24, 20), on=t.mute,
                         press=lambda t=t: m.toggle_flag("mute", t)),
                    item(("solo", t.id), "tick", f"Solo {t.name}", QRectF(ox + 40, y + ROW_H - 28, 24, 20), on=t.solo,
                         press=lambda t=t: m.toggle_flag("solo", t))]
            for s, x, w in spans:
                code, res = proj.cell(t, s), None
                if not code.strip():
                    gives = "empty"
                else:
                    res = m.score.result(t, s)
                    gives = (f"mistake. {res.error}" if res.error
                             else f"{len(res.events)} note{'s' if len(res.events) != 1 else ''}")
                if not code.strip() and lang.has_rule(t.code):
                    res = m.score.result(t, s)
                    gives = (f"mistake. {res.error}" if res.error
                             else f"{len(res.events)} note{'s' if len(res.events) != 1 else ''}, from the track's rule")
                voices = m.score.voiced(t, s)
                if voices[2] and not voice_rows and not (res is not None and res.error):
                    gives += f", and {len(voices[0])} from its voice{'s' if len(voices[2]) != 1 else ''} {' and '.join(voices[2])}"
                if res is not None and res.reads and not res.error:
                    gives += ", reading " + " and ".join("itself last time" if x == "last" else x for x in res.reads)
                if res is not None and res.visits and not res.error:
                    gives += ", crossing " + crossed_names(res, m.project)
                if res is not None and not res.error:
                    gives += meetings_text(res)
                if res is not None and not res.error and any(bars for _, bars, _ in res.metres):
                    gives += ", in bars of its own"
                if m.project.take(t, s):
                    gives += f", take {m.project.take(t, s) + 1}"
                if (t.id, s.id) in self.running():
                    gives += ", with " + self.running_words(self.running()[(t.id, s.id)]) + " still sounding"
                if m.audio_said(t, s):
                    gives += ", " + m.audio_said(t, s)
                kids.append(item(("cell", t.id, s.id), "button", mark("cell", t.id, s.id) + f"{t.name}, {s.name}: {gives}",
                                 QRectF(x, y, w, ROW_H), spoken(code, "Code"), go("cell", t.id, s.id)))
            names = [v.name for v in m.score.voices(t)]
            if names:
                kids.insert(1, item(("fold", t.id), "tick", f"Show {t.name}'s voices on rows of their own: {' and '.join(names)}",
                                    QRectF(ox + HEADER_W - 26, y + 5, 22, 22), on=t.id not in self.folded,
                                    press=lambda t=t: self.fold(t)))
            rows.append(item(("row", t.id), "group", f"Track {t.name}", QRectF(0, y, width, ROW_H), kids=kids))
            for v, vy in voice_rows:        # read-only: pressing one goes to the track's code or cell, where it is written
                kids = [item(("voice", v.id), "button", f"Voice {v.name} of {t.name}. Its code is the track's",
                             QRectF(ox, vy, HEADER_W, VOICE_H), press=go("track", t.id))]
                for s, x, w in spans:
                    res = m.score.result(v, s)
                    gives = (f"mistake. {res.error}" if res.error else
                             f"{len(res.events)} note{'s' if len(res.events) != 1 else ''}" if res.events else "silent")
                    kids.append(item(("voice cell", v.id, s.id), "button", f"{v.name}, voice of {t.name}, {s.name}: {gives}",
                                     QRectF(x, vy, w, VOICE_H), "Read-only. Pressing this selects the track's cell.",
                                     go("cell", t.id, s.id)))
                rows.append(item(("voice row", v.id), "group", f"Voice {v.name} of {t.name}", QRectF(0, vy, width, VOICE_H), kids=kids))
        lanes = self.fx()[0]
        for scope, top, h in self.lane_tops():      # effects: a row for each thing that has them, a button for each bar
            on = self.fx_label(scope)
            kids = []
            if scope[0] != "track":
                members = self.fx()[2].get(scope[1], []) if scope[0] == "bus" else []
                kids.append(item(("fx row", scope), "button",
                                 (f"Bus {scope[1]}: " + (" and ".join(t.name for t in members) or "no tracks") + " play into it")
                                 if scope[0] == "bus" else "The whole song, after its tracks and buses",
                                 QRectF(ox, top - 4, HEADER_W, h + 4), "Read-only. Pressing this selects the code that sets it up.",
                                 lambda scope=scope: self.pick_fx(scope, None, None)))
                if scope[0] == "bus":       # a fader cannot be dragged from here, so two buttons move it
                    level = f"now {fader_words(m.level_of(scope))}"
                    kids += [item(("bus level", scope[1], way), "button", f"Turn the {scope[1]} bus {word}, {level}",
                                  QRectF(ox + METER_X + (HEADER_W - METER_X - 16) / 2 * half, top - 1, (HEADER_W - METER_X - 16) / 2, 16),
                                  "One decibel.", lambda scope=scope, way=way: m.nudge_level(scope, way))
                             for half, (way, word) in enumerate(((-1, "down"), (1, "up")))]
            for i, name in enumerate(lanes.get(scope, ())):
                for run in self.fx_runs(scope, name, spans):
                    for x0, x1, values, s in run:
                        kids.append(item(("fx", scope, name, s.id, round(x0)), "button",
                                         f"{name} on {on}, {s.name}: {self.fx_words(values, spoken=True) or 'as it comes'}",
                                         QRectF(x0, top + i * LANE_H, x1 - x0, LANE_H),
                                         "An effect. Read-only. Pressing this selects the code that asks for it.",
                                         lambda scope=scope, name=name, s=s: self.pick_fx(scope, name, s)))
            rows.append(item(("fx rows", scope), "group", f"Effects on {on}", QRectF(0, top - 4, width, h + 4), kids=kids))
        rows.append(item(("add track",), "button", "Add a track", QRectF(ox, below, HEADER_W, 36),
                         press=lambda: m.pick_instrument(lambda name: m.add_track(name), self.mapToGlobal(self.centre()))))
        return rows

    def sync_access(self):
        if getattr(self.main, "ready", False):
            self.handles.sync(self.access_items)

    def locate(self, pos):
        """What is under a point: (kind, track, section, extra)."""
        ox, oy = self.offsets()
        x, y = pos.x() / Z, pos.y() / Z
        in_left, in_top = x - ox < HEADER_W, y - oy < HEADER_H
        track = section = None
        own_row, top = False, 0
        if not in_top:
            rows, below = self.layout()
            for t, ty, voices in rows:         # a voice's row counts as its track: that is where its code is
                if ty <= y < ty + ROW_H or any(vy <= y < vy + VOICE_H for _, vy in voices):
                    track, own_row, top = t, y < ty + ROW_H, ty
            lane = self.lane_at(y)
            if track is None and below <= y < below + 36 and in_left:
                return ("add track", None, None, None)
        end = HEADER_W
        if not in_left:
            for s, sx, w in self.section_spans():
                end = sx + w
                if sx <= x < end:
                    section = s
                    break
            else:
                if in_top and x < end + 110:
                    return ("add section", None, None, None)
        if in_left and in_top:
            return ("setup", None, None, None)
        if not in_top and lane:               # an effect's bar, or the row it is on
            return ("fx", None, section, lane)
        if in_left and track:
            lx, ly = x - ox, y - top
            if own_row and ROW_H - 30 <= ly <= ROW_H - 6 and 12 <= lx < 36:
                return ("mute", track, None, None)
            if own_row and ROW_H - 30 <= ly <= ROW_H - 6 and 40 <= lx < 64:
                return ("solo", track, None, None)
            if own_row and ly < 28 and lx >= HEADER_W - 28 and self.main.score.voices(track):
                return ("fold", track, None, None)
            return ("track", track, None, None)
        if in_top and section:
            sx = next(a for s, a, w in self.section_spans() if s is section)
            edge = abs(x - (sx + section.bars * self.ppb)) < 6
            return ("edge" if edge else "section", None, section, (x - sx) / self.ppb)
        if track and section:
            return ("cell", track, section, None)
        return ("none", None, None, None)

    # -- the bars to loop ------------------------------------------------------
    def loop_spans(self):
        """Where the loop is drawn: [(left, right)], from left to right. Sections that follow on in the song need not be
        beside each other here."""
        m, spans = self.main, self.section_spans()
        if not m.chosen_bars():
            s = m.sel_section()
            return [(x, x + w) for section, x, w in spans if section is s] if s else [(HEADER_W, max(HEADER_W, self.width() / Z))]
        (a, z), column, found = m.loop_range(), {s.id: (x, w) for s, x, w in spans}, []
        for part in m.score.parts:
            if part.start < z and part.end > a and part.section.id in column:
                (x, w), per = column[part.section.id], self.ppb / m.project.bar_beats(part.section)
                found.append((x + max(0.0, a - float(part.start)) * per, min(x + w, x + (min(z, float(part.end)) - float(part.start)) * per)))
        joined = []
        for x0, x1 in sorted(found):
            if joined and x0 <= joined[-1][1] + 0.01:
                joined[-1] = (joined[-1][0], max(x1, joined[-1][1]))
            else:
                joined.append((x0, x1))
        return joined

    def on_ruler(self, pos):
        """Whether a point is on the bar numbers, along the foot of the sections' headers."""
        ox, oy = self.offsets()
        x, y = pos.x() / Z, pos.y() / Z
        spans = self.section_spans()
        return HEADER_H - RULER_H <= y - oy < HEADER_H and x - ox >= HEADER_W and bool(spans) and x < spans[-1][1] + spans[-1][2]

    def bar_at(self, pos, anchor=None):
        """The bar of the song under a point, as Score.bars( ) gives it. A section stands here once however often it is
        played, so it is the playing that is sounding, or the first. With the bar a drag began on, it is as far towards
        the point as the song goes the same way as the arrangement: the next section must come next in the song too."""
        m, x = self.main, pos.x() / Z
        spans, score = self.section_spans(), m.score
        to, (section, sx, _) = next(((i, s) for i, s in reversed(list(enumerate(spans))) if x >= s[1]), (0, spans[0]))
        i = max(0, int((x - sx) / self.ppb))
        if anchor is None:
            beat = m.player.position if m.player and m.player.playing else None
            now = [part for part in (score.parts_at(beat) if beat is not None else []) if part.section is section]
            part = now[0] if now else score.first(section)
        else:
            part = anchor[2]
            at = next((n for n, s in enumerate(spans) if s[0] is part.section), to)
            way = 1 if to > at else -1
            while at != to:
                at += way
                after = next((other for other in score.parts if other.section is spans[at][0] and
                              (other.start == part.end if way > 0 else other.end == part.start)), None)
                if after is None:
                    i = 10 ** 6 if way > 0 else 0
                    break
                part = after
        mine = [bar for bar in score.bars() if bar[2] is part]
        return min(mine, key=lambda bar: abs(bar[3] - i)) if mine else None

    def loop_end_at(self, pos):
        """Which end of the chosen bars a point is on, 0 or 1, or None."""
        spans = self.loop_spans() if self.main.chosen_bars() else []
        if not spans or not self.on_ruler(pos):
            return None
        x, (first, last) = pos.x() / Z, self.main.chosen_bars()
        ends = []
        for which, (a, z, part, n, _) in enumerate((first, last)):
            sx = next((sx for s, sx, _ in self.section_spans() if s is part.section), None)
            if sx is not None:
                per = self.ppb / self.project.bar_beats(part.section)
                ends.append((abs(x - sx - ((z if which else a) - float(part.start)) * per), which))
        return min(ends)[1] if ends and min(ends)[0] <= 5 else None

    # -- painting --------------------------------------------------------------
    def update(self, *_):
        """Something has changed: everything is to be drawn afresh."""
        self.still = None
        super().update()

    def beat(self):
        """The beat to show, or None at rest. With reduced motion it moves once a beat."""
        now = self.main.player.position if self.main.player else None
        if now is None or not self.main.acc["motion"] or self.shown is None or int(now) != int(self.shown):
            self.shown = now
        return self.shown

    def heads_at(self, beat):
        """The playheads: (x, bar.beat within the section) for each section sounding at a beat."""
        heads, fine = [], Z * self.devicePixelRatioF() * 4       # it glides by quarters of a screen pixel
        if beat is not None:
            column = {s.id: (sx, w) for s, sx, w in self.section_spans()}
            for part in self.main.score.parts_at(beat):
                if part.section.id in column:
                    bpb, (sx, w) = self.project.bar_beats(part.section), column[part.section.id]
                    local = float(beat - part.start)
                    x = sx + (local / bpb * self.ppb) % max(w, 1)
                    heads.append((round(x * fine) / fine, f"{int(local // bpb) + 1}.{int(local % bpb) + 1}"))
        return heads

    def lit_now(self, beat):
        """In the board view, the tiles lit at a beat: they are part of the picture."""
        if beat is None or self.main.cell_text != "board":
            return None
        lit = {}
        for part in self.main.score.parts_at(beat):
            for t in self.project.tracks:
                met = set()
                lit[t.id, part.section.id] = (self.lit_cells(t, part.section, beat, met), met)
        return lit

    def meters(self, rows=None):
        """Where each meter in the headers is: {its name: its place}. rows: as layout( ) gives them, if that is known."""
        ox, _ = self.offsets()
        wide = HEADER_W - METER_X - 16
        rows = self.layout()[0] if rows is None else rows
        return {**{("track", t.id): QRectF(ox + METER_X, y + ROW_H - 12, wide, 3) for t, y, _ in rows},
                **{("bus", name): QRectF(ox + METER_X, y + 20, wide, 3) for name, y, _ in self.extra[1]}}

    def groove(self, y, level):
        """A fader in a header, its top at y: (its groove, where its handle is along it)."""
        ox, _ = self.offsets()
        g = QRectF(ox + METER_X, y, HEADER_W - METER_X - 16, 5)
        return g, g.x() + g.width() * min(level, 1.5) / 1.5

    def fader(self, track, top):
        """A track's fader in its header: (its groove, where its handle is along it)."""
        return self.groove(top + ROW_H - 24, track.gain)

    def bus_fader(self, name, top):
        """A bus's, above its meter as a track's is."""
        return self.groove(top + 8, self.project.bus_level(name))

    def faders(self, rows=None):
        """Every fader: [(a track's id or ("bus", its name), its groove, where its handle is, its colour)]."""
        rows = self.layout()[0] if rows is None else rows
        return ([(t.id, *self.fader(t, y), TRACK_COLOURS[i % len(TRACK_COLOURS)]) for i, (t, y, _) in enumerate(rows)]
                + [(("bus", name), *self.bus_fader(name, y), BUS_COLOURS[i % len(BUS_COLOURS)])
                   for i, (name, y, _) in enumerate(self.extra[1])])

    def handle_at(self, pos):
        """Whose fader handle is at a point, or None. Only the handle is taken hold of, so that pressing the
        header anywhere else selects what it is of and leaves its level alone."""
        x, y = pos.x() / Z, pos.y() / Z
        if y < self.offsets()[1] + HEADER_H:
            return None
        return next((key for key, g, at, _ in self.faders() if abs(x - at) <= 7 and g.y() - 6 <= y <= g.bottom() + 5), None)

    def on_handle(self, track, pos):
        return self.handle_at(pos) == track.id

    def fader_looks(self, key):
        """What a fader shows: its level, and whether that is being changed, so is written beside it."""
        return self.main.level_of(key), self.main.level_run == key

    def level_flag(self, key, g, at):
        """Where a level is written while it is changed, inside the header: above a track's handle, and under a bus's,
        which has nothing but its tracks' names there."""
        wide = QFontMetricsF(mono(10)).horizontalAdvance(fader_words(self.main.level_of(key))) + 10
        return QRectF(min(at - wide / 2, g.right() + 8 - wide), g.y() + (16 if isinstance(key, tuple) else -20), wide, 15)

    def picture_of(self):
        """What the picture depends on that can change without update( ) being called."""
        ox, oy = self.offsets()
        size = self.scroll.viewport().size()
        return ox, oy, size.width(), size.height(), self.width(), self.height(), Z, self.devicePixelRatioF(), self.hasFocus()

    def frame(self):
        """Many times a second: draw what has moved since the last frame, and only that."""
        if not self.isVisible():
            return
        beat = self.beat()
        if self.still is None or self.still_of != self.picture_of() or self.still_lit != self.lit_now(beat):
            return self.update()
        self.heads = self.heads_at(beat)
        was, had = self.drawn
        region, fine = QRegion(), Z * self.devicePixelRatioF()
        rows, top = self.layout()[0], self.offsets()[1]
        foot = top + self.scroll.viewport().height() / Z        # what is scrolled out of sight is let be

        def redraw(r):
            nonlocal region
            region = region.united(QRect(int(r.x() * Z) - 2, int(r.y() * Z) - 2, int(r.width() * Z) + 5, int(r.height() * Z) + 5))
        if self.heads != was:
            _, oy = self.offsets()
            for x, label in was + self.heads:
                redraw(QRectF(x - 4, HEADER_H, 8, self.height() / Z))
                redraw(QRectF(x - 2, oy + HEADER_H - 16, 14 + 9 * len(label), 15))
        for key, r in self.meters(rows).items():
            if top < r.bottom() + 3 and r.y() - 3 < foot and had.get(key) != meter_ends(self.main.level(key), r.width(), fine):
                redraw(r)
        for key, g, _, _ in self.faders(rows):
            if not top < g.y() + 40 or not g.y() - 30 < foot:
                continue
            looks = self.fader_looks(key)
            if had.get(("fader", key)) != looks:        # all across its header, as the handle and the figure by it both move
                redraw(QRectF(self.offsets()[0] + 8, g.y() - 24, HEADER_W - 12, 58 if isinstance(key, tuple) else 40))
        if not region.isEmpty():
            self.moving = True
            super().update(region)

    @painted
    def paintEvent(self, e, p):
        moving, self.moving = self.moving, False
        of = self.picture_of()
        if not moving or self.still is None or self.still_of != of:     # not asked for by frame(): anything may have changed
            size, fine = self.scroll.viewport().size(), self.devicePixelRatioF()
            self.still = QPixmap(max(1, round(size.width() * fine)), max(1, round(size.height() * fine)))
            self.still.setDevicePixelRatio(fine)
            self.still.fill(QColor(BG))
            self.still_of, beat = of, self.beat()
            self.still_lit, self.heads = self.lit_now(beat), self.heads_at(beat)
            q = QPainter(self.still)
            try:
                q.translate(-self.scroll.horizontalScrollBar().value(), -self.scroll.verticalScrollBar().value())
                self.draw_still(q, beat)
            finally:
                q.end()
        p.drawPixmap(self.scroll.horizontalScrollBar().value(), self.scroll.verticalScrollBar().value(), self.still)
        self.draw_moving(p, e.region())

    def draw_moving(self, p, region):
        """The playheads and the meters, over the picture of the rest: those that are in the region being painted."""
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(Z, Z)
        ox, oy = self.offsets()
        wide, high = self.width() / Z, self.height() / Z
        rows, bottom = self.layout()
        p.save()
        p.setClipRect(QRectF(ox + HEADER_W, oy + HEADER_H, wide, high), Qt.IntersectClip)      # under the headers
        for px, _ in self.heads:
            glow = QColor(ACCENT)
            glow.setAlpha(50)
            p.setPen(QPen(glow, 6))
            p.drawLine(QPointF(px, HEADER_H), QPointF(px, bottom))
            p.setPen(QPen(QColor(ACCENT), 2))
            p.drawLine(QPointF(px, HEADER_H), QPointF(px, bottom))
        p.restore()
        p.save()
        p.setClipRect(QRectF(ox + HEADER_W, oy, wide, HEADER_H), Qt.IntersectClip)
        for px, label in self.heads:        # the playhead's flag: bar . beat
            p.setFont(mono(10))
            flag = QRectF(px - 1, oy + HEADER_H - 15, p.fontMetrics().horizontalAdvance(label) + 9, 13)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ACCENT))
            p.drawRoundedRect(flag, 2, 2)
            p.setPen(QColor("#15161a"))
            p.drawText(flag, Qt.AlignCenter, label)
        p.restore()
        p.setClipRect(QRectF(ox, oy + HEADER_H, HEADER_W, high), Qt.IntersectClip)
        ends = dict(self.drawn[1])          # of those that are not drawn now, what was drawn last is still there

        def shows(r):
            return region.intersects(QRect(int(r.x() * Z) - 3, int(r.y() * Z) - 3, int(r.width() * Z) + 7, int(r.height() * Z) + 7))
        for key, r in self.meters(rows).items():
            if shows(r):
                level = self.main.level(key)
                draw_meter(p, r, level)
                ends[key] = meter_ends(level, r.width(), Z * self.devicePixelRatioF())
        for key, g, at, hue in self.faders(rows):
            if shows(QRectF(ox + 8, g.y() - 24, HEADER_W - 12, 58 if isinstance(key, tuple) else 40)):
                self.draw_fader(p, key, g, at, QColor(hue))
                ends["fader", key] = self.fader_looks(key)
        self.drawn = (list(self.heads), ends)

    def draw_fader(self, p, key, g, at, hue):
        """The level a track or a bus is set to, with a handle to drag. Its meter goes under it."""
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(LINE))
        p.drawRoundedRect(g, 2, 2)
        p.setBrush(hue)
        p.drawRoundedRect(QRectF(g.x(), g.y(), at - g.x(), 5), 2, 2)
        p.setPen(QPen(QColor(PANEL), 1))
        p.setBrush(QColor(TEXT))
        p.drawRoundedRect(QRectF(at - 3, g.y() - 3.5, 6, 12), 2, 2)
        level, changing = self.fader_looks(key)
        if changing:
            flag = self.level_flag(key, g, at)
            p.setPen(QPen(QColor(LINE), 1))
            p.setBrush(QColor(BG))
            p.drawRoundedRect(flag, 3, 3)
            p.setPen(QColor(TEXT))
            p.setFont(mono(10))
            p.drawText(flag, Qt.AlignCenter, fader_words(level))

    def draw_still(self, p, now):
        """Everything but the playheads, the meters and the faders. now: the beat sounding, or None."""
        p.setRenderHint(QPainter.Antialiasing)
        ox, oy = self.offsets()
        view = QSizeF(self.scroll.viewport().size()) / Z
        p.scale(Z, Z)
        proj, sel = self.project, self.main.selection
        self.boards = {}
        spans = self.section_spans()
        small, tiny, bold = QFont(self.font()), mono(10), QFont(self.font())
        small.setPointSize(11)
        bold.setPointSize(13)
        bold.setBold(True)
        code_font = mono(11)
        char_w = QFontMetricsF(code_font).horizontalAdvance("0")

        if self.trim_memo is None:          # worked out once per change, not on every repaint
            self.trim_memo = {t.id: self.main.score.trims(t) for t in proj.tracks}
        trims = self.trim_memo
        firsts = {}                      # each section's first playing in the form
        for part in self.main.score.parts:
            firsts.setdefault(part.section.id, part)
        column = {s.id: (sx, w) for s, sx, w in spans}
        rows_at, below = self.layout()
        for ti, (track, y, voice_rows) in enumerate(rows_at):
            colour = QColor(TRACK_COLOURS[ti % len(TRACK_COLOURS)])
            audible = proj.audible(track)
            for voice, vy in voice_rows:        # a voice's own row: its notes and its mistakes, nothing to edit
                if vy + VOICE_H < oy or vy > oy + view.height():
                    continue
                for s, sx, w in spans:
                    if sx + w < ox or sx > ox + view.width():
                        continue
                    r = QRectF(sx + 1, vy + 1, w - 2, VOICE_H - 2)
                    res = self.main.score.result(voice, s)
                    fill = QColor(colour)
                    fill.setAlpha(30 if audible else 15)
                    p.setPen(Qt.NoPen)
                    p.setBrush(fill)
                    p.drawRoundedRect(r, 5, 5)
                    tint, box = colour.lighter(135) if audible else QColor(DIM), r.adjusted(4, 4, -4, -4)
                    self.draw_roll(p, box, self.draw_waves(p, box, s, res.events, proj.section_beats(s), tint), proj.section_beats(s), tint)
                    if res.error:
                        p.setBrush(Qt.NoBrush)
                        p.setPen(QPen(QColor(BAD), 1.5))
                        p.drawRoundedRect(r, 5, 5)
                        badge(p, r.right() - 16, r.y() + 4)
            if y + ROW_H < oy or y > oy + view.height():
                continue
            for s, sx, w in spans:
                if sx + w < ox or sx > ox + view.width():
                    continue
                r = QRectF(sx + 1, y + 1, w - 2, ROW_H - 2)
                res = self.main.score.result(track, s)
                more = [] if voice_rows else self.main.score.voiced(track, s)[0]      # folded: its voices' notes share the cell
                code = proj.cell(track, s)
                chosen = sel == ("cell", track.id, s.id)
                fill = QColor(colour)
                fill.setAlpha(82 if code.strip() else 46 if res.rule else 16)
                if not audible:
                    fill.setAlpha(fill.alpha() // 2)
                p.setPen(Qt.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(r, 5, 5)
                p.save()
                p.setClipRect(r)
                self.draw_running(p, r, track, s, not code.strip() and not res.rule, colour.lighter(120) if audible else QColor(DIM), small)
                grid, starts = lang.board(track.code, code) if self.main.cell_text == "board" else ((), ())
                if grid:                    # the cell's grid of operations, playheads lit, with its notes beneath
                    tag = ("↳ rule" if r.width() >= 170 else "↳") if res.rule else ""
                    keep = QFontMetricsF(small).horizontalAdvance(tag) + 10 if tag else 0     # room for the tag beside the board
                    met = set()
                    mine = sel == ("cell", track.id, s.id)
                    inside = self.tile and self.tile[:2] == (track.id, s.id) and mine
                    drag = self.tile_drag
                    band = self.draw_board(p, r, grid, starts, colour, self.lit_cells(track, s, now, met), audible, res.rule,
                                           keep, self.shared_tiles(s, w - 2), met,
                                           self.tile[2:] if inside else self.main.cells.cur if mine and not res.rule else None,
                                           drag[5] if drag and drag[5] and (drag[0], drag[1]) == (track, s) else None)
                    self.boards[(track.id, s.id)] = (*self.board_at, res.rule, starts)
                    if tag:                 # nothing written here: it is the track's rule, tagged and a little fainter
                        p.setFont(small)
                        p.setPen(QColor(DIM))
                        p.drawText(QRectF(r.x(), r.y() + 4, r.width() - 6, 14), Qt.AlignRight | Qt.AlignVCenter, tag)
                        p.setOpacity(0.75 if audible else 0.4)
                    self.draw_sound(p, band.adjusted(4, 0, -4, -3), track, s, res.events + more, proj.section_beats(s),
                                   colour.lighter(120) if audible else QColor(DIM))
                    p.setOpacity(1.0)
                elif code.strip():
                    show = self.main.cell_text
                    events, beats = res.events + more, proj.section_beats(s)
                    band = r                # where the notes and the level line are drawn
                    if show in ("over", "code"):       # code on a dark panel at the top, notes in their own band below
                        rows = [ln for ln in code.strip("\n").split("\n")][:3]
                        block = 6 + len(rows) * LINE_H
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(14, 15, 19, 215))
                        p.drawRoundedRect(QRectF(r.x() + 3, r.y() + 3, r.width() - 6, block), 4, 4)
                        p.setOpacity(1.0 if audible else 0.55)
                        p.setFont(code_font)
                        for li, line in enumerate(rows):
                            x = r.x() + 9
                            for text, tint in coloured(line[:int(r.width() // char_w) + 1]):
                                p.setPen(QColor(tint))
                                p.drawText(QPointF(x, r.y() + 3 + LINE_H * (li + 1) - 2), text)
                                x += char_w * len(text)
                        p.setOpacity(1.0)
                        band = QRectF(r.x(), r.y() + block + 6, r.width(), r.height() - block - 8)
                        self.draw_sound(p, band.adjusted(4, 0, -4, -2), track, s, events, beats, colour.lighter(120) if audible else QColor(DIM))
                        events = []
                    lines = []
                    if show == "caption":
                        first = code.strip().split("\n")[0].strip()
                        lines = [first[2:].strip()] if first.startswith("//") and first[2:].strip() else []
                    p.setFont(small)
                    p.setPen(QColor(255, 255, 255, 215))
                    for li, line in enumerate(lines):
                        p.drawText(QPointF(r.x() + 8, r.y() + 16 + li * 12), line)
                    top = 24 if lines else 6
                    if events or show not in ("over", "code") and proj.audio.get((track.id, s.id)):
                        band = QRectF(r.x(), r.y() + top, r.width(), r.height() - top - 2)
                        self.draw_sound(p, band.adjusted(4, 0, -4, -4), track, s, events, beats, colour.lighter(120) if audible else QColor(DIM))
                elif res.rule:              # nothing written here: the track's rule plays, drawn fainter and tagged
                    p.setFont(small)
                    p.setPen(QColor(DIM))
                    p.drawText(QPointF(r.x() + 8, r.y() + 16), "↳ rule")
                    band = QRectF(r.x(), r.y() + 24, r.width(), r.height() - 26)
                    p.setOpacity(0.75 if audible else 0.4)
                    self.draw_sound(p, band.adjusted(4, 0, -4, -4), track, s, res.events + more, proj.section_beats(s),
                                   colour.lighter(120) if audible else QColor(DIM))
                    p.setOpacity(1.0)
                else:
                    band = r
                    if proj.audio.get((track.id, s.id)):        # its code has been cleared, and its audio still plays
                        self.draw_sound(p, r.adjusted(4, 24, -4, -4), track, s, [], proj.section_beats(s), colour.lighter(120) if audible else QColor(DIM))
                order = [t.name for t in proj.tracks]
                crossed = sorted({v[3] for v in res.visits}, key=lambda n: order.index(n) if n in order else len(order)) \
                    if not res.error else []
                if (res.reads or crossed) and not res.error:         # this cell is made from others, or walks their boards
                    p.setFont(small)
                    words = "   ".join(filter(None, ["⇠ " + ", ".join(res.reads) if res.reads else "",
                                                     "⇅ " + ", ".join(crossed) if crossed else ""]))
                    wide = p.fontMetrics().horizontalAdvance(words)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(0, 0, 0, 120))
                    p.drawRoundedRect(QRectF(r.right() - wide - 14, r.bottom() - 19, wide + 10, 16), 4, 4)
                    p.setPen(QColor(TEXT))
                    p.drawText(QPointF(r.right() - wide - 9, r.bottom() - 7), words)
                if proj.take(track, s):         # not the first take of its chance
                    p.setFont(small)
                    words = f"take {proj.take(track, s) + 1}"
                    wide = p.fontMetrics().horizontalAdvance(words)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(0, 0, 0, 120))
                    p.drawRoundedRect(QRectF(r.x() + 4, r.bottom() - 19, wide + 10, 16), 4, 4)
                    p.setPen(QColor(TEXT))
                    p.drawText(QPointF(r.x() + 9, r.bottom() - 7), words)
                if res.metres and not res.error:        # bars of its own: their lines, in its own colour
                    whole = float(proj.section_beats(s))
                    p.setPen(QPen(QColor(colour.lighter(150).red(), colour.lighter(150).green(), colour.lighter(150).blue(), 150 if audible else 70), 1))
                    for at in lang.bar_lines(res.metres, whole):
                        bx = sx + at / whole * w
                        p.drawLine(QPointF(bx, r.y() + 2), QPointF(bx, r.bottom() - 2))
                        p.drawLine(QPointF(bx, r.y() + 2), QPointF(bx + 4, r.y() + 2))
                if trims.get(track.id) and s.id in firsts:
                    self.draw_trim(p, band, trims[track.id], float(firsts[s.id].start), proj.section_beats(s))
                self.draw_audio_tag(p, r, track, s, small, res.error)
                p.restore()
                if res.error or chosen:
                    p.setBrush(Qt.NoBrush)
                    thick = (3 if self.hasFocus() else 2) if chosen else 1.5      # heavier while the keys are here
                    p.setPen(QPen(QColor(BAD if res.error and not chosen else ACCENT), thick,
                                  Qt.SolidLine if not res.error or not chosen else Qt.DashLine))
                    if res.error and chosen:
                        p.setPen(QPen(QColor(BAD), thick))
                    p.drawRoundedRect(r, 5, 5)
                    if res.error:
                        badge(p, r.right() - 16, r.y() + 4)

        self.draw_effects(p, spans, ox, oy, view, tiny)

        # bar lines over the cells
        bottom = below
        for s, sx, w in spans:
            for b in range(1, s.bars):
                p.setPen(QPen(QColor(255, 255, 255, 20), 1))
                p.drawLine(QPointF(sx + b * self.ppb, HEADER_H + 2), QPointF(sx + b * self.ppb, bottom - 2))

        # the looped stretch: everything outside it is dimmed
        loop, looped = self.main.loop_box.isChecked(), self.loop_spans()
        if loop:
            shade, edge = QColor(0, 0, 0, 110), float(HEADER_W)
            for x0, x1 in [*looped, (max(edge, self.width() / Z),) * 2]:
                p.fillRect(QRectF(edge, HEADER_H, max(0.0, x0 - edge), bottom - HEADER_H), shade)
                edge = x1
            p.setPen(QPen(QColor(ACCENT), 1, Qt.DashLine))
            for x in (x for x0, x1 in looped for x in (x0 + 1, x1 - 1)):
                p.drawLine(QPointF(x, HEADER_H), QPointF(x, bottom))

        # section headers, pinned to the top
        p.fillRect(QRectF(ox, oy, view.width(), HEADER_H), QColor(BG))
        bar_no = 1
        for s, sx, w in spans:
            r = QRectF(sx + 1, oy + 1, w - 2, HEADER_H - 3)
            chosen = sel[0] == "section" and sel[1] == s.id
            p.setPen(QPen(QColor(ACCENT), 2) if chosen else Qt.NoPen)
            p.setBrush(QColor(PANEL))
            p.drawRoundedRect(r, 5, 5)
            wash = QColor(SECTION_COLOURS[proj.sections.index(s) % len(SECTION_COLOURS)])
            wash.setAlpha(58)
            p.setPen(Qt.NoPen)
            p.setBrush(wash)
            p.drawRoundedRect(r, 5, 5)
            p.save()
            p.setClipRect(r)
            p.setPen(Qt.NoPen)                 # the section's colour, as in the form strip
            p.setBrush(QColor(SECTION_COLOURS[proj.sections.index(s) % len(SECTION_COLOURS)]))
            p.drawRoundedRect(QRectF(r.x() + 8, r.y() + 8, 9, 9), 2, 2)
            p.setPen(QColor(TEXT))
            p.setFont(bold)
            p.drawText(QPointF(r.x() + 23, r.y() + 18), s.name)
            p.setFont(small)
            p.setPen(QColor(DIM))
            label = f"{s.bars} bar{'s' if s.bars != 1 else ''}" + (f" in {s.beats:g}" if s.beats else "")
            p.drawText(QPointF(r.x() + 8, r.y() + 35), label)
            if self.main.ear and s.cue.get("address"):
                label += " · " + s.cue["address"]
                p.drawText(QPointF(r.x() + 8, r.y() + 35), label)
            wide, state = p.fontMetrics().horizontalAdvance(label), self.main.cue_words(s)
            if state:
                p.setPen(QColor(ACCENT))
                p.drawText(QPointF(r.x() + 8 + wide, r.y() + 35), " · " + state)
                wide += p.fontMetrics().horizontalAdvance(" · " + state)
            self.draw_code(p, r.x() + 16 + wide, r.y() + 35, s.code, code_font, char_w)
            p.setFont(tiny)
            for b in range(s.bars):
                bx = sx + b * self.ppb
                p.setPen(QColor(LINE))
                p.drawLine(QPointF(bx, oy + HEADER_H - 9), QPointF(bx, oy + HEADER_H - 3))
                if self.ppb >= 34 or b % 4 == 0:
                    p.setPen(QColor(DIM))
                    p.drawText(QPointF(bx + 3, oy + HEADER_H - 5), str(bar_no + b))
            p.restore()
            bar_no += s.bars
        end = spans[-1][1] + spans[-1][2] if spans else HEADER_W
        p.setPen(QColor(DIM))
        p.setFont(small)
        p.drawText(QRectF(end + 8, oy, 100, HEADER_H), Qt.AlignVCenter, "+ section")
        if loop or self.main.chosen_bars():     # a bar along the ruler marks the loop, grey while it is off
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ACCENT if loop else FAINT))
            for x0, x1 in looped:
                p.drawRoundedRect(QRectF(x0 + 2, oy + HEADER_H - 3, max(2.0, x1 - x0 - 4), 3), 1.5, 1.5)

        # track headers, pinned to the left
        p.fillRect(QRectF(ox, oy + HEADER_H, HEADER_W, view.height()), QColor(BG))
        for ti, (track, y, voice_rows) in enumerate(rows_at):
            r = QRectF(ox + 1, y + 1, HEADER_W - 3, ROW_H - 2)
            chosen = sel[0] == "track" and sel[1] == track.id
            p.setPen(QPen(QColor(ACCENT), 2) if chosen else Qt.NoPen)
            p.setBrush(QColor(PANEL))
            p.drawRoundedRect(r, 5, 5)
            hue = QColor(TRACK_COLOURS[ti % len(TRACK_COLOURS)])
            wash = QColor(hue)
            wash.setAlpha(40)
            p.setPen(Qt.NoPen)
            p.setBrush(wash)
            p.drawRoundedRect(r, 5, 5)
            p.setBrush(hue)
            p.drawRoundedRect(QRectF(ox + 1, y + 1, 6, ROW_H - 2), 2, 2)
            p.setPen(hue.lighter(125))
            p.setFont(bold)
            p.drawText(QRectF(ox + 13, y + 6, HEADER_W - 22, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(track.name, Qt.ElideRight, HEADER_W - 24))
            p.setFont(small)
            known = track.instrument in self.main.library
            p.setPen(QColor(DIM if known else BAD))
            p.drawText(QRectF(ox + 13, y + 28, HEADER_W - 22, 16), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(
                           track.instrument + ("" if voice_rows else
                                               "".join(" + " + v.name for v in self.main.score.voices(track))),
                           Qt.ElideRight, HEADER_W - 24))
            if self.main.score.voices(track):       # fold or unfold its voices
                p.setPen(QColor(TEXT))
                p.setFont(bold)
                p.drawText(QRectF(ox + HEADER_W - 26, y + 5, 20, 22), Qt.AlignCenter, "▾" if voice_rows else "▸")
                p.setFont(small)
            for voice, vy in voice_rows:
                vr = QRectF(ox + 1, vy + 1, HEADER_W - 3, VOICE_H - 2)
                wash = QColor(TRACK_COLOURS[ti % len(TRACK_COLOURS)])
                wash.setAlpha(22)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(PANEL))
                p.drawRoundedRect(vr, 5, 5)
                p.setBrush(wash)
                p.drawRoundedRect(vr, 5, 5)
                p.setPen(QColor(TRACK_COLOURS[ti % len(TRACK_COLOURS)]).lighter(125))
                p.drawText(QRectF(ox + 22, vy + 6, HEADER_W - 32, 20), Qt.AlignLeft | Qt.AlignVCenter,
                           p.fontMetrics().elidedText("↳ " + voice.name, Qt.ElideRight, HEADER_W - 34))
                p.setPen(QColor(DIM))
                p.drawText(QRectF(ox + 22, vy + 27, HEADER_W - 32, 18), Qt.AlignLeft | Qt.AlignVCenter,
                           p.fontMetrics().elidedText(f"voice of {track.name}", Qt.ElideRight, HEADER_W - 34))
            p.save()
            p.setClipRect(r.adjusted(0, 0, -4, 0))
            self.draw_code(p, ox + 13, y + 60, track.code, code_font, char_w)
            p.restore()
            for label, on, bx, tint in (("M", track.mute, 12, "#e0a040"), ("S", track.solo, 40, "#60b0e0")):
                b = QRectF(ox + bx, y + ROW_H - 28, 24, 20)
                p.setPen(Qt.NoPen)
                p.setPen(QPen(QColor(TEXT), 1.5) if on else QPen(QColor(LINE), 1))      # lit, and ringed: not colour alone
                p.setBrush(QColor(tint) if on else QColor(RAISED))
                p.drawRoundedRect(b, 4, 4)
                p.setPen(QColor("#111" if on else DIM))
                p.drawText(b, Qt.AlignCenter, label)
        self.draw_effect_headers(p, rows_at, ox, small, bold)
        p.setPen(QColor(DIM))
        p.setFont(small)
        p.drawText(QRectF(ox + 13, below, HEADER_W, 36), Qt.AlignVCenter, "+ track")

        # the corner: project setup
        p.fillRect(QRectF(ox, oy, HEADER_W, HEADER_H), QColor(BG))
        r = QRectF(ox + 1, oy + 1, HEADER_W - 3, HEADER_H - 3)
        p.setPen(QPen(QColor(ACCENT), 2) if sel[0] == "setup" else Qt.NoPen)
        p.setBrush(QColor(RAISED))
        p.drawRoundedRect(r, 5, 5)
        p.setPen(QColor(TEXT))
        p.setFont(bold)
        p.drawText(QPointF(r.x() + 10, r.y() + 17), "setup" + ("  ƒ" if proj.setup.strip() else ""))
        p.setFont(small)
        p.setPen(QColor(DIM))
        p.drawText(QPointF(r.x() + 10, r.y() + 32), f"{proj.tempo:g} bpm · {proj.beats_per_bar}/4")


    @staticmethod
    def fx_words(values, before=None, spoken=False):
        """An effect's settings in a few words; given the settings before, only what changed."""
        def number(x):
            return x if isinstance(x, str) else f"{round(x, 3):g}"         # by: is a track's name
        return (", " if spoken else " · ").join(
            f"{k} " + ((" to " if spoken else "→").join(number(x) for x in (v[0], v[-1])) if isinstance(v, tuple) else number(v))
            for k, v in values.items() if before is None or before.get(k) != v)

    def shapers(self, scope, name, section=None):
        """The names of the tracks an effect listens to with by:, over the song or in one section."""
        return list(dict.fromkeys(v["by"] for sid, _, _, v in self.fx()[1].get((scope, name), ())
                                  if v.get("by") and (section is None or sid == section.id)))

    def fx_runs(self, scope, name, spans):
        """An effect's bars across the sections, joined where they touch: [[(x from, x to, settings, section), ...], ...]."""
        column = {s.id: (s, sx, w) for s, sx, w in spans}
        pieces = sorted(((column[sid][1] + a * column[sid][2], column[sid][1] + b * column[sid][2], v, column[sid][0])
                         for sid, a, b, v in self.fx()[1].get((scope, name), ()) if sid in column), key=lambda x: x[:2])
        runs = []
        for piece in pieces:
            if runs and abs(piece[0] - runs[-1][-1][1]) < 0.5:
                runs[-1].append(piece)
            else:
                runs.append([piece])
        return runs

    def draw_effects(self, p, spans, ox, oy, view, font):
        """The bars: one row of them for each effect on a track, a bus or the song, named and coloured by kind."""
        lanes = self.fx()[0]
        band, bus_rows, song = self.extra
        end = spans[-1][1] + spans[-1][2] if spans else HEADER_W
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 9))
        for y, h in [(y, h) for _, y, h in bus_rows] + ([song] if song else []):      # these rows have no cells behind them
            p.drawRoundedRect(QRectF(HEADER_W + 1, y + 1, end - HEADER_W - 2, h - 2), 5, 5)
        left = ox + HEADER_W
        p.setFont(font)
        fm = p.fontMetrics()
        for scope, top, _ in self.lane_tops():
            quiet = scope[0] == "track" and not any(        # a silent track's, or a sound with no out, which passes none
                t.id == scope[1] and self.project.audible(t) and getattr(self.main.library.get(t.instrument), "routed", True)
                for t in self.project.tracks)
            for i, name in enumerate(lanes.get(scope, ())):
                y = top + i * LANE_H
                if y + LANE_H < oy or y > oy + view.height():
                    continue
                colour = QColor(FX_COLOURS[FX_FAMILY.get(name, "")])
                fill, edge = QColor(colour), QColor(colour)
                fill.setAlpha(30 if quiet else 66)
                edge.setAlpha(110 if quiet else 215)
                for run in self.fx_runs(scope, name, spans):
                    if run[-1][1] < ox or run[0][0] > ox + view.width():
                        continue
                    r = QRectF(run[0][0] + 1, y + 1, run[-1][1] - run[0][0] - 2, LANE_H - 3)
                    p.setPen(QPen(edge, 1))
                    p.setBrush(fill)
                    p.drawRoundedRect(r, 4, 4)
                    before = None
                    for k, (x0, x1, values, _) in enumerate(run):
                        moved = next((v for v in values.values() if isinstance(v, tuple) and max(v) > min(v)), None)
                        if moved:               # a setting that sweeps: its shape, drawn along the bar
                            lo, hi = min(moved), max(moved)
                            under = QColor(colour)
                            under.setAlpha(40 if quiet else 95)
                            p.setPen(Qt.NoPen)
                            p.setBrush(under)           # filled, so the words over it stay readable
                            p.drawPolygon(QPolygonF([QPointF(x0 + 2, y + LANE_H - 3)] + [
                                QPointF(x0 + 2 + j / (len(moved) - 1) * (x1 - x0 - 4),
                                        y + LANE_H - 4 - (v - lo) / (hi - lo) * (LANE_H - 7)) for j, v in enumerate(moved)]
                                + [QPointF(x1 - 2, y + LANE_H - 3)]))
                        fresh = before is None or values != before
                        if k and fresh:         # its settings change here
                            p.setPen(QPen(edge, 1))
                            p.drawLine(QPointF(x0, y + 3), QPointF(x0, y + LANE_H - 5))
                        if fresh or x0 < left < x1:         # named where it starts, and again at the left edge once that scrolls off
                            named = before is None or x0 < left < x1
                            words = (name + "  " if named else "") + self.fx_words(values, None if named else before)
                            x = max(x0, left) + 6
                            room = next((q[0] for q in run[k + 1:] if q[2] != values), run[-1][1]) - x - 4      # until it changes
                            if room > 16:
                                p.setPen(QColor(TEXT) if not quiet else QColor(DIM))
                                p.drawText(QRectF(x, y, room, LANE_H - 2), Qt.AlignLeft | Qt.AlignVCenter,
                                           fm.elidedText(words, Qt.ElideRight, int(room)))
                        before = values

    def draw_effect_headers(self, p, rows_at, ox, small, bold):
        """Beside the bars: what each row of them is on, and a bracket joining a bus to its tracks."""
        lanes, _, buses = self.fx()
        band, bus_rows, song = self.extra
        tops = {t.id: y for t, y, _ in rows_at}
        p.setFont(small)
        for tid, y in band.items():
            p.setPen(QColor(DIM))
            p.drawText(QRectF(ox + 13, y, HEADER_W - 40, len(lanes["track", tid]) * LANE_H + 4), Qt.AlignLeft | Qt.AlignVCenter, "↳ effects")
        for i, (name, y, h) in enumerate(bus_rows):
            hue = QColor(BUS_COLOURS[i % len(BUS_COLOURS)])
            members = buses.get(name, [])
            self.effect_header(p, ox, y, h, hue, name, "bus of " + ", ".join(t.name for t in members) if members else "bus with no tracks",
                               small, bold, METER_X - 19)
            if members:                 # the bracket: down the edge of the headers, with a mark at each of its tracks
                x = ox + HEADER_W - 7 - 6 * (i % 4)
                p.setPen(QPen(hue, 2))
                p.drawLine(QPointF(x, tops[members[0].id] + ROW_H / 2), QPointF(x, y + h / 2))
                p.setPen(Qt.NoPen)
                p.setBrush(hue)
                for t in members:
                    p.drawEllipse(QPointF(x, tops[t.id] + ROW_H / 2), 3.5, 3.5)
                p.drawEllipse(QPointF(x, y + h / 2), 3.5, 3.5)
        if song:
            self.effect_header(p, ox, song[0], song[1], QColor(TEXT), "song", "everything together", small, bold)

    @staticmethod
    def effect_header(p, ox, y, h, hue, name, about, small, bold, room=HEADER_W - 30):
        r = QRectF(ox + 1, y + 1, HEADER_W - 3, h - 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(PANEL))
        p.drawRoundedRect(r, 5, 5)
        p.setBrush(hue)
        p.drawRoundedRect(QRectF(ox + 1, y + 1, 6, h - 2), 2, 2)
        p.setPen(hue)
        p.setFont(bold)
        p.drawText(QRectF(ox + 13, y + 4, room + 2, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(name, Qt.ElideRight, room))
        p.setPen(QColor(DIM))
        p.setFont(small)
        p.drawText(QRectF(ox + 13, y + 24, HEADER_W - 28, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(about, Qt.ElideRight, HEADER_W - 30))

    @staticmethod
    def draw_code(p, x, y, code, font, char_w):
        """The first working line of a header's code, coloured, on one line."""
        line = next((ln.strip() for ln in code.split("\n") if ln.strip() and not ln.strip().startswith("//")), "")
        p.setFont(font)
        for text, tint in coloured(line[:80]):
            p.setPen(QColor(tint))
            p.drawText(QPointF(x, y), text)
            x += char_w * len(text)

    @staticmethod
    def draw_trim(p, r, segments, start, length):
        """The track's gain( ) curve across one cell: the top edge is 0 dB, the bottom -60."""
        count = max(2, int(r.width() // 6))
        levels = [Score.trim_at(segments, start + length * i / (count - 1) - (1e-6 if i == count - 1 else 0))
                  for i in range(count)]
        if all(abs(v) < 0.05 for v in levels):
            return
        points = [QPointF(r.x() + r.width() * i / (count - 1),
                          r.y() + 3 + (r.height() - 6) * min(1.0, max(0.0, -v / 60)))
                  for i, v in enumerate(levels)]
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 150), 1.3))
        p.drawPolyline(points)

    def shared_tiles(self, section, width):
        """In a section where playheads cross between tracks, every board uses one tile width, so columns line up
        down the section. None where nothing crosses."""
        key = (section.id, width)
        if self.tiles_key.get(section.id) == key:
            return self.tiles.get(section.id)
        proj, widths, crossing = self.main.project, [], False
        for track in proj.tracks:
            res = self.main.score.result(track, section)
            crossing = crossing or bool(res.visits)
            rows, _ = lang.board(track.code, proj.cell(track, section))
            if rows:
                th = max(4.0, min(20.0, (ROW_H - 2 - 35) / len(rows)))
                widths.append(self.tile_width(QRectF(0, 0, width, ROW_H - 2), rows, th, 34 if res.rule else 0))
        self.tiles_key[section.id] = key
        self.tiles[section.id] = min(widths) if crossing and widths else None
        return self.tiles[section.id]

    def lit_cells(self, track, section, beat, together=None):
        """Where playheads stand on a cell's board at this beat of the song: {(column, row): its own playhead's
        number, or the colour of the track whose playhead has crossed onto it}. The cells holding more than
        one playhead are added to together, when a set is given."""
        if beat is None:
            return {}
        part = next((q for q in self.main.score.parts_at(beat) if q.section is section), None)
        if part is None:
            return {}
        local, lit, score, on = float(beat - part.start), {}, self.main.score, {}
        if part.plays(track):
            res = score.result(track, section, part)
            if not res.error:
                i = bisect.bisect_right(res.trace, (local, float("inf")))
                for at, until, head, _, _, x, y in reversed(res.trace[max(0, i - 400):i]):
                    if until > local and x is not None:
                        lit.setdefault((x, y), head)
                        on.setdefault((x, y), set()).add(head)
        key = (section.id, part.start, part.key)
        if key not in self.visitors:        # which tracks' playheads leave their own boards in this part: found once
            self.visitors[key] = [
                (QColor(TRACK_COLOURS[ti % len(TRACK_COLOURS)]), other, res.visits)
                for ti, other in enumerate(self.main.project.tracks) if part.plays(other)
                for res in [score.result(other, section, part)] if res.visits and not res.error]
        for colour, other, visits in self.visitors[key]:
            if other is not track:
                i = bisect.bisect_right(visits, (local, float("inf")))
                for at, until, head, name, x, y in reversed(visits[max(0, i - 400):i]):
                    if until > local and name == track.name:
                        lit[(x, y)] = colour
                        on.setdefault((x, y), set()).add((other.id, head))
        if together is not None:
            together.update(cell for cell, who in on.items() if len(who) > 1)
        return lit

    PLAYS = re.compile(r"(?:[A-Za-z_]\w*\s*:\s*)?(note|emit|chord|play|flow|steps|phrase)\b")

    @staticmethod
    def tile_width(r, rows, th, keep=0, pad=5):
        fm = QFontMetricsF(mono(9 if th >= 15 else 8))
        longest = max((fm.horizontalAdvance(text) for row in rows for text in row), default=0.0)
        # tiles as wide as their longest text when there is room, so a board stays a compact map of its cell
        return max(4.0, min(max(30.0, longest + 16), (r.width() - 2 * pad - keep) / max(len(row) for row in rows)))

    def draw_board(self, p, r, rows, starts, colour, lit, audible, ruled=False, keep=0, tw=None, met=(), cur=None, drop=None):
        """A cell's grid of operations, small, at the top of its box. Returns the band left under it for the notes."""
        columns, pad = max(len(row) for row in rows), 5
        room = r.height() - pad - 30                    # the notes keep a band of their own
        th = max(4.0, min(20.0, room / len(rows)))
        p.setFont(mono(9 if th >= 15 else 8))
        fm = QFontMetricsF(p.font())
        tw = min(tw or 1e9, self.tile_width(r, rows, th, keep, pad))
        words = tw >= 26 and th >= 12
        self.board_at = (r.x() + pad, r.y() + pad, tw, th, columns, len(rows))
        dim = 1.0 if audible else 0.5
        marked = {(x, y) for x, y, _ in starts} if tw >= 9 and th >= 9 else set()
        for y, row in enumerate(rows):
            for x in range(columns):
                text = row[x] if x < len(row) else ""
                t = QRectF(r.x() + pad + x * tw, r.y() + pad + y * th, tw - 1.5, th - 1.5)
                if t.right() > r.right() or t.bottom() > r.bottom():
                    continue
                plays = bool(self.PLAYS.match(text))
                fill = QColor(colour.lighter(115)) if plays else QColor(10, 11, 15)
                fill.setAlphaF((0.62 if plays else 0.42) * dim * (0.8 if ruled else 1.0))
                p.setPen(Qt.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(t, 2.5, 2.5)
                if (x, y) in lit:               # a playhead is here now
                    who = lit[(x, y)]       # a visitor from another track shows in that track's colour
                    glow = (who if isinstance(who, QColor) else QColor(TRACK_COLOURS[who % len(TRACK_COLOURS)])).lighter(125)
                    glow.setAlpha(225)
                    p.setBrush(glow)
                    p.setPen(QPen(QColor(255, 255, 255, 230), 1.2))
                    p.drawRoundedRect(t, 2.5, 2.5)
                    if (x, y) in met:           # two playheads on one cell: a meeting, ringed
                        p.setBrush(Qt.NoBrush)
                        p.setPen(QPen(QColor(255, 255, 255), 2))
                        p.drawRoundedRect(t.adjusted(-2.5, -2.5, 2.5, 2.5), 4.5, 4.5)
                ink = QColor("#111216") if (x, y) in lit else QColor(TEXT)
                ink.setAlphaF((1.0 if (x, y) in lit else 0.92) * dim)
                if text in CellGrid.ARROWS:
                    p.setPen(Qt.NoPen)
                    p.setBrush(ink)
                    p.drawPolygon(CellGrid.triangle(t.center(), CellGrid.ARROWS[text], max(2.0, min(tw, th) / 3.4)))
                elif not text:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(255, 255, 255, int(70 * dim)))
                    p.drawEllipse(t.center(), 1.1, 1.1)
                elif text in lang.GLYPHS or text in lang.TURNS:
                    if th >= 9:
                        p.setPen(ink)
                        p.drawText(t, Qt.AlignCenter, text)
                elif words:
                    p.setPen(ink)
                    inset = 9 if (x, y) in marked else 3        # clear of the mark where a playhead sets out
                    p.drawText(t.adjusted(inset, 0, -2, 0), Qt.AlignVCenter | Qt.AlignLeft,
                               fm.elidedText(text, Qt.ElideRight, t.width() - inset - 2))
        for i, (x, y, d) in enumerate(starts):          # where each playhead sets out
            if y < len(rows) and x < columns and (x, y) in marked:
                p.setPen(QPen(QColor("#101116"), 0.8))
                p.setBrush(QColor(TRACK_COLOURS[i % len(TRACK_COLOURS)]).lighter(120))
                at = QPointF(r.x() + pad + x * tw + 4.5, r.y() + pad + y * th + (th - 1.5) / 2)
                p.drawPolygon(CellGrid.triangle(at, lang.heading(d), 3.0))
        for where, pen in ((cur, QPen(QColor(ACCENT), 1.6)), (drop, QPen(QColor(255, 255, 255), 1.6, Qt.DashLine))):
            if where and where[0] <= columns and where[1] <= len(rows):     # the cursor (one past the edge is a new tile); a drag's landing
                p.setBrush(Qt.NoBrush)
                p.setPen(pen)
                p.drawRoundedRect(QRectF(r.x() + pad + where[0] * tw, r.y() + pad + where[1] * th, tw - 1.5, th - 1.5), 2.5, 2.5)
        top = r.y() + pad + len(rows) * th + 2
        return QRectF(r.x(), top, r.width(), max(0.0, r.bottom() - top))

    # -- editing a board where it is drawn ---------------------------------------------
    def tile_at(self, pos):
        """The tile of a drawn board under a point: (track, section, column, row, on a playhead's start mark), or None."""
        kind, track, section, _ = self.locate(pos)
        at = self.boards.get((track.id, section.id)) if kind == "cell" else None
        if not at:
            return None
        x0, y0, tw, th, columns, rows, ruled, starts = at
        x, y = pos.x() / Z - x0, pos.y() / Z - y0
        if not (0 <= x < columns * tw and 0 <= y < rows * th):
            return None
        cx, cy = int(x // tw), int(y // th)
        return track, section, cx, cy, any((a, b) == (cx, cy) for a, b, _ in starts) and x - cx * tw < 10

    def tile_rect(self, track, section, x, y):
        x0, y0, tw, th, *_ = self.boards[(track.id, section.id)]
        return QRectF(x0 + x * tw, y0 + y * th, tw - 1.5, th - 1.5)

    def ruled(self, track, section):
        at = self.boards.get((track.id, section.id))
        return bool(at and at[6])

    def source(self, track, section):
        """A drawn board as (its rows, its playhead starts, a way to write them back): the cell's own code,
        or the track's rule where the cell is empty."""
        m = self.main
        if not self.ruled(track, section):
            return [list(r) for r in m.cells.rows], list(m.cells.heads), m.cells.write
        rows, heads = lang.board(track.code, "")

        def write(new, starts=None):
            code = lang.with_rule_rows(track.code, new)
            if starts is not None:
                code = lang.with_heads(code, starts)
            if code != track.code:
                m.checkpoint()
                track.code = code
                m.changed()
        return [list(r) for r in rows], list(heads), write

    def focus_tile(self):
        """(track, section, column, row) while the keys work inside the selected cell's board, else None."""
        m = self.main
        if self.tile and m.selection == ("cell", *self.tile[:2]) and self.tile[:2] in self.boards and m.cell_text == "board":
            return m.sel_track(), m.sel_section(), self.tile[2], self.tile[3]
        return None

    def pick_tile(self, track, section, x, y, say=False):
        """Select a board's cell and put the cursor on one of its tiles: the keys then work inside the board."""
        m = self.main
        fresh = self.tile is None or self.tile[:2] != (track.id, section.id)
        m.select(("cell", track.id, section.id))
        self.tile = (track.id, section.id, x, y)
        if not self.ruled(track, section):
            m.cells.cur = (x, y)
            m.cells.update()
            m.cells.sync_access()
        if fresh:
            rule = f" This is {track.name}'s rule: every empty cell on the track plays it." if self.ruled(track, section) else ""
            m.statusBar().showMessage("In the board: arrows move, type to write a tile, Delete empties it, Esc leaves." + rule, 8000)
        if say:
            rows = self.source(track, section)[0]
            text = rows[y][x] if y < len(rows) and x < len(rows[y]) else ""
            m.announce(f"Column {x}, row {y}: {text or 'empty'}")
        self.update()

    def put_tile(self, track, section, x, y, text):
        rows, _, write = self.source(track, section)
        text = text.strip()
        inside = y < len(rows) and x < len(rows[y])
        if text == (rows[y][x] if inside else "") or not text and not inside:
            return
        while len(rows) <= y:
            rows.append([])
        rows[y] += [""] * (x + 1 - len(rows[y]))
        rows[y][x] = text
        write(rows)

    def begin_tile(self, track, section, x, y, first=None):
        self.pick_tile(track, section, x, y)
        self.repaint()
        if (track.id, section.id) not in self.boards:
            return
        r = self.tile_rect(track, section, x, y)
        rows = self.source(track, section)[0]
        self.tile_edit = (track.id, section.id, x, y)
        e = self.entry
        e.setText((rows[y][x] if y < len(rows) and x < len(rows[y]) else "") if first is None else first)
        e.setFont(mono(11 * Z))
        e.setStyleSheet(f"QLineEdit {{ background:{BG}; color:{TEXT}; border:1px solid {ACCENT}; padding:0 3px }}")
        width, height = int(max(r.width(), 230) * Z), int(max(r.height(), 22) * Z)
        left = min(int(r.x() * Z), max(0, self.width() - width - 4))
        e.setGeometry(left, int(r.center().y() * Z - height / 2), width, height)
        e.show()
        e.raise_()
        e.setFocus()
        if first is None:
            e.selectAll()

    def finish_tile(self, keep, step=None):
        if not self.tile_edit:
            return
        (tid, sid, x, y), self.tile_edit = self.tile_edit, None
        m, text, typing = self.main, self.entry.text(), self.entry.hasFocus()
        self.entry.hide()
        if typing:
            self.setFocus()
        track, section = m.sel_track(), m.sel_section()
        if m.selection != ("cell", tid, sid) or not track or not section:
            return
        if keep:
            self.put_tile(track, section, x, y, text)
        if step:
            self.repaint()          # the board may have grown: lay it out before finding the next tile
            at = self.boards.get((tid, sid))
            nx, ny = x + step[0], y + step[1]
            if at and 0 <= nx <= at[4] and 0 <= ny <= at[5]:        # one past the edge starts a new column or row
                self.begin_tile(track, section, nx, ny)
        self.update()

    def drop_tile(self, track, section, x, y, head, to):
        """Finish a drag inside one board: a cell's code changes places with another's, or a playhead's start moves."""
        m = self.main
        self.pick_tile(track, section, *to)
        rows, heads, write = self.source(track, section)
        if head:
            moved = next((h for h in heads if tuple(h[:2]) == (x, y)), None)
            if moved:
                write(rows, [h for h in heads if tuple(h[:2]) not in ((x, y), to)] + [(to[0], to[1], moved[2])])
                m.announce(f"The playhead now starts on column {to[0]}, row {to[1]}")
        else:
            for cx, cy in ((x, y), to):
                while len(rows) <= cy:
                    rows.append([])
                rows[cy] += [""] * (cx + 1 - len(rows[cy]))
            rows[y][x], rows[to[1]][to[0]] = rows[to[1]][to[0]], rows[y][x]
            write(rows)
            m.announce(f"Moved to column {to[0]}, row {to[1]}")

    def tile_key(self, e, at):
        """A key pressed while the cursor is inside a board. True if it was used."""
        track, section, x, y = at
        k, mods = e.key(), e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)
        steps = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        _, _, _, _, columns, rows, _, _ = self.boards[(track.id, section.id)]
        if k in steps and not mods:
            self.pick_tile(track, section, max(0, min(columns, x + steps[k][0])), max(0, min(rows, y + steps[k][1])), say=True)
        elif k == Qt.Key_Escape:
            self.tile = None
            self.main.announce("Out of the board")
            self.update()
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_F2):
            self.begin_tile(track, section, x, y)
        elif k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.put_tile(track, section, x, y, "")
        elif not mods and e.text() and e.text().isprintable() and not e.text().isspace():
            self.begin_tile(track, section, x, y, e.text())
        else:
            return False
        return True

    @staticmethod
    def draw_roll(p, r, events, length, colour):
        if not events or r.width() < 4 or r.height() < 6:
            return
        pitches = [e.pitch for e in events if e.pitch is not None]
        lo, hi = (min(pitches), max(pitches)) if pitches else (0, 0)
        span = max(hi - lo, 6)
        lo -= (span - (hi - lo)) / 2
        h = max(2.0, min(5.0, r.height() / (span + 1)))
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        for e in events:
            x = r.x() + e.beat / length * r.width()
            if e.pitch is None:
                p.drawRect(QRectF(x, r.y() + r.height() * 0.2, 2, r.height() * 0.7))
            else:
                y = r.bottom() - h - (e.pitch - lo) / span * (r.height() - h)
                w = max(2.0, min(e.hold / length * r.width(), r.right() - x) - 1)
                p.drawRect(QRectF(x, y, w, h))

    def draw_sound(self, p, r, track, section, events, beats, colour):
        """A cell's notes, or the outline of the audio that plays in their place."""
        take = self.main.audio_take(track, section)
        shape = take and self.main.files.shape(take["file"])
        if not shape:
            return self.draw_roll(p, r, self.draw_waves(p, r, section, events, beats, colour), beats, colour)
        if r.width() < 4 or r.height() < 6:
            return
        score, part = self.main.score, self.main.score.first(section)
        start = part.start if part else self.project.section_start(section)
        m = score.tempo_map
        whole = m.seconds(start + beats) - m.seconds(start)         # the cell is as wide as its section is long
        top = max(max(high, -low) for low, high in shape) or 1.0
        step, mid = take["seconds"] / len(shape) / whole * r.width(), r.center().y()
        up, down, x = [], [], r.x()
        i, each = 0, max(1, int(1 / step)) if step else 1           # no finer than the screen
        while i < len(shape) and x <= r.right():
            some = shape[i:i + each]
            up.append(QPointF(x, mid - max(h for _, h in some) / top * r.height() / 2 - 0.5))
            down.append(QPointF(x, mid - min(low for low, _ in some) / top * r.height() / 2 + 0.5))
            i, x = i + each, x + step * each
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        p.drawPolygon(QPolygonF(up + down[::-1]))

    def wave_of(self, name):
        """The outline of one of the project's own sounds: [(lowest, highest), ...], from -1 to 1 at its loudest, followed
        by the same at half the detail, and half that again."""
        kept = self.project.sounds.get(name)
        if not kept:
            return None
        if kept["file"] not in self.waves:
            found = self.main.files.find(kept["file"])
            if found is None:
                return None                     # not remembered: it may come back
            try:
                got = soundfiles.looks(found, 3000)
                top = max(max(high, -low) for low, high in got) or 1.0
                levels = [[(low / top, high / top) for low, high in got]]
                while len(levels[-1]) > 32:
                    fine = levels[-1]
                    levels.append([(min(x[0] for x in fine[i:i + 2]), max(x[1] for x in fine[i:i + 2])) for i in range(0, len(fine), 2)])
                self.waves[kept["file"]] = levels
            except (OSError, ValueError):
                self.waves[kept["file"]] = None
        return self.waves[kept["file"]]

    def heard_of(self, event, held):
        """What a replay( ) of the project's own sound plays, if its hold is so many seconds: (how many seconds of it are
        heard, a function from seconds since it began to how far through the file it is), or None if it is not one."""
        if not event.sample or event.sample[0] != "replay" or not self.wave_of(event.sample[1]):
            return None
        _, name, a, b, rate, backwards = event.sample
        long = self.project.sounds[name]["seconds"]
        span = float(b - a) * long
        if rate == "fit":
            rate = span / max(held, 1e-4) * (-1 if backwards else 1)
        return min(held, span / abs(rate)), (lambda t: float(b) + t * rate / long) if rate < 0 else (lambda t: float(a) + t * rate / long)

    def draw_waves(self, p, r, section, events, beats, colour):
        """The sounds a cell replays, each as its own shape for as long as it is heard: slices, turned round, and squeezed
        or drawn out as they are. Returns the events that are not such sounds."""
        if r.width() < 4 or r.height() < 6 or not self.project.sounds:
            return events
        rest, score, part = [], self.main.score, self.main.score.first(section)
        start, m = float(part.start if part else self.project.section_start(section)), score.tempo_map
        ox, room = self.offsets()[0], 20000             # so many columns and no more, for a cloud of hundreds at once
        view = ox + self.scroll.viewport().width() / Z
        for e in events:
            if not e.sample or e.sample[0] != "replay":
                rest.append(e)
                continue
            x0 = r.x() + e.beat / beats * r.width()
            if self.wave_of(e.sample[1]) and (x0 >= view or x0 + e.hold / beats * r.width() <= ox):
                continue                        # out of view
            began = m.seconds(start + e.beat)
            got = room > 0 and self.heard_of(e, m.seconds(start + e.beat + e.hold) - began)
            if not got:
                rest.append(e)
                continue
            lasts, place = got
            x1 = r.x() + (m.beat(began + lasts) - start) / beats * r.width()
            if x0 < view and x1 > ox:
                room -= self.draw_wave(p, r, x0, x1, self.wave_of(e.sample[1]), place(0), place(lasts), colour, e.controls.get("amp", 1.0))
        return rest

    def draw_wave(self, p, r, x0, x1, levels, a, b, colour, loud=1.0):
        """A sound's shape from x0 to x1, which are a and b of the way through it: how many columns that took. Only what is
        in the box and in view is drawn, at the finest the screen or the outline shows, a stretch at a time."""
        ox = self.offsets()[0]
        left, right = max(x0, r.x(), ox), min(x1, r.right(), ox + self.scroll.viewport().width() / Z)
        if right <= left or x1 <= x0:
            return 1
        per = abs(b - a) / (x1 - x0)                                # how much of the file to a pixel
        level = min(len(levels) - 1, max(0, int(math.log2(max(1.0, per * len(levels[0]))))))
        shape = levels[level]
        step = max(1.0, 1 / max(per * len(shape), 1e-9))
        tall, long = r.height() / 2 * min(1.0, abs(loud)), x1 - x0
        many = 200                                                  # columns to a stretch
        p.save()
        p.setClipRect(r.adjusted(0, -1, 0, 1), Qt.IntersectClip)
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        p.translate(x0, r.center().y())
        columns = 0
        for k in range(int((left - x0) / step / many), int((right - x0) / step / many) + 1):
            key = (id(levels), level, round(a, 9), round(b, 9), round(long, 3), round(tall, 2), k)
            drawn = self.drawn_waves.get(key)
            if drawn is None:
                if len(self.drawn_waves) > 2000:
                    self.drawn_waves.clear()
                up, down, n = [], [], len(shape)
                for c in range(k * many, (k + 1) * many + 1):       # one more, to meet the next stretch
                    x = min(c * step, long)
                    i, j = int((a + (b - a) * x / long) * n), int((a + (b - a) * min(1.0, (x + step) / long)) * n)
                    some = shape[max(0, min(n - 1, i, j)):max(1, min(n, max(min(i, j) + 1, i, j)))]
                    up.append(QPointF(x, -max(h for _, h in some) * tall - 0.5))
                    down.append(QPointF(x, -min(low for low, _ in some) * tall + 0.5))
                    if x >= long:
                        break
                drawn = self.drawn_waves[key] = QPolygonF(up + down[::-1])
            p.drawPolygon(drawn)
            columns += many
        p.restore()
        return min(columns, (right - left) / step)

    def running(self):
        """Where sounds are still heard in the sections after their own, as each section first plays: {(track's id,
        section's id): [(from, to, parts of the section; from, to, parts of the file; its name; its level; the section it
        began in), ...]}."""
        if not self.project.sounds:
            return {}
        score = self.main.score
        replays, known = score.replays(), {n: k["file"] for n, k in self.project.sounds.items()}
        memo = self.running_memo
        if memo and memo[0] is replays and memo[1] == known:
            return memo[2]
        m, found, whose = score.tempo_map, {}, {}
        firsts = {part.section.id: part for part in reversed(score.parts)}
        ends = {float(part.start): (float(part.end), part.section) for part in score.parts}
        for beat, track, event, at in replays:
            whose.setdefault((track.id, event.sample[1]), []).append((beat, at))
        for beat, track, event, at in replays:
            began, (close, home) = m.seconds(beat), ends[at]
            if beat + event.hold <= close + 1e-6:
                continue
            got = self.heard_of(event, m.seconds(beat + event.hold) - began)
            if not got:
                continue
            until, place = min(began + got[0], m.seconds(score.length)), got[1]
            later = next((b for b, other in whose[(track.id, event.sample[1])] if b > beat and other != at), None)
            if later is not None:               # started afresh by a later playing, which takes its place
                until = min(until, m.seconds(later))
            for part in firsts.values():
                start, end = float(part.start), float(part.end)
                a, z = m.seconds(start), min(until, m.seconds(end))
                if start >= close - 1e-6 and z - a > 0.02:
                    found.setdefault((track.id, part.section.id), []).append(
                        (0.0, (m.beat(z) - start) / (end - start), place(a - began), place(z - began), event.sample[1],
                         event.controls.get("amp", 1.0), home.name))
        self.running_memo = (replays, known, found)
        return found

    def draw_running(self, p, r, track, section, empty, colour, font):
        """What is heard here of a sound that began in a section before, fainter, and named where there is nothing else to see."""
        some = self.running().get((track.id, section.id))
        if not some:
            return
        band = r.adjusted(4, 12 + LINE_H, -4, -4)               # in line with it in the cell it comes from
        p.setOpacity(0.5)
        for x0, x1, a, b, name, loud, _ in some:
            self.draw_wave(p, band, band.x() + x0 * band.width(), band.x() + x1 * band.width(), self.wave_of(name), a, b, colour, loud)
        p.setOpacity(1.0)
        if empty:
            p.setFont(font)
            p.setPen(QColor(DIM))
            x = max(r.x(), self.offsets()[0] + HEADER_W) + 8            # kept in view as its cell scrolls
            p.drawText(QPointF(x, r.y() + 16), self.running_words(some))

    @staticmethod
    def running_words(some):
        names = {}
        for *_, name, _, home in some:
            names.setdefault(home, {})["\\" + name] = None
        return ", ".join(f"{', '.join(found)} from {home}" for home, found in names.items())

    def draw_audio_tag(self, p, r, track, section, font, error):
        """The mark on a cell that plays audio, or is being rendered."""
        words, tint = self.main.audio_words(track, section, short=r.width() < 150)
        if not words:
            return
        p.setFont(font)
        wide = p.fontMetrics().horizontalAdvance(words)
        box = QRectF(r.right() - wide - (32 if error else 14), r.y() + 4, wide + 10, 16)
        p.setPen(QPen(QColor(tint), 1))
        p.setBrush(QColor(14, 15, 19, 235))
        p.drawRoundedRect(box, 4, 4)
        p.setPen(QColor(tint))
        p.drawText(box, Qt.AlignCenter, words)

    # -- keys ------------------------------------------------------------------
    def spot(self):
        """(track index, section index) of the selection; -1 is the header row or column."""
        m, p = self.main, self.project
        t, s = m.sel_track(), m.sel_section()
        return (p.tracks.index(t) if t else -1), (p.sections.index(s) if s else -1)

    def centre(self):
        """The middle of what is selected, in this widget's pixels."""
        ti, si = self.spot()
        spans = self.section_spans()
        ox, oy = self.offsets()
        x = spans[si][1] + spans[si][2] / 2 if si >= 0 else ox + HEADER_W / 2
        y = self.track_y(self.project.tracks[ti]) + ROW_H / 2 if ti >= 0 else oy + HEADER_H / 2
        return QPoint(int(x * Z), int(y * Z))

    def keyPressEvent(self, e):
        m, p, k = self.main, self.project, e.key()
        at = self.focus_tile()
        if at and self.tile_key(e, at):
            return
        ti, si = self.spot()
        steps = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if k in steps and not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            ti = max(-1, min(len(p.tracks) - 1, ti + steps[k][1]))
            si = max(-1, min(len(p.sections) - 1, si + steps[k][0]))
            m.select(("cell", p.tracks[ti].id, p.sections[si].id) if ti >= 0 and si >= 0 else
                     ("track", p.tracks[ti].id) if ti >= 0 else ("section", p.sections[si].id) if si >= 0 else ("setup",))
            at = self.centre()
            self.scroll.ensureVisible(at.x(), at.y(), int((HEADER_W + 60) * Z), int((HEADER_H + ROW_H) * Z))
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            m.editor.setFocus()
        elif k == Qt.Key_F2 and m.selection[0] == "cell" and (m.selection[1], m.selection[2]) in self.boards:
            w, h = m.cells.size             # into the board: the keys work on its tiles until Esc
            inside = not self.ruled(m.sel_track(), m.sel_section())
            self.pick_tile(m.sel_track(), m.sel_section(), min(m.cells.cur[0], max(w - 1, 0)) if inside else 0,
                           min(m.cells.cur[1], max(h - 1, 0)) if inside else 0, say=True)
        elif k == Qt.Key_Space:
            m.toggle_play()
        elif e.matches(QKeySequence.Copy) and m.selection[0] == "cell":
            m.copy_cell(m.sel_track(), m.sel_section())
        elif e.matches(QKeySequence.Paste) and m.selection[0] == "cell":
            m.paste_cell(m.sel_track(), m.sel_section())
        elif k == Qt.Key_R:
            m.roll(-1 if e.modifiers() & Qt.ShiftModifier else 1)
        elif k == Qt.Key_M:
            m.toggle_flag("mute")
        elif k == Qt.Key_S:
            m.toggle_flag("solo")
        elif k == Qt.Key_V and m.sel_track():
            self.fold(m.sel_track())
        elif k == Qt.Key_F:
            m.select(("form",))
        elif k == Qt.Key_Menu or (k == Qt.Key_F10 and e.modifiers() & Qt.ShiftModifier):
            kind = m.selection[0]
            self.menu(kind, m.sel_track(), m.sel_section(), 0, self.mapToGlobal(self.centre()))
        else:
            super().keyPressEvent(e)

    def focusInEvent(self, e):
        self.update()

    def focusOutEvent(self, e):
        self.update()

    # -- mouse -----------------------------------------------------------------
    def mouseMoveEvent(self, e):
        if self.tile_drag:
            track, section, x, y, head, _ = self.tile_drag
            hit = self.tile_at(e.position())
            to = hit[2:4] if hit and hit[:2] == (track, section) and hit[2:4] != (x, y) else None
            if to != self.tile_drag[5]:
                self.tile_drag = (track, section, x, y, head, to)
                self.setCursor(Qt.ClosedHandCursor)
                self.update()
            return
        if self.main.loop_drag:
            if self.main.pull_loop(e.position().x(), lambda anchor: self.bar_at(e.position(), anchor)):
                at = e.position().toPoint()
                self.scroll.ensureVisible(at.x() - int(HEADER_W * Z), at.y(), 0, 0) if at.x() < (self.offsets()[0] + HEADER_W) * Z else \
                    self.scroll.ensureVisible(at.x(), at.y(), int(12 * Z), 0)
            return
        if self.level_drag:
            key, x0, was = self.level_drag
            moved = (e.position().x() - x0) / Z / (HEADER_W - METER_X - 16) * 1.5
            self.main.set_level(key, max(0, min(150, round((was + moved) * 100))) / 100)
            return
        if self.drag:
            section, x0, bars0 = self.drag
            bars = max(1, int(round(bars0 + (e.position().x() - x0) / (self.ppb * Z))))
            if bars != section.bars:
                section.bars = bars
                self.main.changed(structure=True)
            return
        kind, track = self.locate(e.position())[:2]
        if self.on_ruler(e.position()):
            self.setCursor(Qt.SizeHorCursor if self.loop_end_at(e.position()) is not None else Qt.PointingHandCursor)
            return
        hit = self.tile_at(e.position()) if kind == "cell" and self.boards else None
        self.setCursor(Qt.SizeHorCursor if kind == "edge" or kind in ("track", "fx") and self.handle_at(e.position()) is not None else
                       Qt.OpenHandCursor if hit and hit[4] else Qt.ArrowCursor)

    def mouseReleaseEvent(self, _):
        self.drag = None
        self.main.drop_loop()
        if self.level_drag:
            self.level_drag = None
            self.main.level_set()
        if self.tile_drag:
            (track, section, x, y, head, to), self.tile_drag = self.tile_drag, None
            self.setCursor(Qt.ArrowCursor)
            if to:
                self.drop_tile(track, section, x, y, head, to)
            self.update()

    def mousePressEvent(self, e):
        kind, track, section, extra = self.locate(e.position())
        m = self.main
        if e.button() == Qt.RightButton and kind == "fx":
            return                          # read-only: its code is where it is changed
        if e.button() == Qt.RightButton:
            return self.menu("track" if kind == "fold" else kind, track, section, extra, e.globalPosition().toPoint())
        if kind in ("edge", "section") and self.on_ruler(e.position()):     # a drag here chooses bars; a click is the section's
            m.lift_loop(e.position().x(), self.bar_at(e.position()), self.loop_end_at(e.position()),
                        lambda: m.select(("section", section.id)), section)
        elif kind == "edge":
            m.checkpoint()
            self.drag = (section, e.position().x(), section.bars)
        elif kind == "mute" or kind == "solo":
            m.checkpoint()
            setattr(track, kind, not getattr(track, kind))
            m.changed()
        elif kind == "fold":
            self.fold(track)
        elif kind == "add track":
            m.pick_instrument(lambda name: m.add_track(name), e.globalPosition().toPoint())
        elif kind == "add section":
            m.add_section()
        elif kind == "setup" or kind == "form":
            m.select((kind,))
        elif kind == "track":
            m.select(("track", track.id))
            if self.on_handle(track, e.position()):
                self.level_drag = (track.id, e.position().x(), track.gain)
                self.setCursor(Qt.SizeHorCursor)
        elif kind == "section":
            m.select(("section", section.id))
        elif kind == "fx" and self.handle_at(e.position()) is not None:     # a bus's: what is selected stays so
            key = self.handle_at(e.position())
            self.level_drag = (key, e.position().x(), m.level_of(key))
            self.setCursor(Qt.SizeHorCursor)
        elif kind == "fx":
            self.pick_fx(*extra, section)
        elif kind == "cell":
            hit = self.tile_at(e.position())
            if hit:                 # a tile of its board: the cursor goes there, and a drag may begin
                self.pick_tile(*hit[:4])
                self.tile_drag = (*hit, None)
            else:
                self.tile = None
                m.select(("cell", track.id, section.id))

    def mouseDoubleClickEvent(self, e):
        hit = self.tile_at(e.position())
        if hit:
            self.tile_drag = None
            return self.begin_tile(*hit[:4])
        if self.on_ruler(e.position()) and self.main.chosen_bars() and \
                any(x0 <= e.position().x() / Z < x1 for x0, x1 in self.loop_spans()):
            return self.main.forget_loop()
        kind, track, section, _ = self.locate(e.position())
        key = self.handle_at(e.position()) if kind in ("track", "fx") else None
        if key is not None:
            self.main.set_level(key, 1.0 if isinstance(key, tuple) else Track.gain)     # back to the level a new one has
            self.main.level_set()
        elif kind == "track":
            self.main.rename(track, "Track name")
        elif kind == "section":
            self.main.rename(section, "Section name")
        elif kind in ("cell", "fx"):
            self.main.editor.setFocus()

    def menu(self, kind, track, section, extra, where):
        m, menu = self.main, QMenu(self)
        if kind == "cell":
            menu.addAction("Copy cell").triggered.connect(lambda: m.copy_cell(track, section))
            a = menu.addAction("Paste cell")
            a.setEnabled(m.clipboard is not None)
            a.triggered.connect(lambda: m.paste_cell(track, section))
            menu.addAction("Clear cell").triggered.connect(lambda: m.set_cell_code(track, section, ""))
            menu.addSeparator()
            menu.addAction("Roll again").triggered.connect(lambda: m.roll(1, track, section))
            a = menu.addAction("Roll back")
            a.setEnabled(m.project.take(track, section) > 0)
            a.triggered.connect(lambda: m.roll(-1, track, section))
            menu.addAction("Bake cell").triggered.connect(lambda: m.bake("cell", track, section))
            menu.addSeparator()
            has = bool(m.project.audio.get((track.id, section.id)))
            menu.addAction("Render again" if has else "Render to audio").triggered.connect(lambda: m.render_cell(track, section))
            menu.addAction("Render with its track's effects").triggered.connect(lambda: m.render_cell(track, section, True))
            a = menu.addAction("Back to code")
            a.setEnabled(has)
            a.triggered.connect(lambda: m.back_to_code(track, section))
            a = menu.addAction("Name this audio…")
            a.setEnabled(bool(m.audio_take(track, section)))
            a.triggered.connect(lambda: m.name_audio(track, section))
            menu.addSeparator()
        if kind in ("track", "mute", "solo", "cell"):
            sub = menu.addMenu("Instrument")
            m.fill_instrument_menu(sub, lambda name: m.set_instrument(track, name))
            menu.addAction("Rename track…").triggered.connect(lambda: m.rename(track, "Track name"))
            menu.addAction("Add track below…").triggered.connect(
                lambda: m.pick_instrument(lambda name: m.add_track(name, track), where))
            menu.addAction("Remove track").triggered.connect(lambda: m.remove_track(track))
            if kind != "cell":
                menu.addSeparator()
                menu.addAction("Render track to audio").triggered.connect(lambda: m.render_track(track))
                b = menu.addAction("Track back to code")
                b.setEnabled(m.has_audio(track=track))
                b.triggered.connect(lambda: m.track_to_code(track))
            menu.addSeparator()
        if kind in ("section", "edge", "cell"):
            menu.addAction("Trigger section").triggered.connect(lambda: m.trigger(section))
            menu.addAction("Add section after").triggered.connect(lambda: m.add_section(section))
            menu.addAction("Duplicate section").triggered.connect(lambda: m.duplicate_section(section))
            if kind != "cell":
                bar = int(round(extra))
                a = menu.addAction(f"Split at bar line {bar}" if 0 < bar < section.bars else "Split (point at a bar line)")
                a.setEnabled(0 < bar < section.bars)
                a.triggered.connect(lambda: m.split_section(section, bar))
            menu.addAction("Split in half").setEnabled(section.bars >= 2)
            menu.actions()[-1].triggered.connect(lambda: m.split_section(section, section.bars // 2))
            menu.addAction("Rename section…").triggered.connect(lambda: m.rename(section, "Section name"))
            a = menu.addAction("Remove section")
            a.setEnabled(len(m.project.sections) > 1)
            a.triggered.connect(lambda: m.remove_section(section))
            if kind != "cell":
                menu.addSeparator()
                menu.addAction("Render section to audio").triggered.connect(lambda: m.render_section(section))
                b = menu.addAction("Section back to code")
                b.setEnabled(m.has_audio(section=section))
                b.triggered.connect(lambda: m.section_to_code(section))
        if not menu.isEmpty():
            menu.exec(where)


class Flow(QWidget):
    """The signal flow, whole: every track through its effects and fader, into its bus or the song, and out.
    Effects are lit while they run; at rest, with a cell or section chosen, those of that section are."""
    ROW, BOX_H, CHIP_H, TRACK_W = 52, 38, 22, 150

    def __init__(self, main):
        super().__init__()
        self.main, self.beat, self.tall = main, None, 0
        self.setFocusPolicy(Qt.StrongFocus)
        self.handles = Handles(self)

    def plan(self):
        """What is drawn: (boxes, wires, width, height). A box is a dict with kind "track", "fx", "fader", "bus",
        "song" or "out" and its rect; a wire is (from point, to point, colour, whether it skips the effects)."""
        m, proj = self.main, self.main.project
        lanes, _, buses = m.grid.fx()
        fm = QFontMetricsF(mono(10))
        half = self.CHIP_H / 2

        def chain(x, mid, scope):
            chips = []
            for name in lanes.get(scope, ()):
                w = fm.horizontalAdvance(name) + 18
                chips.append(dict(kind="fx", scope=scope, name=name, rect=QRectF(x, mid - half, w, self.CHIP_H)))
                x += w + 8
            return chips, x
        boxes, wires, ends, y = [], [], {}, 16
        for i, t in enumerate(proj.tracks):
            mid, colour = y + self.ROW / 2, TRACK_COLOURS[i % len(TRACK_COLOURS)]
            boxes.append(dict(kind="track", track=t, colour=colour, rect=QRectF(16, mid - self.BOX_H / 2, self.TRACK_W, self.BOX_H)))
            inst = m.library.get(t.instrument)
            direct = inst is not None and not inst.routed          # no out control: it plays straight to the song
            x = 16 + self.TRACK_W + 16
            if not direct:
                chips, x = chain(x, mid, ("track", t.id))
                boxes += chips + [dict(kind="fader", track=t, rect=QRectF(x, mid - half, 52, self.CHIP_H))]
                wires.append((QPointF(16 + self.TRACK_W, mid), QPointF(x, mid), colour, False))
                x += 52
            ends[t.id] = (x, mid, colour, direct)
            y += self.ROW
        tracks_end = max([x for x, *_ in ends.values()] + [16 + self.TRACK_W])
        col, bus_at, taken = tracks_end + 80, {}, []
        for i, (name, members) in enumerate(buses.items()):
            mids = [ends[t.id][1] for t in members]
            mid = sum(mids) / len(mids) if mids else y + self.ROW / 2
            while any(abs(mid - other) < self.ROW - 6 for other in taken):
                mid += self.ROW
            taken.append(mid)
            y = max(y, mid + self.ROW / 2)
            colour = BUS_COLOURS[i % len(BUS_COLOURS)]
            boxes.append(dict(kind="bus", name=name, colour=colour, members=members, rect=QRectF(col, mid - self.BOX_H / 2, 112, self.BOX_H)))
            chips, x = chain(col + 112 + 12, mid, ("bus", name))
            boxes += chips + [dict(kind="fader", bus=name, rect=QRectF(x, mid - half, 52, self.CHIP_H))]
            wires.append((QPointF(col + 112, mid), QPointF(x, mid), colour, False))
            x += 52
            bus_at[name] = (x, mid, colour)
        song_x = max([x for x, *_ in bus_at.values()] + [tracks_end]) + 80
        song_mid = max(16 + self.ROW / 2, (16 + y) / 2)
        boxes.append(dict(kind="song", rect=QRectF(song_x, song_mid - self.BOX_H / 2, 84, self.BOX_H)))
        chips, x = chain(song_x + 84 + 12, song_mid, ("all",))
        boxes += chips + [dict(kind="out", rect=QRectF(x + 28, song_mid - self.BOX_H / 2, 60, self.BOX_H))]
        wires.append((QPointF(song_x + 84, song_mid), QPointF(x + 28, song_mid), TEXT, False))
        for t in proj.tracks:
            x0, mid, colour, direct = ends[t.id]
            bus = "" if direct else m.score.bus_of(t)
            to = QPointF(col, bus_at[bus][1]) if bus in bus_at else QPointF(song_x, song_mid)
            wires.append((QPointF(x0, mid), to, colour, direct))
        for x0, mid, colour in bus_at.values():
            wires.append((QPointF(x0, mid), QPointF(song_x, song_mid), colour, False))
        self.heard = []             # (from a track, to an effect that listens to it, the track's colour)
        for box in (b for b in boxes if b["kind"] == "fx"):
            for name in m.grid.shapers(box["scope"], box["name"]):
                track = next((t for t in proj.tracks if t.name == name), None)
                if track:           # it is heard before its fader
                    fader = next((b["rect"] for b in boxes if b["kind"] == "fader" and b.get("track") is track), None)
                    if fader:
                        up = box["rect"].center().y() < fader.center().y()
                        self.heard.append((QPointF(fader.left() - 4, fader.center().y()),
                                           QPointF(box["rect"].center().x(), box["rect"].bottom() if up else box["rect"].top()),
                                           ends[track.id][2]))
        return boxes, wires, x + 28 + 60 + 24, max(y, song_mid + self.ROW / 2) + 16

    def lit(self, scope, name):
        """Whether to draw an effect as on: running now while playing; at rest, in the chosen section if there is one."""
        m = self.main
        if self.beat is not None:
            return m.effect_running(scope, name, self.beat, None)
        s = m.sel_section() if m.selection[0] in ("cell", "section") else None
        return s is None or any(sid == s.id for sid, *_ in m.grid.fx()[1].get((scope, name), ()))

    def refit(self):
        _, _, w, h = self.plan()
        self.tall = h
        self.setMinimumSize(int(w * Z), int(h * Z))
        self.resize(max(self.width(), int(w * Z)), max(self.height(), int(h * Z)))
        self.update()
        self.sync_access()

    def sync_access(self):
        if getattr(self.main, "ready", False):
            self.handles.sync(self.access_items)

    def words(self, box):
        """A box as a screen reader should say it."""
        m, kind = self.main, box["kind"]
        if kind == "track":
            t = box["track"]
            return f"Track {t.name}, sound {t.instrument}" + ("" if m.project.audible(t) else ", silent")
        if kind == "fader":
            if "bus" in box:
                return f"The {box['bus']} bus's fader, level {round(m.project.bus_level(box['bus']) * 100)} percent"
            return f"{box['track'].name}'s fader, level {round(box['track'].gain * 100)} percent"
        if kind == "fx":
            by = m.grid.shapers(box["scope"], box["name"])
            return f"{box['name']} on {m.grid.fx_label(box['scope'])}" + (f", shaped by {' and '.join(by)}" if by else "") + (", on" if self.lit(box["scope"], box["name"]) else ", off")
        if kind == "bus":
            return f"Bus {box['name']}: " + (" and ".join(t.name for t in box["members"]) or "no tracks") + " play into it"
        return "The whole song" if kind == "song" else "Out"

    def press(self, box):
        """Go to the code behind a box."""
        m, kind = self.main, box["kind"]
        if kind == "bus" or "bus" in box:
            m.grid.pick_fx(("bus", box.get("bus") or box["name"]), None, None)
        elif kind in ("track", "fader"):
            m.select(("track", box["track"].id))
        elif kind == "fx":
            m.grid.pick_fx(box["scope"], box["name"], m.sel_section() if m.selection[0] in ("cell", "section") else None)
        elif kind == "song":
            m.select(("setup",))
        self.setFocus()

    def access_items(self):
        return [item(("flow", i), "button", self.words(b), b["rect"],
                     "Part of the signal flow. Pressing this selects the code behind it." if b["kind"] != "out" else "",
                     (lambda b=b: self.press(b)) if b["kind"] != "out" else None)
                for i, b in enumerate(self.plan()[0])]

    def mousePressEvent(self, e):
        at = QPointF(e.position().x() / Z, e.position().y() / Z)
        hit = next((b for b in self.plan()[0] if b["rect"].contains(at)), None)
        if hit and hit["kind"] != "out" and e.button() == Qt.LeftButton:
            self.press(hit)

    @painted
    def paintEvent(self, _, p):
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(BG))
        p.scale(Z, Z)
        m = self.main
        boxes, wires, _, _ = self.plan()
        small, bold, chip = QFont(self.font()), QFont(self.font()), mono(10)
        small.setPointSize(11)
        bold.setPointSize(13)
        bold.setBold(True)
        p.setBrush(Qt.NoBrush)
        for a, b, colour, direct in wires:
            ink = QColor(colour)
            ink.setAlpha(150)
            p.setPen(QPen(ink, 1.6, Qt.DashLine if direct else Qt.SolidLine))      # dashed: it passes no effects on the way
            path = QPainterPath(a)
            bend = max(20.0, (b.x() - a.x()) / 2)
            path.cubicTo(QPointF(a.x() + bend, a.y()), QPointF(b.x() - bend, b.y()), b)
            p.drawPath(path)
        for a, b, colour in self.heard:         # dotted, ending in a point: one track shapes another's sound
            ink, down = QColor(colour), 1 if b.y() > a.y() else -1
            p.setPen(QPen(ink, 1.6, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            path, reach = QPainterPath(a), max(14.0, abs(b.y() - a.y()) / 2)
            path.cubicTo(QPointF(a.x(), a.y() + down * reach), QPointF(b.x(), b.y() - down * reach), b - QPointF(0, down * 6))
            p.drawPath(path)
            p.setPen(Qt.NoPen)
            p.setBrush(ink)
            p.drawPolygon(QPolygonF([b, b + QPointF(-4, -down * 7), b + QPointF(4, -down * 7)]))
        sel = m.selection
        for box in boxes:
            r, kind = box["rect"], box["kind"]
            if kind == "fx":
                on = self.lit(box["scope"], box["name"])
                colour = QColor(FX_COLOURS[FX_FAMILY.get(box["name"], "")])
                fill, edge = QColor(colour), QColor(colour)
                fill.setAlpha(120 if on else 0)
                edge.setAlpha(230 if on else 110)
                p.setPen(QPen(edge, 1.2, Qt.SolidLine if on else Qt.DotLine))       # off is dotted and hollow, not only fainter
                p.setBrush(QColor(BG))
                p.drawRoundedRect(r, 5, 5)
                p.setBrush(fill)
                p.drawRoundedRect(r, 5, 5)
                p.setPen(QColor(TEXT if on else DIM))
                p.setFont(chip)
                p.drawText(r, Qt.AlignCenter, box["name"])
                continue
            if kind == "fader":
                level = m.project.bus_level(box["bus"]) if "bus" in box else box["track"].gain
                p.setPen(QPen(QColor(LINE), 1))
                p.setBrush(QColor(BG))
                p.drawRoundedRect(r, 5, 5)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(DIM))
                p.drawRoundedRect(QRectF(r.x() + 6, r.bottom() - 6, (r.width() - 12) * min(level, 1.5) / 1.5, 2.5), 1, 1)
                p.setPen(QColor(DIM))
                p.setFont(chip)
                p.drawText(r.adjusted(0, 0, 0, -5), Qt.AlignCenter, "fader")
                continue
            hue = QColor(box.get("colour", TEXT))
            chosen = (kind == "track" and sel[0] in ("track", "cell") and sel[1] == box["track"].id) or (kind == "song" and sel[0] == "setup")
            p.setPen(QPen(QColor(ACCENT), 2) if chosen else Qt.NoPen)
            p.setBrush(QColor(PANEL))
            p.drawRoundedRect(r, 6, 6)
            p.setPen(Qt.NoPen)
            p.setBrush(hue)
            p.drawRoundedRect(QRectF(r.x(), r.y(), 6, r.height()), 2, 2)
            quiet = kind == "track" and not m.project.audible(box["track"])
            p.setPen(QColor(DIM) if quiet else hue.lighter(125) if kind in ("track", "bus") else QColor(TEXT))
            p.setFont(bold)
            name = box["track"].name if kind == "track" else box.get("name", kind)
            under = (box["track"].instrument + (" · muted" if quiet else "") if kind == "track" else "bus" if kind == "bus" else "")
            fm = p.fontMetrics()
            p.drawText(QRectF(r.x() + 13, r.y() + (2 if under else 0), r.width() - 18, 20 if under else r.height()),
                       Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(name, Qt.ElideRight, int(r.width() - 18)))
            if under:
                p.setPen(QColor(DIM))
                p.setFont(small)
                p.drawText(QRectF(r.x() + 13, r.y() + 19, r.width() - 18, 16), Qt.AlignLeft | Qt.AlignVCenter,
                           p.fontMetrics().elidedText(under, Qt.ElideRight, int(r.width() - 18)))


class Ribbon(QWidget):
    """The form played out, in real time: each section as it comes, layered where playheads
    overlap, wider where the tempo is slower, with the tempo drawn underneath."""
    LANE, CHIP, TEMPO, LABEL = 24, 60, 28, 50
    SECTION = re.compile(r"(?:[A-Za-z_]\w*\s*:\s*)?([A-Za-z_]\w*)")
    PLAYED = re.compile(r"\s*(?:\w+\s*:\s*)?play\(\s*\\(\w+)")
    DECIDES = re.compile(r"\s*(?:\w+\s*:\s*)?(?:if|branch|play)\b")

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.lanes = []
        self.rows = 1
        self.board, self.starts, self.tw, self.th = (), (), 24.0, 17.0
        # As in the arrangement, all but the playhead is kept as a picture, which is drawn again when what is lit changes.
        self.still, self.still_of, self.moving, self.at = None, None, False, None
        self.handles = Handles(self)
        self.setFont(mono(11))
        self.setMouseTracking(True)

    def arrange(self):
        """Put the parts on as few rows as their overlaps allow."""
        ends, self.lanes = [], []
        for part in self.main.score.parts:
            lane = next((i for i, end in enumerate(ends) if end <= part.start), len(ends))
            if lane == len(ends):
                ends.append(0)
            ends[lane] = part.end
            self.lanes.append((lane, part))
        self.rows = max(1, min(len(ends), 4))
        self.setFixedHeight(int((12 + self.LANE * self.rows + self.TEMPO) * Z))
        # The form's own grid, drawn small at the left as a map: its width sets where the played-out strip starts.
        self.board, self.starts = lang.board("", self.main.project.form)
        columns = max((len(row) for row in self.board), default=0)
        tall = self.LANE * self.rows + self.TEMPO - 4
        self.th = max(5.0, min(17.0, tall / max(1, len(self.board))))
        self.tw = max(6.0, min(24.0, 264.0 / max(1, columns)))
        self.CHIP = self.LABEL + (columns * self.tw + 10 if columns else 0)
        self.update()
        self.sync_access()

    def choose(self, part):
        """Select a part's section, keeping to the track in hand."""
        main = self.main
        t = main.sel_track() or (main.project.tracks[0] if main.project.tracks else None)
        main.select(("cell", t.id, part.section.id) if t else ("section", part.section.id))

    def access_items(self):
        main, score = self.main, self.main.score
        left, k, m = self.span()
        bpb = main.project.beats_per_bar
        broken = score.form_result.error
        items = [item(("form",), "button",
                      ("Selected. " if main.selection[0] == "form" else "") + "Form: the order the sections play in"
                      + (". It has a mistake, so the sections play in order" if broken else ""),
                      QRectF(6, 6, self.CHIP, self.LANE * self.rows + self.TEMPO - 3),
                      spoken(main.project.form, "Form code"), lambda: main.select(("form",)))]
        for i, (lane, part) in enumerate(self.lanes):
            x0, x1 = left + m.seconds(part.start) * k, left + m.seconds(part.end) * k
            at = m.seconds(part.start)
            bars = float(part.beats) / main.project.bar_beats(part.section)
            items.append(item(("part", i), "button",
                              f"Part {i + 1} of {len(self.lanes)}: {self.label(part)}, from bar {score.where(part.start)[0] + 1:g}, "
                              f"{bars:g} bar{'s' if bars != 1 else ''}, at {int(at // 60)}:{int(at % 60):02d}, "
                              f"{m.bpm(part.start):.0f} beats a minute",
                              QRectF(x0 + 0.5, 6 + min(lane, 3) * self.LANE, max(2.0, x1 - x0 - 1.5), self.LANE - 3),
                              press=lambda part=part: self.choose(part)))
        return items

    def sync_access(self):
        if getattr(self.main, "ready", False):
            self.handles.sync(self.access_items)

    def resizeEvent(self, e):
        self.sync_access()

    def span(self):
        """(left edge, pixels a second, the tempo map)."""
        m = self.main.score.tempo_map
        left = self.CHIP + 14
        return left, (self.width() / Z - left - 12) / max(m.seconds(self.main.score.length), 0.5), m

    def label(self, part):
        text = part.section.name
        if part.transpose:
            text += f" {part.transpose:+d}"
        if part.only is not None:
            text += " [" + " ".join(part.only) + "]"
        if part.mute:
            text += " −" + " −".join(part.mute)
        for name, value in part.given:
            text += f" {name}: {lang.shown(value)}"
        return text

    def colour(self, section):
        sections = self.main.project.sections
        return QColor(SECTION_COLOURS[sections.index(section) % len(SECTION_COLOURS)] if section in sections else DIM)

    def update(self, *_):
        """Something has changed: everything is to be drawn afresh."""
        self.still = None
        super().update()

    def beat(self):
        return self.main.player.position if self.main.player else None

    def picture_of(self, beat):
        """What the picture depends on that can change without update( ) being called."""
        now = () if beat is None else tuple(i for i, (_, part) in enumerate(self.lanes) if part.start <= beat < part.end)
        return self.width(), self.height(), Z, self.devicePixelRatioF(), now, self.lit(beat), self.main.selection

    def head(self, beat):
        """Where the playhead is, to a quarter of a screen pixel, or None at rest."""
        if beat is None:
            return None
        left, k, m = self.span()
        fine = Z * self.devicePixelRatioF() * 4
        return round((left + m.seconds(beat) * k) * fine) / fine

    def frame(self):
        """Many times a second: move the playhead, and draw the rest again only if what is lit has changed."""
        if not self.isVisible():
            return
        beat = self.beat()
        if self.still is None or self.still_of != self.picture_of(beat):
            return self.update()
        x = self.head(beat)
        if x != self.at:
            self.moving = True
            for edge in (self.at, x):
                if edge is not None:
                    super().update(QRect(int(edge * Z) - 3, 0, 7, self.height()))

    @painted
    def paintEvent(self, _, p):
        beat, (moving, self.moving) = self.beat(), (self.moving, False)
        of = self.picture_of(beat)
        if not moving or self.still is None or self.still_of != of:
            fine = self.devicePixelRatioF()
            self.still = QPixmap(max(1, round(self.width() * fine)), max(1, round(self.height() * fine)))
            self.still.setDevicePixelRatio(fine)
            self.still_of = of
            q = QPainter(self.still)
            try:
                self.draw_still(q, beat)
            finally:
                q.end()
        p.drawPixmap(0, 0, self.still)
        self.at = self.head(beat)
        if self.at is not None:
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(Z, Z)
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.drawLine(QPointF(self.at, 3), QPointF(self.at, self.height() / Z - 3))

    def draw_still(self, p, beat):
        """Everything but the playhead."""
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(BG))
        p.scale(Z, Z)
        main, score = self.main, self.main.score
        left, k, m = self.span()
        chosen = main.sel_section()

        # the chip that opens the form's code
        chip = QRectF(6, 6, self.CHIP, self.LANE * self.rows + self.TEMPO - 3)
        broken = score.form_result.error
        p.setPen(QPen(QColor(ACCENT), 2) if main.selection[0] == "form" else QPen(QColor(BAD), 1.5) if broken else Qt.NoPen)
        p.setBrush(QColor(RAISED))
        p.drawRoundedRect(chip, 4, 4)
        bold = QFont(main.font())
        bold.setPointSize(13)
        bold.setBold(True)
        p.setFont(bold)
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(6, 6, self.LABEL, self.LANE * self.rows - 3), Qt.AlignCenter, "form")
        self.draw_map(p, chip, beat, broken)

        p.setFont(self.font())
        for lane, part in self.lanes:
            if lane > 3:
                continue
            x0, x1 = left + m.seconds(part.start) * k, left + m.seconds(part.end) * k
            r = QRectF(x0 + 0.5, 6 + lane * self.LANE, max(2.0, x1 - x0 - 1.5), self.LANE - 3)
            now = beat is not None and part.start <= beat < part.end
            tint = self.colour(part.section)
            fill = QColor(tint)
            fill = fill.lighter(125) if now else fill
            p.setPen(QPen(QColor("#ffffff"), 2) if part.section is chosen else Qt.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(r, 3, 3)
            p.setPen(QColor("#101116"))            # dark on full colour reads best
            if r.width() > 16:
                p.drawText(r.adjusted(6, 0, -3, 0), Qt.AlignVCenter | Qt.AlignLeft,
                           p.fontMetrics().elidedText(("▶ " if now else "") + self.label(part), Qt.ElideRight, int(r.width() - 9)))

        # the loop: a line along the top, grey while it is off, and the rest of the song dimmed while it is on
        on, chosen = main.loop_box.isChecked(), main.chosen_bars()
        if on or chosen:
            x0, x1 = (left + m.seconds(beat) * k for beat in main.loop_range())
            p.setPen(Qt.NoPen)
            if on:
                p.setBrush(QColor(0, 0, 0, 120))
                whole = left + m.seconds(score.length) * k
                for a, z in ((left, x0), (x1, whole)):
                    if z - a > 0.5:
                        p.drawRect(QRectF(a, 5, z - a, self.LANE * self.rows))
            p.setBrush(QColor(ACCENT if on else FAINT))
            p.drawRoundedRect(QRectF(x0, 1, max(3.0, x1 - x0), 3), 1.5, 1.5)

        # tempo underneath: a line over the song, with its value wherever it settles
        top = 8 + self.LANE * self.rows
        end = score.length
        values = [m.bpm(end * i / 160) for i in range(161)]
        low, high = min(values), max(values)
        room = self.TEMPO - 12

        def y(bpm):
            return top + room + 2 - (room * (bpm - low) / (high - low) if high > low else room / 2)
        p.setPen(QPen(QColor(DIM), 1.6))
        p.drawPolyline([QPointF(left + m.seconds(end * i / 160) * k, y(v)) for i, v in enumerate(values)])
        p.setFont(mono(10))
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(6, top, self.LABEL, self.TEMPO - 6), Qt.AlignCenter, "bpm")
        last = -100.0
        for b0, b1, a, c in m.segments:
            if b0 >= end:
                break
            if a == c:                      # label the steady stretches
                x = left + m.seconds(b0) * k
                if x - last > 34:
                    p.drawText(QPointF(x + 3, y(a) - 3 if y(a) - 3 > top + 8 else y(a) + 10), f"{a:g}")
                    last = x
        total = m.seconds(end)
        p.drawText(QRectF(self.width() / Z - 60, top, 52, self.TEMPO - 6), Qt.AlignRight | Qt.AlignBottom, f"{int(total // 60)}:{int(total % 60):02d}")

    def lit(self, beat):
        """Where the form's playheads stand at this beat: {(column, row): playhead number}."""
        res = self.main.score.form_result
        if beat is None or res.error:
            return {}
        return {(x, y): h for at, until, h, _, _, x, y in res.trace if at <= beat < until and x is not None}

    def draw_map(self, p, chip, beat, broken):
        """The form as the board its playheads walk: a tile for each cell, sections in their colours."""
        if not self.board:
            return
        names = {s.name: s for s in self.main.project.sections}
        lit, tw, th = self.lit(beat), self.tw, self.th
        p.save()
        p.setClipRect(chip.adjusted(2, 2, -2, -2))
        x0 = chip.x() + self.LABEL + 2
        y0 = chip.y() + (chip.height() - th * len(self.board)) / 2
        p.setFont(mono(8 if th < 14 else 9))
        for y, row in enumerate(self.board):
            for x, text in enumerate(row):
                t = QRectF(x0 + x * tw, y0 + y * th, tw - 1.5, th - 1.5)
                word = self.PLAYED.match(text) or self.SECTION.match(text)     # play(\\Verse) is Verse; play(choose(…)) decides
                section = names.get(word.group(1)) if word else None
                on = (x, y) in lit
                fill = self.colour(section) if section else QColor(10, 11, 15, 110)
                if broken and section:
                    fill.setAlpha(110)
                p.setPen(QPen(QColor("#ffffff"), 1.4) if on else Qt.NoPen)
                p.setBrush(fill.lighter(130) if on and section else QColor(ACCENT) if on else fill)
                p.drawRoundedRect(t, 2.5, 2.5)
                ink = QColor("#101116") if section or on else QColor(TEXT)
                if section:
                    if tw >= 13 and th >= 10:
                        p.setPen(ink)
                        p.drawText(t, Qt.AlignCenter, section.name[:2 if tw >= 20 else 1])
                elif text in CellGrid.ARROWS:
                    p.setPen(Qt.NoPen)
                    p.setBrush(ink)
                    p.drawPolygon(CellGrid.triangle(t.center(), CellGrid.ARROWS[text], max(2.0, min(tw, th) / 3.6)))
                elif not text:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(255, 255, 255, 70))
                    p.drawEllipse(t.center(), 1.0, 1.0)
                elif th >= 9 and tw >= 9:       # anything else: its glyph, or a mark for a cell that decides or sets
                    p.setPen(ink)
                    mark = text if text in lang.GLYPHS or text in lang.TURNS else "?" if self.DECIDES.match(text) \
                        else "↷" if text.startswith("jump") else "⑂" if text.startswith("fork") else "="
                    p.drawText(t, Qt.AlignCenter, mark)
        for i, (x, y, d) in enumerate(self.starts):
            if y < len(self.board) and tw >= 10 and th >= 10:
                p.setPen(QPen(QColor("#101116"), 0.8))
                p.setBrush(QColor(TEXT))
                p.drawPolygon(CellGrid.triangle(QPointF(x0 + x * tw + 3.5, y0 + y * th + 3.5), lang.heading(d), 2.6))
        p.restore()

    def bar_at(self, pos):
        """The bar of the song under a point."""
        left, k, m = self.span()
        beat = m.beat(max(0.0, (pos.x() / Z - left) / k))
        bars = self.main.score.bars()
        return next((bar for bar in bars if beat < bar[1]), bars[-1] if bars else None)

    def loop_end_at(self, pos):
        """Which end of the chosen bars a point is on, 0 or 1, or None."""
        if not self.main.chosen_bars():
            return None
        left, k, m = self.span()
        off, which = min((abs(pos.x() / Z - left - m.seconds(beat) * k), i) for i, beat in enumerate(self.main.loop_range()))
        return which if off <= 4 else None

    def mousePressEvent(self, e):
        left, k, m = self.span()
        x, y = e.position().x() / Z, e.position().y() / Z
        if x < left - 4:
            return self.main.select(("form",))
        part = next((part for lane, part in self.lanes if left + m.seconds(part.start) * k <= x < left + m.seconds(part.end) * k
                     and lane == int((y - 6) // self.LANE)), None)
        if e.button() != Qt.LeftButton:     # only the left button drags
            return part and self.choose(part)
        self.main.lift_loop(e.position().x(), self.bar_at(e.position()), self.loop_end_at(e.position()),
                            lambda: part and self.choose(part))

    def mouseMoveEvent(self, e):
        if self.main.loop_drag:
            self.main.pull_loop(e.position().x(), lambda _: self.bar_at(e.position()))
        else:
            self.setCursor(Qt.SizeHorCursor if self.loop_end_at(e.position()) is not None else Qt.ArrowCursor)

    def mouseReleaseEvent(self, _):
        self.main.drop_loop()

    def mouseDoubleClickEvent(self, e):
        bar, chosen = self.bar_at(e.position()), self.main.chosen_bars()
        if chosen and chosen[0][0] <= bar[0] <= chosen[1][0] and e.position().x() / Z >= self.span()[0] - 4:
            self.main.forget_loop()


class Strip(QScrollArea):
    """A row of controls that scrolls sideways when the window is too narrow for it,
    rather than forcing the window wider."""

    def __init__(self, inner):
        super().__init__()
        self.setWidget(inner)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea { background:transparent }")
        self.viewport().setAutoFillBackground(False)
        inner.setAutoFillBackground(False)
        self.fit()

    def fit(self):
        self.widget().layout().activate()
        need = self.widget().minimumSizeHint()
        bar = self.horizontalScrollBar().sizeHint().height() if need.width() > self.width() else 0
        self.setFixedHeight(need.height() + bar)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()


class Finder(QWidget):
    """The bar over the code that finds words anywhere in the song, and puts others in their place."""

    def __init__(self, main):
        super().__init__()
        self.main, self.found = main, []         # [(place, start, end)], in the order they are gone through
        self.setAccessibleName("Find and replace")
        self.text, self.new = QLineEdit(), QLineEdit()
        self.text.setAccessibleName("Find")
        self.text.setPlaceholderText("Find")
        self.text.setToolTip("Return goes to the next, Shift and Return to the one before, Esc shuts this.")
        self.new.setAccessibleName("Replace with")
        self.new.setPlaceholderText("Replace with")
        self.new.setToolTip("Return replaces the one that is selected, and goes to the next.")
        self.count = QLabel()
        self.where = QComboBox()
        self.where.setAccessibleName("Where to look")
        self.where.addItem("In all the song’s code", "all")
        self.where.addItem("In the code shown", "here")
        self.case, self.words = QCheckBox("Match case"), QCheckBox("Whole words")
        self.words.setToolTip("Finds amp, but not the amp in ampl")

        def button(text, name, slot, tip=""):
            b = QPushButton(text)
            b.setAccessibleName(name)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.clicked.connect(lambda: slot())
            return b
        self.back = button("‹", "Previous", lambda: self.go(-1), "The one before")
        self.on = button("›", "Next", lambda: self.go(1), "The next one")
        self.one = button("Replace", "Replace this one", self.replace_one)
        self.every = button("Replace All", "Replace all", self.replace_all)
        self.shut = button("Done", "Shut find and replace", self.close_bar)
        grid = QGridLayout(self)
        grid.setContentsMargins(2, 0, 2, 6)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        for row, parts in enumerate(((self.text, self.back, self.on, self.where, self.count, self.shut),
                                     (self.new, self.one, self.every, self.case, self.words))):
            line = QHBoxLayout()
            line.setSpacing(6)
            for part in parts:
                line.addWidget(part, 1 if part is self.count else 0)
            if row:
                line.addStretch(1)
            grid.addLayout(line, row, 0)
        self.text.textChanged.connect(self.typed)
        self.text.returnPressed.connect(lambda: self.go(-1 if QApplication.keyboardModifiers() & Qt.ShiftModifier else 1))
        self.new.returnPressed.connect(self.replace_one)
        for box in (self.case, self.words):
            box.toggled.connect(self.typed)
        self.where.currentIndexChanged.connect(self.typed)
        self.rescale()

    def rescale(self):
        for box in (self.text, self.new):
            box.setFont(mono(12 * Z))
            box.setFixedWidth(int(240 * Z))
        for b in (self.back, self.on):
            b.setFixedWidth(int(30 * Z))
        self.count.setMinimumWidth(int(170 * Z))
        self.count.setStyleSheet(f"color:{DIM}")

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close_bar()
        else:
            super().keyPressEvent(e)

    # -- what is looked for ----------------------------------------------------------
    def query(self):
        return finding.Query(self.text.text(), self.case.isChecked(), self.words.isChecked())

    def only(self):
        return self.main.selection if self.where.currentData() == "here" else None

    def open_bar(self):
        """Show it, looking for what is selected in the code if that is part of one line."""
        chosen = self.main.editor.textCursor().selectedText()
        self.main.find_strip.show()
        if chosen and "\u2029" not in chosen and self.main.editor.hasFocus():
            self.text.setText(chosen)
        self.recount()
        self.main.find_strip.fit()
        self.text.setFocus()
        self.text.selectAll()

    def close_bar(self):
        self.main.find_strip.hide()
        self.main.found_marks = []
        self.main.mark_code()
        self.main.editor.setFocus()

    def at(self):
        """Where the code's own selection begins and ends."""
        c = self.main.editor.textCursor()
        return c.selectionStart(), c.selectionEnd()

    def current(self):
        """Which of those found is the one selected in the code, if one is."""
        return next((i for i, (place, a, b) in enumerate(self.shown) if place == self.main.selection and (a, b) == self.at()), None)

    def recount(self):
        """Look again: the code, what is selected or what is looked for has changed."""
        m = self.main
        self.found = self.query().everywhere(m.project, self.only())
        code = m.current_code()
        # the same, with those in the code on screen counted as the editor counts them
        self.shown = [(place, finding.wide(code, a), finding.wide(code, b)) if place == m.selection and not code.isascii() else (place, a, b)
                      for place, a, b in self.found]
        now, many, spots = self.current(), len(self.found), len({place for place, _, _ in self.found})
        self.count.setText("" if not self.text.text() else "Not found" if not many else
                           (f"{now + 1} of {many}" if now is not None else f"{many} found") +
                           (f", in {spots} places" if spots > 1 else ""))
        for b in (self.back, self.on, self.one, self.every):
            b.setEnabled(bool(many))
        marks = []
        for place, a, b in self.shown:
            if place == m.selection and len(marks) < 2000 and b <= m.editor.document().characterCount() - 1:
                sel = QTextEdit.ExtraSelection()
                colour = QColor(ACCENT)
                colour.setAlpha(70)
                sel.format.setBackground(colour)
                sel.cursor = QTextCursor(m.editor.document())
                sel.cursor.setPosition(a)
                sel.cursor.setPosition(b, QTextCursor.KeepAnchor)
                marks.append(sel)
        m.found_marks = marks
        m.mark_code()

    # -- going through them ------------------------------------------------------------
    def typed(self, *_):
        """Show the first from where the code's selection begins, if it is in the code on screen: nothing else opens until asked."""
        self.recount()
        here = [(a, b) for place, a, b in self.shown if place == self.main.selection]
        start = self.at()[0]
        if here:
            self.pick(*next((x for x in here if x[0] >= start), here[0]))

    def pick(self, a, b):
        c = QTextCursor(self.main.editor.document())
        c.setPosition(a)
        c.setPosition(b, QTextCursor.KeepAnchor)
        self.main.editor.setTextCursor(c)
        self.recount()

    def go(self, by, past=None):
        """Select the next, or the one before, wherever it is in the song, and round again at the end. past: where in the code
        on screen to go on from, if not from what is selected in it."""
        m = self.main
        if m.debounce.isActive():               # something has just been typed
            m.debounce.stop()
            m.refresh()
        self.recount()
        if not self.found:
            return m.announce(f"“{self.text.text()}” is not in " + ("this code." if self.only() else "the song’s code."), force=True) if self.text.text() else None
        order = {place: i for i, (place, _) in enumerate(finding.places(m.project))}
        here = order.get(m.selection)
        if here is None:                        # a place with no code in it comes where it would if it had some
            every = [("setup",), ("form",), *(("section", s.id) for s in m.project.sections)]
            for t in m.project.tracks:
                every += [("track", t.id), *(("cell", t.id, s.id) for s in m.project.sections)]
            before = every[:every.index(m.selection)]
            here = max((order[p] for p in before if p in order), default=-1) + 0.5
        a, b = self.at() if past is None else (past, past)
        spots = [(order[place], start, end) for place, start, end in self.shown]
        if by > 0:
            i = next((i for i, (place, start, end) in enumerate(spots) if (place, start) >= (here, b if (here, a, b) in spots or past is not None else a)), 0)
        else:
            i = next((i for i in reversed(range(len(spots))) if spots[i][:2] < (here, a)), len(spots) - 1)
        place = self.found[i][0]
        if place != m.selection:
            m.select(place)                     # which looks again, now with this code on screen
            if place[0] in ("track", "section", "cell"):
                at = m.grid.centre()
                m.grid.scroll.ensureVisible(at.x(), at.y(), int((HEADER_W + 60) * Z), int((HEADER_H + ROW_H) * Z))
        self.pick(*self.shown[i][1:])
        m.announce(self.count.text())

    # -- replacing -----------------------------------------------------------------------
    def replace_one(self):
        """Replace the one that is selected and go to the next. If none is, only go to one, so that it is seen first."""
        m = self.main
        self.recount()
        if self.current() is None:
            return self.go(1)
        m.typing = False                        # each is an undo step of its own
        c = m.editor.textCursor()
        c.insertText(self.new.text())
        m.editor.setTextCursor(c)
        m.typing = False
        m.debounce.stop()
        m.refresh()
        if self.found:
            self.go(1, past=c.position())

    def replace_all(self):
        """Replace every one, as one undo step."""
        m, query = self.main, self.query()
        m.debounce.stop()
        self.recount()
        if not self.found:
            return
        m.checkpoint()
        m.typing = False
        many, spots = query.replace(m.project, self.new.text(), self.only())
        m.load_editor()
        m.refresh()
        m.announce(f"Replaced {many}" + (f", in {spots} places" if spots > 1 else "") + ". Undo puts them back.", force=True)


class Output(QWidget):
    """The song's level, at the end of the top bar: left over right, as they reach the limiter, and what the limiter is
    doing. It is framed as the readout beside Play is, and its figure has a place of its own, so nothing moves as it changes."""
    BAR = 132
    PAD, LEFT = 10, 27      # the room inside the frame, and where the bars begin, after the letters that say which is which

    def __init__(self, main):
        super().__init__()
        self.main, self.drawn = main, None
        self.setAccessibleName("Output level")
        self.setToolTip("The song's level as it reaches the limiter: left above, right below.\n"
                        "Past the shaded mark, which turns red, the limiter turns it down, which dulls the sound and makes it pump.\n"
                        "If it says limiting, lower the tracks' levels.")

    def words(self, spoken=False):
        """The highest level of late, and whether the limiter is working: for beside the bars, or to be read out."""
        held = max((level[1] for level in (self.main.level("left"), self.main.level("right")) if level), default=-180.0)
        if held > LIMIT_DB + 0.05:
            return (f"limiting {held - LIMIT_DB:.1f} dB" if not spoken else
                    f"the limiter is turning the song down by {held - LIMIT_DB:.1f} decibels"), True
        if held <= METER_LO:
            return ("" if not spoken else "the song is silent"), False
        return (f"{minus(held, 1)} dB" if not spoken else f"the song peaks at {minus(held)} decibels"), False

    def looks(self):
        return self.words(), *(meter_ends(self.main.level(key), self.BAR, Z * self.devicePixelRatioF()) for key in ("left", "right"))

    def frame(self):
        if self.looks() != self.drawn:
            self.update()

    @painted
    def paintEvent(self, _, p):
        self.drawn = self.looks()
        text, limiting = self.words()
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(Z, Z)
        wide, tall, edge = self.width() / Z, self.height() / Z, 1 / Z
        mid = tall / 2
        p.setPen(QPen(QColor(BAD if limiting else LINE), edge))       # the frame says it too, once the limiter is working
        p.setBrush(QColor(BASE))
        p.drawRoundedRect(QRectF(edge / 2, edge / 2, wide - edge, tall - edge), 6, 6)
        p.setFont(mono(7))
        for key, letter, y in (("left", "L", mid - 7.5), ("right", "R", mid + 1.5)):
            p.setPen(QColor(DIM))
            p.drawText(QRectF(self.PAD, y - 2.5, 9, 10), Qt.AlignCenter, letter)
            draw_meter(p, QRectF(self.LEFT, y, self.BAR, 5), self.main.level(key), LIMIT_DB, BAD)
        p.setPen(QPen(QColor(FAINT), 1))
        for db in (-36, -24, -12):          # something to read it against
            x = self.LEFT + self.BAR * meter_place(db)
            p.drawLine(QPointF(x, mid + 8.5), QPointF(x, mid + 10.5))
        figure = QRectF(self.LEFT + self.BAR + 10, 0, wide - self.LEFT - self.BAR - 10 - self.PAD, tall)
        p.setPen(QColor(BAD if limiting else TEXT if text else FAINT))
        if limiting:                        # in two lines, so that the frame need be no wider for it
            word, _, by = text.partition(" ")
            p.setFont(mono(8.5))
            p.drawText(figure.adjusted(0, 4, 0, -mid), Qt.AlignRight | Qt.AlignVCenter, word)
            p.drawText(figure.adjusted(0, mid, 0, -4), Qt.AlignRight | Qt.AlignVCenter, by)
        else:
            p.setFont(mono(11))
            p.drawText(figure, Qt.AlignRight | Qt.AlignVCenter, text or "−∞ dB")


class Aside(QWidget):
    """The slack in the top bar, with a few words at its far end. They are shown whole or not at all: in a narrow window
    they give way, so that what comes after them in the bar stays on it."""
    GAP = 14

    def __init__(self, label):
        super().__init__()
        self.label = label
        label.setParent(self)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def minimumSizeHint(self):
        return QSize(0, 0)

    def sizeHint(self):
        need = self.label.sizeHint()
        return QSize(need.width() + int(2 * self.GAP * Z), need.height())

    def place(self):
        need, gap = self.label.sizeHint().width(), int(self.GAP * Z)
        self.label.setGeometry(self.width() - need - gap, 0, need, self.height())
        self.label.setVisible(need + 2 * gap <= self.width())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.place()


class FocusRing(QWidget):
    """A thick outline round whatever has the keyboard, drawn over the window."""

    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.hide()

    def follow(self, w):
        window = self.parentWidget()
        if w is None or w is self or not window.isAncestorOf(w):
            return self.hide()
        outer = w.parentWidget()
        if outer and isinstance(outer.parentWidget(), QAbstractScrollArea) and outer is outer.parentWidget().viewport():
            w = outer.parentWidget()          # a scrolled pane: ring the part that shows
        box = QRect(w.mapTo(window, QPoint(0, 0)), w.size()).adjusted(-3, -3, 3, 3)
        if box != self.geometry():
            self.setGeometry(box)
        self.show()
        self.raise_()

    @painted
    def paintEvent(self, _, p):
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(ACCENT), 3))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), 5, 5)


class Picture(QWidget):
    """What would become of a sound and a cell, to scale: the cell is a box, and the sound is what is in it."""

    def __init__(self, kind, room, seconds, after, turns, reach, peaks, colour):
        """kind: "cell", "run", "file" or "keep"; the cell's length in seconds, the sound's, and the cell's if it is fitted
        to the sound; how many times it repeats if it is left as it is; how much of it is heard if it runs on past the
        cell; how loud it is along its length."""
        super().__init__()
        self.kind, self.room, self.seconds, self.after = kind, room, seconds, after
        self.turns, self.reach, self.peaks, self.colour = turns, reach, peaks, colour
        self.setFixedSize(round(150 * Z), round(34 * Z))
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def layout_of(self):
        """(the cell's length, [(where the sound is drawn from, how long, whether it is heard)], a length that was: or None).
        Every picture is to the same scale."""
        if self.kind == "cell":
            return self.after, [(0.0, min(self.seconds, self.after), True)], self.room
        if self.kind == "file":
            return self.room, [(0.0, self.room, True)], self.seconds
        if self.kind == "run" or self.seconds > self.room:
            heard = min(self.seconds, self.reach) if self.kind == "run" else self.room
            left_out = [(0.0, self.seconds, False)] if heard < self.seconds else []
            return self.room, left_out + [(0.0, heard, True)], None
        return self.room, [(i * self.seconds, self.seconds, True) for i in range(max(1, self.turns))], None

    def paintEvent(self, _):
        cell, sounds, was = self.layout_of()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h, edge = self.width() - 2.0, self.height() - 2.0, max(1.0, 1.3 * Z)
        scale = w / max(self.room, self.seconds, self.after)
        wide = lambda seconds: max(5 * Z, seconds * scale)          # never too thin to be seen
        able, step = self.isEnabled(), 3.0 * Z
        silent = max(wide(at + long) for at, long, heard in sounds if heard)        # where what is heard of it stops
        if was and abs(wide(was) - wide(cell)) > edge * 2:
            p.setPen(QPen(QColor(DIM), edge * 0.8, Qt.DashLine))
            p.drawLine(QPointF(1 + wide(was) - edge, 2), QPointF(1 + wide(was) - edge, h))
            if wide(was) > wide(cell):                              # the sound as long as it was
                p.drawLine(QPointF(1 + wide(cell), 1 + h / 2), QPointF(1 + wide(was) - edge, 1 + h / 2))
        p.setPen(Qt.NoPen)
        for at, long, heard in sounds:
            colour = QColor(self.colour if able else DIM)
            colour.setAlphaF(1.0 if heard and able else 0.35)
            p.setBrush(colour)
            x, end = 1 + at * scale, 1 + at * scale + wide(long)
            if not heard:
                x = 1 + silent + step * 0.7                         # only what is left out, after what is heard
            whole = self.seconds if self.kind in ("keep", "run") else long
            first = x
            while x < end - 0.5:
                through = min(0.999, max(0.0, (x - 1) / scale - at) / whole)
                tall = max(2 * Z, (h - 8 * Z) * self.peaks[int(through * len(self.peaks))])
                gap = 1.0 * Z if x + step >= end and x > first and at + long < cell - 1e-6 else 0
                p.drawRect(QRectF(x, 1 + (h - tall) / 2, max(1.0, min(step * 0.62, end - x) - gap), tall))
                x += step
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(TEXT if able else DIM), edge))
        p.drawRoundedRect(QRectF(1, 1, min(w, wide(cell)), h), 2 * Z, 2 * Z)
        p.end()


class Choice(QPushButton):
    """A button that says under its words what it would do, beside a picture of it."""

    def __init__(self, words, what, picture=None):
        super().__init__()
        self.setAccessibleName(words)
        self.setAccessibleDescription(what)
        row, column = QHBoxLayout(self), QVBoxLayout()
        row.setContentsMargins(*(round(v * Z) for v in (14, 9, 14, 10)))
        row.setSpacing(round(16 * Z))
        column.setSpacing(round(3 * Z))
        if picture:
            row.addWidget(picture)
        row.addLayout(column, 1)
        self.lines = [QLabel(words), QLabel(what)]
        for label in self.lines:
            label.setTextFormat(Qt.PlainText)
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            column.addWidget(label)
        font = self.lines[0].font()
        font.setBold(True)
        self.lines[0].setFont(font)
        self.setStyleSheet(f"QPushButton {{ background:{RAISED}; border:1px solid {LINE}; border-radius:{round(6 * Z)}px }} "
                           f"QPushButton:hover {{ border-color:{DIM} }} QPushButton:default {{ border:{max(2, round(2 * Z))}px solid {ACCENT} }} "
                           f"QPushButton:disabled {{ background:{PANEL} }} QLabel {{ color:{TEXT}; background:transparent }} QLabel:disabled {{ color:{DIM} }}")

    def sizeHint(self):
        for label in self.lines:
            label.ensurePolished()              # its font has to be the one it will be drawn in before it is measured
        self.layout().invalidate()
        edge = 2 * max(2, round(2 * Z))         # the outline of the one that Return chooses
        return self.layout().sizeHint() + QSize(edge, edge)

    minimumSizeHint = sizeHint


class Placing(QDialog):
    """Asked when a sound goes into a cell of another length: which of them gives way."""

    def __init__(self, main, question, lengths, choices, default):
        """choices: [(what it answers, its words, what it would do, whether it can be chosen, a picture of it or None)]."""
        super().__init__(main)
        self.setWindowTitle("Import Audio")
        self.setAccessibleName(question)
        self.setAccessibleDescription(lengths)
        self.setWindowModality(Qt.WindowModal)
        if sys.platform == "darwin":
            self.setWindowFlags(Qt.Sheet)               # it comes out of the main window, and cannot be lost behind it
        self.answer, self.buttons = None, {}
        column = QVBoxLayout(self)
        column.setContentsMargins(*[round(18 * Z)] * 4)
        column.setSpacing(round(9 * Z))
        self.said = [QLabel(question), QLabel(lengths)]
        for label in self.said:
            label.setTextFormat(Qt.PlainText)           # it holds a file's name
            label.setWordWrap(True)
            column.addWidget(label)
        font = label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.2)
        self.said[0].setFont(font)
        label.setStyleSheet(f"color:{DIM}")
        column.addSpacing(round(4 * Z))
        for answer, words, what, able, picture in choices:
            b = Choice(words, what, picture)
            b.setEnabled(able)
            b.clicked.connect(lambda _=False, a=answer: self.choose(a))
            column.addWidget(b)
            self.buttons[answer] = b
        no = QDialogButtonBox(QDialogButtonBox.Cancel)
        no.rejected.connect(self.reject)
        column.addWidget(no)
        self.buttons[default].setDefault(True)
        self.buttons[default].setFocus()
        self.setMinimumWidth(max(round(500 * Z), column.minimumSize().width()))         # and never too narrow for its words

    def choose(self, answer):
        self.answer = answer
        self.accept()


class Question(QDialog):
    """A question about the project, with a button for each answer. Escape is always the answer that changes nothing."""

    APART = QKeySequence("Ctrl+D")

    def __init__(self, main, question, more, choices, default, apart=None):
        """choices: {what it answers: its words}, the last of them being Escape's. apart: one to keep away from the main one,
        at the far left, because it loses something; Command-D (Ctrl+D) chooses it."""
        super().__init__(main)
        self.setWindowTitle("tesserae")
        self.setAccessibleName(question)
        self.setAccessibleDescription(more)
        self.setWindowModality(Qt.WindowModal)
        if sys.platform == "darwin":
            self.setWindowFlags(Qt.Sheet)
        self.answer, self.buttons = list(choices)[-1], {}
        column, row = QVBoxLayout(self), QHBoxLayout()
        column.setContentsMargins(*(round(v * Z) for v in (22, 20, 22, 22)))
        column.setSpacing(round(7 * Z))
        self.said = [QLabel(question), QLabel(more)]
        for label in self.said:
            label.setTextFormat(Qt.PlainText)           # it holds a file's name
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignCenter)
            column.addWidget(label)
        font = label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.2)
        self.said[0].setFont(font)
        label.setStyleSheet(f"color:{DIM}")
        column.addSpacing(round(12 * Z))
        column.addLayout(row)
        row.setSpacing(round(10 * Z))
        wide = 0
        for answer, words in choices.items():
            b = self.buttons[answer] = QPushButton(words)
            b.setAutoDefault(False)                     # Return is always the one that is filled in; Space presses the one with the keys
            b.clicked.connect(lambda _=False, a=answer: self.choose(a))
            first = answer == default
            b.setStyleSheet(f"QPushButton {{ color:{'#15161a' if first else TEXT}; background:{ACCENT if first else RAISED}; "
                            f"border:{max(1, round(Z))}px solid {ACCENT if first else LINE}; border-radius:{round(5 * Z)}px; "
                            f"padding:{round(6 * Z)}px {round(16 * Z)}px; {'font-weight:600' if first else ''} }} "
                            f"QPushButton:hover {{ {'background:#ffe6bf' if first else f'border-color:{DIM}'} }} "
                            f"QPushButton:focus {{ border:{max(2, round(2 * Z))}px solid {TEXT} }}")
            b.ensurePolished()
            wide = max(wide, b.sizeHint().width())
        if apart:
            b = self.buttons[apart]
            b.setShortcut(self.APART)
            b.setToolTip(self.APART.toString(QKeySequence.NativeText))
        for answer in sorted(reversed(list(choices)), key=lambda a: a != apart):    # the main one goes last, at the right
            self.buttons[answer].setMinimumWidth(wide)
            row.addWidget(self.buttons[answer], 1)      # all as wide as each other, and together as wide as the words
        self.buttons[default].setDefault(True)
        across = max(round(430 * Z), column.minimumSize().width())
        self.setFixedWidth(across)
        edges = column.contentsMargins()
        for label in self.said:                         # just as tall as its lines, so that the gaps stay even
            label.ensurePolished()
            label.setFixedHeight(max(0, label.heightForWidth(across - edges.left() - edges.right())))
        self.buttons[default].setFocus()

    def choose(self, answer):
        self.answer = answer
        self.accept()


class Exporting(QDialog):
    """What an export is to be: which part of the song, in how many files, of what kind, how loud and how it ends. The
    choices that were made last time are there to begin with, and a set of them can be kept under a name."""

    WHAT = (("song", "The whole song"), ("section", "One section"), ("bars", "A range of bars"), ("sections", "Each section, as a file of its own"))
    PARTS = (("mix", "One mix"), ("tracks", "A file for each track"), ("buses", "A file for each bus"))
    FORM = (("wav", "WAV"), ("aiff", "AIFF"), ("mp4", "Video of the stage (MP4)"), ("mid", "MIDI, the notes alone"))
    SIZE = (("1080", "1920 \u00d7 1080"), ("4k", "3840 \u00d7 2160"), ("square", "1080 \u00d7 1080, square"), ("tall", "1080 \u00d7 1920, upright"))
    FPS = ((30, "30 a second"), (60, "60 a second"))
    DEPTH = (("16", "16-bit"), ("24", "24-bit"), ("float", "32-bit float"))
    RATE = ((44100, "44.1 kHz"), (48000, "48 kHz"), (96000, "96 kHz"))
    LEVEL = (("heard", "As heard, through the limiter"), ("open", "Before the limiter, as it is"), ("peak", "Loudest peak at \u22121 dB"),
             ("loud", "Loudness of \u221214 LUFS, for streaming"))
    APART = (("open", "Before the limiter, as they are"), ("peak", "Loudest peak at \u22121 dB, all by the same amount"))
    ENDING = (("rung", "Until it has rung out"), ("tail", "So long after the last bar"), ("cut", "Cut at the last bar"),
              ("loop", "What rings on laid over the start, to loop"))
    CUSTOM = "Your own choices"

    def __init__(self, main, work, options, kept, section=None):
        """work: an exporting.Export of the project. kept: {name: Options} that the user has kept. section: the one that is
        selected, for a choice of one section to begin at."""
        super().__init__(main)
        self.setWindowTitle("Export")
        self.setAccessibleName("Export")
        self.setWindowModality(Qt.WindowModal)
        if sys.platform == "darwin":
            self.setWindowFlags(Qt.Sheet)
        self.work, self.kept, self.filling = work, dict(kept), True
        self.mixed = "heard"            # the level that was chosen for a mix, to come back to
        self.sections = [x for x in work.project.sections if work.score.first(x)]
        self.picked = section if section and any(x.id == section for x in self.sections) else (self.sections[0].id if self.sections else "")
        bars = max(1, len(exporting.bar_lines(work.project, work.score)) - 1)
        column, form = QVBoxLayout(self), QFormLayout()
        column.setContentsMargins(*[round(18 * Z)] * 4)
        column.setSpacing(round(10 * Z))
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        def box(name, choices, more=None):
            made = QComboBox()
            made.setAccessibleName(name)
            for value, words in choices:
                made.addItem(words, value)
            made.currentIndexChanged.connect(self.changed)
            row = QHBoxLayout()
            row.addWidget(made, 1)
            for extra in more or ():
                row.addWidget(extra)
            form.addRow(name, row)
            return made

        def number(name, low, high, value, kind=QSpinBox):
            made = kind()
            made.setAccessibleName(name)
            made.setRange(low, high)
            made.setValue(value)
            made.valueChanged.connect(self.changed)
            return made
        self.preset, self.keep, self.drop = QComboBox(), QPushButton("Keep\u2026"), QPushButton("Remove")
        self.preset.setAccessibleName("Preset")
        self.keep.setAccessibleName("Keep these choices as a preset")
        self.drop.setAccessibleName("Remove this preset")
        for b in (self.keep, self.drop):
            b.setAutoDefault(False)
        row = QHBoxLayout()
        row.addWidget(self.preset, 1)
        row.addWidget(self.keep)
        row.addWidget(self.drop)
        form.addRow("Preset", row)
        self.section = QComboBox()
        self.section.setAccessibleName("Section")
        for x in self.sections:
            self.section.addItem(x.name, x.id)
        self.section.currentIndexChanged.connect(self.changed)
        self.first, self.last = number("First bar", 1, bars, 1), number("Last bar", 1, bars, bars)
        self.to = QLabel("to")
        self.what = box("What", self.WHAT, (self.section, self.first, self.to, self.last))
        self.parts = box("As", self.PARTS)
        self.parts_row = form.rowCount() - 1
        self.depth, self.rate = QComboBox(), QComboBox()
        for made, name, choices in ((self.depth, "Bit depth", self.DEPTH), (self.rate, "Sample rate", self.RATE)):
            made.setAccessibleName(name)
            for value, words in choices:
                made.addItem(words, value)
            made.currentIndexChanged.connect(self.changed)
        self.form = box("Format", self.FORM, (self.depth, self.rate))
        self.shows, self.size, self.fps = QComboBox(), QComboBox(), QComboBox()
        for made, name, choices in ((self.shows, "What the video shows", STAGE_SHOWS), (self.size, "Picture size", self.SIZE),
                                    (self.fps, "Pictures a second", self.FPS)):
            made.setAccessibleName(name)
            for value, words in choices:
                made.addItem(words, value)
            made.currentIndexChanged.connect(self.changed)
        self.shows.setToolTip("Its colours, text and trails are as View > Stage Options has them.")
        self.seen = QHBoxLayout()
        self.seen.addWidget(self.shows, 1)
        self.seen.addWidget(self.size)
        self.seen.addWidget(self.fps)
        form.addRow("Picture", self.seen)
        self.level = box("Level", self.LEVEL)
        self.level_row = form.rowCount() - 1
        self.tail = number("Seconds after the last bar", 0, 60, 4, QDoubleSpinBox)
        self.tail.setDecimals(1)
        self.tail.setSuffix(" s")
        self.ending = box("Ending", self.ENDING, (self.tail,))
        self.ending_row = form.rowCount() - 1
        self.takes = number("Performances", 1, 16, 1)
        self.takes.setToolTip("More than one, and each is a file in which chance falls another way.")
        form.addRow("Performances", self.takes)
        column.addLayout(form)
        self.rows = form
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setStyleSheet(f"color:{DIM}")
        self.summary.setMinimumHeight(round(54 * Z))
        self.summary.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        column.addWidget(self.summary)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.go = self.buttons.addButton("Export\u2026", QDialogButtonBox.AcceptRole)
        self.buttons.button(QDialogButtonBox.Cancel).setAutoDefault(False)      # or Return would press it, as the first of the two
        self.go.setDefault(True)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        column.addWidget(self.buttons)
        self.preset.activated.connect(self.choose_preset)
        self.keep.clicked.connect(self.ask_keep)
        self.drop.clicked.connect(lambda: self.remove(self.preset.currentText()))
        self.setMinimumWidth(round(560 * Z))
        self.show_options(options)
        self.what.setFocus()

    def presets(self):
        return {**exporting.PRESETS, **self.kept}

    @staticmethod
    def put(box, value):
        at = box.findData(value)
        box.setCurrentIndex(max(at, 0))

    def show_options(self, o):
        """Set every choice from some options."""
        self.filling = True
        o = o.sound()
        self.put(self.what, o.what)
        self.put(self.section, o.section if any(x.id == o.section for x in self.sections) else self.picked)
        self.first.setValue(min(o.bars))
        self.last.setValue(max(o.bars) if o.what == "bars" else self.last.maximum())
        self.put(self.parts, o.parts)
        self.fill_levels(o.parts)
        for made, value in ((self.form, o.form), (self.depth, o.depth), (self.rate, o.rate), (self.level, o.level), (self.ending, o.ending),
                            (self.shows, o.shows), (self.size, o.size), (self.fps, o.fps)):
            self.put(made, value)
        self.tail.setValue(o.tail)
        self.takes.setValue(o.takes)
        self.filling = False
        self.changed()

    def fill_levels(self, parts):
        """A set of tracks or buses has to add up, so it has fewer levels to choose from."""
        want = self.LEVEL if parts == "mix" else self.APART
        if [self.level.itemData(i) for i in range(self.level.count())] != [v for v, _ in want]:
            was, block = self.level.currentData(), self.level.blockSignals(True)
            if parts == "mix":
                was = self.mixed
            elif was:
                self.mixed = was
            self.level.clear()
            for value, words in want:
                self.level.addItem(words, value)
            self.put(self.level, was if was in dict(want) else "open")
            self.level.blockSignals(block)

    def options(self):
        return exporting.Options(what=self.what.currentData(), section=self.section.currentData() or "", bars=(self.first.value(), self.last.value()),
                                 parts=self.parts.currentData(), form=self.form.currentData(), depth=self.depth.currentData(), rate=self.rate.currentData(),
                                 level=self.level.currentData(), ending=self.ending.currentData(), tail=self.tail.value(), takes=self.takes.value(),
                                 shows=self.shows.currentData(), size=self.size.currentData(), fps=self.fps.currentData()).sound()

    @staticmethod
    def same(a, b):
        """Whether two sets of options are the same but for which section or bars they are of, and what is not used."""
        strip = lambda o: {**o.to_dict(), "section": "", "bars": None, "tail": o.tail if o.ending == "tail" else 0,
                           **({} if o.form == "mp4" else {"shows": "", "size": "", "fps": 0})}
        return strip(a) == strip(b)

    def changed(self, *_):
        if self.filling:
            return
        self.filling = True
        video, notes = (self.form.currentData() == form for form in ("mp4", "mid"))
        self.fill_levels("mix" if video or notes else self.parts.currentData())
        self.filling = False
        self.rows.setRowVisible(self.seen, video)
        self.rows.setRowVisible(self.parts_row, not video and not notes)        # its sound is the one mix, and in the one form
        for row in (self.level_row, self.ending_row):           # and MIDI has no sound at all
            self.rows.setRowVisible(row, not notes)
        for made in (self.depth, self.rate):
            made.setVisible(not video and not notes)
        o = self.options()
        self.section.setVisible(o.what == "section")
        for part in (self.first, self.to, self.last):
            part.setVisible(o.what == "bars")
        self.tail.setVisible(o.ending == "tail" and not notes)
        names = list(self.presets())
        fits = [n for n in names if self.same(self.presets()[n], o)]
        now = self.preset.currentText() if self.preset.currentText() in fits else fits[0] if fits else self.CUSTOM
        block = self.preset.blockSignals(True)
        self.preset.clear()
        self.preset.addItems(names + ([self.CUSTOM] if now == self.CUSTOM else []))
        self.preset.setCurrentText(now)
        self.preset.blockSignals(block)
        self.drop.setEnabled(now in self.kept)
        self.summary.setText(self.described(o))
        self.go.setEnabled(self.able)

    def described(self, o):
        """What these options would write, in words, and anything that will be missing from it."""
        self.able = False
        try:
            names, seconds = self.work.names(o), self.work.seconds(o)
            left = self.work.groups(o)[1]
        except audio.AudioError as e:
            return f"Nothing to export: {e}."
        self.able = True
        each = len(names) // max(1, len(seconds))
        after = {"rung": 2.0, "tail": o.tail, "cut": 0.0, "loop": 0.0}[o.ending]
        if o.form == "mid":
            said = (f"{len(names)} MIDI file" + ("s: " if len(names) != 1 else ": ") + lasting(max(seconds)) +
                    ("" if len(names) == 1 else " each" if len(seconds) == 1 else " the longest") +
                    ". It has the notes, tempo, metres and section names, with a track for each of the song’s. Sounds, effects and recordings are not in it.")
            return said + self.lacking(left)
        rate = (film.bits(o.size, o.fps) + film.SOUND_BITS) / 8 if o.form == "mp4" else o.rate * 2 * {"16": 2, "24": 3, "float": 4}[o.depth]
        size = sum(t + after for t in seconds) * rate * each
        kind = f"video, {dict(self.SIZE)[o.size].split(',')[0]} at {o.fps} pictures a second" if o.form == "mp4" else f"{dict(self.DEPTH)[o.depth]} {dict(self.FORM)[o.form]} at {dict(self.RATE)[o.rate]}"
        longest = lasting(max(seconds) + (o.tail if o.ending == "tail" else 0.0))
        said = (f"1 file, {kind}: {longest}" if len(names) == 1 else f"{len(names)} files, {kind}: {longest}" +
                (" each" if len(seconds) == 1 else " the longest")) + f", about {megabytes(size)}" + (" in all." if len(names) > 1 else ".")
        if o.ending == "rung":
            said += " Longer if it rings on."
        said += self.lacking(left)
        room, free = self.work.room(o), shutil.disk_usage(tempfile.gettempdir()).free
        if room > free:
            said += f" It needs about {megabytes(room)} of disk while it works, and only {megabytes(free)} is free."
        return said

    def lacking(self, left):
        """What will not be in an export: the tracks that are left out, and the cells with mistakes."""
        said = " Left out: " + ", ".join(f"{name} ({why})" for name, why in left[:3]) + (f" and {len(left) - 3} more" if len(left) > 3 else "") + "." if left else ""
        wrong = self.work.mistakes()
        return said + (f" {len(wrong)} cell{'s have' if len(wrong) != 1 else ' has'} a mistake in the code and will be silent." if wrong else "")

    def choose_preset(self, *_):
        name = self.preset.currentText()
        if name in self.presets():
            o = self.presets()[name]
            self.show_options(exporting.Options(**{**o.to_dict(), "section": self.section.currentData() or "",
                                                   "bars": (self.first.value(), self.last.value())}))

    def ask_keep(self):
        name, ok = QInputDialog.getText(self, "Keep as a Preset", "A name for these choices:")
        if ok and not self.keep_as(name) and name.strip():
            QMessageBox.information(self, "Keep as a Preset", f"“{name.strip()}” is a name that comes with tesserae. Choose another.")

    def keep_as(self, name):
        """Keep the choices as they are under a name. One of the names that come with it cannot be written over."""
        name = " ".join(name.split())[:40]
        if not name or name in exporting.PRESETS or name == self.CUSTOM:
            return False
        self.kept[name] = self.options()
        self.changed()
        self.preset.setCurrentText(name)
        self.drop.setEnabled(True)
        return True

    def remove(self, name):
        if self.kept.pop(name, None) is not None:
            self.changed()


class ImportingMidi(QDialog):
    """Asked when a MIDI file is brought in: which of its tracks, where they go, and whether its timing is tidied."""

    GRIDS = (("", "As it is in the file"), ("1/4", "To the nearest sixteenth note"), ("1/4 1/3", "To sixteenths and eighth-note triplets"),
             ("1/2", "To the nearest eighth note"), ("1/8", "To the nearest thirty-second note"))

    def __init__(self, main, name, found, parts, where, section=None, cell=None):
        """where: "new", "song" or "cell", for the choice to begin at. section: the one it would start from. cell: the
        (track, section) that is selected, if one is."""
        super().__init__(main)
        self.setWindowTitle("Import MIDI")
        self.setAccessibleName("Import MIDI")
        self.setWindowModality(Qt.WindowModal)
        if sys.platform == "darwin":
            self.setWindowFlags(Qt.Sheet)
        self.main, self.found, self.parts, self.cell = main, found, parts, cell
        column, form = QVBoxLayout(self), QFormLayout()
        column.setContentsMargins(*[round(18 * Z)] * 4)
        column.setSpacing(round(10 * Z))
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        many = sum(len(q.notes) for q in parts)
        head = QLabel(f"{name}: {many} note{'s' if many != 1 else ''}, {lasting(TempoMap(120, [(b, bpm, 0) for b, bpm in found.tempos]).seconds(found.length))}, "
                      f"{found.tempos[0][1]:.4g} BPM")
        head.setTextFormat(Qt.PlainText)
        head.setWordWrap(True)
        column.addWidget(head)
        self.tracks = QListWidget()
        self.tracks.setAccessibleName("Tracks to bring in")
        for q in parts:
            item = QListWidgetItem(f"{q.name}: {len(q.notes)} note{'s' if len(q.notes) != 1 else ''}, on {q.instrument}")
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            self.tracks.addItem(item)
        self.tracks.setCurrentRow(0)
        self.tracks.setMinimumHeight(round(min(max(len(parts), 3), 8) * 24 * Z))
        self.tracks.itemChanged.connect(self.changed)
        column.addWidget(self.tracks)
        self.where, self.section, self.grid = QComboBox(), QComboBox(), QComboBox()
        self.where.setAccessibleName("Where to")
        self.section.setAccessibleName("From section")
        self.grid.setAccessibleName("Timing")
        self.where.addItem("A new song, with its tempo and metres", "new")
        if main.project.sections:
            self.where.addItem("New tracks in this song, from section", "song")
        if cell:
            self.where.addItem(f"The selected cell: {cell[0].name}, {cell[1].name}", "cell")
        for x in main.project.sections:
            self.section.addItem(x.name, x.id)
        self.section.setCurrentIndex(max(0, self.section.findData(section.id) if section else 0))
        for value, words in self.GRIDS:
            self.grid.addItem(words, value)
        row = QHBoxLayout()
        row.addWidget(self.where, 1)
        row.addWidget(self.section)
        form.addRow("Into", row)
        form.addRow("Timing", self.grid)
        column.addLayout(form)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setStyleSheet(f"color:{DIM}")
        self.summary.setMinimumHeight(round(54 * Z))
        self.summary.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        column.addWidget(self.summary)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.go = self.buttons.addButton("Import", QDialogButtonBox.AcceptRole)
        self.buttons.button(QDialogButtonBox.Cancel).setAutoDefault(False)
        self.go.setDefault(True)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        column.addWidget(self.buttons)
        self.setMinimumWidth(round(520 * Z))
        self.where.setCurrentIndex(max(0, self.where.findData(where)))
        self.where.currentIndexChanged.connect(self.changed)
        self.section.currentIndexChanged.connect(self.changed)
        self.changed()
        self.where.setFocus()

    def chosen(self):
        """Which of the file's tracks are ticked."""
        return [i for i in range(self.tracks.count()) if self.tracks.item(i).checkState() == Qt.Checked]

    def steps(self):
        return [Fraction(g) for g in self.grid.currentData().split()] or None

    def changed(self, *_):
        where, some = self.where.currentData(), self.chosen()
        self.section.setVisible(where == "song")
        able, said = bool(some), "Tick a track to bring in."
        if some and where == "new":
            said = "It opens as a song of its own. Bars that come again are written once, as one section."
        elif some and where == "song":
            said = f"{len(some)} new track{'s' if len(some) != 1 else ''}, with sections added at the end if there are too few."
            if abs(self.found.tempos[0][1] - self.main.project.tempo) > 0.01 or len(self.found.tempos) > 1:
                said += f" They follow this song’s tempo of {self.main.project.tempo:.4g} BPM, and not the file’s."
        elif some:
            able = len(some) == 1
            track, section = self.cell
            said = ("Its notes are written in the cell" + (", in place of what is there" if self.main.project.cell(track, section).strip() else "") +
                    f", as far as they fit in {section.name}.") if able else "A cell holds one track: tick only one."
        self.summary.setText(said)
        self.go.setEnabled(able)


def megabytes(size):
    return f"{size / 1e9:.1f} GB" if size >= 9.5e8 else f"{size / 1e6:.0f} MB" if size >= 9.5e6 else f"{size / 1e6:.1f} MB" if size >= 1e5 else f"{max(1, round(size / 1e3))} kB"


class Triggers(QDialog):
    """Sections played from outside: whether OSC is listened for, and how a section plays when it is triggered."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        p, settings = main.project, main.settings
        self.setWindowTitle("Section triggers")
        column = QVBoxLayout(self)
        column.setContentsMargins(*[round(20 * Z)] * 4)
        column.setSpacing(round(8 * Z))

        def words(text, dim=True):
            label = QLabel(text)
            label.setTextFormat(Qt.PlainText)           # it may hold what a message from elsewhere said
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if dim:
                label.setStyleSheet(f"color:{DIM}")
            return label

        def heading(text):
            label = QLabel(text)
            font = label.font()
            font.setBold(True)
            label.setFont(font)
            return label

        def choice(options, now, name, slot):
            box = QComboBox()
            for value, text in options.items():
                box.addItem(text, value)
            box.setCurrentIndex(max(0, box.findData(now)))
            box.setAccessibleName(name)
            box.currentIndexChanged.connect(lambda i: slot(box.itemData(i)))
            return box

        # listening
        column.addWidget(heading("Listening"))
        row = QHBoxLayout()
        self.on = QCheckBox("Listen for OSC")
        self.on.setChecked(bool(main.ear))
        self.port = QSpinBox(minimum=1024, maximum=65535)
        self.port.setValue(main.ear.port if main.ear else settings.value("osc/port", triggers.PORT, type=int))
        self.port.setAccessibleName("Port")
        self.port.setKeyboardTracking(False)
        self.whose = QComboBox()
        self.whose.addItem("From this computer only", False)
        self.whose.addItem("From any computer on the network", True)
        self.whose.setCurrentIndex(int(settings.value("osc/network", False, type=bool)))
        self.whose.setAccessibleName("Who is listened to")
        row.addWidget(self.on)
        row.addSpacing(round(16 * Z))
        row.addWidget(QLabel("Port"))
        row.addWidget(self.port)
        row.addSpacing(round(16 * Z))
        row.addWidget(self.whose)
        row.addStretch(1)
        column.addLayout(row)
        self.where, self.came = words(""), words("")
        column.addWidget(self.where)
        column.addWidget(self.came)
        self.on.toggled.connect(self.listening)
        self.port.valueChanged.connect(self.listening)
        self.whose.currentIndexChanged.connect(self.listening)

        # how the song's sections play
        column.addSpacing(round(8 * Z))
        column.addWidget(heading("When a section is triggered"))
        form = QFormLayout()
        form.setVerticalSpacing(round(8 * Z))
        self.song = {}
        for key, name in (("start", "It starts"), ("then", "It plays"), ("again", "If it is already playing")):
            self.song[key] = choice(triggers.CHOICES[key], p.cue.get(key, triggers.USUAL[key]), name,
                                    lambda value, key=key: main.set_cue(main.project.cue, key, value, triggers.USUAL[key]))
            form.addRow(name, self.song[key])
        column.addLayout(form)

        # and any that differ
        column.addSpacing(round(8 * Z))
        column.addWidget(heading("Each section"))
        inside = QWidget()
        table = QGridLayout(inside)
        table.setContentsMargins(0, 0, round(8 * Z), 0)
        table.setHorizontalSpacing(round(8 * Z))
        table.setVerticalSpacing(round(6 * Z))
        for i, title in enumerate(("", "Section", "Address", "Starts", "Plays")):
            table.addWidget(words(title), 0, i)
        self.rows = {}
        for n, s in enumerate(p.sections, 1):
            fire = QPushButton("▶")
            fire.setFixedWidth(round(34 * Z))
            fire.setAutoDefault(False)
            fire.setAccessibleName(f"Trigger {s.name}")
            fire.setToolTip(f"Trigger {s.name}, as a message would")
            fire.clicked.connect(lambda _=False, i=s.id: self.fire(i))
            address = QLineEdit(s.cue.get("address", ""))
            address.setPlaceholderText(triggers.address_of(s) if not s.cue.get("address") else "")
            address.setMinimumWidth(round(230 * Z))
            address.setAccessibleName(f"Address of {s.name}")
            address.setToolTip("Type another address for this section to answer to, or leave it empty for the usual one")
            address.editingFinished.connect(lambda i=s.id, box=address: self.addressed(i, box))
            boxes = [choice({"": "As the song's do", **triggers.CHOICES[key]}, s.cue.get(key, ""), f"{s.name}: {key}",
                            lambda value, key=key, i=s.id: self.own(i, key, value)) for key in ("start", "then")]
            name = QLabel(f"{n}  {s.name}")
            name.setTextFormat(Qt.PlainText)
            for i, widget in enumerate((fire, name, address, *boxes)):
                table.addWidget(widget, n, i)
            self.rows[s.id] = (fire, address, *boxes)
        table.setRowStretch(len(p.sections) + 1, 1)
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(inside)
        inside.ensurePolished()
        size = inside.sizeHint()
        scroll.setMinimumSize(size.width() + round(20 * Z), min(size.height() + 4, round(260 * Z)))
        column.addWidget(scroll, 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        done = QPushButton("Close")
        done.setDefault(True)
        done.clicked.connect(self.accept)
        foot.addWidget(done)
        column.addLayout(foot)
        self.look = QTimer(self, interval=150)
        self.look.timeout.connect(self.tell)
        self.look.start()
        self.tell()

    def listening(self, *_):
        wrong = self.main.set_listening(self.on.isChecked(), self.port.value(), bool(self.whose.currentData()))
        if wrong:
            self.on.blockSignals(True)
            self.on.setChecked(False)
            self.on.blockSignals(False)
        self.tell(wrong)

    def tell(self, wrong=""):
        """What to send to, and what has come."""
        m = self.main
        if wrong:
            self.where.setText(wrong)
        elif m.ear:
            place = m.ear.network and triggers.this_computer() or "127.0.0.1"
            self.where.setText(f"Send to {place}, port {m.ear.port}: an address below, or {triggers.PREFIX}/section with a section's name or number."
                               + (" Anyone on the network can then start and stop the song, but not change it." if m.ear.network else ""))
        elif self.where.text()[:4] != "Port":
            self.where.setText("Off. Programs such as Unreal Engine and Pd can play sections while it is on.")
        self.came.setText("Last message: " + m.ear_said if m.ear else "")
        self.came.setVisible(bool(m.ear))

    def section(self, ident):
        """A section as it is now: an undo makes them afresh."""
        return self.main.by_id(self.main.project.sections, ident)

    def fire(self, ident):
        if self.section(ident):
            self.main.trigger(self.section(ident))

    def own(self, ident, key, value):
        if self.section(ident):
            self.main.set_cue(self.section(ident).cue, key, value, "")

    def addressed(self, ident, box):
        s, text = self.section(ident), triggers.own_address(box.text())
        if not s:
            return
        other = next((x for x in self.main.project.sections if x is not s and text and x.cue.get("address") == text), None)
        if other or triggers.reserved(text):
            self.main.announce(f"{other.name} already answers to {text}." if other else
                               f"Addresses that begin with {triggers.PREFIX} are tesserae's own. Choose another.", force=True)
            text = s.cue.get("address", "")
        self.main.set_cue(s.cue, "address", text, "")
        box.setText(text)
        box.setPlaceholderText("" if text else triggers.address_of(s))


class LoopBars(QDialog):
    """Which bars of the song to loop, by number: the same as dragging over them, for the keyboard."""

    def __init__(self, main):
        super().__init__(main)
        self.main, self.bars = main, main.score.bars()
        self.setWindowTitle("Loop bars")
        chosen = main.chosen_bars()
        if not chosen:
            s = main.sel_section()
            mine = [bar for bar in self.bars if s and bar[2] is main.score.first(s)] or self.bars
            chosen = mine[0], mine[-1]
        column, row = QVBoxLayout(self), QHBoxLayout()
        column.setContentsMargins(*[round(20 * Z)] * 4)
        column.setSpacing(round(12 * Z))
        top = max(bar[4] for bar in self.bars)
        self.ends = [QSpinBox(minimum=1, maximum=top) for _ in range(2)]
        for words, box, bar in zip(("Bars", "to"), self.ends, chosen):
            box.setValue(bar[4])
            box.setAccessibleName("First bar" if words == "Bars" else "Last bar")
            box.valueChanged.connect(self.tell)
            row.addWidget(QLabel(words))
            row.addWidget(box)
        row.addWidget(QLabel(f"of {top}"))
        row.addStretch(1)
        column.addLayout(row)
        self.words = QLabel()
        self.words.setTextFormat(Qt.PlainText)
        self.words.setStyleSheet(f"color:{DIM}")
        self.words.setMinimumWidth(round(300 * Z))
        column.addWidget(self.words)
        foot = QHBoxLayout()
        foot.addStretch(1)
        for words, slot in (("Cancel", self.reject), ("Loop", self.accept)):
            b = QPushButton(words)
            b.setDefault(words == "Loop")
            b.clicked.connect(slot)
            foot.addWidget(b)
        column.addLayout(foot)
        self.tell()
        self.ends[0].setFocus()
        self.ends[0].selectAll()

    def found(self):
        """The bars asked for, the earlier first."""
        return [next((bar for bar in self.bars if bar[4] >= n), self.bars[-1]) for n in sorted(box.value() for box in self.ends)]

    def tell(self, *_):
        self.words.setText(self.main.inside_words(*self.found()))

    def accept(self):
        self.main.loop_over(*self.found())
        self.main.loop_settled()
        super().accept()


class About(QDialog):
    """What tesserae is, and who it is for."""

    def __init__(self, main):
        super().__init__(main)
        self.setWindowTitle("About tesserae")
        column = QVBoxLayout(self)
        column.setContentsMargins(*[int(28 * Z)] * 4)
        column.setSpacing(int(12 * Z))
        picture = QPixmap(str(mac.ICON))
        if not picture.isNull():
            side, fine = int(112 * Z), self.devicePixelRatioF()
            picture = picture.scaled(round(side * fine), round(side * fine), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            picture.setDevicePixelRatio(fine)
            icon = QLabel()
            icon.setPixmap(picture)
            icon.setAlignment(Qt.AlignCenter)
            column.addWidget(icon)
        number = mac.version()

        def link(where, text):
            return f"<a style='color:{ACCENT}' href='{where}'>{text}</a>"
        self.words = []
        for text in (f"<span style='font-size:{round(22 * Z)}px; font-weight:600'>tesserae</span><br>"
                     f"<span style='color:{DIM}'>Part music programming, part DAW"
                     f"{'<br>Version ' + number if number else ''}</span>",
                     "A grid of code cells that plays through SuperCollider.",
                     "<i>For Matt, Aglaia, and Richard</i>",
                     link("https://github.com/maetyu-d/tesserae", "tesserae on GitHub")):
            label = QLabel(text)
            label.setTextFormat(Qt.RichText)
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
            label.setFixedWidth(int(320 * Z))
            label.setTextInteractionFlags(Qt.TextBrowserInteraction)      # to be copied, and its links reached by the keyboard
            label.setOpenExternalLinks(True)
            column.addWidget(label)
            self.words.append(label)
        shut = QPushButton("Close")
        shut.setDefault(True)
        shut.clicked.connect(self.accept)
        column.addWidget(shut, 0, Qt.AlignCenter)
        shut.setFocus()
        column.setSizeConstraint(QVBoxLayout.SetFixedSize)


class Access(QDialog):
    """The accessibility choices. Each takes effect as it is changed, and is remembered."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Accessibility")
        form = QFormLayout(self)
        form.setVerticalSpacing(10)

        def choice(key, options, tip):
            box = QComboBox()
            for value, text in options:
                box.addItem(text, value)
            box.setCurrentIndex(max(0, [v for v, _ in options].index(main.acc[key]) if main.acc[key] in [v for v, _ in options] else 0))
            box.currentIndexChanged.connect(lambda i: main.set_access(key, box.itemData(i)))
            box.setToolTip(tip)
            return box

        def tick(key, text, tip, enabled=True):
            box = QCheckBox(text)
            box.setChecked(bool(main.acc[key]) and enabled)
            box.setEnabled(enabled)
            box.toggled.connect(lambda on: main.set_access(key, on))
            box.setToolTip(tip)
            box.setAccessibleDescription(tip)
            return box

        def heading(text):
            label = QLabel(text)
            f = label.font()
            f.setBold(True)
            label.setFont(f)
            form.addRow(label)

        heading("Seeing")
        self.scale = choice("scale", [(v, f"{round(v * 100)}%") for v in SCALES],
                            "The size of all text, the arrangement, the form strip and the cell grid.")
        self.theme = choice("theme", [("standard", "Standard"), ("contrast", "High contrast")],
                            "High contrast is white on black, with brighter lines and code colours.")
        self.palette = choice("palette", [("vivid", "Vivid"), ("safe", "Colour-blind safe")],
                              "Track and section colours that stay apart under the common kinds of colour blindness.")
        form.addRow("Size of text and interface", self.scale)
        form.addRow("Theme", self.theme)
        form.addRow("Track and section colours", self.palette)
        form.addRow(tick("focus", "Strong outline round whatever has the keyboard",
                         "A thick outline follows the keyboard focus between panes, boxes and buttons."))
        form.addRow(tick("cursor", "Wide text cursor in the code", "Makes the insertion point four times as wide."))
        form.addRow(tick("motion", "Reduce motion",
                         "While playing, the playheads and lit cells move once a beat instead of continuously."))
        heading("Hearing what is on screen")
        form.addRow(tick("reader", "Screen reader support",
                         "Lets a screen reader such as VoiceOver explore the arrangement, cell grid and form strip, "
                         "and tells it what is selected and when code has a mistake or is fixed."))
        form.addRow(tick("speak", "Speak announcements aloud",
                         "Speaks what is selected, mistakes and fixes, using the computer's voice.",
                         enabled=main.voice_available()))
        form.addRow(tick("beep", "Sound a cue when code has a mistake", "The system alert sounds when working code stops working."))
        note = QLabel("Every choice is also in reach from the keyboard: see the Go and View menus. "
                      "Mistakes, mute, solo and the playing section are marked with symbols as well as colour.")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Close | QDialogButtonBox.RestoreDefaults)
        buttons.rejected.connect(self.close)
        buttons.button(QDialogButtonBox.Close).clicked.connect(self.close)
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self.restore)
        form.addRow(buttons)

    def restore(self):
        self.main.reset_access()
        self.close()


class Beats(QDoubleSpinBox):
    """Beats to the bar: whole numbers are shown and stepped as whole numbers, and a part of a beat can be typed."""

    def textFromValue(self, value):
        return f"{value:g}"


class Main(QMainWindow):
    rendered = Signal(object)       # a cell has been rendered to audio, or could not be, away from the window
    exported = Signal(object)       # and the same of an export

    def __init__(self, path=None, sound=True):
        super().__init__()
        self.shipped = instruments.scan()       # what tesserae has itself; a project's own SynthDefs are added to it
        self.library = dict(self.shipped)
        self.own = {}                           # the project's own SynthDefs, as last put in the library
        self.project = Project.blank()
        self.score = Score(self.project, self.library)
        self.files = self.score.files = frozen.Store()     # the sound files of cells rendered to audio
        self.rendering = {}       # (track id, section id) -> the number of the rendering under way
        self.renderings, self.batches = 0, {}      # how many have been asked for; number -> what is known of one under way
        self.workers = concurrent.futures.ThreadPoolExecutor(2)
        self.rendered.connect(self.take_in)
        self.server = self.player = None
        self.level_run = None       # the id of the track whose level is being changed, until it comes to rest
        self.level_said = 0.0       # when a screen reader was last given the song's level
        self.levels, self.metered, self.meters_lit = {}, 0.0, False     # meter -> [decibels now, the highest of late, when]
        self.path = self.source = None      # the file it is saved in; the file it came from, which a lesson is not saved over
        self.recovery, self.unkept = recovery.Keeper(), False       # a copy of what is not saved; whether that has failed
        self.ear = None             # what listens for OSC, while it is on
        self.ear_said = "Nothing has come yet"      # the last message that came, and what was made of it
        self.loop_out = False       # whether the loop button is out only because a section was triggered
        self.cue_seen = (None, None)        # the triggered section that plays and the one that waits, as last drawn
        self.loop_bars = None       # the bars chosen to loop: ((section id, which playing, bar), the last likewise), or None for the section
        self.loop_drag = None       # [x pressed at, the bar that stays, whether it has moved, what a click does, the section] meanwhile
        self.selection = ("setup",)
        self.clipboard = None
        self.undo_stack, self.redo_stack = [], []
        self.saved = self.project.to_json()
        self.questioning = False                    # while a question is up
        self.exporting = None                       # what is known of an export under way
        self.exported.connect(self.export_done)
        self.export_watch = QTimer(self, interval=100, timeout=self.show_export)
        self.loading = False
        self.marks = []           # instructions lit in the editor
        self.stage = None         # the window for an audience, while it is open
        self.stage_kept = None    # what its picture is made from that only an edit changes: kept between frames
        self.edits = 0            # how many times anything has been worked out afresh
        self.settings = app_settings()
        self.cell_text = self.settings.value("cells", "over")          # what arrangement cells show with their notes
        if self.cell_text not in ("over", "notes", "caption", "board"):
            self.cell_text = "over"
        self.fitted = True        # the arrangement keeps to its tracks until its divider is dragged
        s = self.settings
        self.acc = dict(scale=s.value("access/scale", 1.0, type=float), theme=s.value("access/theme", "standard"),
                        palette=s.value("access/palette", "vivid"), focus=s.value("access/focus", False, type=bool),
                        cursor=s.value("access/cursor", False, type=bool), motion=s.value("access/motion", False, type=bool),
                        speak=s.value("access/speak", False, type=bool), beep=s.value("access/beep", False, type=bool),
                        reader=s.value("access/reader", False, type=bool))
        Handles.on = self.acc["reader"]
        if self.acc["scale"] not in SCALES:
            self.acc["scale"] = 1.0
        if self.acc["theme"] not in THEMES:
            self.acc["theme"] = "standard"
        if self.acc["palette"] not in PALETTES:
            self.acc["palette"] = "vivid"
        global Z, BASE_FONT
        Z = self.acc["scale"]
        BASE_FONT = BASE_FONT or QFont(QApplication.font())
        apply_look(self.acc["theme"], self.acc["palette"])
        self.voice = None
        self.heard = (None, False, "")     # (selection, was a mistake, its words) last announced
        self.said = ""                     # the last announcement
        self.found_marks, self.playing_marks = [], []       # what is lit in the code: see mark_code
        self.last_cell = None
        self.drawn_beat = None
        self.ready = False
        self.typing = False       # a run of typing is one undo step

        self.build()
        self.setAcceptDrops(True)               # SynthDef files, anywhere in the window
        self.ring = FocusRing(self)
        self.restyle()
        self.resize(1280, 800)
        if path:
            self.open(path)
        else:
            t, s = self.project.tracks[0], self.project.sections[0]
            self.select(("cell", t.id, s.id))
        self.refresh()
        self.tick = QTimer(self, interval=12)
        self.tick.timeout.connect(self.pump)
        self.tick.start()
        self.frames = QTimer(self, interval=8, timerType=Qt.PreciseTimer)       # the playhead and the meters
        self.frames.timeout.connect(self.next_frame)
        self.frames.start()
        self.watch = QTimer(self, interval=90)        # keeps the focus outline on what has the keyboard
        self.watch.timeout.connect(lambda: self.ring.follow(QApplication.focusWidget()) if self.acc["focus"] else self.ring.hide())
        self.watch.timeout.connect(self.keep_pace)
        self.watch.start()
        self.autosave = QTimer(self, interval=5000)
        self.autosave.timeout.connect(self.keep)
        self.autosave.start()
        self.ready = True
        self.sync_access()
        self.grid.setFocus()        # the keys start on the arrangement, not in the tempo field
        if sound:
            QTimer.singleShot(150, self, self.start_sound)
        if self.settings.value("osc/on", False, type=bool):
            self.set_listening(True)

    # -- layout ----------------------------------------------------------------
    def build(self):
        bar = self.addToolBar("Transport")
        bar.setMovable(False)
        self.bar = bar

        def gap(width):
            w = QWidget()
            w.setFixedWidth(width)
            bar.addWidget(w)

        # Transport: play or stop, where the song is, and whether the section loops.
        self.play_button = QPushButton("▶  Play")
        self.play_button.setCursor(Qt.PointingHandCursor)
        self.play_button.setToolTip("Play from the selected section, or stop ("
                                    + QKeySequence("Ctrl+Return").toString(QKeySequence.NativeText) + ")")
        self.play_button.clicked.connect(self.toggle_play)
        bar.addWidget(self.play_button)
        gap(8)
        self.where = QLabel("")
        self.where.setFont(mono(12))
        self.where.setAlignment(Qt.AlignCenter)
        self.where.setToolTip("Bar and beat, and the tempo there")
        bar.addWidget(self.where)
        gap(8)
        self.loop_box = QPushButton("⟲  Loop section")
        self.loop_box.setCheckable(True)
        self.loop_box.setCursor(Qt.PointingHandCursor)
        self.loop_box.setToolTip("Play the selected section round and round.\nTo loop other bars, drag along the bar numbers, or along the strip above them")
        self.loop_box.toggled.connect(self.loop_changed)
        bar.addWidget(self.loop_box)
        gap(10)
        bar.addSeparator()
        gap(10)
        self.tempo_label = QLabel("Tempo")
        bar.addWidget(self.tempo_label)
        gap(6)
        self.tempo = QDoubleSpinBox(minimum=20, maximum=400, decimals=1, singleStep=1)
        self.tempo.setSuffix(" bpm")
        self.tempo.valueChanged.connect(self.tempo_changed)
        bar.addWidget(self.tempo)
        self.told = set()       # recordings a replay was told are missing, since the song was last started
        self.sound_label = QLabel()         # whether there is sound, said in the slack before the meter
        self.sound_label.setTextFormat(Qt.RichText)
        self.sound_aside = Aside(self.sound_label)
        bar.addWidget(self.sound_aside)
        self.output = Output(self)          # the end of the chain, at the end of the bar
        bar.addWidget(self.output)
        self.sound_state("starting")
        self.style_transport()
        self.show_where(None)

        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        self.grid = Grid(self, scroll)
        scroll.setWidget(self.grid)
        self.flow = Flow(self)              # the signal flow, in the arrangement's place when asked for
        self.flow_scroll = QScrollArea()
        self.flow_scroll.setFrameShape(QScrollArea.NoFrame)
        self.flow_scroll.setWidget(self.flow)
        self.flow_scroll.setStyleSheet(f"QScrollArea {{ background:{BG} }}")
        self.flow_scroll.hide()

        # the inspector: one strip above the code, for the selected track, section or project
        self.dim_labels = []
        def row(*items):
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            for item in items:
                if isinstance(item, str):
                    item = QLabel(item)
                    self.dim_labels.append(item)
                h.addWidget(item)
            return box
        self.track_name = QLineEdit()
        self.track_name.setFixedWidth(110)
        self.track_name.editingFinished.connect(lambda: self.apply_name(self.sel_track(), self.track_name))
        self.inst_button = QPushButton()
        self.inst_button.setMinimumWidth(110)
        self.inst_button.clicked.connect(lambda: self.pick_instrument(
            lambda n: self.set_instrument(self.sel_track(), n), self.inst_button.mapToGlobal(self.inst_button.rect().bottomLeft())))
        self.gain = QSlider(Qt.Horizontal, minimum=0, maximum=150)
        self.gain.setFixedWidth(110)
        self.gain.valueChanged.connect(self.gain_changed)
        self.gain.sliderReleased.connect(self.level_set)
        self.gain.setToolTip("How loud the track is. Its fader in the arrangement is the same control: double-click that to put it back.")
        self.mute, self.solo = QCheckBox("Mute"), QCheckBox("Solo")
        self.mute.clicked.connect(lambda on: self.flag("mute", on))
        self.solo.clicked.connect(lambda on: self.flag("solo", on))
        self.bus_label = QLabel()                   # shown for a track that plays into a bus: its name, and its level
        self.dim_labels.append(self.bus_label)
        self.bus_gain = QSlider(Qt.Horizontal, minimum=0, maximum=150)
        self.bus_gain.setFixedWidth(110)
        self.bus_gain.valueChanged.connect(self.bus_gain_changed)
        self.bus_gain.sliderReleased.connect(self.level_set)
        self.bus_gain.setToolTip("How loud the bus is that this track plays into, with every other track that does. Its fader in the "
                                 "arrangement is the same control: double-click that to put it back.")
        self.track_box = row("Track", self.track_name, self.inst_button, "Level", self.gain, self.mute, self.solo, self.bus_label, self.bus_gain)

        self.section_name = QLineEdit()
        self.section_name.setFixedWidth(100)
        self.section_name.editingFinished.connect(lambda: self.apply_name(self.sel_section(), self.section_name))
        self.bars = QSpinBox(minimum=1, maximum=256)
        self.bars.valueChanged.connect(self.bars_changed)
        self.metre = Beats(minimum=0, maximum=16, decimals=2, singleStep=1)     # 3.5 is a bar of seven eighths
        self.metre.setSpecialValueText("song's")       # 0: the section follows the song's beats per bar
        self.metre.setToolTip("Beats to the bar in this section; the lowest setting follows the song's")
        self.metre.valueChanged.connect(self.metre_changed)
        self.section_box = row("   Section", self.section_name, "Bars", self.bars, "Beats", self.metre)

        self.bpb = QSpinBox(minimum=1, maximum=16)
        self.bpb.valueChanged.connect(lambda v: self.project_value("beats_per_bar", v))
        self.seed = QSpinBox(minimum=0, maximum=99999)
        self.seed.valueChanged.connect(lambda v: self.project_value("seed", v))
        self.fresh = QCheckBox("New each play")
        self.fresh.setToolTip("Draw the chance seed afresh every time Play is pressed, so no two performances are the same")
        self.fresh.toggled.connect(self.set_indeterminate)
        self.project_box = row("Beats per bar", self.bpb, "Chance seed", self.seed, self.fresh)

        strip = QWidget()
        h = QHBoxLayout(strip)
        h.setContentsMargins(2, 0, 2, 4)
        for box in (self.track_box, self.section_box, self.project_box):
            h.addWidget(box)
        h.addStretch()

        self.title = QLabel()
        self.title.setFont(mono(12))
        self.title.setStyleSheet(f"color:{TEXT}; padding:6px 2px 2px 2px")
        self.editor = CodeEdit()
        self.editor.textChanged.connect(self.code_typed)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setFont(mono(11))
        self.count = QLabel()             # what the code gives, when it works
        self.count.setFont(mono(11))
        self.count.setStyleSheet(f"color:{DIM}; padding:6px 4px 2px 2px")
        self.route = QLabel()              # what the selection's sound passes through
        self.route.setFont(mono(11))
        self.route.setTextFormat(Qt.RichText)
        self.route.setStyleSheet("padding:0px 2px 3px 2px")
        self.route.setMinimumWidth(1)
        self.route.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.route_said = ""
        head = QHBoxLayout()
        head.addWidget(self.title)
        head.addWidget(self.count, 1)                # the count gives way first; neither makes the window wider
        self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.count.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.title.setMinimumWidth(1)
        self.status.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        mid = QWidget()
        v = QVBoxLayout(mid)
        v.setContentsMargins(8, 0, 4, 6)
        self.cells = CellGrid()
        self.cells.edited.connect(self.grid_edited)
        self.cell_scroll = QScrollArea()
        self.cell_scroll.setWidget(self.cells)
        self.cell_scroll.setFrameShape(QScrollArea.NoFrame)
        self.cell_scroll.setStyleSheet(f"QScrollArea {{ background:{BASE} }}")
        self.cell_scroll.setMinimumHeight(70)
        self.cell_scroll.setMinimumWidth(180)
        self.code_split = QSplitter(Qt.Horizontal)
        self.code_split.addWidget(self.editor)
        self.code_split.addWidget(self.cell_scroll)
        self.code_split.setChildrenCollapsible(False)
        self.code_split.setSizes([520, 380])
        self.code_fitted = True
        self.code_split.splitterMoved.connect(lambda *_: setattr(self, "code_fitted", False))
        v.addLayout(head)
        v.addWidget(self.route)
        self.audio_label = QLabel()         # said while the selected cell plays audio, with what can be done about it
        self.audio_label.setFont(mono(11))
        self.audio_label.setMinimumWidth(1)
        self.audio_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.audio_again, self.audio_back = QPushButton("Render Again"), QPushButton("Back to Code")
        self.audio_again.clicked.connect(lambda: self.render_cell())
        self.audio_back.clicked.connect(lambda: self.back_to_code())
        self.audio_box = QWidget()
        h = QHBoxLayout(self.audio_box)
        h.setContentsMargins(2, 0, 2, 4)
        h.setSpacing(6)
        h.addWidget(self.audio_label, 1)
        self.audio_name = QPushButton("Name…")
        self.audio_name.setToolTip("Name this audio, so that replay( ) can play and slice it in any cell")
        self.audio_name.clicked.connect(lambda: self.name_audio())
        h.addWidget(self.audio_name)
        h.addWidget(self.audio_again)
        h.addWidget(self.audio_back)
        self.audio_box.hide()
        v.addWidget(self.audio_box)
        self.strip = Strip(strip)
        v.addWidget(self.strip)
        self.finder = Finder(self)
        self.find_strip = Strip(self.finder)
        self.find_strip.hide()
        v.addWidget(self.find_strip)
        v.addWidget(self.code_split, 1)
        v.addWidget(self.status)

        # on the right: the sound's controls, and the language reference when asked for
        self.controls = QTextBrowser()
        self.controls.setFrameShape(QTextBrowser.NoFrame)
        self.help = QTextBrowser()
        self.help.setFrameShape(QTextBrowser.NoFrame)
        self.help.setHtml(REFERENCE)
        self.right = QWidget()
        v = QVBoxLayout(self.right)
        v.setContentsMargins(4, 6, 0, 6)
        v.addWidget(self.controls, 2)
        v.addWidget(self.help, 3)

        self.lower = lower = QSplitter(Qt.Horizontal)
        for w in (mid, self.right):
            lower.addWidget(w)
        lower.setStretchFactor(0, 1)
        self.split = split = QSplitter(Qt.Vertical)
        self.ribbon = Ribbon(self)
        top = QWidget()
        v = QVBoxLayout(top)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self.ribbon)
        v.addWidget(scroll, 1)
        v.addWidget(self.flow_scroll, 1)
        split.addWidget(top)
        split.addWidget(lower)
        split.setStretchFactor(1, 1)
        split.splitterMoved.connect(lambda *_: setattr(self, "fitted", False))
        self.setCentralWidget(split)

        # at the bottom, while an export is under way: how far it has got, and a way to stop it
        self.export_box = QWidget()
        h = QHBoxLayout(self.export_box)
        h.setContentsMargins(0, 0, 6, 0)
        self.export_words, self.export_bar, stop = QLabel(), QProgressBar(), QPushButton("Stop")
        self.export_bar.setRange(0, 100)
        self.export_bar.setTextVisible(False)
        self.export_bar.setAccessibleName("Export progress")
        stop.setAccessibleName("Stop exporting")
        stop.clicked.connect(self.stop_export)
        stop.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.export_box.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        for part in (self.export_words, self.export_bar, stop):
            h.addWidget(part)
        self.statusBar().addPermanentWidget(self.export_box)
        self.export_box.hide()

        self.debounce = QTimer(self, interval=220, singleShot=True)
        self.debounce.timeout.connect(self.refresh)
        self.level_rest = QTimer(self, interval=600, singleShot=True)       # once a track's level has stopped moving
        self.level_rest.timeout.connect(self.level_rested)
        self.idle = QTimer(self, interval=1200, singleShot=True)
        self.idle.timeout.connect(lambda: setattr(self, "typing", False))

        self.suggestions = Suggestions(self)
        for box in (self.editor, self.cells.entry, self.grid.entry):
            self.suggestions.watch(box, lambda: self.selection)

        def act(menu, text, slot, key=None):
            a = QAction(text, self)
            if key:
                a.setShortcut(QKeySequence(key))
            a.triggered.connect(lambda: slot())
            menu.addAction(a)
            return a
        mb = self.menuBar()
        self.menus = {}          # the menus of the bar, by title, in order
        def toggle(menu, text, slot, key=None, on=False):
            a = act(menu, text, slot, key)
            a.setCheckable(True)
            a.setChecked(on)
            return a

        def live(menu, able=(), ticked=()):
            """While a menu is open, grey out what has nothing to act on and tick what is on. Everything is enabled
            again as it shuts, so that the shortcuts go on working whatever was chosen when it was last open."""
            def show():
                for a, test in able:
                    a.setEnabled(bool(test()))
                for a, test in ticked:
                    a.setChecked(bool(test()))
            menu.aboutToShow.connect(show)
            menu.aboutToHide.connect(lambda: [a.setEnabled(True) for a, _ in able])

        t, sec = self.sel_track, self.sel_section
        cell = lambda: self.selection[0] == "cell" and t() and sec()

        # File: the project as a whole, and what comes into it and goes out of it
        m = self.menus["File"] = mb.addMenu("File")
        act(m, "New", self.new, QKeySequence.New)
        act(m, "Open…", self.open_dialog, QKeySequence.Open)
        self.recent_menu = m.addMenu("Open Recent")
        self.recent_menu.aboutToShow.connect(self.fill_recent)
        self.left_menu = m.addMenu("Recover Unsaved Work")
        self.left_menu.aboutToShow.connect(self.fill_left)
        m.addSeparator()
        act(m, "Save", self.save, QKeySequence.Save)
        act(m, "Save As…", self.save_as, QKeySequence.SaveAs)
        m.addSeparator()
        act(m, "Import SynthDefs…", self.import_synthdefs, "Ctrl+Shift+I")
        act(m, "Import a Folder of SynthDefs…", lambda: self.import_synthdefs(folder=True))
        self.own_menu = m.addMenu("This Project's SynthDefs")
        self.own_menu.aboutToShow.connect(self.fill_own_menu)
        act(m, "Import Audio…", self.import_audio, "Ctrl+Shift+U")
        act(m, "Import MIDI…", self.import_midi, "Ctrl+Shift+J")
        self.sounds_menu = m.addMenu("This Project's Sounds")
        self.sounds_menu.aboutToShow.connect(self.fill_sounds_menu)
        m.addSeparator()
        act(m, "Export…", self.choose_export, "Ctrl+E")
        self.export_stop = act(m, "Stop Exporting", self.stop_export)
        live(m, [(self.export_stop, lambda: self.exporting)])

        m = self.menus["Edit"] = mb.addMenu("Edit")
        act(m, "Undo", self.undo, "Ctrl+Z")
        act(m, "Redo", self.redo, "Ctrl+Shift+Z")
        m.addSeparator()
        act(m, "Find and Replace…", self.finder.open_bar, "Ctrl+F")
        more = [act(m, "Find Next", lambda: self.finder.go(1), "F3"), act(m, "Find Previous", lambda: self.finder.go(-1), "Shift+F3")]
        live(m, [(a, lambda: self.finder.text.text()) for a in more])
        m.addSeparator()
        self.suggesting = toggle(m, "Suggest While Typing", self.suggesting_toggled, on=self.settings.value("suggest", True, type=bool))
        act(m, "Suggest Now", self.suggestions.ask, "Alt+Esc")
        self.suggestions.on = self.suggesting.isChecked()
        m.addSeparator()
        act(m, "Line Up Columns", self.tidy, "Ctrl+Shift+L")

        # View: what is on screen, and how large
        m = self.menus["View"] = mb.addMenu("View")
        self.show_cells = toggle(m, "Cell Grid", lambda: self.load_editor(), "Ctrl+G", True)
        self.show_flow = toggle(m, "Signal Flow", self.flow_toggled, "Ctrl+Shift+F", self.settings.value("flow", False, type=bool))
        self.show_stage = toggle(m, "Stage", self.stage_toggled, "Ctrl+Shift+P")      # for an audience: never open unasked
        sub = m.addMenu("Stage Options")
        kept = self.settings
        self.stage_look = dict(shows=kept.value("stage/shows", "both"), colours=kept.value("stage/colours", "colour"),
                               text=kept.value("stage/text", "medium"), trails=kept.value("stage/trails", "fade"))
        for kind, choices in (("shows", STAGE_SHOWS),
                              ("trails", (("fade", "Trails That Fade"), ("stay", "Trails That Stay"), ("off", "No Light Cycles"))),
                              ("colours", (("colour", "Colour"), ("mono", "White on Black"))),
                              ("text", (("small", "Small Text"), ("medium", "Medium Text"), ("large", "Large Text")))):
            if self.stage_look[kind] not in dict(choices):
                self.stage_look[kind] = choices[0][0] if kind != "text" else "medium"
            group = QActionGroup(self)
            for key, text in choices:
                group.addAction(toggle(sub, text, lambda kind=kind, key=key: self.set_stage(kind, key),
                                       on=key == self.stage_look[kind]))
            sub.addSeparator()
        self.stage_follow = toggle(sub, "Follow the Song", self.follow_toggled, on=kept.value("stage/follow", True, type=bool))
        self.stage_full = toggle(sub, "Full Screen", lambda: self.stage and self.stage.set_full(self.stage_full.isChecked()),
                                 "Ctrl+Alt+F")
        live(sub, able=[(self.stage_full, lambda: self.stage is not None)],
             ticked=[(self.stage_full, lambda: bool(self.stage and self.stage.isFullScreen()))])
        m.addSeparator()
        sub = m.addMenu("Arrangement Cells Show")
        group = QActionGroup(self)
        for key, text in (("board", "Board and Notes"), ("over", "Code and Notes"), ("caption", "Notes and a Caption"),
                          ("notes", "Notes Only")):
            a = toggle(sub, text, lambda key=key: self.set_cell_text(key), on=key == self.cell_text)
            group.addAction(a)
        m.addSeparator()
        act(m, "Zoom In", lambda: self.zoom(1.25), "Ctrl+=")
        act(m, "Zoom Out", lambda: self.zoom(0.8), "Ctrl+-")
        act(m, "Fit the Arrangement", lambda: self.fit(True))
        m.addSeparator()
        act(m, "Larger Text", lambda: self.step_scale(1), "Ctrl+Alt+=")
        act(m, "Smaller Text", lambda: self.step_scale(-1), "Ctrl+Alt+-")
        act(m, "Accessibility…", self.open_access, "Ctrl+Alt+A")
        self.reader_action = toggle(m, "Screen Reader Support", lambda: self.set_access("reader", not self.acc["reader"]),
                                    "Ctrl+Alt+R", self.acc["reader"])

        # Go: moving the selection and the keyboard
        m = self.menus["Go"] = mb.addMenu("Go")
        act(m, "Setup", lambda: self.go("setup"), "Ctrl+1")
        act(m, "Form", lambda: self.go("form"), "Ctrl+2")
        act(m, "This Track's Code", lambda: self.go("track"), "Ctrl+3")
        act(m, "This Section's Code", lambda: self.go("section"), "Ctrl+4")
        act(m, "Back to the Cell", lambda: self.go("cell"), "Ctrl+5")
        m.addSeparator()
        for text, key, step in (("Cell to the Left", "Ctrl+Alt+Left", (-1, 0)), ("Cell to the Right", "Ctrl+Alt+Right", (1, 0)),
                                ("Cell Above", "Ctrl+Alt+Up", (0, -1)), ("Cell Below", "Ctrl+Alt+Down", (0, 1))):
            act(m, text, lambda step=step: self.step_cell(*step), key)
        m.addSeparator()
        act(m, "Next Pane", lambda: self.pane(1), "F6")
        act(m, "Previous Pane", lambda: self.pane(-1), "Shift+F6")
        m.addSeparator()
        act(m, "Describe the Selection", lambda: self.announce(self.describe(), force=True), "Ctrl+I")

        # Track, Section, Cell: the three things the grid is made of, each with everything that can be done to it
        m = self.menus["Track"] = mb.addMenu("Track")
        act(m, "Add Track…", lambda: self.pick_instrument(lambda n: self.add_track(n)), "Ctrl+T")
        below = act(m, "Add Track Below…", lambda: t() and self.pick_instrument(lambda n, at=t(): self.add_track(n, at)))
        m.addSeparator()
        self.sound_menu = m.addMenu("Instrument")
        self.sound_menu.aboutToShow.connect(lambda: (self.sound_menu.clear(), self.fill_instrument_menu(
            self.sound_menu, lambda name: self.set_instrument(t(), name))))
        rename = act(m, "Rename Track…", lambda: t() and self.rename(t(), "Track name"))
        remove = act(m, "Remove Track", lambda: t() and self.remove_track(t()))
        m.addSeparator()
        mute = toggle(m, "Mute", lambda: self.toggle_flag("mute"), "Ctrl+Alt+M")
        solo = toggle(m, "Solo", lambda: self.toggle_flag("solo"), "Ctrl+Alt+S")
        fold = act(m, "Fold or Unfold Its Voices", lambda: t() and self.grid.fold(t()), "Ctrl+Alt+V")
        m.addSeparator()
        bake = act(m, "Bake the Track's Generated Cells", lambda: self.bake("track"), "Ctrl+Shift+B")
        freeze = act(m, "Render the Track to Audio", self.render_track)
        thaw = act(m, "Track Back to Code", self.track_to_code)
        live(m, [(freeze, t), (thaw, lambda: t() and self.has_audio(track=t()))] + [(a, t) for a in (below, self.sound_menu.menuAction(), rename, remove, mute, solo, fold, bake)],
             [(mute, lambda: t() and t().mute), (solo, lambda: t() and t().solo)])

        m = self.menus["Section"] = mb.addMenu("Section")
        act(m, "Add Section", self.add_section, "Ctrl+Shift+N")
        again = act(m, "Duplicate Section", lambda: sec() and self.duplicate_section(sec()))
        split = act(m, "Split Section in Half", lambda: sec() and self.split_section(sec(), sec().bars // 2), "Ctrl+D")
        m.addSeparator()
        rename = act(m, "Rename Section…", lambda: sec() and self.rename(sec(), "Section name"))
        remove = act(m, "Remove Section", lambda: sec() and self.remove_section(sec()))
        m.addSeparator()
        fire = act(m, "Trigger Section", lambda: sec() and self.trigger(sec()), "Ctrl+Shift+T")
        m.addSeparator()
        act(m, "Bake the Form", lambda: self.bake("form"), "Ctrl+Alt+B")
        freeze = act(m, "Render the Section to Audio", self.render_section)
        thaw = act(m, "Section Back to Code", self.section_to_code)
        live(m, [(freeze, sec), (fire, sec), (thaw, lambda: sec() and self.has_audio(section=sec())), (again, sec), (rename, sec), (split, lambda: sec() and sec().bars >= 2),
                 (remove, lambda: sec() and len(self.project.sections) > 1)])

        m = self.menus["Cell"] = mb.addMenu("Cell")
        copy = act(m, "Copy Cell", lambda: cell() and self.copy_cell(t(), sec()), "Ctrl+Shift+C")
        paste = act(m, "Paste Cell", lambda: cell() and self.paste_cell(t(), sec()), "Ctrl+Shift+V")
        clear = act(m, "Clear Cell", lambda: cell() and self.set_cell_code(t(), sec(), ""))
        m.addSeparator()
        roll = act(m, "Roll Again", lambda: self.roll(1), "Ctrl+R")
        back = act(m, "Roll Back to the Take Before", lambda: self.roll(-1), "Ctrl+Shift+R")
        m.addSeparator()
        bake = act(m, "Bake the Cell", lambda: self.bake("cell"), "Ctrl+B")
        m.addSeparator()
        freeze = act(m, "Render to Audio", self.render_cell, "Ctrl+Shift+A")
        fx = act(m, "Render with Its Track's Effects", lambda: self.render_cell(wet=True))
        thaw = act(m, "Back to Code", self.back_to_code)
        name = act(m, "Name This Audio…", self.name_audio)
        m.addSeparator()
        old = act(m, "Render Everything Out of Date", self.render_old, "Ctrl+Alt+E")
        has = lambda: cell() and self.project.audio.get((t().id, sec().id))
        m.aboutToShow.connect(lambda: freeze.setText("Render Again" if has() else "Render to Audio"))
        live(m, [(copy, cell), (clear, cell), (roll, cell), (bake, cell), (freeze, cell), (fx, cell), (thaw, has), (old, self.out_of_date),
                 (name, lambda: cell() and self.audio_take(t(), sec())), (paste, lambda: cell() and self.clipboard is not None),
                 (back, lambda: cell() and self.project.take(t(), sec()) > 0)])

        # Play: hearing it
        m = self.menus["Play"] = mb.addMenu("Play")
        act(m, "Play / Stop", self.toggle_play, "Ctrl+Return")
        loop = toggle(m, "Loop Section", self.loop_box.toggle, "Ctrl+L")
        act(m, "Loop Bars…", self.ask_loop, "Ctrl+Alt+L")
        section = act(m, "Loop the Selected Section Instead", lambda: self.chosen_bars() and self.forget_loop())
        m.addSeparator()
        listening = toggle(m, "Listen for OSC", lambda: self.set_listening(not self.ear))
        act(m, "Section Triggers…", lambda: Triggers(self).exec())
        m.aboutToShow.connect(lambda: loop.setText("Loop " + self.loop_words(short=True).capitalize()))
        m.addSeparator()
        self.fresh_action = toggle(m, "A New Performance on Every Play", lambda: self.set_indeterminate(not self.project.indeterminate))
        act(m, "Keep This Performance", lambda: self.set_indeterminate(False, keep=True))
        live(m, [(section, self.chosen_bars)], [(loop, self.loop_box.isChecked), (listening, lambda: self.ear)])

        # Help: learning it. On a Mac this menu also searches every other one.
        m = self.menus["Help"] = mb.addMenu("Help")
        self.show_help = toggle(m, "Language Reference", self.reference_toggled, "Ctrl+/", self.settings.value("reference", False, type=bool))
        m.addSeparator()
        act(m, "Next Lesson", self.next_lesson, "Ctrl+Shift+E")
        ex = self.examples_menu = m.addMenu("Lessons")       # a course: numbered lessons under the part each belongs to
        ex.setToolTipsVisible(True)
        self.lessons, self.lesson = [], None        # the lessons' files in order; which of them is open, if one is
        try:
            course = json.loads((EXAMPLES / "course.json").read_text())
        except (OSError, ValueError):
            course = []
        for part in course:
            if not ex.isEmpty():
                ex.addSeparator()
            ex.addAction(part["part"]).setEnabled(False)        # a heading; a menu's own section titles are not drawn on a Mac
            for lesson in part["lessons"]:
                p = EXAMPLES / (lesson["file"] + ".tesserae")
                if p.exists():
                    a = act(ex, f"{len(self.lessons) + 1}   {lesson['title']}", lambda i=len(self.lessons): self.open_lesson(i))
                    a.setToolTip(lesson.get("about", ""))
                    a.setStatusTip(lesson.get("about", ""))
                    self.lessons.append(p)
        others = [p for p in sorted(EXAMPLES.glob("*.tesserae")) if p not in self.lessons]     # any the course does not list
        if others:
            ex.addSeparator()
        for p in others:
            act(ex, p.stem.replace("-", " ").title(), lambda p=p: self.open(p, example=True))
        m.addSeparator()
        act(m, "About tesserae", lambda: About(self).exec()).setMenuRole(QAction.AboutRole)    # a Mac has it in the app's own menu
        self.reference_toggled()
        self.flow_toggled(say=False)

        # names for screen readers: the painted panes describe themselves, and say what the keys do
        for widget, name, about in (
                (self.grid, "Arrangement", "Tracks down, sections across. Arrow keys move between cells and their headers. "
                                           "Return edits the code, Space plays, M mutes and S solos the track, V folds its voices, F opens the form. "
                                           "Each row is a group holding its header and cells; pressing one selects it."),
                (self.cells, "Cell grid", "The selected cell's own grid. Arrow keys move, Return edits a cell, Delete clears it. "
                             "Each row is a group of cells; pressing one puts the cursor on it."),
                (self.ribbon, "Form strip", "The song as it will play, part by part. Pressing a part selects its section."),
                (self.editor, "Code", ""), (self.play_button, "Play or stop", ""), (self.loop_box, "Loop the selected section", ""),
                (self.tempo, "Tempo in beats a minute", ""), (self.track_name, "Track name", ""), (self.inst_button, "Track sound", ""),
                (self.gain, "Track level", ""), (self.bus_gain, "Bus level", ""), (self.section_name, "Section name", ""), (self.bars, "Bars in the section", ""),
                (self.metre, "Beats to the bar in the section", "The lowest setting follows the song's"),
                (self.bpb, "Beats per bar", ""), (self.seed, "Chance seed", ""), (self.fresh, "A new performance on every play", ""), (self.controls, "The sound's controls", ""),
                (self.help, "Language reference", ""), (self.status, "Mistake in the code", ""), (self.count, "What the code gives", ""),
                (self.where, "Position and tempo", "")):
            widget.setAccessibleName(name)
            widget.setAccessibleDescription(about)
        self.cells.moved.connect(lambda words: self.announce(words))

    # -- accessibility -----------------------------------------------------------
    def restyle(self):
        """Apply the size, theme and palette to everything already on screen."""
        global Z
        Z = self.acc["scale"]
        apply_look(self.acc["theme"], self.acc["palette"])
        app = QApplication.instance()
        font = QFont(BASE_FONT)
        font.setPointSizeF(BASE_FONT.pointSizeF() * Z)
        app.setFont(font)
        dark(app)
        side = int(15 * Z)                 # tick boxes with an edge that shows, and a tick drawn to match the theme
        tick = QPixmap(side * 2, side * 2)
        tick.fill(Qt.transparent)
        tp = QPainter(tick)
        tp.setRenderHint(QPainter.Antialiasing)
        tp.setPen(QPen(QColor("#101116"), side * 0.36, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        tp.drawPolyline([QPointF(side * 0.44, side * 1.04), QPointF(side * 0.84, side * 1.44), QPointF(side * 1.56, side * 0.56)])
        tp.end()
        path = os.path.join(tempfile.gettempdir(), f"tesserae-tick-{os.getpid()}.png")
        tick.save(path)
        app.setStyleSheet(
            f"QCheckBox::indicator {{ width:{side}px; height:{side}px; border:{max(1, round(1.5 * Z))}px solid {DIM}; "
            f"border-radius:3px; background:{BASE} }} "
            f"QCheckBox::indicator:checked {{ background:{ACCENT}; border-color:{TEXT}; image:url({path}) }} "
            f"QCheckBox::indicator:disabled {{ border-color:{FAINT} }} "
            + scroll_bars() + " " + boxes())
        for w in self.findChildren(QWidget):
            if not isinstance(w, (Grid, Ribbon, CellGrid, Entry, Numbers, CodeEdit)) and not self.editor.isAncestorOf(w):
                w.setFont(font)
        self.editor.rescale(self.acc["cursor"])
        for label, size in ((self.title, 12), (self.status, 11), (self.count, 11), (self.where, 12), (self.route, 11)):
            label.setFont(mono(size * Z))
        self.title.setStyleSheet(f"color:{TEXT}; padding:6px 2px 2px 2px")
        self.count.setStyleSheet(f"color:{DIM}; padding:6px 4px 2px 2px")
        self.cell_scroll.setStyleSheet(f"QScrollArea {{ background:{BASE} }}")
        self.style_transport()
        for label in self.dim_labels:
            label.setStyleSheet(f"color:{DIM}")
        for widget, width in ((self.track_name, 110), (self.section_name, 100), (self.gain, 110), (self.bus_gain, 110),
                              (self.bars, 62), (self.metre, 82), (self.bpb, 56), (self.seed, 80)):
            widget.setFixedWidth(int(width * Z))
        self.inst_button.setMinimumWidth(int(110 * Z))
        self.inst_button.setStyleSheet(            # of a height with the boxes beside it
            f"QPushButton {{ background:{RAISED}; color:{TEXT}; border:1px solid {LINE}; border-radius:{int(5 * Z)}px; "
            f"padding:{max(1, int(2 * Z))}px {int(10 * Z)}px; min-height:{int(18 * Z)}px }} "
            f"QPushButton:hover {{ border-color:{DIM} }} QPushButton:pressed {{ background:{LINE} }}")
        self.export_bar.setFixedSize(int(130 * Z), int(8 * Z))
        self.export_bar.setStyleSheet(f"QProgressBar {{ background:{LINE}; border:none; border-radius:{int(4 * Z)}px }} "
                                      f"QProgressBar::chunk {{ background:{ACCENT}; border-radius:{int(4 * Z)}px }}")
        self.strip.fit()
        self.finder.rescale()
        self.find_strip.fit()
        self.show_where(None if not (self.player and self.player.playing) else self.player.position)
        self.grid.resize_to_project()
        self.load_editor()
        self.ribbon.arrange()
        self.refresh()
        QTimer.singleShot(0, self, lambda: (self.fit(), self.fit_code()))     # dropped if the window has gone

    def set_access(self, key, value):
        self.acc[key] = value
        self.settings.setValue("access/" + key, value)
        if key in ("scale", "theme", "palette", "cursor"):
            self.restyle()
        if key == "reader":
            self.reader_changed()
        if key == "speak" and value:
            self.announce("Announcements will be spoken.", force=True)

    def reader_changed(self):
        Handles.on = self.acc["reader"]
        self.reader_action.setChecked(self.acc["reader"])
        self.sync_access()

    def reset_access(self):
        for key, value in dict(scale=1.0, theme="standard", palette="vivid", focus=False, cursor=False, motion=False,
                               speak=False, beep=False, reader=False).items():
            self.acc[key] = value
            self.settings.setValue("access/" + key, value)
        self.reader_changed()
        self.restyle()

    def step_scale(self, by):
        i = max(0, min(len(SCALES) - 1, SCALES.index(self.acc["scale"]) + by))
        self.set_access("scale", SCALES[i])
        self.announce(f"Text size {round(SCALES[i] * 100)} percent", force=True)

    def open_access(self):
        Access(self).exec()

    def voice_available(self):
        try:
            from PySide6.QtTextToSpeech import QTextToSpeech  # noqa: F401
            return True
        except ImportError:
            return False

    def announce(self, words, force=False):
        """Say something to whoever cannot see it: a screen reader if support for one is on, and the voice if
        that is. Either also shows it at the bottom of the window; force shows it there regardless."""
        if not words or not (self.ready or force):
            return
        self.said = words
        if force or self.acc["reader"] or self.acc["speak"]:
            self.statusBar().showMessage(words, 6000)
        if self.acc["reader"]:
            try:
                QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self, words))
            except Exception:      # an accessibility bridge that will not take it must not stop the work
                pass
        if self.acc["speak"] and self.voice_available():
            if self.voice is None:
                from PySide6.QtTextToSpeech import QTextToSpeech
                self.voice = QTextToSpeech(self)
            self.voice.stop()
            self.voice.say(words.replace("×", "and"))

    def describe(self):
        """The selection in words."""
        k, t, s, p = self.selection[0], self.sel_track(), self.sel_section(), self.project
        state = lambda t: (", muted" if t.mute else "") + (", solo" if t.solo else "")  # noqa: E731
        result = self.status.text().replace("\n", " ") + (f" {self.route_said}." if self.route_said else "")
        heard = self.level(("track", t.id)) if t and k in ("cell", "track") else None
        if heard and heard[1] > METER_LO:
            result += f" Its track peaks at {minus(heard[1])} decibels."
        if self.levels.get("left"):
            said = self.output.words(spoken=True)[0]
            result += f" {said[0].upper()}{said[1:]}."
        if k == "cell" and t and s:
            return f"Cell: track {t.name}{state(t)}, section {s.name}, {p.section_beats(s)} beats. {result}"
        if k == "track" and t:
            return f"Track {t.name}, sound {t.instrument}{state(t)}. Its code runs before each of its cells. {result}"
        if k == "section" and s:
            return f"Section {s.name}, {s.bars} bar{'s' if s.bars != 1 else ''}{f' of {s.beats:g} beats' if s.beats else ''}. Its code runs before each cell in it. {result}"
        if k == "form":
            return f"Form: which sections play, and when. {result}"
        return f"Setup: code that runs before every cell. {p.tempo:g} beats a minute, {p.beats_per_bar} beats to the bar. {result}"

    def go(self, kind):
        p, t, s = self.project, self.sel_track(), self.sel_section()
        if kind in ("setup", "form"):
            self.select((kind,))
        elif kind == "track" and (t or p.tracks):
            self.select(("track", (t or p.tracks[0]).id))
        elif kind == "section" and (s or p.sections):
            self.select(("section", (s or p.sections[0]).id))
        elif kind == "cell" and p.tracks and p.sections:
            last = self.last_cell or ()
            t = t or self.by_id(p.tracks, last[1] if last else None) or p.tracks[0]
            s = s or self.by_id(p.sections, last[2] if last else None) or p.sections[0]
            self.select(("cell", t.id, s.id))
        self.editor.setFocus()

    def pane(self, by):
        """Move the keyboard between the arrangement, the code and the cell grid."""
        panes = [w for w in (self.grid, self.editor, self.cells) if w.isVisible()]
        here = QApplication.focusWidget()
        i = next((i for i, w in enumerate(panes) if w is here or w.isAncestorOf(here)), -1) if here else -1
        target = panes[(i + by) % len(panes)]
        target.setFocus()
        self.announce(target.accessibleName() + ". " + (self.cells.describe() if target is self.cells else self.describe()))

    def sync_access(self):
        """Bring the unseen handles over the drawn panes up to date."""
        if self.ready:
            self.grid.sync_access()
            self.cells.sync_access()
            self.ribbon.sync_access()

    def toggle_flag(self, name, track=None):
        t = track or self.sel_track()
        if t:
            self.checkpoint()
            setattr(t, name, not getattr(t, name))
            self.load_editor()
            self.refresh()
            self.announce(f"Track {t.name} " + ({"mute": "muted", "solo": "solo"}[name] if getattr(t, name)
                                                else {"mute": "unmuted", "solo": "no longer solo"}[name]))

    # -- view --------------------------------------------------------------------
    def set_cell_text(self, key):
        self.cell_text = key
        self.settings.setValue("cells", key)
        self.grid.update()

    def step_cell(self, dx, dy):
        """Move to the next cell over and keep typing: no mouse needed between cells."""
        p, t, s = self.project, self.sel_track(), self.sel_section()
        if not p.tracks or not p.sections:
            return
        ti = p.tracks.index(t) if t else 0
        si = p.sections.index(s) if s else 0
        if self.selection[0] == "cell":
            ti, si = max(0, min(len(p.tracks) - 1, ti + dy)), max(0, min(len(p.sections) - 1, si + dx))
        self.select(("cell", p.tracks[ti].id, p.sections[si].id))
        self.editor.setFocus()

    def reference_toggled(self):
        on = self.show_help.isChecked()
        self.settings.setValue("reference", on)
        self.help.setVisible(on)
        self.side_panel()

    def suggesting_toggled(self):
        self.suggestions.on = on = self.suggesting.isChecked()
        self.settings.setValue("suggest", on)
        self.suggestions.shut()
        self.announce("Suggestions while typing are " + ("on." if on else "off."))

    def flow_toggled(self, say=True):
        """The signal flow takes the arrangement's place, or gives it back."""
        on = self.show_flow.isChecked()
        self.settings.setValue("flow", on)
        self.grid.scroll.setVisible(not on)
        self.flow_scroll.setVisible(on)
        if on:
            self.flow.refit()
        self.fit()
        if say:
            self.announce("Signal flow: every track through its effects, into its bus or the song, and out" if on else "Arrangement")

    def side_panel(self):
        """The right-hand column: as wide as it needs, gone when there is nothing in it."""
        on, sound = self.show_help.isChecked(), self.sel_track() is not None
        self.controls.setVisible(sound)
        self.right.setVisible(on or sound)
        want = 340 if on else 210
        sizes = self.lower.sizes()
        if self.right.isVisible() and sizes[1] != want and sum(sizes):
            self.lower.setSizes([max(200, sum(sizes) - want), want])

    def open_to_fit(self):
        """Show the window filling the screen, but for the menu bar and the Dock. Made smaller again, it is in the middle and
        still all on the screen."""
        room = self.screen().availableGeometry()
        size = QSize(min(1280, round(room.width() * 0.85)), min(800, round(room.height() * 0.85)))
        self.resize(size)
        self.move(room.x() + (room.width() - size.width()) // 2, room.y() + (room.height() - size.height()) // 2)
        self.showMaximized()

    def fit(self, force=False):
        """Give the arrangement the height its tracks need, and the rest to the editor."""
        if force:
            self.fitted = True
        total = sum(self.split.sizes())
        if self.fitted and total:
            need = (self.flow.tall if self.show_flow.isChecked() else self.grid.bottom()) + 58 + (self.ribbon.height() if self.ribbon.isVisible() else 0)
            top = max(150, min(need, int(total * 0.62)))
            self.split.setSizes([top, total - top])

    def fit_code(self):
        """The code comes first; the cell grid beside it takes the width it needs, up to 45%."""
        total = sum(self.code_split.sizes())
        if self.code_fitted and total and self.cell_scroll.isVisible():
            grid = max(200, min(self.cells.minimumWidth() + 24, int(total * 0.45)))
            self.code_split.setSizes([total - grid, grid])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "suggestions"):
            self.suggestions.shut()
        QTimer.singleShot(0, self, self.fit)
        QTimer.singleShot(0, self, self.fit_code)

    # -- the stage -------------------------------------------------------------
    def stage_toggled(self):
        """Open the window for an audience, or shut it."""
        if self.show_stage.isChecked() and not self.stage:
            self.stage = stage.Stage(self, **self.stage_look)
            self.stage.closed.connect(self.stage_closed)
            self.stage.present()
            self.stage.frame()
            self.announce("Stage open" + (", full screen on the other display." if self.stage.isFullScreen() else "."))
        elif not self.show_stage.isChecked() and self.stage:
            self.stage.close()

    def stage_closed(self):
        if self.stage:
            self.stage.deleteLater()
            self.stage = None
            self.stage_kept = None
            self.show_stage.setChecked(False)
            self.announce("Stage closed.")

    def set_stage(self, kind, key):
        """What the stage shows, its colours or the size of its code: kept for next time."""
        self.stage_look[kind] = key
        self.settings.setValue("stage/" + kind, key)
        if self.stage:
            self.stage.choose(**self.stage_look)

    def follow_toggled(self):
        self.settings.setValue("stage/follow", self.stage_follow.isChecked())
        self.stage_kept = None

    def stage_scene(self):
        """What the stage shows at this moment: the code and what is lit in it, and for each track the notes of the bar
        being played with how loud it is. At rest it is the editor's code and the selected section's first bar, lying
        flat. While the song plays it follows the song, unless that is turned off: the code is every track's cell in
        whichever section is sounding, each under its track's name, and there is no cursor in any."""
        p, k, t, s = self.project, self.selection[0], self.sel_track(), self.sel_section()
        beat = self.grid.beat()
        kept = self.stage_kept
        token = (self.edits, int(time.monotonic() * 2), self.selection)     # an edit, or half a second, and it is found afresh
        if not kept or kept["token"] != token or not (beat is None if kept["until"] is None else
                                                      beat is not None and kept["from"] <= beat < kept["until"]):
            parts = self.score.parts_at(beat) if beat is not None else []
            part = next((q for q in parts if q.section is s), parts[0] if parts else None)
            if beat is None:
                part = self.score.first(s) if s else None
            section = part.section if part else s or (p.sections[0] if p.sections else None)
            metre = float(p.bar_beats(section)) if section else float(p.beats_per_bar)
            bar = int(float(beat - part.start) // metre) if part and beat is not None else 0
            steps = int(round(metre * 4))
            steps = max(1, steps if steps <= 32 else int(round(metre * 2)) if metre * 2 <= 48 else int(round(metre)))
            tracks = []
            for i, track in enumerate(p.tracks if section else ()):
                r = notes = None
                if p.audible(track) and (part is None or part.plays(track)):
                    r, low = self.score.result(track, section, part), (bar - 1) * metre
                    notes = tuple((round(e.beat - bar * metre, 4), round(float(e.hold), 4),
                                   None if e.pitch is None else float(e.pitch)) for e in r.events
                                  if low <= e.beat < low + 2 * metre and not (e.sample and e.sample[0] == "record"))
                tracks.append((track, TRACK_COLOURS[i % len(TRACK_COLOURS)], r, notes or (),
                               (track.code if r.rule else p.cell(track, section)) if r else ""))
            played = self.score.parts
            now = played.index(part) if part in played and beat is not None else None
            start = max(0, (now or 0) - 2)
            ends = (float(part.start) + bar * metre, min(float(part.start) + (bar + 1) * metre, float(part.end))) \
                if part and beat is not None else (None, None)
            shown = None            # the cells shown in the editor's place: (name, colour, as worked out, code, effects asked for)
            what = {"setup": "setup", "form": "form", "track": f"track {t.name}" if t else "",
                    "section": f"section {s.name}" if s else "", "cell": f"{t.name} × {s.name}" if t and s else ""}[k]
            if self.stage_follow.isChecked() and beat is not None and part and k != "form":
                shown, what = [], section.name
                for track, colour, r, _, source in tracks:
                    if not r or not source.strip():
                        continue
                    asks = []
                    for i, line in enumerate(source.split("\n")):
                        ask = self.FX_ASK.search(line.split("//")[0])
                        to = self.FX_TO.search(ask.group(2)) if ask else None
                        if ask:
                            asks.append((i, ask.group(1), (("all",) if to.group(1) == "all" else ("bus", to.group(1))) if to
                                         else ("track", track.id)))
                    shown.append((track.name, colour, r, source.rstrip("\n"), asks))
            kept = self.stage_kept = {
                "shown": shown,
                "token": token, "from": ends[0], "until": ends[1], "part": part, "metre": metre, "bar": bar, "steps": steps,
                "tracks": tracks, "playing": now,
                "tint": SECTION_COLOURS[p.sections.index(section) % len(SECTION_COLOURS)] if section else SECTION_COLOURS[0],
                "form": tuple((q.section.name, i == now) for i, q in enumerate(played[start:start + 9], start)),
                "title": "tesserae · {} · {}".format(Path(self.path).stem if self.path else "Untitled", what)}
        part, metre, bar = kept["part"], kept["metre"], kept["bar"]
        local = float(beat - part.start) if part and beat is not None else None
        deep = getattr(getattr(self, "stage", None), "shows", None) in stage.DEEP      # no code is seen there, so none is looked at
        rows = []
        for track, colour, r, notes, source in kept["tracks"]:
            says = ""
            if r and local is not None and not r.error and not deep:
                j = bisect.bisect_right(r.trace, (local, float("inf")))
                for at, until, _, a, b, _, _ in reversed(r.trace[max(0, j - 60):j]):
                    if until > local and b > a:
                        says = " ".join(source[a:b].split())[:48]
                        break
            heard = self.level(("track", track.id)) if self.server and beat is not None else None
            rows.append(stage.Row(track.name, colour, says, round(meter_place(heard[0]) * 40) / 40 if heard else None, notes,
                                  "kick" in f"{track.name} {track.instrument}".lower()))
        if kept["shown"] is not None and local is not None:         # following the song: every track's code
            panels = []
            for name, own, r, code, asks in kept["shown"]:
                if deep:
                    panels.append(stage.Panel(name, own, code, None, (), (), ""))
                    continue
                j = bisect.bisect_right(r.trace, (local, float("inf")))
                lit = tuple(sorted({(a, min(b, len(code)), own if h == 0 else TRACK_COLOURS[h % len(TRACK_COLOURS)])
                                    for at, until, h, a, b, _, _ in r.trace[max(0, j - 400):j]
                                    if until > local and min(b, len(code)) > a}))
                effects = tuple((line, FX_COLOURS[FX_FAMILY.get(fx, "")]) for line, fx, scope in asks
                                if self.effect_running(scope, fx, beat, None))
                panels.append(stage.Panel(name, own, code, None, lit, effects, str(r.error).split("\n")[0] if r.error else ""))
        else:
            own = TRACK_COLOURS[p.tracks.index(t) % len(TRACK_COLOURS)] if k == "cell" and t else None
            lit = tuple(sorted({(a, b, own if own and h == 0 else TRACK_COLOURS[h % len(TRACK_COLOURS)]) for a, b, h, _, _ in self.marks}))
            effects = tuple(sorted((line, FX_COLOURS[FX_FAMILY.get(name, "")])
                                   for line, (name, running) in self.editor.fx_marks.items() if running))
            watched = self.stage_follow.isChecked() and beat is not None        # a song being watched has no cursor in it
            panels = [stage.Panel("", own or stage.INK, self.editor.toPlainText(),
                                  None if watched else self.editor.textCursor().position(), lit, effects,
                                  self.status.text() if self.heard[1] else "")]
        return stage.Scene(
            title=kept["title"], panels=tuple(panels), rows=tuple(rows), beats=metre,
            origin=None if local is None else float(part.start) + bar * metre,
            steps=kept["steps"], at=None if local is None else round((local - bar * metre) * 256) / 256, form=kept["form"],
            where=re.sub(r"\s{2,}", "   ", self.where.text().strip()), still=bool(self.acc["motion"]), part=kept["playing"],
            tint=kept["tint"])

    # -- selection -------------------------------------------------------------
    def by_id(self, items, ident):
        return next((x for x in items if x.id == ident), None)

    def sel_track(self):
        return self.by_id(self.project.tracks, self.selection[1]) if self.selection[0] in ("track", "cell") else None

    def sel_section(self):
        s = self.selection
        ident = s[2] if s[0] == "cell" else s[1] if s[0] == "section" else None
        return self.by_id(self.project.sections, ident)

    def select(self, selection):
        self.selection = selection
        if selection[0] in ("track", "cell") and not self.sel_track() or \
                selection[0] in ("section", "cell") and not self.sel_section():
            self.selection = ("setup",)
        self.typing = False
        if self.selection[0] == "cell":
            self.last_cell = self.selection
        self.load_editor()
        if self.player and self.player.playing and self.loop_box.isChecked() and not self.chosen_bars():
            self.player.retime(self.loop_range())
        changed = self.heard[0] != self.selection
        self.refresh()
        if changed:
            self.announce(self.describe())

    def current_code(self):
        k, t, s = self.selection[0], self.sel_track(), self.sel_section()
        return (self.project.setup if k == "setup" else self.project.form if k == "form" else t.code if k == "track"
                else s.code if k == "section" else self.project.cell(t, s))

    def load_editor(self):
        self.loading = True
        k, t, s, p = self.selection[0], self.sel_track(), self.sel_section(), self.project
        code = self.current_code()
        if self.editor.toPlainText() != code:
            self.editor.setPlainText(code)
        self.title.setText({"setup": "Setup · runs before every cell",
                            "form": "Form · which sections play, and when · a grid like any cell, with section names in it",
                            "track": f"Track code · {t.name if t else ''} · runs before each of its cells",
                            "section": f"Section code · {s.name if s else ''} · runs before each cell in it",
                            "cell": (f"<span style='color:{TRACK_COLOURS[p.tracks.index(t) % len(TRACK_COLOURS)]}'>{t.name}</span>"
                                     f" <span style='color:{DIM}'>×</span> "
                                     f"<span style='color:{SECTION_COLOURS[p.sections.index(s) % len(SECTION_COLOURS)]}'>{s.name}</span>"
                                     f" <span style='color:{DIM}'>· {p.section_beats(s)} beats</span>") if t and s else ""}[k])
        self.cell_scroll.setVisible(k in ("cell", "form") and self.show_cells.isChecked())
        if k == "form" or k == "cell" and t:
            self.cells.colour = QColor(TRACK_COLOURS[p.tracks.index(t) % len(TRACK_COLOURS)] if t else ACCENT)
            self.cells.words = set(self.score.section_names()) if k == "form" else set()
            self.cells.tints = ({x.name: QColor(SECTION_COLOURS[i % len(SECTION_COLOURS)]) for i, x in enumerate(p.sections)}
                                if k == "form" else {})
            self.cells.load(code)
            QTimer.singleShot(0, self, self.fit_code)
        self.editor.setPlaceholderText(
            ("// empty: this track's rule plays here. Anything written replaces it; a comment keeps it silent"
             if k == "cell" and t and lang.has_rule(t.code) else "note(0, step: 1) | note(4, step: 1) | rest(2)") if k == "cell" else
            "set(step: 1/4)\n> | note(0) | note(4) | <      // a rule: every empty cell on this track plays it" if k == "track" else
            "Intro | Verse | Verse(transpose: 5) | Out | @" if k == "form" else "def tune = steps([0, _, 4], step: 1/2)\nscale(\\minor, root: D3)")
        self.track_box.setVisible(t is not None)
        self.section_box.setVisible(s is not None)
        self.project_box.setVisible(k == "setup")
        self.strip.fit()
        if t:
            self.track_name.setText(t.name)
            self.inst_button.setText(t.instrument)
            self.show_levels()
            self.mute.setChecked(t.mute)
            self.solo.setChecked(t.solo)
        if s:
            self.section_name.setText(s.name)
            self.bars.setValue(s.bars)
            self.metre.setValue(s.beats)
        self.bpb.setValue(p.beats_per_bar)
        self.seed.setValue(p.seed)
        self.seed.setEnabled(not p.indeterminate)
        self.fresh.setChecked(p.indeterminate)
        self.fresh_action.setChecked(p.indeterminate)
        self.tempo.setValue(p.tempo)
        inst = self.library.get(t.instrument) if t else None
        html = f"<p style='color:{BAD}'>{t.instrument} is not installed. Drop its .scsyndef or .scd file on the window to bring it in.</p>" if t else ""
        if inst:
            rows = "".join(f"<tr><td><code>{k}</code></td><td style='color:{DIM};padding-left:14px'>{v:.4g}</td></tr>"
                           for k, v in inst.params.items())
            kind = ("pitched" if inst.pitched else "unpitched: use note()") + (", held for the note's length" if inst.gated else ", rings out by itself")
            html = (f"<h4>{inst.name.upper()} · {inst.group}</h4><p style='color:{DIM}'>{kind}</p>"
                    f"<p>Controls, as keywords: <code>note(0, {next(iter(inst.params), 'amp')}: …)</code></p>"
                    f"<table>{rows}</table>")
        self.controls.setHtml(html)
        self.side_panel()
        self.loading = False

    # -- change bookkeeping ----------------------------------------------------
    def checkpoint(self):
        """Remember the project as it is now, as one undo step."""
        snap = self.project.to_json()
        if not self.undo_stack or self.undo_stack[-1] != snap:
            self.undo_stack.append(snap)
            del self.undo_stack[:-200]
        self.redo_stack.clear()
        self.level_run = None

    def restore(self, snap):
        self.level_run = None
        seed = self.project.seed
        self.project.__dict__.update(Project.from_json(snap).__dict__)
        self.use_synths()
        if self.project.indeterminate:      # its seed is not kept with it: stay with the performance that is showing
            self.project.seed = seed
        self.use_audio()
        self.grid.resize_to_project()
        self.fit()
        self.select(self.selection)

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.project.to_json())
            self.restore(self.undo_stack.pop())

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.project.to_json())
            self.restore(self.redo_stack.pop())

    def changed(self, structure=False):
        if structure:
            self.grid.resize_to_project()
            self.fit()
            self.load_editor()
            if self.player and self.player.playing:
                on = self.loop_box.isChecked()
                self.player.retime(self.loop_range() if on else None, within=bool(on and self.chosen_bars()))
        self.refresh()

    def refresh(self):
        self.edits += 1
        self.show_loop()
        self.follow_loop()
        self.grid.check_height()
        if not (self.player and self.player.playing):
            self.show_where(None)           # at rest the readout says where Play would start
        k, t, s = self.selection[0], self.sel_track(), self.sel_section()
        text, colour = "", DIM
        if k == "cell" and t and s:
            r = self.score.result(t, s)
            if r.error:
                text, colour = str(r.error) + ("\nStill playing the last version that worked." if r.stale else ""), BAD
            elif self.project.cell(t, s).strip():
                text = f"{len(r.events)} note{'s' if len(r.events) != 1 else ''}"
            elif r.rule:
                text = f"{len(r.events)} note{'s' if len(r.events) != 1 else ''}, from {t.name}'s rule"
            else:
                text = "Empty cell: silent."
            extra, wrong, names = self.score.voiced(t, s)
            if names and not r.error:
                if wrong:
                    text, colour = f"In the voice {names[0] if len(names) == 1 else 's'}: {wrong}".replace("voice s:", "voices:"), BAD
                else:
                    text += f" + {len(extra)} from {' and '.join(names)}"
            if r.reads and not r.error:
                text += ", reading " + " and ".join("itself last time" if x == "last" else x for x in r.reads)
            if r.visits and not r.error:
                text += ", crossing " + crossed_names(r, self.project)
            if not r.error:
                text += meetings_text(r)
            if self.project.take(t, s):
                text += f". Take {self.project.take(t, s) + 1}"
            if self.audio_said(t, s):
                text += ". " + self.audio_said(t, s).capitalize()
        elif k == "form":
            r, parts = self.score.form_result, self.score.parts
            bars = round(self.score.where(self.score.length)[0], 3)
            if r.error:
                text, colour = f"{r.error}\nPlaying the sections in order until this is fixed.", BAD
            elif not self.project.form.strip():
                text = "No form: the sections play once each, left to right."
            else:
                text = (f"{len(parts)} section{'s' if len(parts) != 1 else ''} over {bars:g} bars"
                        + (f"; it does not stop by itself, so it is played for {FORM_BARS} bars. End a path with @ to stop."
                           if bars >= FORM_BARS else ""))
            e = r.error
        else:
            label = "setup" if k == "setup" else f"track {t.name}" if k == "track" and t else f"section {s.name}" if s else ""
            e = self.score.header_error(label)
            if e:
                text, colour = str(e), BAD
        err = (r.error if t and s else None) if k == "cell" else e
        mine = err and (err.source == k if k in ("cell", "form") else True)
        bad = err.cell if mine and k in ("cell", "form") else None
        line = err.line if mine else None
        if line != self.editor.bad_line:
            self.editor.bad_line = line
            self.editor.numbers.update()
        if bad != self.cells.bad:
            self.cells.bad = bad
            self.cells.update()
        html, self.route_said = self.signal_path()
        self.route.setText(html)
        self.route.setToolTip(self.route_said)
        self.route.setVisible(bool(html))
        self.show_levels()                  # a track's code may just have named another bus
        self.show_audio()
        self.show_effects(self.player.position if self.player and self.player.playing else None)
        self.status.setText(text)             # mistakes go under the code; anything else beside the title
        self.status.setStyleSheet(f"color:{colour}")
        self.status.setVisible(colour == BAD)
        self.count.setText("" if colour == BAD else text)
        self.count.setToolTip("" if colour == BAD else text)
        was, wrong = self.heard, colour == BAD
        self.heard = (self.selection, wrong, text)
        if was[0] == self.selection and self.ready:       # the same code, with a new outcome
            if wrong and (not was[1] or was[2] != text):
                self.announce("Mistake. " + text.replace("\n", " "))
                if self.acc["beep"] and not was[1]:
                    QApplication.beep()
            elif was[1] and not wrong:
                self.announce("Fixed. " + text)
        self.ribbon.arrange()
        if self.find_strip.isVisibleTo(self):
            self.finder.recount()
        self.sync_access()
        name = Path(self.path).stem if self.path else "Untitled"
        self.setWindowTitle(f"{name}{' •' if self.project.to_json() != self.saved else ''} — tesserae")
        self.grid.update()

    def code_typed(self):
        if self.loading:
            return
        if not self.typing:
            self.checkpoint()
            self.typing = True
        self.idle.start()
        code, k, t, s = self.editor.toPlainText(), self.selection[0], self.sel_track(), self.sel_section()
        if k == "setup":
            self.project.setup = code
        elif k == "form":
            self.project.form = code
            self.cells.load(code)
            self.fit_code()
        elif k == "track":
            t.code = code
        elif k == "section":
            s.code = code
        else:
            self.project.set_cell(t, s, code)
            self.cells.load(code)
            self.fit_code()
        self.debounce.start()

    def grid_edited(self, code):
        """An edit made in the cell grid: rewrite the text, as one undo step."""
        self.typing = False
        c = self.editor.textCursor()
        c.select(QTextCursor.Document)
        c.insertText(code)
        self.typing = False
        self.debounce.stop()
        self.refresh()

    def tidy(self):
        neat = lang.tidy(self.editor.toPlainText())
        if neat != self.editor.toPlainText():
            c = self.editor.textCursor()
            c.select(QTextCursor.Document)
            c.insertText(neat)

    FX_ASK = re.compile(r"\bfx\(\s*\\(\w+)(.*)")
    FX_TO = re.compile(r"\bto:\s*\\(\w+)")

    def show_effects(self, beat):
        """Mark each line of the code that asks for an effect, and light the ones running at this beat."""
        k, t, s = self.selection[0], self.sel_track(), self.sel_section()
        marks = {}
        for i, line in enumerate(self.editor.toPlainText().split("\n") if k != "form" else ()):
            asks = self.FX_ASK.search(line.split("//")[0])
            if asks:
                to = self.FX_TO.search(asks.group(2))
                scope = (("all",) if to.group(1) == "all" else ("bus", to.group(1))) if to else ("track", t.id) if t else None
                marks[i] = (asks.group(1), self.effect_running(scope, asks.group(1), beat, s if k in ("cell", "section") else None))
        if marks != self.editor.fx_marks:
            self.editor.fx_marks = marks
            self.editor.numbers.update()
        if self.flow_scroll.isVisible():        # the flow lights what is running too
            self.flow.beat = beat
            self.flow.refit()

    def effect_running(self, scope, name, beat, section):
        """Whether an effect is on at a beat of the song. scope None is any track's; a section given must be the
        one playing, since its code or cell is what asks."""
        if beat is None or section and not any(part.section is section for part in self.score.parts_at(beat)):
            return False
        return any(n == name and (scope == on or scope is None and on[0] == "track") and run[0][0] <= beat < run[-1][1]
                   for on, n, run in self.score.effect_uses())

    def signal_path(self):
        """What the selection's sound passes through, in order, as (rich text, plain words). For a cell or a
        section it is the effects in that section; for a track or the setup, those anywhere in the song."""
        k, t, s = self.selection[0], self.sel_track(), self.sel_section()
        if k == "form":
            return "", ""
        lanes, bars, buses = self.grid.fx()
        here = s if k in ("cell", "section") else None

        def names(scope):
            found = [n for n in lanes.get(scope, ()) if not here or any(sid == here.id for sid, *_ in bars[scope, n])]
            return [(n, " by " + " and ".join(by) if by else "") for n in found for by in [self.grid.shapers(scope, n, here)]]
        stages = []                 # (what, its effects or None for a stage that has none to have, a note)
        if t:
            inst = self.library.get(t.instrument)
            bus = self.score.bus_of(t)
            if inst is not None and not inst.routed:
                stages.append((t.name, None, "its sound has no out, so it passes no track or bus effects"))
            else:
                stages += [(t.name, names(("track", t.id)), ""), ("fader", None, "")]
                stages += [(f"{bus} bus", names(("bus", bus)), ""), ("fader", None, "")] if bus else []
        else:
            stages.append(("each track", None, ""))
            stages += [(f"{bus} bus", names(("bus", bus)), "from " + ", ".join(m.name for m in buses[bus]) if buses[bus] else "")
                       for bus in buses]
        stages += [("song", names(("all",)), ""), ("out", None, "")]
        if not any(found for _, found, _ in stages) and not any(note for *_, note in stages) and not buses:
            return "", ""           # nothing to show: no effects and no buses anywhere near
        arrow = f" <span style='color:{FAINT}'>→</span> "
        html = arrow.join(
            f"<span style='color:{TEXT}'>{what}</span>"
            + (f"<span style='color:{DIM}'>: </span>" + f"<span style='color:{DIM}'>, </span>".join(
                f"<span style='color:{FX_COLOURS[FX_FAMILY.get(n, '')]}'>{n}{by}</span>" for n, by in found) if found else "")
            + (f" <span style='color:{DIM}'>({note})</span>" if note else "") for what, found, note in stages)
        where = f"in {here.name}" if here else "anywhere in the song"
        plain = ", then ".join(what + (": " + " and ".join(n + by for n, by in found) if found else "") + (f" ({note})" if note else "")
                               for what, found, note in stages)
        return f"<span style='color:{DIM}'>path</span>  {html} <span style='color:{DIM}'> · {where}</span>", f"Sound path {where}: {plain}"

    def show_playheads(self, beat):
        """Light the instructions sounding now, when the selected cell is the one playing."""
        marks, t, s = [], self.sel_track(), self.sel_section()
        if beat is not None and self.selection[0] == "form":
            r = self.score.form_result
            if not r.error and self.project.form == self.editor.toPlainText():
                marks = [(a, b, h, x, y) for at, until, h, a, b, x, y in r.trace if at <= beat < until and b > a]
        elif beat is not None and self.selection[0] == "cell" and t and s:
            part = next((part for part in self.score.parts_at(beat) if part.section is s), None)
            local = float(beat - part.start) if part else -1
            r = self.score.result(t, s, part) if part else None
            if r and not r.error and not r.rule and self.project.cell(t, s) == self.editor.toPlainText():
                marks = [(a, b, h, x, y) for at, until, h, a, b, x, y in r.trace if at <= local < until]
        if marks == self.marks:
            return
        self.marks = marks
        self.cells.lit = {(x, y): h for _, _, h, x, y in marks if x is not None}
        heads = {}
        for _, _, h, x, y in marks:
            heads.setdefault((x, y), set()).add(h)
        self.cells.met = {cell for cell, who in heads.items() if len(who) > 1 and cell[0] is not None}
        self.cells.update()
        found = []
        for a, b, h, _, _ in marks:
            sel = QTextEdit.ExtraSelection()
            colour = QColor(TRACK_COLOURS[h % len(TRACK_COLOURS)])
            colour.setAlpha(90)
            sel.format.setBackground(colour)
            sel.cursor = QTextCursor(self.editor.document())
            sel.cursor.setPosition(a)
            sel.cursor.setPosition(b, QTextCursor.KeepAnchor)
            found.append(sel)
        self.playing_marks = found
        self.mark_code()

    def mark_code(self):
        """Light the code: what the find bar has found, and over it the instructions that are sounding."""
        self.editor.setExtraSelections(self.found_marks + self.playing_marks)

    # -- edits -----------------------------------------------------------------
    def fill_instrument_menu(self, menu, chosen):
        groups = {}
        for inst in self.library.values():
            groups.setdefault(inst.group, []).append(inst.name)
        for group in sorted(groups, key=lambda g: (g != instruments.OWN, g)):       # the project's own come first
            sub = menu.addMenu(group)
            for name in sorted(groups[group], key=str.lower):
                sub.addAction(name).triggered.connect(lambda _=False, n=name: chosen(n))
        menu.addSeparator()
        menu.addAction("Import SynthDefs…").triggered.connect(lambda: self.import_synthdefs(chosen))

    def pick_instrument(self, chosen, where=None):
        menu = QMenu(self)
        self.fill_instrument_menu(menu, chosen)
        menu.exec(where or self.grid.mapToGlobal(self.grid.rect().topLeft()))

    def add_track(self, instrument, after=None):
        self.checkpoint()
        index = self.project.tracks.index(after) + 1 if after else None
        t = self.project.add_track(instrument, index=index)
        s = self.sel_section() or self.project.sections[0]
        self.changed(structure=True)
        self.select(("cell", t.id, s.id))

    def after_removal(self, kind, items, index, ident):
        """If what was selected has gone, move to its neighbour (or to setup when none is left)."""
        sel = self.selection
        slot = {"track": 1, "section": 2 if sel[0] == "cell" else 1}[kind]
        if sel[0] in (kind, "cell") and sel[slot] == ident:
            if items:
                sel = list(sel)
                sel[slot] = items[min(index, len(items) - 1)].id
                self.selection = tuple(sel)
            else:
                self.selection = ("setup",)

    def remove_track(self, track):
        self.checkpoint()
        index = self.project.tracks.index(track)
        self.project.remove_track(track)
        self.after_removal("track", self.project.tracks, index, track.id)
        self.changed(structure=True)
        self.select(self.selection)

    def set_instrument(self, track, name):
        if track:
            self.checkpoint()
            track.instrument = name
            self.changed(structure=True)

    def add_section(self, after=None):
        self.checkpoint()
        after = after or self.sel_section()
        index = self.project.sections.index(after) + 1 if after else None
        s = self.project.add_section(bars=after.bars if after else 4, index=index)
        self.changed(structure=True)
        t = self.sel_track()
        self.select(("cell", t.id, s.id) if t else ("section", s.id))

    def split_section(self, section, bar):
        if not 0 < bar < section.bars:
            return self.statusBar().showMessage("A one-bar section cannot be split.", 4000)
        self.checkpoint()
        self.project.split_section(section, bar)
        self.changed(structure=True)

    def duplicate_section(self, section):
        self.checkpoint()
        self.project.duplicate_section(section)
        self.changed(structure=True)

    def remove_section(self, section):
        if len(self.project.sections) > 1:
            self.checkpoint()
            index = self.project.sections.index(section)
            self.project.remove_section(section)
            self.after_removal("section", self.project.sections, index, section.id)
            self.changed(structure=True)
            self.select(self.selection)

    def rename(self, item, prompt):
        name, ok = QInputDialog.getText(self, prompt, prompt, text=item.name)
        if ok and name.strip():
            self.checkpoint()
            item.name = name.strip()
            self.changed(structure=True)

    def apply_name(self, item, field):
        if item and field.text().strip() and field.text().strip() != item.name:
            self.checkpoint()
            item.name = field.text().strip()
            self.changed(structure=True)

    def gain_changed(self, value):
        t = self.sel_track()
        if t and not self.loading:
            self.set_level(t.id, value / 100)

    def bus_gain_changed(self, value):
        bus = self.sel_bus()
        if bus and not self.loading:
            self.set_level(("bus", bus), value / 100)

    def sel_bus(self):
        """The bus the selected track plays into, or ""."""
        t = self.sel_track()
        inst = self.library.get(t.instrument) if t else None
        return self.score.bus_of(t) if t and (inst is None or inst.routed) else ""

    def level_of(self, key):
        """What a fader is set to. key: a track's id, or ("bus", its name)."""
        if isinstance(key, tuple):
            return self.project.bus_level(key[1])
        track = self.by_id(self.project.tracks, key)
        return track.gain if track else 0.0

    def set_level(self, key, level):
        """Move a fader. All of one move is one step to undo."""
        track = None if isinstance(key, tuple) else self.by_id(self.project.tracks, key)
        if abs(self.level_of(key) - level) < 1e-6 or not track and not isinstance(key, tuple):
            return
        if self.level_run != key:
            self.checkpoint()
            self.level_run = key
        if track:
            track.gain = level
        else:
            self.project.set_bus_level(key[1], level)
        self.show_levels()
        self.grid.frame()               # only the fader is drawn as it moves, so that the meters keep going;
        self.level_rest.start()         # the rest of the window catches up once it stops
        if self.flow_scroll.isVisible():
            self.flow.update()          # the faders are in the signal flow too

    def nudge_level(self, key, decibels_more):
        """Turn a fader up or down by so many decibels, as one step."""
        level = max(self.level_of(key), 0.01) * 10 ** (decibels_more / 20)
        self.set_level(key, round(min(1.5, level), 3) if level > 0.011 or decibels_more > 0 else 0.0)
        self.level_set()
        self.announce(f"The {key[1]} bus is at {fader_words(self.level_of(key))}" if isinstance(key, tuple) else fader_words(self.level_of(key)))

    def show_levels(self):
        """Put the sliders under the arrangement where the faders in it are."""
        track, bus, loading = self.sel_track(), self.sel_bus(), self.loading
        self.loading = True
        if track:
            self.gain.setValue(round(track.gain * 100))
        if bus:
            self.bus_gain.setValue(round(self.project.bus_level(bus) * 100))
            self.bus_label.setText(f"{bus} bus")
            self.bus_gain.setAccessibleName(f"Level of the {bus} bus")
        self.loading = loading
        if self.bus_gain.isHidden() == bool(bus):
            self.bus_label.setVisible(bool(bus))
            self.bus_gain.setVisible(bool(bus))
            self.strip.fit()

    def level_rested(self):
        if self.gain.isSliderDown() or self.bus_gain.isSliderDown() or self.grid.level_drag:
            self.level_rest.start()         # still held
        else:
            self.level_set()

    def level_set(self):
        """A track's level has been let go of, or left alone for a moment."""
        self.level_rest.stop()
        if self.level_run is not None:
            self.level_run = None
            self.refresh()

    def flag(self, name, on):
        t = self.sel_track()
        if t:
            self.checkpoint()
            setattr(t, name, on)
            self.refresh()

    def bars_changed(self, value):
        s = self.sel_section()
        if s and not self.loading and s.bars != value:
            self.checkpoint()
            s.bars = value
            self.changed(structure=True)

    def metre_changed(self, value):
        s = self.sel_section()
        value = int(value) if value == int(value) else float(value)      # a whole number is written as it always was
        if s and not self.loading and s.beats != value:
            self.checkpoint()
            s.beats = value
            self.changed(structure=True)

    def project_value(self, name, value):
        if not self.loading and getattr(self.project, name) != value:
            self.checkpoint()
            setattr(self.project, name, value)
            self.changed(structure=True)

    def set_indeterminate(self, on, keep=False):
        """Whether every play is a new performance. Turning it off keeps the one that is showing."""
        p = self.project
        if self.loading:
            return
        if bool(on) == p.indeterminate:
            if keep:
                self.announce(f"Every play is already the same performance: chance seed {p.seed}.", force=True)
            return
        self.checkpoint()
        p.indeterminate = bool(on)
        self.changed(structure=True)
        self.announce("Every play will be a new performance." if on else
                      f"Kept this performance: every play is now the same, chance seed {p.seed}.", force=True)

    def new_performance(self):
        """Draw the chance seed afresh, as Play does when every play is to be new."""
        p, seed = self.project, self.project.seed
        while seed == p.seed:
            seed = random.randint(1, 99999)
        p.seed = seed
        self.changed(structure=True)
        self.announce(f"Performance {seed}.")

    def tempo_changed(self, value):
        if not self.loading and self.project.tempo != value:
            self.project.tempo = value
            if self.player:
                self.player.retime()
            self.refresh()

    def copy_cell(self, track, section):
        self.clipboard = self.project.cell(track, section)
        self.announce(f"Copied {track.name}, {section.name}", force=True)

    def paste_cell(self, track, section):
        if self.clipboard is not None:
            self.set_cell_code(track, section, self.clipboard)

    def bake(self, what, track=None, section=None):
        """Write what code generates here back out as plain code. One undo step; nothing changes if it cannot be exact."""
        given = track is not None and section is not None       # from a cell's own menu
        track, section = track or self.sel_track(), section or self.sel_section()
        if what == "cell" and not (given or self.selection[0] == "cell" and track and section):
            return self.announce("Select a cell to bake.", force=True)
        if what == "track" and not track:
            return self.announce("Select a track, or one of its cells, to bake.", force=True)
        steps = len(self.undo_stack)
        self.checkpoint()
        try:
            said = (bake.cell(self.score, track, section) if what == "cell" else
                    bake.track(self.score, track) if what == "track" else bake.form(self.score))
        except bake.Refused as e:
            del self.undo_stack[steps:]
            return self.announce(f"Not baked: {e}.", force=True)
        self.changed(structure=True)
        self.announce(said + ". Undo brings the code back.", force=True)

    # -- cells rendered to audio -------------------------------------------------
    def audio_take(self, track, section):
        """What the project keeps of the audio in a cell's first playing, if there is any and it can be found."""
        entry = self.project.audio.get((track.id, section.id))
        if not entry or self.score.audio_state(track, section) == "lost":
            return None
        return entry["takes"][next((n for n in entry["plays"] if n is not None), 0)]

    def audio_words(self, track, section, short=False):
        """The mark for a cell's corner, and its colour."""
        if (track.id, section.id) in self.rendering:
            return "…" if short else "rendering…", TEXT
        state = self.score.audio_state(track, section)
        what = "audio + fx" if state and self.project.audio[(track.id, section.id)].get("wet") else "audio"
        if state == "old":
            return "audio !" if short else what + ", out of date", ACCENT
        if state == "lost":
            return "no audio" if short else "audio missing", BAD
        return ("audio" if short else what, TEXT) if state else ("", TEXT)

    def audio_said(self, track, section):
        if (track.id, section.id) in self.rendering:
            return "rendering to audio"
        state = self.score.audio_state(track, section)
        fx = " with its effects" if state and self.project.audio[(track.id, section.id)].get("wet") else ""
        return {"audio": f"playing as audio{fx}", "old": f"playing as audio{fx}, out of date",
                "lost": "its audio is missing, so its code plays", "": ""}[state]

    def show_audio(self):
        """The line above the code while the selected cell plays audio."""
        t, s = (self.sel_track(), self.sel_section()) if self.selection[0] == "cell" else (None, None)
        busy = bool(t and s) and (t.id, s.id) in self.rendering
        state = self.score.audio_state(t, s) if t and s else ""
        fx = ", its track's effects included" if state and self.project.audio[(t.id, s.id)].get("wet") else ""
        words = ("Rendering to audio…" if busy else
                 {"audio": f"This cell plays as audio{fx}. Its code is kept underneath.",
                  "old": f"This cell plays as audio{fx}, and something it was made from has changed since.",
                  "lost": "This cell's audio is missing, so its code plays."}.get(state, ""))
        self.audio_label.setText(words)
        self.audio_label.setToolTip(words)
        self.audio_label.setStyleSheet(f"color:{BAD if state == 'lost' else ACCENT if state == 'old' and not busy else TEXT}")
        self.audio_name.setVisible(state in ("audio", "old") and not busy)
        self.audio_again.setVisible(bool(state) and not busy)
        self.audio_back.setVisible(bool(state) and not busy)
        self.audio_box.setVisible(bool(words))

    def render_cell(self, track=None, section=None, wet=None):
        """Have a cell play as audio: its notes are written to a file in the background, and its code is kept.
        wet puts its track's own effects in the audio; left out, they stay as they were for this cell."""
        given = track is not None and section is not None       # from a cell's own menu
        track, section = track or self.sel_track(), section or self.sel_section()
        if not (given or self.selection[0] == "cell") or not track or not section:
            return self.announce("Select a cell to render to audio.", force=True)
        self.render_cells([(track, section)], f"{track.name}, {section.name}", one=True, wet=wet)

    def render_track(self, track=None):
        track = track or self.sel_track()
        if not track:
            return self.announce("Select a track, or one of its cells, to render to audio.", force=True)
        self.render_cells([(track, s) for s in self.project.sections], track.name)

    def render_section(self, section=None):
        section = section or self.sel_section()
        if not section:
            return self.announce("Select a section, or a cell in it, to render to audio.", force=True)
        self.render_cells([(t, section) for t in self.project.tracks], section.name)

    def out_of_date(self):
        """The cells whose audio is not what their code would play now, or cannot be found."""
        return [(t, s) for t in self.project.tracks for s in self.project.sections
                if self.score.audio_state(t, s) in ("old", "lost")] if self.project.audio else []

    def render_old(self):
        cells = self.out_of_date()
        if not cells:
            return self.announce("No audio is out of date.", force=True)
        self.render_cells(cells, "what was out of date")

    def render_cells(self, cells, label, one=False, wet=None):
        """Render cells in the background, and put their audio in place together, as one undo step. Of several, those
        whose audio is already right are left alone. They are worked out one at a time, so the window goes on answering."""
        todo = [(t.id, s.id) for t, s in cells if (one or self.score.audio_state(t, s) != "audio")
                and (one or (t.id, s.id) not in self.rendering)]
        if not todo:
            return self.announce(f"Everything in {label} that can play as audio already does.", force=True)
        self.renderings += 1
        number = self.renderings
        self.batches[number] = dict(label=label, one=one, wet=wet, todo=todo, asked=len(todo), out=0, made={}, refused=[], silent=[])
        for key in todo:
            self.rendering[key] = number
        if not one:
            self.announce(f"Rendering {label} to audio", force=True)
        self.plan_next(number)

    def plan_next(self, number):
        """Work out the next cell of a batch, and hand it to be rendered."""
        batch = self.batches.get(number)
        if not batch:
            return                      # another project has been opened
        if batch["todo"]:
            key = batch["todo"].pop(0)
            track, section = self.by_id(self.project.tracks, key[0]), self.by_id(self.project.sections, key[1])
            if self.rendering.get(key) == number and track and section:
                try:
                    wet = self.project.audio.get(key, {}).get("wet") if batch["wet"] is None else batch["wet"]
                    job, folder = frozen.plan(self.score, track, section, wet), self.files.work
                except frozen.Refused as e:
                    del self.rendering[key]
                    batch["silent" if isinstance(e, frozen.Silent) else "refused"].append((f"{track.name}, {section.name}", str(e)))
                else:
                    batch["out"] += 1

                    def work():
                        try:
                            made, wrong = frozen.run(job, folder), ""
                        except Exception as e:
                            made, wrong = None, str(e) or type(e).__name__
                        try:
                            self.rendered.emit((job, number, made, wrong))
                        except RuntimeError:
                            pass                    # the window has gone
                    self.workers.submit(work)
                    if batch["one"]:
                        self.announce(f"Rendering {job.label} to audio", force=True)
            if batch["todo"]:
                QTimer.singleShot(0, self, lambda: self.plan_next(number))
        self.finish(number)
        self.refresh()

    def take_in(self, done):
        """A cell's audio is ready: keep it until the rest of its batch is."""
        job, number, made, wrong = done
        batch, key = self.batches.get(number), (job.track, job.section)
        if not batch:
            return                      # another project is open
        batch["out"] -= 1
        if self.rendering.get(key) == number:       # else it was asked for again since, or sent back to code
            if wrong:
                del self.rendering[key]
                batch["refused"].append((job.label, wrong))
            else:
                batch["made"][key] = made
        self.finish(number)

    def finish(self, number):
        """Put a batch's audio in place once all of it is ready, and say what became of it."""
        batch = self.batches[number]
        if batch["todo"] or batch["out"]:
            if not batch["one"]:
                done = batch["asked"] - len(batch["todo"]) - batch["out"]
                self.statusBar().showMessage(f"Rendering {batch['label']} to audio: {done} of {batch['asked']} cells")
            return
        del self.batches[number]
        ready = []
        for key, made in batch["made"].items():
            track, section = self.by_id(self.project.tracks, key[0]), self.by_id(self.project.sections, key[1])
            if self.rendering.get(key) == number:
                del self.rendering[key]
                if track and section:
                    ready.append((track, section, made))
        if ready:
            self.checkpoint()
            self.typing = False         # what is typed after this is an undo step of its own
            for track, section, made in ready:
                self.project.set_audio(track, section, made)
            self.use_audio()
        self.refresh()
        label, refused, silent = batch["label"], batch["refused"], batch["silent"]
        if batch["one"]:
            if ready:
                ways = len(ready[0][2]["takes"])
                self.announce(f"{label} now plays as audio" + (" with its track's effects in it" if ready[0][2].get("wet") else "") + (f", in the {ways} ways it plays over the song" if ways > 1 else "")
                              + ". Its code is kept; Back to Code returns to it.", force=True)
            elif refused or silent:
                self.announce(f"Not rendered: {(refused or silent)[0][1]}.", force=True)
            return
        said = (f"Rendered {label}: {len(ready)} cell{'s' if len(ready) != 1 else ''} now play{'s' if len(ready) == 1 else ''} as audio" if ready
                else f"Nothing in {label} was rendered")
        if refused:
            said += ". Left as code: " + "; ".join(f"{who} ({why})" for who, why in refused[:3])
            said += f"; and {len(refused) - 3} more" if len(refused) > 3 else ""
        elif not ready and silent:
            said += ": nothing plays there"
        self.announce(said + ".", force=True)

    def back_to_code(self, track=None, section=None):
        given = track is not None and section is not None
        track, section = track or self.sel_track(), section or self.sel_section()
        if not (given or self.selection[0] == "cell") or not track or not section:
            return self.announce("Select a cell that plays as audio.", force=True)
        self.cells_to_code([(track, section)], f"{track.name}, {section.name}")

    def track_to_code(self, track=None):
        track = track or self.sel_track()
        if track:
            self.cells_to_code([(track, s) for s in self.project.sections], track.name)

    def section_to_code(self, section=None):
        section = section or self.sel_section()
        if section:
            self.cells_to_code([(t, section) for t in self.project.tracks], section.name)

    def cells_to_code(self, cells, label):
        """Have cells play from their code again, as one undo step, and call off any that are being rendered."""
        busy = [self.rendering.pop((t.id, s.id), None) for t, s in cells]
        had = [(t, s) for t, s in cells if (t.id, s.id) in self.project.audio]
        if had:
            self.checkpoint()
            for t, s in had:
                self.project.set_audio(t, s, None)
        elif not any(busy):
            return self.announce(f"{label} already plays from its code.", force=True)
        self.refresh()
        self.announce(f"{label} plays from its code.", force=True)

    def has_audio(self, track=None, section=None):
        """Whether any cell of a track, or of a section, plays as audio or is about to."""
        return any((track is None or t == track.id) and (section is None or s == section.id)
                   for t, s in [*self.project.audio, *self.rendering])

    def use_audio(self):
        """Have the server read in the files the song now needs, ahead of when they sound."""
        if self.server and self.project.audio:
            self.server.prepare(list(self.score.takes_in_use()))
        if self.player and self.project.sounds:
            self.player.hear_sounds()

    # -- named sounds ------------------------------------------------------------
    def all_code(self):
        p = self.project
        return [p.setup, *(x.code for x in p.tracks), *(x.code for x in p.sections), *p.cells.values()]

    def name_audio(self, track=None, section=None, name=None):
        """Keep a cell's audio under a name, for replay( ) to play and slice in any cell. It is a copy: rendering the
        cell again, or going back to its code, leaves it as it is until the name is given again."""
        given = track is not None and section is not None
        track, section = track or self.sel_track(), section or self.sel_section()
        if not (given or self.selection[0] == "cell") or not track or not section or not self.audio_take(track, section):
            return self.announce("Select a cell that plays as audio.", force=True)
        if name is None:
            usual = re.sub(r"\W+", "", track.name.title().replace("_", "")) or "Sound"
            usual = (usual[0].lower() + usual[1:] if usual[0].isalpha() else "sound")
            name, ok = QInputDialog.getText(self, "Name This Audio", "A name for replay( ) to play it by:", text=usual)
            if not ok:
                return
        name = name.strip().lstrip("\\")
        if not frozen.SAID.match(name):
            return self.announce("A sound's name is letters and numbers, starting with a letter.", force=True)
        if self.recorded(name):
            return self.announce(f"The song already records something as \\{name}; choose another name.", force=True)
        try:
            kept = frozen.named(self.project.audio[(track.id, section.id)], self.files)
        except (frozen.Refused, OSError, ValueError) as e:
            return self.announce(f"Not named: {e}.", force=True)
        again = name in self.project.sounds
        self.checkpoint()
        self.typing = False
        self.project.sounds[name] = kept
        self.use_audio()
        self.refresh()
        self.announce(f"{'Replaced' if again else 'Named'} \\{name}. In any cell, replay(\\{name}) plays it, and "
                      f"replay(\\{name}, slices: 8, order: [0, 3, 2, 1]) slices it.", force=True)

    def recorded(self, name):
        """Whether the song records something under a name as it plays, so that it cannot be a kept sound's too."""
        return any(re.search(r"record\(\s*(?:name:\s*)?\\" + re.escape(name) + r"\b", code) for code in self.all_code())

    def import_audio(self, name=None):
        """Ask for sound files, and keep them in the project as named sounds. name: one that is there, to be replaced."""
        kinds = "Sound files (" + " ".join("*" + k for k in soundfiles.KINDS) + ")"
        at = self.settings.value("sounds", "")
        if name:
            path, _ = QFileDialog.getOpenFileName(self, f"Replace {name}", at, kinds)
            paths = [path] if path else []
        else:
            paths, _ = QFileDialog.getOpenFileNames(self, "Import Audio", at, kinds)
        if paths:
            self.settings.setValue("sounds", str(Path(paths[0]).parent))
            self.bring_sounds(paths, replacing=name)

    def bring_sounds(self, paths, cell=None, replacing=None):
        """Read sound files into the project, and say what came and what did not. cell: the (track, section) one was
        dropped on, which is given the code to play it if it is empty. All of it is one undo step."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            files, more = soundfiles.find(paths)
            got = soundfiles.bring_all(files, self.files.work)
        finally:
            QApplication.restoreOverrideCursor()
        wrong = [(path.name, str(kept)) for path, kept in got if isinstance(kept, Exception)]
        came, had, sounds = [], [], self.project.sounds
        new = [(path, kept) for path, kept in got if not isinstance(kept, Exception)]
        plan = None
        if cell and len(new) == 1 and self.cell_free(*cell):
            plan = self.plan_sound(new[0][0].name, new[0][1], *cell)
            if not plan:
                self.announce("Nothing was imported.", force=True)
                return []
        if new:
            self.checkpoint()
            self.typing = False
        for path, kept in new:
            same = next((n for n, k in sounds.items() if k["file"] == kept["file"]), None)
            if replacing:
                sounds[replacing] = kept
                came.append(replacing)
            elif same:                      # the very same sound is here already
                had.append(same)
            else:
                taken = set(sounds)
                name = soundfiles.name_for(path, taken)
                while self.recorded(name):
                    taken.add(name)
                    name = soundfiles.name_for(path, taken)
                sounds[name] = kept
                came.append(name)
        if new:
            self.use_audio()
            name, said = (came or had)[0], ""
            if plan:
                said = " " + self.put_sound(name, plan, *cell)
            elif came:
                said = f" In any cell, replay(\\{name}) plays it."
            self.changed(structure=bool(plan))
            self.load_editor()
            words = ", ".join("\\" + n for n in (came or had)[:6]) + (f" and {len(came or had) - 6} more" if len(came or had) > 6 else "")
            self.announce((f"Replaced {words}" if replacing else f"Imported {words}" if came else
                           f"{words} {'is' if len(had) == 1 else 'are'} already in this project") + "." + said, force=True)
        if more:
            wrong.append(("Too many files", f"only the first {soundfiles.MOST} were brought in, and {more} left out"))
        if wrong:
            lines = [f"{who}: {what}" for who, what in wrong]
            QMessageBox.warning(self, "Import Audio", "\n\n".join(lines[:8]) + (f"\n\nand {len(lines) - 8} more" if len(lines) > 8 else ""))
        return came or had

    def import_midi(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import MIDI", self.settings.value("midi", ""),
                                              "MIDI files (" + " ".join("*" + k for k in midi.KINDS) + ")")
        if path:
            self.settings.setValue("midi", str(Path(path).parent))
            self.bring_midi(path)

    def bring_midi(self, path, cell=None):
        """Read a MIDI file, ask where its notes are to go, and put them there. cell: the (track, section) it was dropped on."""
        name = Path(path).name
        try:
            found = midi.read(path)
            parts = midi.parts_of(found, self.library)
        except midi.MidiError as e:
            return QMessageBox.warning(self, "Import MIDI", f"{name} could not be read: {e}.")
        if not cell and self.selection[0] == "cell" and self.sel_track() and self.sel_section():
            cell = (self.sel_track(), self.sel_section())
        bare = not any(code.strip() for code in self.project.cells.values()) and not self.project.audio
        where = "new" if bare or self.source in self.lessons else "song"
        asking = ImportingMidi(self, name, found, parts, where, cell[1] if cell else self.sel_section(), cell)
        go = asking.exec() == QDialog.Accepted
        where, only, grid = asking.where.currentData(), asking.chosen(), asking.steps()
        section = self.by_id(self.project.sections, asking.section.currentData())
        asking.deleteLater()
        if go:
            self.place_midi(path, found, where, only, grid, section, cell)

    def place_midi(self, path, found, where="new", only=None, grid=None, section=None, cell=None):
        """Put a MIDI file's notes in a new song, in new tracks of this one, or in a cell of it."""
        name, said, steps = Path(path).name, "", len(self.undo_stack)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if where == "new":
                project, lost = midi.song(found, self.shipped, grid, only)
            else:
                self.checkpoint()
                self.typing = False
                if where == "song":
                    tracks, new, lost = midi.into(self.project, self.score, found, self.library, section, grid, only)
                else:
                    many, over, lost = midi.fill(self.project, self.score, found, self.library, *cell, grid, only)
        except midi.MidiError as e:
            del self.undo_stack[steps:]
            said = str(e)
        finally:
            QApplication.restoreOverrideCursor()
        if said:
            return QMessageBox.warning(self, "Import MIDI", f"{name} was not imported: {said}.")
        plural = lambda n, what: f"{n} {what}{'s' if n != 1 else ''}"
        if where == "new":
            if not self.confirm_discard("importing a song"):
                return
            self.adopt(project, None)
            self.saved = ""                     # it is in no file yet, so it shows as changed, and is asked about
            self.refresh()
            said = f"Imported {name}: {plural(len(project.tracks), 'track')}, {plural(len(project.sections), 'section')}"
        elif where == "song":
            self.changed(structure=True)
            self.select(("cell", tracks[0].id, (section or self.project.sections[0]).id))
            said = f"Imported {name}: {plural(len(tracks), 'new track')}" + (f" and {plural(len(new), 'new section')}" if new else "")
            if new and self.project.form.strip():
                said += ", which the form does not play until you add " + ("it" if len(new) == 1 else "them")
        else:
            self.changed(structure=True)
            self.select(("cell", cell[0].id, cell[1].id))
            said = f"Imported {plural(many, 'note')} into {cell[0].name}, {cell[1].name}"
            if over:
                said += f". {over} more came after its last bar and {'were' if over != 1 else 'was'} left out"
        said += "".join(". " + x[0].upper() + x[1:] for x in lost) + "."
        self.announce(said, force=True)
        self.statusBar().showMessage(said, 20000)

    def cell_free(self, track, section):
        return not self.project.cell(track, section).strip() and not self.project.audio.get((track.id, section.id))

    def section_seconds(self, section):
        """How long a section lasts, the first time it plays."""
        m, part = self.score.tempo_map, self.score.first(section)
        if part is None:
            return self.project.section_beats(section) * 60 / self.project.tempo
        return m.seconds(float(part.end)) - m.seconds(float(part.start))

    def bars_to_hold(self, seconds, section):
        """The fewest bars that would make a section as long as a sound, whatever its tempo does on the way: None if no
        number of them would."""
        was, least, most = section.bars, 1, self.bars.maximum()

        def holds(bars):
            section.bars = bars
            return self.section_seconds(section) >= seconds - near(seconds)
        try:
            if not holds(most):
                return None
            while least < most:
                half = (least + most) // 2
                least, most = (least, half) if holds(half) else (half + 1, most)
            return least
        finally:
            section.bars = was

    def others_play(self, track, section):
        """Whether any other track has something in a section, which would change if its length did."""
        part = self.score.first(section)
        return any(owner is not track and ((owner.id, section.id) in self.project.audio or self.score.result(who, section, part).events)
                   for who in self.score.players() for owner in (getattr(who, "parent", who),))

    def plan_sound(self, shown, kept, track, section):
        """How a sound is to go into a cell: (the code for it, with {name} for its name; the bars its section is to have;
        the bars of an empty section to add at the end of the song), or None if that was called off. It is asked, unless they are the same length already."""
        room, part, seconds = self.section_seconds(section), self.score.first(section), kept["seconds"]
        bar = float(self.project.bar_beats(section))
        held = float(part.beats) if part else section.bars * bar            # the form can give a section a length of its own
        whole = "replay(\\{name}, step: sectionLength)"          # which stays true if the section's length changes
        if abs(room - seconds) <= near(seconds):
            return whole, section.bars, 0
        turns = round(room / seconds)                           # a loop, if so many of it fill the cell
        repeats = turns > 1 and abs(room - turns * seconds) <= turns * near(seconds) and held % turns == 0
        plain = whole
        if repeats:
            each = f"sectionLength / {turns}" if "tempo" in track.code else f"{held / turns:g}"
            plain = f"replay(\\{{name}}, step: {each})"
        bars, say = self.bars_to_hold(seconds, section), lambda n: f"{n:g} bar" + ("" if n == 1 else "s")
        if bars is None:
            fits = f"It would need more than {self.bars.maximum()} bars" if held == section.bars * bar else \
                f"The form sets how long section {section.name} is"
        elif bars == section.bars:
            fits = f"Section {section.name} stays at {say(bars)}, which holds all of it"
        else:
            fits = f"Section {section.name} becomes {say(bars)}" + (", on every track" if len(self.project.tracks) > 1 else "")
        if seconds > room:
            last = ("Cut the file off", f"Plays the first {lasting(room)}")
        else:
            last = ("Leave both as they are", f"Plays {turns} times" if repeats else "Plays once, then silence")
        after, peaks = seconds, soundfiles.outline(self.files.find(kept["file"]) or "")
        if bars is not None:
            was, section.bars = section.bars, bars
            after, section.bars = self.section_seconds(section), was
        runs, more, reach, runs_words = self.run_on(seconds, track, section) if seconds > room else (None, 0, room, "")
        colour = TRACK_COLOURS[self.project.tracks.index(track) % len(TRACK_COLOURS)]
        look = lambda kind: Picture(kind, room, seconds, after, turns if repeats else 1, reach, peaks, colour)
        # A long sound is to be heard whole, and what other tracks play is to stay as it is.
        alone = seconds > room and not self.others_play(track, section)
        default = "cell" if alone and bars is not None else "run" if runs else "keep"
        shown = shown if len(shown) <= 40 else shown[:24] + "…" + shown[-15:]
        answer = self.ask_placing(f"How should {shown} fit this cell?",
                                  f"The file is {lasting(seconds)}; the cell is {lasting(room)} ({say(held / bar)}).", [
            ("cell", "Fit the cell to the file", fits, bars is not None, look("cell")),
            *([("run", "Let the file run on past the cell", runs_words, bool(runs), look("run"))] if seconds > room else []),
            ("file", "Fit the file to the cell", paced(seconds / room), True, look("file")),
            ("keep", *last, True, look("keep"))], default)
        return {"cell": (whole, bars, 0), "run": (runs, section.bars, more), "file": (whole[:-1] + ", speed: \\fit)", section.bars, 0),
                "keep": (plain, section.bars, 0)}.get(answer)

    def run_on(self, seconds, track, section):
        """How a sound longer than its cell would carry on through the sections after it, with every other track left as
        it is: (the code for it, or None if it cannot; the bars to add at the end of the song for it to be heard to its
        end; how many seconds of it are heard; and that in words)."""
        p, score, m, part = self.project, self.score, self.score.tempo_map, self.score.first(section)
        if part is None:
            return None, 0, 0.0, f"The form does not play section {section.name}"
        start = float(part.start)
        began = m.seconds(start)
        again = next((x for x in score.parts if x.section is section and x.start > part.start), None)      # it starts over there
        left = m.seconds(float(again.start) if again else score.length) - began
        reach, more, added, was = min(seconds, left), 0, None, p.next_id
        try:
            if left < seconds - near(seconds) and not p.form.strip():       # a form says for itself how long the song is
                added = p.add_section()
                more = self.bars_to_hold(seconds - left, added) or self.bars.maximum()
                added.bars = more
                reach = min(seconds, left + self.section_seconds(added))
            if reach <= self.section_seconds(section) + near(seconds):
                return None, 0, reach, "This cell plays again straight after" if again else "The song ends with this cell"
            m = score.tempo_map
            code = lambda beats: f"replay(\\{{name}}, step: {beats}) | @"
            need = m.beat(began + seconds) - start
            beats, cell = math.ceil(need - 0.01), p.cell(track, section)
            try:                        # a track with a tempo of its own counts its own beats
                p.set_cell(track, section, code(beats).replace("{name}", "x"))
                events = score.result(track, section, part).events
                if events and events[0].hold and "tempo" in track.code:
                    beats = math.ceil(beats * need / events[0].hold - 0.01)
            finally:
                p.set_cell(track, section, cell)
        finally:
            if added:
                p.remove_section(added)
                p.next_id = was
        whole = reach >= seconds - near(seconds)
        words = "No other track changes" if whole else f"Plays {lasting(reach)} of it, until {'this cell plays again' if again else 'the song ends'}"
        return code(beats), more, reach, words + (f"; adds {more} empty bar{'' if more == 1 else 's'} at the end" if more else "")

    def ask_placing(self, question, lengths, choices, default):
        self.activateWindow()                   # the file may have been dragged from another program, which is still in front
        box = Placing(self, question, lengths, choices, default)
        box.exec()
        box.deleteLater()
        return box.answer

    def put_sound(self, name, plan, track, section):
        """Write a cell that plays a sound as planned: what to say of it."""
        code, bars, more = plan
        longer, section.bars = section.bars != bars, bars
        self.project.set_cell(track, section, code.replace("{name}", name))
        if more:                                # room for the rest of it, where nothing else is to play
            added = self.project.add_section(bars=more)
            for t in self.project.tracks:
                if any(self.score.result(who, added, self.score.first(added)).events for who in (t, *self.score.voices(t))):
                    self.project.set_cell(t, added, "// silent")         # its rule would have filled the cell
        self.select(("cell", track.id, section.id))
        return f"It plays in {track.name}, {section.name}" + (f", which now has {bars} bar{'' if bars == 1 else 's'}." if longer else
                                                              f" and on, with section {added.name} added for the rest of it." if more else ".")

    def use_sound(self, name):
        """Play a sound in the selected cell, from the menu."""
        track, section = self.sel_track(), self.sel_section()
        if self.selection[0] != "cell" or not track or not section:
            return self.announce("Select a cell for it to play in.", force=True)
        if not self.cell_free(track, section):
            return self.announce(f"{track.name}, {section.name} has something in it already. Write replay(\\{name}) where it should play.", force=True)
        plan = self.plan_sound("\\" + name, self.project.sounds[name], track, section)
        if not plan:
            return
        self.checkpoint()
        self.typing = False
        said = self.put_sound(name, plan, track, section)
        self.changed(structure=True)
        self.load_editor()
        self.announce(f"\\{name}: {said[0].lower()}{said[1:]}", force=True)

    def rename_sound(self, name, to=None):
        if to is None:
            to, ok = QInputDialog.getText(self, "Rename", "A name for replay( ) to play it by:", text=name)
            if not ok:
                return
        to = to.strip().lstrip("\\")
        if to == name:
            return
        if not frozen.SAID.match(to):
            return self.announce("A sound's name is letters and numbers, starting with a letter.", force=True)
        if to in self.project.sounds or self.recorded(to):
            return self.announce(f"There is already a \\{to} in this project; choose another name.", force=True)
        self.checkpoint()
        self.project.sounds[to] = self.project.sounds.pop(name)
        self.use_audio()
        self.changed()
        self.announce(f"\\{name} is now \\{to}.", force=True)

    def sound_used(self, name):
        return any(re.search(r"(?:replay\(\s*(?:name:\s*)?|\bsound:\s*)\\" + re.escape(name) + r"\b", code) for code in self.all_code())

    def fill_sounds_menu(self):
        menu = self.sounds_menu
        menu.clear()
        for name in sorted(self.project.sounds, key=str.lower):
            sub, kept, used = menu.addMenu(name), self.project.sounds[name], self.sound_used(name)
            came = f", from {kept['from']}".replace("&", "&&") if kept.get("from") else ""
            sub.addAction(f"{kept['seconds']:.1f} seconds{came}").setEnabled(False)
            sub.addAction("Play in the Selected Cell").triggered.connect(lambda _=False, n=name: self.use_sound(n))
            sub.addAction("Replace with a File…").triggered.connect(lambda _=False, n=name: self.import_audio(n))
            a = sub.addAction("Rename…")
            if used:
                a.setEnabled(False)
                a.setText("Rename (it is in use)")
            a.triggered.connect(lambda _=False, n=name: self.rename_sound(n))
            a = sub.addAction("Remove from This Project")
            if used:
                a.setEnabled(False)
                a.setText("Remove from This Project (it is in use)")
            a.triggered.connect(lambda _=False, n=name: self.remove_sound(n))
        if menu.isEmpty():
            menu.addAction("None yet: import audio, or drop its files on the window").setEnabled(False)

    def remove_sound(self, name):
        self.checkpoint()
        self.project.sounds.pop(name, None)
        self.refresh()
        self.announce(f"Removed the sound {name} from this project", force=True)

    def roll(self, step=1, track=None, section=None):
        """Another take of a cell's chance, or the one before. Every take can be had again; Bake keeps one as written notes."""
        given = track is not None and section is not None       # from a cell's own menu
        track, section = track or self.sel_track(), section or self.sel_section()
        if not (given or self.selection[0] == "cell") or not track or not section:
            return self.announce("Select a cell to roll again.", force=True)
        old = self.project.take(track, section)
        new = old + step
        if new < 0:
            return self.announce(f"{track.name}, {section.name} is on its first take.", force=True)

        def heard():
            r = self.score.result(track, section)
            return r.error and str(r.error), [(e.beat, e.hold, e.pitch, sorted(e.controls.items()), e.glide, e.moves, e.sample) for e in r.events], r.effects
        before, steps = heard(), len(self.undo_stack)
        if before[0] and step > 0:
            return self.announce(f"{track.name}, {section.name} has a mistake; mend it before rolling again.", force=True)
        self.checkpoint()
        self.project.set_take(track, section, new)
        if heard() == before and step > 0 and not old:   # nothing here is drawn by chance: leave it as it was
            self.project.set_take(track, section, old)
            del self.undo_stack[steps:]
            return self.announce(f"Nothing in {track.name}, {section.name} is left to chance, so every take is the same.", force=True)
        self.changed()
        heard_as = " It plays as audio: Render Again to hear this take." if self.score.audio_state(track, section) == "old" else ""
        self.announce(f"{track.name}, {section.name}: take {new + 1}." + ("" if new else " The first.") + heard_as, force=True)

    def set_cell_code(self, track, section, code):
        """Clear a cell, or paste over it: all that was there goes, its audio too."""
        self.checkpoint()
        self.project.set_cell(track, section, code)
        self.project.set_audio(track, section, None)
        self.rendering.pop((track.id, section.id), None)
        self.load_editor()
        self.refresh()

    def zoom(self, factor):
        self.grid.ppb = max(14.0, min(400.0, self.grid.ppb * factor))
        self.grid.resize_to_project()

    # -- the project's own SynthDefs ---------------------------------------------
    def use_synths(self):
        """Put the project's own SynthDefs in the library, if they are not the ones already there."""
        if self.project.synths != self.own:
            self.own = dict(self.project.synths)
            library, effects = instruments.for_project(self.project, self.shipped)
            self.library.clear()                # the score and the player hold this same library
            self.library.update(library)
            self.score.set_library(effects)

    def import_synthdefs(self, chosen=None, folder=False):
        """Ask for files and bring in their SynthDefs. chosen is given the first instrument among them."""
        usual = Path.home() / "Library/Application Support/SuperCollider/synthdefs"      # where SuperCollider writes them
        at = self.settings.value("synthdefs", str(usual) if usual.is_dir() else "")
        if folder:
            path = QFileDialog.getExistingDirectory(self, "Import a Folder of SynthDefs", at)
            paths = [path] if path else []
        else:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Import SynthDefs", at,
                "SynthDefs and SuperCollider code (*.scsyndef *.scd);;Another project's SynthDefs (*.tesserae *.tessera)")
        if paths:
            self.settings.setValue("synthdefs", paths[0] if folder else str(Path(paths[0]).parent))
            self.bring_in(paths, chosen)

    def bring_in(self, paths, chosen=None):
        """Read SynthDefs from files into the project, and say what came and what did not."""
        QApplication.setOverrideCursor(Qt.WaitCursor)       # SuperCollider takes a moment to compile code
        try:
            found, wrong = importing.read(paths)
        finally:
            QApplication.restoreOverrideCursor()
        came, notes = [], []
        if found:
            self.checkpoint()
            again = {n for n in found if n in self.project.synths}
            self.project.synths.update({n: base64.b64encode(d).decode("ascii") for n, d in found.items()})
            self.use_synths()
            for name in found:
                effect = self.score.effects.get(name)
                inst = effect if effect and effect.group == instruments.OWN else self.library[name]
                came.append((name, inst is effect))
                why = self.server.plays(inst) if self.server else ""
                if why:
                    notes.append((name, f"came in, but scsynth cannot play it ({why}). It may need a plug-in that does not come with SuperCollider"))
                elif inst is effect and not name.isidentifier():
                    notes.append((name, "came in, but fx( ) cannot say a name with spaces or signs in it; rename the SynthDef"))
                elif inst is not effect and not inst.routed:
                    notes.append((name, "came in, but it has no control called out, so its track's effects and bus are passed by"))
            sounds = [n for n, fx in came if not fx]
            if chosen and sounds:
                chosen(sounds[0])               # its own undo step, after the import's
            self.changed()
            self.load_editor()
            words = lambda names: ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
            said = []
            if sounds:
                said.append("instruments " * (len(sounds) > 1) + words(sounds))
            if len(sounds) < len(came):
                said.append("for effects, " + words([f"fx(\\{n})" for n, fx in came if fx]))
            self.announce(("Updated " if again == set(found) else "Imported ") + "; ".join(said) + ". Kept in this project.", force=True)
        if wrong or notes:
            lines = [f"{who}: {what}" for who, what in wrong + notes]
            QMessageBox.warning(self, "Import SynthDefs", "\n\n".join(lines[:8]) + (f"\n\nand {len(lines) - 8} more" if len(lines) > 8 else ""))
        return [n for n, _ in came]

    def synth_used(self, name):
        """Whether anything in the project plays a SynthDef or passes sound through it."""
        p = self.project
        return any(t.instrument == name for t in p.tracks) or any(
            re.search(r"fx\(\s*\\" + re.escape(name) + r"\b", c) for c in self.all_code())

    def fill_own_menu(self):
        menu = self.own_menu
        menu.clear()
        for name in sorted(self.project.synths, key=str.lower):
            sub = menu.addMenu(name)
            if name in self.library and self.library[name].group == instruments.OWN:
                sub.addAction("Add a Track with It").triggered.connect(lambda _=False, n=name: self.add_track(n))
            a = sub.addAction("Remove from This Project")
            if self.synth_used(name):
                a.setEnabled(False)
                a.setText("Remove from This Project (it is in use)")
            a.triggered.connect(lambda _=False, n=name: self.remove_synth(n))
        if menu.isEmpty():
            menu.addAction("None yet: import some, or drop their files on the window").setEnabled(False)

    def remove_synth(self, name):
        self.checkpoint()
        self.project.synths.pop(name, None)
        self.use_synths()
        self.changed()
        self.load_editor()
        self.announce(f"Removed {name} from this project", force=True)

    def dragEnterEvent(self, e):
        if QApplication.activeModalWidget():
            return                      # a question is waiting to be answered
        if synthdef_files(e.mimeData()) or sound_files(e.mimeData()) or midi_files(e.mimeData()):
            e.setDropAction(Qt.CopyAction)
            e.accept()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        paths, sounds = synthdef_files(e.mimeData()), sound_files(e.mimeData())
        notes = midi_files(e.mimeData())
        if QApplication.activeModalWidget() or not paths and not sounds and not notes:
            return
        e.setDropAction(Qt.CopyAction)
        e.accept()
        track, cell, port = None, None, self.grid.scroll.viewport()     # dropped on a track, a SynthDef becomes that track's sound
        at = port.mapFrom(self, e.position().toPoint())
        if port.isVisible() and port.rect().contains(at):
            kind, track, section, _ = self.grid.locate(QPointF(self.grid.mapFrom(port, at)))
            cell = (track, section) if kind == "cell" else None

        def bring():
            folders = [p for p in paths if p.is_dir()]
            heard = {p for p in folders if soundfiles.find([p])[0]}         # a folder of sounds need not hold SynthDefs too
            synths = [p for p in paths if p not in heard or importing.holds(p)]
            if synths:
                self.bring_in(synths, (lambda n: self.set_instrument(track, n)) if track else None)
            if sounds or heard:
                self.bring_sounds([*sounds, *(p for p in folders if p in heard)], cell)
            for i, p in enumerate(notes):
                self.bring_midi(p, None if i else cell)         # a second file is not to go in the same cell
        QTimer.singleShot(0, self, bring)       # once the drag is over, so that the window it came from is not held up

    # -- files -----------------------------------------------------------------
    def called(self):
        """What to call this project in a sentence."""
        if self.path:
            return f"“{Path(self.path).stem}”"
        return "your version of this lesson" if self.source in self.lessons else "this project"

    def confirm_discard(self, before="closing it"):
        """Whether to go on with something that puts this project away: at once if it is saved, or else as the answer is.
        before: what is about to happen."""
        if self.project.to_json() == self.saved:
            return True
        if self.questioning:            # asked to quit while a question is up: that has to be answered first
            return False
        answer = self.ask(f"Save {self.called()} before {before}?",
                          ("The changes since you last saved it" if self.path else "It has not been saved, and") + " will be lost if you don’t.",
                          {"save": "Save" if self.path else "Save…", "lose": "Don’t Save", "stay": "Cancel"}, "save", apart="lose")
        if answer == "save":
            return bool(self.save())    # not if it could not be, or no name was given
        return answer == "lose"

    def ask(self, question, more, choices, default, apart=None):
        """Put a question over this window, and give the answer chosen."""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowMinimized)       # to the size it was, which may be all of the screen
        self.activateWindow()
        box = Question(self, question, more, choices, default, apart)
        taken = [a for a in self.findChildren(QAction) if apart and a.shortcut() == Question.APART]
        for a in taken:                 # on a Mac the menus have first call on a key, even while they are out of reach
            a.setShortcut(QKeySequence())
        self.questioning = True
        try:
            box.exec()
        finally:
            self.questioning = False
            for a in taken:
                a.setShortcut(Question.APART)
            box.deleteLater()
        return box.answer

    def adopt(self, project, path, source=None):
        """Take on another project. source is the file it came from, if it has one, even when it is not to be saved over."""
        self.stop()
        self.rendering.clear()
        self.batches.clear()
        self.files.opened(source or path, project.audio_files())
        self.project.__dict__.update(project.__dict__)
        self.use_synths()
        self.score.cache.clear()
        self.lesson = None
        self.loop_bars = self.loop_drag = None
        self.path, self.source = path, source or path
        self.saved = self.project.to_json()
        self.recovery.clear()           # what was here before was saved, or was not wanted
        self.use_audio()
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.grid.resize_to_project()
        self.fit(True)
        p = self.project
        self.select(("cell", p.tracks[0].id, p.sections[0].id) if p.tracks and p.sections else ("setup",))

    def recent(self):
        """The projects last opened or saved, newest first."""
        kept = self.settings.value("recent", []) or []
        return [kept] if isinstance(kept, str) else [str(p) for p in kept]

    def note_recent(self, path):
        path = str(Path(path).resolve())
        self.settings.setValue("recent", ([path] + [p for p in self.recent() if p != path])[:10])

    def fill_recent(self):
        menu = self.recent_menu
        menu.clear()
        menu.setToolTipsVisible(True)
        for p in self.recent():
            if Path(p).is_file():
                a = menu.addAction(Path(p).name)
                a.setToolTip(p)
                a.triggered.connect(lambda _=False, p=p: self.open(p))
        if menu.isEmpty():
            menu.addAction("None yet").setEnabled(False)
        else:
            menu.addSeparator()
            menu.addAction("Clear This List").triggered.connect(lambda: self.settings.setValue("recent", []))

    # -- unsaved work ------------------------------------------------------------
    def keep(self):
        """Every few seconds: keep a copy of what has changed since the project was saved, in case tesserae ends first."""
        text = self.project.to_json()
        if text == self.saved:
            return self.recovery.clear()
        try:
            self.recovery.keep(text, self.saved, self.files, self.project.audio_files(), self.path, self.source)
            self.unkept = False
        except OSError as e:
            if not self.unkept:         # said once, until it works again
                self.unkept = True
                self.announce(f"Unsaved work cannot be kept for recovery: {e.strerror or e}. Save often.", force=True)

    def asked(self, text, more, yes, no, sure=True):
        """Put a question: whether the answer was yes. sure: whether Return means yes."""
        return self.ask(text, more, {"yes": yes, "no": no}, "yes" if sure else "no") == "yes"

    def offer_recovery(self):
        """At the start: say if tesserae ended before some work was saved, and offer it back."""
        found = recovery.left()
        if not found:
            return
        latest, more = found[0], len(found) - 1
        if self.asked("tesserae closed before some work was saved.", f"Recover “{latest.name}”, last changed {latest.said}?\n\n" + (
                f"{more} more {'is' if more == 1 else 'are'} in File > Recover Unsaved Work." if more else
                "If not now, it stays in File > Recover Unsaved Work."), "Recover", "Not Now"):
            self.recover(latest)

    def recover(self, item):
        """Open work that was left behind, as it was: changed, and not yet saved."""
        if not self.confirm_discard(f"recovering “{item.name}”"):
            return
        lock = recovery.claim(item.folder)
        if not lock:
            return self.announce("That work is open in another window, or has been recovered already.", force=True)
        with lock:
            try:
                project = item.project()
                item.bring(self.files)
            except Exception as e:
                return QMessageBox.warning(self, "Recover", f"{item.name} could not be recovered: {e}")
            before = item.on_disk()
            self.adopt(project, str(item.path) if before else None, item.source)
            self.saved = before.to_json() if before else ""        # so it shows as changed, and is asked about
            if before:
                self.files.ours |= before.audio_files()
            self.keep()                 # this window's own copy, before the old one goes
            if self.recovery.kept:
                recovery.discard(item)
        self.refresh()
        self.announce(f"Recovered {item.name}. " + (
            "Save to keep it." if before else
            f"{item.path.name} has changed since, or has gone, so this is a separate copy: save it under a name of its own."
            if item.path else "It has not been saved: choose Save to keep it."), force=True)

    def fill_left(self):
        menu = self.left_menu
        menu.clear()
        for item in recovery.left():
            sub = menu.addMenu(f"{item.name}, {item.said}")
            sub.addAction("Recover").triggered.connect(lambda _=False, i=item: self.recover(i))
            sub.addAction("Delete…").triggered.connect(lambda _=False, i=item: self.discard_left(i))
        if menu.isEmpty():
            menu.addAction("Nothing to recover").setEnabled(False)

    def discard_left(self, item):
        if self.asked(f"Delete the unsaved work in “{item.name}”, last changed {item.said}?", "It cannot be brought back.",
                      "Delete", "Cancel", sure=False):
            recovery.discard(item)
            self.announce(f"Deleted the unsaved work in {item.name}", force=True)

    def new(self):
        if self.confirm_discard("starting a new one"):
            self.adopt(Project.blank(), None)

    def open_dialog(self):
        if self.confirm_discard("opening another"):
            path, _ = QFileDialog.getOpenFileName(self, "Open", "", "tesserae projects (*.tesserae *.tessera)")
            if path:
                self.open(path, ask=False)

    def open(self, path, example=False, ask=True):
        if ask and not self.confirm_discard("opening a lesson" if path in self.lessons else f"opening “{Path(path).stem}”"):
            return
        try:
            project = Project.load(path)
        except Exception as e:
            return QMessageBox.warning(self, "Open", f"{Path(path).name} could not be opened: {e}")
        self.adopt(project, None if example else str(path), path)
        if not example:
            self.note_recent(path)
        if example:
            self.select(("setup",))         # a lesson opens on its own words: what it shows, and what to try

    def open_lesson(self, i):
        self.open(self.lessons[i], example=True)
        if self.source == self.lessons[i]:          # not if it was thought better of
            self.lesson = i

    def next_lesson(self):
        """The lesson after the one that is open; the first, if none is."""
        if self.lessons:
            i = 0 if self.lesson is None else self.lesson + 1
            if i < len(self.lessons):
                self.open_lesson(i)
            else:
                self.announce("That was the last lesson", force=True)

    def save(self):
        """Save the project, asking where if it has no file yet: whether it was saved."""
        if not self.path:
            return self.save_as()
        names = self.project.audio_files()
        try:
            lost = self.files.save(self.path, names)
            self.project.save(self.path)
            self.files.saved(self.path, names)
        except OSError as e:
            QMessageBox.warning(self, "Save", f"The project could not be saved: {e}")
            return False
        if lost:
            self.announce("Saved, but some of its audio could not be found. Cells without theirs play from their code, "
                          "and named sounds without theirs are silent.", force=True)
        self.note_recent(self.path)
        self.source, self.saved = self.path, self.project.to_json()
        self.recovery.clear()
        self.refresh()
        return True

    def save_as(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save As", self.path or "untitled.tesserae", "tesserae projects (*.tesserae)")
        if not path:
            return False
        before, self.path = self.path, path if path.endswith((".tesserae", ".tessera")) else path + ".tesserae"
        if self.save():
            return True
        self.path = before              # it is not there, so it is not this project's file
        return False

    # -- exporting --------------------------------------------------------------
    def kept_exports(self):
        """The sets of export choices the user has kept under names: {name: Options}."""
        try:
            kept = json.loads(self.settings.value("export/presets", "") or "{}")
            return {str(name): exporting.Options.from_dict(d) for name, d in kept.items() if isinstance(d, dict)}
        except (ValueError, AttributeError, TypeError):
            return {}

    def choose_export(self):
        """Ask what to export and how, beginning from what was chosen last time, and then do it."""
        if self.exporting:
            return self.announce("An export is under way. Wait for it, or stop it in the File menu.", force=True)
        try:
            last = exporting.Options.from_dict(json.loads(self.settings.value("export/options", "") or "{}"))
        except (ValueError, TypeError):
            last = exporting.Options()
        section = self.sel_section()
        asking = Exporting(self, exporting.Export(self.project, self.files, self.library, self.score.effects, self.score), last,
                           self.kept_exports(), section.id if section else None)
        go = asking.exec()
        self.settings.setValue("export/presets", json.dumps({name: o.to_dict() for name, o in asking.kept.items()}))
        if go:
            self.settings.setValue("export/options", json.dumps(asking.options().to_dict()))
            self.export(options=asking.options())

    def export(self, what="song", options=None):
        """Write the song, or what the options ask for, to sound files, in the background. It is of the project as it is now,
        whatever is done to it meanwhile. Without options, `what` is the song as it is heard, the selected section
        ("section") or every track ("tracks")."""
        if self.exporting:
            return self.announce("An export is under way. Wait for it, or stop it in the File menu.", force=True)
        if options is None:
            section = self.sel_section() if what == "section" else None
            if what == "section" and not section:
                return self.announce("Select a section, or a cell in it, to export.", force=True)
            if section and not self.score.first(section):
                return self.announce(f"The form never plays {section.name}, so there is nothing to export.", force=True)
            options = exporting.Options(parts="tracks", depth="float", level="open", ending="tail") if what == "tracks" else \
                exporting.Options(what="section" if section else "song", section=section.id if section else "", depth="16", ending="tail")
        o = options.sound()
        base = exporting.file_name(Path(self.path or self.source or "song").stem)
        folder = self.settings.value("export/folder", "") or ""
        work = exporting.Export(self.project, self.files, self.library, self.score.effects)
        work.look, work.name = dict(self.stage_look), Path(self.path).stem if self.path else "Untitled"
        try:
            names = exporting.Export(self.project, self.files, self.library, self.score.effects, self.score).names(o, base)
        except audio.AudioError as e:
            return self.announce(f"Nothing to export: {e}.", force=True)
        ext = exporting.FORMS[o.form][1]
        if len(names) > 1:
            path = QFileDialog.getExistingDirectory(self, "Choose a Folder for the Files", folder)
            if not path:
                return
            there = [name for name in names if (Path(path) / name).exists()]
            if there and not self.asked(f"Replace {len(there)} file{'s' if len(there) != 1 else ''} in “{Path(path).name}”?",
                                        "An earlier export of these is there already.", "Replace", "Cancel", sure=False):
                return
            kind = {"tracks": "track", "buses": "bus"}.get(o.parts) if o.what != "sections" and o.takes == 1 else None
            label = f"{len(names)} {kind}{('es' if kind == 'bus' else 's') if len(names) != 1 else ''}" if kind else f"{len(names)} files"
            run = lambda **k: work.write(o, path, base, **k)
            self.settings.setValue("export/folder", path)
        else:
            path, _ = QFileDialog.getSaveFileName(self, "Export", str(Path(folder) / names[0]) if folder else names[0],
                                                  f"{exporting.FORMS[o.form][0]} (*{ext})")
            if not path:
                return
            if not path.lower().endswith(ext):
                path += ext             # which the file dialog did not know of when it looked for one to replace
                if Path(path).exists() and not self.asked(f"Replace “{Path(path).name}”?", "There is a file of that name already.",
                                                          "Replace", "Cancel", sure=False):
                    return
            label, run = Path(path).name, lambda **k: work.write(o, path, **k)
            self.settings.setValue("export/folder", str(Path(path).parent))
        what = "tracks" if len(names) > 1 else "song"
        self.exporting = now = dict(label=label, folder=Path(path).name if what == "tracks" else "", part=0.0, stop=threading.Event())

        def go():
            try:
                done = run(progress=lambda part: now.update(part=part), stop=now["stop"])
            except Exception as e:
                done = e
            try:
                self.exported.emit((now, done))
            except RuntimeError:
                pass                    # the window has gone
        now["thread"] = threading.Thread(target=go, daemon=True)
        now["thread"].start()
        self.export_words.setText(f"Exporting {label}")
        self.export_bar.setValue(0)
        self.export_box.show()
        self.export_watch.start()
        self.announce(f"Exporting {label}")

    def show_export(self):
        if self.exporting:
            self.export_bar.setValue(round(self.exporting["part"] * 100))

    def stop_export(self):
        if self.exporting:
            self.exporting["stop"].set()

    def export_done(self, came):
        """An export has finished, failed or been stopped: say which, and what was left out of it."""
        now, done = came
        if now is not self.exporting:
            return
        self.exporting = None
        self.export_watch.stop()
        self.export_box.hide()
        if isinstance(done, audio.Stopped):
            return self.announce(f"Stopped exporting {now['label']}.", force=True)
        if isinstance(done, Exception):
            self.announce(f"{now['label']} could not be exported", force=True)
            return QMessageBox.warning(self, "Export", f"{now['label']} could not be exported: {done}")
        many = lambda names: ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        said = f"Exported {now['label']}" + (f" to {now['folder']}" if now["folder"] else "") + f", {lasting(done.seconds)}" + (
            "" if len(done.files) == 1 else " each" if done.alike else " the longest")
        if done.notes:
            said += f", {done.notes} notes" if done.notes != 1 else ", 1 note"
        if done.told:
            said += ". " + ". ".join(x[0].upper() + x[1:] for x in done.told)
        told = [r for r in done.report if r["peak"] is not None]
        if len(done.files) == 1 and told:
            said += f", peak {told[0]['peak']:.1f} dB".replace("-", "\u2212") + (
                f", {told[0]['loud']:.1f} LUFS".replace("-", "\u2212") if told[0]["loud"] is not None else "")
        if any(r["held"] for r in done.report):
            said += ". It is as loud as it can be without its peaks going over, which is short of \u221214 LUFS"
        clipped = sum(r["clipped"] for r in done.report)
        if clipped:
            said += (f". Peaks over full scale were cut off in {clipped} file{'s' if clipped != 1 else ''}: choose 32-bit float or a "
                     "lower level to keep them")
        if done.left_out:
            said += ". Left out: " + many([f"{name} ({why})" for name, why in done.left_out])
        if done.mistakes:
            said += f". Silent, for a mistake in the code: {many(done.mistakes)}"
        if done.missed:
            said += ". Replayed before any recording was complete, so silent there: " + many(["\\" + name for name in done.missed])
        self.announce(said + ".", force=True)
        self.statusBar().showMessage(said + ".", 20000)         # there may be a good deal of it to read

    def leave_export(self):
        """Whether the window may close: not while an export is under way, unless it is to be given up."""
        if not self.exporting:
            return True
        if self.questioning or not self.asked(f"Stop exporting {self.exporting['label']}?", "It is not finished. Closing now leaves it out.",
                                              "Stop and Close", "Keep Exporting", sure=False):
            return False
        if self.exporting:
            self.exporting["stop"].set()
            self.exporting["thread"].join(5)
        return True

    def closeEvent(self, e):
        if self.confirm_discard() and self.leave_export():      # an export is stopped only once the window is sure to close
            self.export_watch.stop()
            if self.stage:
                self.stage.close()
            if self.ear:
                self.ear.close()
                self.ear = None
            self.tick.stop()               # nothing more is sent once the sound is shut
            self.frames.stop()
            self.watch.stop()
            self.autosave.stop()
            self.level_rest.stop()
            self.recovery.clear()
            self.rendering.clear()
            self.batches.clear()
            self.workers.shutdown(wait=False)
            if self.player and self.player.playing:
                self.player.stop()
            if self.server:
                self.server.close()
            try:                           # the tick-box image made for this run
                for name in ("", "-up", "-down"):
                    os.remove(os.path.join(tempfile.gettempdir(), f"tesserae-tick-{os.getpid()}{name}.png"))
            except OSError:
                pass
            e.accept()
        else:
            e.ignore()

    # -- sound -----------------------------------------------------------------
    # -- meters ----------------------------------------------------------------
    def level(self, key):
        """A meter's (decibels now, the highest of late), or None where nothing has sounded. Keys are "left" and "right"
        for the song, ("track", its id) and ("bus", its name)."""
        got = self.levels.get(key)
        if not got:
            return None
        return (got[1], got[1]) if self.acc["motion"] else (got[0], got[1])    # reduced motion: no bar that dances

    def keep_pace(self):
        """Frames come twice as often as the screen the window is on is redrawn, so that none of its redraws goes without a
        fresh one. A frame in which nothing has moved draws nothing."""
        hz = self.screen().refreshRate() if self.screen() else 60
        wait = max(4, int(500 / hz)) if hz > 1 else 8
        if self.frames.interval() != wait:
            self.frames.setInterval(wait)

    def next_frame(self):
        if not self.read_levels() and self.player and self.player.playing:
            self.grid.frame()
        if self.stage:
            self.stage.frame()

    def read_levels(self):
        """At every frame: take in how loud the sound says everything is, and ask again. It works them out afresh for each
        block of sound it plays, about a hundred times a second. At rest with nothing sounding it is asked less often. True if
        the arrangement has been given its frame with them."""
        now, playing = time.monotonic(), bool(self.player and self.player.playing)
        if not self.server or now - self.metered < (0.3 if self.acc["motion"] else 0.0 if playing or self.meters_lit else 0.1):
            return False
        self.metered = now
        srv = self.server
        srv.drain()
        song = srv.peak("song")
        shown = self.take_levels({**({"left": song[0], "right": song[1]} if song else {}),
                                  **{key: srv.peak(key) for key in srv.mix.meters}}, now)
        srv.ask_levels()
        return shown

    def take_levels(self, peaks, now):
        """peaks: meter -> amplitude, or None for one not heard from. True if the arrangement has had its frame."""
        lit = False
        for key, amp in peaks.items():
            if amp is None:
                continue
            db = decibels(amp)
            level = self.levels.setdefault(key, [db, db, now])
            if db >= level[1] or now - level[2] > METER_HOLD:
                level[1], level[2] = db, now
            level[0] = db
            lit = lit or level[1] > METER_LO
        if lit or self.meters_lit:      # once more after the last of it, to draw them empty
            self.grid.frame()
            self.output.frame()
            if now - self.level_said > 1:
                said = self.output.words(spoken=True)[0]
                if said != self.output.accessibleDescription():
                    self.level_said = now       # there to be asked for, and never read out unasked
                    self.output.setAccessibleDescription(said)
        drawn, self.meters_lit = lit or self.meters_lit, lit
        return drawn

    def start_sound(self):
        self.levels.clear()
        try:
            self.server = audio.Server()
            self.player = audio.Player(self.project, self.score, self.library, self.server)
            self.use_audio()
            self.sound_state("ready")
        except Exception as e:
            self.server = self.player = None
            self.sound_state("No sound")
            self.sound_label.setToolTip(str(e))
            self.statusBar().showMessage(f"No sound: {e}", 15000)

    # -- the loop: the selected section, or any bars of the song -----------------------
    def chosen_bars(self):
        """The first and last of the bars chosen to loop, as Score.bars( ) gives them, or None. They are kept by section,
        playing and bar, so that they stay with their music when the form or another section's length changes."""
        if not self.loop_bars:
            return None
        bars, ends = self.score.bars(), []
        for ident, visit, i in self.loop_bars:
            mine = [bar for bar in bars if bar[2].section.id == ident and bar[2].visit == visit]
            if not mine:
                return None
            ends.append(min(mine, key=lambda bar: abs(bar[3] - i)))
        return tuple(ends) if ends[0][0] <= ends[1][0] else None

    def loop_over(self, one, other):
        """Loop the bars from one to another, whichever comes first. Each is one of Score.bars( )."""
        was = self.loop_bars
        self.loop_bars = tuple((part.section.id, part.visit, i) for _, _, part, i, _ in sorted((one, other), key=lambda bar: bar[0]))
        if self.loop_bars == was and self.loop_box.isChecked():
            return
        if not self.loop_box.isChecked():
            self.loop_box.blockSignals(True)        # the sound follows once the bars are settled
            self.loop_box.setChecked(True)
            self.loop_box.blockSignals(False)
        self.show_loop()

    def forget_loop(self):
        """Go back to looping the selected section."""
        self.loop_bars = self.loop_drag = None
        self.show_loop()
        if self.loop_box.isChecked():
            self.loop_changed(True)
        self.announce("Loop: the selected section", force=True)

    def lift_loop(self, x, bar, end, click, section=None):
        """The mouse is down on a bar of a ruler: it may be a click, or the start of a drag over the bars to loop."""
        chosen = self.chosen_bars()
        held = chosen[1 - end] if end is not None and chosen else bar        # an end is dragged from the bar at the other
        self.loop_drag = [x, held, False, click, section]

    def pull_loop(self, x, find):
        """The mouse has moved, with the button down: True if it is dragging. find: gives the bar under it."""
        x0, anchor, moving, _, section = self.loop_drag
        if not moving and abs(x - x0) < 4 * Z:
            return False
        self.loop_drag[2] = True
        if anchor is None:
            if section:
                self.statusBar().showMessage(f"The form never plays {section.name}, so its bars cannot be looped.", 6000)
            return False
        bar = find(anchor)
        if bar:
            self.loop_over(anchor, bar)
            self.statusBar().showMessage("Loop: " + self.loop_words(), 6000)
        return True

    def drop_loop(self):
        drag, self.loop_drag = self.loop_drag, None
        if not drag:
            return
        if not drag[2]:
            drag[3]()
        elif drag[1] and self.chosen_bars():
            self.loop_settled()

    def loop_settled(self):
        """The bars to loop have been chosen: play them, if the song is playing, and say which they are."""
        self.loop_changed(True)
        if not (self.player and self.player.playing):
            self.show_where(None)
        self.announce("Loop: " + self.loop_words(), force=True)

    def loop_words(self, short=False):
        chosen = self.chosen_bars()
        if not chosen:
            return "section" if short else "the selected section"
        (_, _, one, i, a), (_, _, other, j, z) = chosen
        if short:
            return f"bars {a}–{z}" if z > a else f"bar {a}"
        return (f"bars {a} to {z}" if z > a else f"bar {a}") + f" of the song ({self.inside_words(*chosen)})"

    @staticmethod
    def inside_words(first, last):
        """Where bars are, by section and the bar in it."""
        (_, _, one, i, _), (_, _, other, j, _) = first, last
        if one is other:
            return f"{one.section.name}, bar{f's {i + 1} to {j + 1}' if j > i else f' {i + 1}'}"
        return f"{one.section.name}, bar {i + 1}, to {other.section.name}, bar {j + 1}"

    def show_loop(self):
        """What the loop button says, and where the loop is drawn."""
        words = "⟲  Loop " + self.loop_words(short=True)
        if words != self.loop_box.text():
            self.loop_box.setText(words)
            self.loop_box.setAccessibleName("Loop " + self.loop_words())
            self.loop_box.setToolTip(f"Play {self.loop_words()} round and round.\n" + (
                "To go back to the selected section, double-click the looped bars' numbers" if self.chosen_bars() else
                "To loop other bars, drag along the bar numbers, or along the strip above them"))
        self.loop_room()
        self.grid.update()
        self.ribbon.update()

    def loop_room(self):
        """Make the loop button wide enough for any bars of this song, so that the bar does not shift as they change."""
        font = QFont(self.loop_box.font())
        font.setWeight(QFont.DemiBold)
        most = "8" * len(str(max((bar[4] for bar in self.score.bars()), default=1)))
        wide = max(QFontMetricsF(font).horizontalAdvance(words) for words in ("⟲  Loop section", f"⟲  Loop bars {most}–{most}"))
        self.loop_box.setFixedWidth(math.ceil(wide + 28 * Z))

    def follow_loop(self):
        """Have the player loop what is now to be looped, if an edit has moved it."""
        cue = getattr(self.player, "cue", None) if self.player and self.player.playing else None
        if cue:
            part = self.player.part_of(cue)
            if not part or (float(part.start), float(part.end)) != (self.player.began, self.player.until or self.player.loop[1]):
                self.player.retime()
            return
        if self.player and self.player.playing and self.loop_box.isChecked():
            want = self.loop_range()
            if getattr(self.player, "loop", want) != want:
                self.player.retime(want, within=bool(self.chosen_bars()))

    def ask_loop(self):
        if self.score.bars():
            LoopBars(self).exec()

    def loop_range(self):
        chosen = self.chosen_bars()
        if chosen:
            return chosen[0][0], chosen[1][1]
        s = self.sel_section()
        part = self.score.first(s) if s else None
        if not part:            # nothing chosen, or the form never plays it: the whole song
            return (0.0, self.score.length)
        return (float(part.start), float(part.end))

    def loop_changed(self, on):
        self.loop_out = False
        self.show_loop()
        if self.player and self.player.playing:
            if getattr(self.player, "cue", None) or getattr(self.player, "pending", None):
                self.player.release()           # a loop chosen by hand takes over from a section that was triggered
            self.player.retime(self.loop_range() if on else None, within=bool(on and self.chosen_bars()))
        else:
            self.show_where(None)

    def style_transport(self):
        """The top bar's look, which follows the text size and whether the song is playing."""
        playing = bool(getattr(self, "player", None) and self.player.playing)
        tall, r = int(30 * Z), int(6 * Z)
        self.bar.setStyleSheet(f"QToolBar {{ background:{BG}; border:none; border-bottom:1px solid {LINE}; "
                               f"padding:{int(7 * Z)}px {int(12 * Z)}px; spacing:0 }} "
                               f"QToolBar::separator {{ background:{LINE}; width:1px; margin:{int(4 * Z)}px 0 }}")
        self.play_button.setText("■  Stop" if playing else "▶  Play")
        self.play_button.setFixedSize(int(104 * Z), tall)
        if playing:         # while it plays the button is the way to stop: outlined, so it does not read as "go"
            self.play_button.setStyleSheet(f"QPushButton {{ color:{ACCENT}; background:{BASE}; border:{max(1, round(1.5 * Z))}px solid {ACCENT}; "
                                           f"border-radius:{r}px; font-weight:600 }} QPushButton:hover {{ background:{RAISED} }}")
        else:
            self.play_button.setStyleSheet(f"QPushButton {{ color:#15161a; background:{ACCENT}; border:none; border-radius:{r}px; "
                                           f"font-weight:600 }} QPushButton:hover {{ background:#ffe6bf }}")
        self.where.setFixedSize(int(190 * Z), tall)
        self.where.setFont(mono(12 * Z))
        self.where.setStyleSheet(f"QLabel {{ background:{BASE}; border:1px solid {LINE}; border-radius:{r}px; "
                                 f"color:{TEXT if playing else DIM} }}")
        self.loop_box.setFixedHeight(tall)
        self.loop_box.setStyleSheet(
            f"QPushButton {{ color:{DIM}; background:transparent; border:1px solid {LINE}; border-radius:{r}px; padding:0 {int(12 * Z)}px }} "
            f"QPushButton:hover {{ color:{TEXT}; border-color:{DIM} }} "
            f"QPushButton:checked {{ color:#15161a; background:{ACCENT}; border-color:{ACCENT}; font-weight:600 }}")
        self.tempo_label.setStyleSheet(f"color:{DIM}")
        room = QFontMetricsF(mono(11)).horizontalAdvance("−88.8 dB")        # the most it says on a line
        self.output.setFixedSize(int((Output.LEFT + Output.BAR + 10 + room + Output.PAD) * Z), tall)
        self.sound_aside.place()
        self.tempo.setFixedHeight(tall)
        self.tempo.setMinimumWidth(int(112 * Z))

    def show_where(self, beat):
        """The readout beside Play: bar . beat and the tempo there; at rest, where Play would start."""
        if beat is None:
            beat = self.starts_at() if getattr(self, "ready", False) else 0.0
        bar, inside = self.score.where(beat)
        self.where.setText(f"{int(bar) + 1:3d} . {int(inside) + 1}    {self.score.tempo_map.bpm(beat):.0f} bpm")

    def sound_state(self, state):
        dot = {"ready": "#7bd66f", "starting": ACCENT}.get(state, BAD)
        words = {"ready": "Sound ready", "starting": "Sound starting…"}.get(state, state)
        self.sound_label.setText(f"<span style='color:{dot}'>●</span>&nbsp; <span style='color:{DIM}'>{words}</span>")
        self.sound_said = state
        self.sound_aside.place()

    def starts_at(self):
        """The beat Play starts from: the first of the bars being looped, or of the selected section."""
        if self.loop_box.isChecked() and self.chosen_bars():
            return self.loop_range()[0]
        s = self.sel_section()
        part = self.score.first(s) if s else None
        return float(part.start) if part else 0.0

    # -- sections triggered by hand, or over OSC ---------------------------------------
    def set_listening(self, on, port=None, network=None):
        """Listen for OSC or stop, and remember it: what is wrong if it cannot, else ""."""
        port = self.settings.value("osc/port", triggers.PORT, type=int) if port is None else port
        network = self.settings.value("osc/network", False, type=bool) if network is None else network
        if self.ear:
            self.ear.close()
            self.ear = None
        wrong = ""
        if on:
            try:
                self.ear = triggers.Ear(port, network)
            except OSError:
                wrong = f"Port {port} is in use by another program, so OSC is not being listened for. Choose another."
                self.announce(wrong, force=True)
        for key, value in (("on", bool(on)), ("port", port), ("network", network)):
            self.settings.setValue("osc/" + key, value)
        self.grid.update()
        return wrong

    def listen(self):
        """Do what has been asked for over OSC since it was last looked at."""
        for address, args in self.ear.heard() if self.ear else ():
            if address is None:
                self.ear_said = f"Something came that is {args}"
                continue
            words = " ".join([address, *(f"{a:g}" if isinstance(a, float) else str(a) for a in args)])
            words = words[:120] + "…" * (len(words) > 120)
            try:
                asked = triggers.understand(self.project, address, args)
            except triggers.Unknown as e:
                self.ear_said = f"{words}: {str(e)[:200]}"
                self.statusBar().showMessage("OSC " + self.ear_said, 6000)
                continue
            self.ear_said = words
            if asked and asked[0] == "section":
                self.trigger(asked[1], asked[2])
            elif asked and (asked[0] == "play") != bool(self.player and self.player.playing):
                self.toggle_play()

    def trigger(self, section, cue=None):
        """Play a section as it is set to when it is triggered, or as a cue says."""
        cue = cue or triggers.cue_for(self.project, section)
        part = next((p for p in self.score.parts if p.section.id == cue.section and p.visit == cue.visit), None)
        if not part:
            again = "" if not cue.visit else f" {cue.visit + 1} times"
            return self.announce(f"The form never plays {section.name}{again}, so it cannot be triggered.", force=True)
        if self.player and self.player.playing and self.server.alive():
            self.player.trigger(cue)
        else:
            self.begin(cue)
        self.show_cue()

    def show_cue(self):
        """Keep up with which section was triggered and which waits. A triggered section has its own way of looping, so the
        loop button goes out until one is chosen by hand, or the song is back where it was being looped."""
        on = bool(self.player and self.player.playing)
        now = (getattr(self.player, "cue", None), getattr(self.player, "pending", None)) if on else (None, None)
        was, self.cue_seen = self.cue_seen, now
        changed = now != was
        if was[0] and not now[0] and on and self.player.loop:       # back in a loop that may have been chosen again meanwhile
            self.player.retime(self.loop_range(), within=bool(self.chosen_bars()))
        loops = on and not now[0] and bool(getattr(self.player, "loop", None))
        if on and hasattr(self.player, "loop") and not self.loop_drag and self.loop_box.isChecked() != loops:
            self.loop_box.blockSignals(True)        # the button says whether a loop chosen by hand is what is playing
            self.loop_box.setChecked(loops)
            self.loop_box.blockSignals(False)
            changed, self.loop_out = True, not loops
        elif not on and self.loop_out:              # the song has stopped, and Play will loop as it did
            self.loop_box.blockSignals(True)
            self.loop_box.setChecked(True)
            self.loop_box.blockSignals(False)
            changed, self.loop_out = True, False
        if changed:
            self.show_loop()
            self.grid.sync_access()

    def cue_words(self, section):
        """What a section's header says of its being triggered."""
        cue, waits = self.cue_seen
        if waits and waits.section == section.id:
            return {"beat": "next, on the beat", "end": "next, at the end"}.get(waits.start, "next, on the bar")
        if cue and cue.section == section.id:
            return "looping" if cue.then == "loop" else "playing once"
        return ""

    def set_cue(self, kept, key, value, usual=None):
        """Change how sections play when they are triggered: kept is the song's choices or a section's own."""
        value = None if value == usual else value
        if kept.get(key) != value:
            self.checkpoint()
            kept.pop(key, None)
            if value:
                kept[key] = value
            self.changed()

    def toggle_play(self):
        if self.player and self.player.playing:
            return self.stop()
        self.begin()

    def begin(self, cue=None):
        """Start the song: from where Play does, or with a section that has been triggered."""
        self.told = set()
        if self.server:
            self.server.mix.missed.clear()
        if not self.player or not self.server.alive():
            if self.server:
                self.server.close()
            self.start_sound()
            if not self.player:
                return
        if self.project.indeterminate:
            self.new_performance()
        on = self.loop_box.isChecked() and not cue
        if cue and not self.player.part_of(cue):        # a new performance may not have as many playings of it
            self.announce("This performance does not play that section as often, so it cannot be triggered.", force=True)
        elif cue:
            self.player.start(cue=cue)
        else:
            self.player.start(self.starts_at(), self.loop_range() if on else None, within=bool(on and self.chosen_bars()))
        self.style_transport()

    def stop(self):
        if self.player and self.player.playing:
            self.player.stop()
        self.show_cue()
        self.style_transport()
        self.show_where(None)
        self.show_playheads(None)
        self.show_effects(None)
        self.grid.update()
        self.ribbon.update()

    def pump(self):
        self.listen()
        pl = self.player
        if not pl:
            return
        was = pl.playing
        if was:
            pl.pump()
            self.show_cue()
            beat = pl.position
            if beat is not None:
                bpb = self.project.beats_per_bar
                if not self.acc["motion"] or int(beat) != self.drawn_beat:      # reduced motion: once a beat
                    self.drawn_beat = int(beat)
                    self.show_where(beat)
                    self.ribbon.frame()
                    self.show_playheads(beat)
                    self.show_effects(beat)
            if self.server.failures:
                self.statusBar().showMessage("scsynth: " + self.server.failures[-1], 6000)
                del self.server.failures[:]
            found = self.score.sounds() if self.server.mix.missed - self.told else {}
            missed = sorted(self.server.mix.missed - self.told - set(found))       # one of those is only still being read in
            if missed:              # said once for each name, each time the song is started
                self.told |= set(missed)
                gone = [n for n in missed if n in self.project.sounds]
                if gone:
                    self.announce(f"The audio named {' and '.join(gone)} is missing, so replaying it is silent.", force=True)
                missed = [n for n in missed if n not in gone]
            if missed:
                names = " and ".join("replay(\\" + n + ")" for n in missed)
                self.announce(f"{names} has nothing recorded yet, so it is silent. Play from the cell that records it.", force=True)
        if was and not pl.playing:
            self.stop()


def dark(app):
    app.setStyle("Fusion")
    pal = QPalette()
    for role, colour in ((QPalette.Window, PANEL), (QPalette.WindowText, TEXT), (QPalette.Base, BASE),
                         (QPalette.AlternateBase, PANEL), (QPalette.Text, TEXT), (QPalette.Button, RAISED),
                         (QPalette.ButtonText, TEXT), (QPalette.Highlight, "#4a6fa5"), (QPalette.Mid, LINE), (QPalette.Dark, LINE), (QPalette.HighlightedText, "#fff"),
                         (QPalette.ToolTipBase, PANEL), (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, FAINT)):
        pal.setColor(role, QColor(colour))
    app.setPalette(pal)


def launch(path=None):
    mac.take_name()                     # before there is an application to have one
    stage.depth.prepare()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("tesserae")
    mac.take_icon(app)
    dark(app)
    window = Main(path)
    window.open_to_fit()
    QTimer.singleShot(400, window, window.offer_recovery)
    sys.exit(app.exec())
