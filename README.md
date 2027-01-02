# tesserae

A grid of code cells that plays through SuperCollider. Tracks run down the side, sections of time run along the top, and each cell holds a few lines of code that write that track's notes for that stretch of time. Every track plays a compiled SynthDef through scsynth, as in my previous boustro programming environment and Assemblage, my graphical programming environment.

![The tesserae window playing Sundown, lesson 28: tracks down the side, sections along the top, code and notes in each cell, and the chosen cell's code below with the line that is playing lit](docs/screenshot.png)

Projects are saved as `.tesserae` files. Files from when it was called tessera (`.tessera`) still open.

## Run

Needs Python 3.9+, PySide6 and SuperCollider (for `scsynth`).

```bash
python3 -m tesserae
```

```bash
python3 -m tesserae examples/01-start.tesserae
```

```bash
python3 -m tesserae examples/01-start.tesserae --render song.wav
```

## A course in twenty-nine examples

The examples are lessons, in order: each adds a few things to what the ones before it used, and the later ones are whole pieces made by one method. They are under **Help > Lessons**, grouped by part, and **Next Lesson** (Ctrl+Shift+E) opens the one after the one you are in.

A lesson opens on its setup, which begins with what the lesson shows, what is **new here**, something to **try**, and which lesson is **next**. Every other piece of code in it is commented where it does something for the first time. Nothing you change is saved over an example.

**Start here**

| | Lesson | What it shows | New in it |
| --- | --- | --- | --- |
| 1 | `01-start` | A song is a grid. Tracks go down, sections go across, and each cell holds code that makes that track's notes for that section. | note( ), rest( ), `\|`, step:, hold:, amp:, chord( ), steps( ), def, play( ), set( ), scale( ), transpose( ), gain( ) |
| 2 | `02-patterns` | One short line can make a long part, when what it plays depends on the bar, the beat or chance. | seq( ), bar, beat, if( ), chance( ), hits:, euclid( ) and mask( ), sectionLength, gain( ) that glides |
| 3 | `03-form` | The same song as lesson 2, with a form: one line that says which sections play, in what order, and how. | the form, Section(bars:, only:, transpose:), labels and jump( ), n, @ |
| 4 | `04-tempo` | The speed set from code: by the form, by a section, and by one track against the rest. | tempo( ) in the form, in a section's code and in a track's code; beats: to get there gradually |

**Time and feel**

| | Lesson | What it shows | New in it |
| --- | --- | --- | --- |
| 5 | `05-feel` | The same bar of drums played straight, then swung and laid back, then cut up. | swing( ), late:, loose( ), rush:, cut( ), stutter( ) |
| 6 | `06-stress` | The same notes all the way through; only where the weight falls changes. | accent( ) by the beat, accent: on notes, a section with its own beats to the bar |
| 7 | `07-odd-bars` | Every track counts its own bars: a kick in four, a mallet whose bars are seven, five and six eighths long by turns, and a bass in three, so their stresses part and meet again. | metre( ) for bars of a track's own, changing from bar to bar; a section in seven eighths |
| 8 | `08-tape` | Pitch that wavers like a worn reel, a tune played through bent time, steps of uneven length, and a section in seven. | bend:, wow( ), warp( ), steps( ) with a list of step lengths |
| 9 | `09-echoes` | A drone that breathes and beats, and a sequence whose echoes fall between its own notes. | over( ), echo( ), beating( ), morph( ), shift( ) |

**Sound**

| | Lesson | What it shows | New in it |
| --- | --- | --- | --- |
| 10 | `10-rooms` | The same band all through; what changes is what its sound passes through. | fx( ), bus( ), to:, a setting that sweeps with over( ), beats: |
| 11 | `11-resample` | The band plays, the tape track records it, and then the tape is the instrument. | record( ), replay( ) with speed:, slices: and order: |

**Boards and rules**

| | Lesson | What it shows | New in it |
| --- | --- | --- | --- |
| 12 | `12-canon` | A cell can be a board: rows of tiles that a playhead walks. Here one playhead sends off a second, and the two play a canon. | rows of tiles, > and R to turn, fork( ) |
| 13 | `13-boards` | Every cell here is a board, and where a playhead goes decides what is heard. | head, pace( ), lattice( ), edges( ), a playhead that crosses other tracks' boards, the form as a board |
| 14 | `14-collisions` | What is heard depends on where playheads run into each other. | several playheads on one board, meet( ), whenMet( ), turn( ), wander( ), take(visit) |
| 15 | `15-rules` | A track's code can hold a rule that every empty cell on the track plays, so one section and a form are a whole song. | rules, values the form passes, voice( ), from( ), count( ) |

**Chance**

| | Lesson | What it shows | New in it |
| --- | --- | --- | --- |
| 16 | `16-clouds` | The notes are not written. Each part says how many there are and where they tend to lie. | cloud( ), gauss( ), uniform( ), expo( ), poisson( ), walk( ), from( ) |
| 17 | `17-wander` | The form chooses each next section by weighted chance, leaning on where it has just been. | chain( ) with rows of weights, choosing the form's next section |
| 18 | `18-hearsay` | One tune is written. Every other line is learnt from it, or from another part. | phrase( ), chain( ) learnt from a tune, order:, chain(last) |

**Studies**

| | Lesson | What it shows | New in it |
| --- | --- | --- | --- |
| 19 | `19-process` | One pattern of eight notes, built up, phased against itself, added to and thinned out. | build, phase( ), displace( ), with( ), top( ), times( ) |
| 20 | `20-brackets` | Nothing here says exactly when a note sounds. Each has a window to begin in and a window to end in. | bracket( ), deal( ), proportion( ), within( ) |
| 21 | `21-overtones` | Every pitch is a partial of one low A, and one tune of six notes sets the whole song. | harmonics( ), formula( ), expand( ), stretch( ), sway( ) |
| 22 | `22-pure` | Just intonation that follows the harmony, one tune passed between three players, and a lead that glides. | ratios( ), share( ), glide:, drift( ) |

**For an audience**

| | Lesson | What it shows | New in it |
| --- | --- | --- | --- |
| 23 | `23-trails` | A song made to be watched on the stage: each section shows something else the light cycles do. | View > Stage, with Light Cycles Only and Trails That Stay; notes held long to be seen as well as heard |

**One sound shaping another**

| | Lesson | What it shows | New in it |
| --- | --- | --- | --- |
| 24 | `24-speaking-chords` | Chords that never stop, heard only through the rhythm of a drum or the vowels of a voice that are not heard themselves. | fx(\vocode, by: ) and fx(\transfer, by: ), a muted track that shapes another, changing by: half way through a cell, shift: and hold: |
| 25 | `25-in-between` | Five ways for a sound to be between two others, or between a note and a cloud: one to a section, and then all at once. | fx( ) with \carve, \morph, \smear, \freeze and \imprint; sound: with one of the project's own sounds |

**Full pieces**

| | Lesson | What it shows | New in it |
| --- | --- | --- | --- |
| 26 | `26-coming-round` | Arpeggios after Philip Glass, phased against themselves after Steve Reich: two marimbas play the same six notes, and the second slides a sixteenth later in each section until it has come round to the first again. The piece tapes itself as it goes, and each section's tape comes back in the next, slowed, doubled in speed and blurred, until the tapes are stacked into a choir, sung by a voice that is not heard, and chopped into breakbeats. | rotate( ) and phase( ) together, so that each section starts where the last one held; a chord read by bar; one tape played at half, twice and a quarter of its speed; tapes through \vocode; drums made of slices, bent to a length with speed: \fit |
| 27 | `27-undertow` | Arpeggios after Philip Glass, played by supersaws in the haze of My Bloody Valentine. In the first of its sections the piece tapes its own eight chords. The second is a dark room, where a band of saxophone, worn electric piano, double bass and brushes plays one chorus of a very slow blues over the tapes at half speed. Then the arpeggios play on through a sea made of those tapes: a blurred, leaning wall with a half-buried tune in the third, single slices drifting in the fourth, and in the fifth the wall again, from tapes of itself. When that has faded the band is still there, and plays its chorus once more with the flute, over a tape of the first time, faster and faster until it is at twice the pace. Then it comes apart: 46 seconds of breakcore in seven, after Venetian Snares, cut from a tape of that ending and from a tape of the cutting. Under the waves one worn two-bar break on the acid drums drags, catches, runs down and drops to half speed. | one list of chords for each section, which the notes and the tapes both follow; a tape of tapes; one def that bends the time of kick, snare and hats together, with cut( ), stretch( ) and warp( ); slices added one at a time; a section played twice that changes by visit; SynthDefs kept in the project |
| 28 | `28-vinegar-engine` | A full piece: an acid track whose drums are cut from its own recording, adapted from boustro. | a bar as a named instruction, t_hit: and glide: for a sliding 303, hold: across rests, voice( ) for a choir sung twice, a bus as a room |
| 29 | `29-sundown` | A full piece built on the Fibonacci series: melodic acid over drums that are taped and cut up, a slow, sad interlude that leaves the series behind, the acid again and larger, and a long ending sung by a robot choir, which the piece then tapes and cuts into dry stabs of itself. | seq( ) read by t, so that rounds of 13, 8 and 5 turn against each other; chords written as lists; a scale counted from 1; a tape cut in 13; a cell read downwards with head; two playheads in one cell |

## Dividing the grid

A new project is one track, one four-bar section and so one empty cell.

- **By instrument:** click **+ track** and choose a SynthDef, or right-click a track.
- **By time:** right-click a section header on a bar line and choose **Split at bar line**, drag a header's right edge to change its length, or click **+ section**.

- **By metre:** a section keeps the song's beats per bar unless you give it its own. Select the section and set **Beats** beside its bars: a section of 4 bars in 7 is 28 beats long, and Beats of 3.5 is a bar of seven eighths. In its cells `bar` and `beatsPerBar` count in that metre, in the form `Verse(bars: 2)` means two of its own bars, and the bar counter at the top counts each section in its own metre.

Click a cell to edit its code. The cell redraws as you type and, while playing, the change is heard from the next notes on. A cell with an error gets a red outline and keeps playing its last working version.

Play and stop with Cmd-Return, or the button at the top left, which becomes Stop while the song plays. Play starts from the selected section; **Loop section** repeats it, and dragging along the bar numbers loops any other bars ([Looping](#looping)). The box between them shows the bar, the beat and the tempo there; at rest it shows where Play would start.

## Cell code

The code in a cell is a small grid of its own, in the notation of boustro's guide. Each line is a row and `|` separates its cells. A playhead starts at the top left, heads right, wraps at the edges and keeps going until the section ends. Turns, sums and rewriting take no time; notes and rests do.

```text
// out along the top, back along the bottom
> | note(0, step: 1/2) | note(2, step: 1/2) | v
^ | note(7, step: 1/2) | note(4, step: 1/2) | <
```

While it plays, the instruction each playhead is on lights up in the editor. **Edit → Line Up Columns** straightens the grid.

### The cell grid

Above the text, the selected cell is drawn as the grid it describes. The two are one thing: typing in either rewrites the other, and defs, comments and `head` lines stay where they are in the text.

- Click a cell and type; Return finishes, Esc cancels, Tab finishes and moves right. Arrow keys move, Delete clears, and copy, cut and paste work on one cell.
- The dashed `+` cells at the right and bottom edges grow the grid.
- Right-click for turns and mirrors, to start a playhead in a cell heading any of eight ways, and to insert or delete rows and columns. Playhead starts move with the rows and columns.
- A small triangle marks where each playhead starts and which way it heads. While the cell plays, the cells sounding now light up in their playhead's colour. A cell with a mistake is outlined in red.
- Column and row numbers along the edges are the ones `head 2 1` and `cell(2, 1)` use.

**View → Cell Grid** hides it.

### Find and replace

**Edit > Find and Replace…** (Ctrl+F) opens a bar over the code that looks through the whole song: the setup, the form, every section's and track's own code, and every cell. If something is selected in the code, it looks for that.

- **Return** goes to the next, wherever it is, and opens that code. Shift+Return goes back. So do F3 and Shift+F3 from anywhere. After the last it starts again at the first.
- The bar says how many there are and in how many places, and marks those in the code on screen.
- **Replace** changes the one that is selected and goes to the next. **Replace All** changes every one. Each is one undo step.
- **In the code shown** looks only in the code on screen. **Match case** tells `D3` from `d3`. **Whole words** finds `amp` but not the `amp` in `ampl`.
- What you type is found as it is written, comments included, and nothing in it has a special meaning.
- Only code is searched. The names of tracks and sections are not, so after renaming one, replace its name in the code that uses it: `\kick`, or `Verse` in the form.
- **Esc** or **Done** shuts the bar.

### Suggestions

As you type, a short list under the word shows what it could become, with a few words on what each is for. It works in the code, the cell grid and the boards in the arrangement. Untick **Edit > Suggest While Typing** to turn it off; the choice is remembered. **Suggest Now** (Option+Esc) shows the list when you ask, whether that is ticked or not.

- **Tab** puts in the one that is lit, and so does a click. The arrow keys light another, and then Return puts it in too. Until you use the arrows, Return is a new line as ever. **Esc** shuts the list, and so does moving the cursor.
- It offers only what fits: instructions where a cell begins, settings inside a call, and only those not yet given. `note(0, cu` finds the track's own `cutoff:`, with its usual value.
- After a backslash it lists names of the right kind: effects in `fx(\`, tracks after `by:`, scales in `scale(\`, sections in the form, directions in `turn(\`, and your recordings and sound files in `replay(\`. After a dot it lists what a phrase or a cell can do.
- Your own names are there too: every `def`, named place and `name = value`, from the setup, the section, the track and the cell, and values the form passes on.
- It says nothing in comments, or for a word that is already whole. `note` is not whole until it has its bracket, so Tab still finishes it.

### Space

By default a cell is read like a line of text: only notes and rests take time, and every pitch is written out. Three settings make the grid itself count, so that where a playhead goes decides what is heard. Each belongs to the playhead that meets it (a fork inherits them), and all three can go in a track's code or the setup to cover every cell. Set in the setup they cover the tracks' cells but not the form, which keeps its own time unless its own code asks.

- **`pace(1/4)`: travel takes time.** Every cell a playhead enters lasts a quarter-beat. An empty cell or `.` is a rest, a note with no `step` of its own lasts one step, and the shape of the path is the rhythm: a loop nine cells round is a nine-step pattern. Arrows, mirrors, `L R U`, `#`, `?`, jumps, `name = value` and settings take no time. A cell that might play, such as `if(chance(50), { note() })`, is still a step when it stays silent, so the rhythm holds. `pace(0)` turns it off.
- **`lattice(1, 2)`: position sets pitch.** A `note()` with no pitch plays the pitch of its place: the top-left cell is the root, each column to the right is one scale step higher and each row up is two higher (so rows further down are lower). A pitch you write still wins, and `tone` is the place's pitch for sums: `note(tone + 7)`, `chord(tone)`. `lattice(4, 2)` lays fifths across and thirds up. `lattice()` turns it off; sounds without pitch ignore it.
- **`edges(\bounce)`: edges turn a playhead back** instead of bringing it in on the other side, without repeating the edge cell. `edges(\wrap)` is the default.

- **`edges(\cross)`: the tracks are neighbours.** Left and right still wrap, but over the top and bottom edges lie the boards of the tracks above and below in the same section, so the section is one tall board. A playhead that crosses walks the other track's cells, same column, and plays what it finds there in its own sound: its own instrument, scale, pace, lattice and settings. Past the last track it comes round to the first.
  - What it finds is that track's cell, or its rule where the cell is empty; a track with nothing there is passed over. The other track's own playheads and settings are untouched, and its board is not changed by the visit.
  - Names in the other track's cells mean what they mean there: its defs and place names apply while the visitor is on that board. A value that track's code starts with (`k = 2`) is taken only if the visitor has no value of that name.
  - The other track's `tempo( )` and `gain( )` cells are passed by: its tempo and fades are its own. A place worked out on one board (`p = cell(3, 1)`) belongs to that board, and using it on a smaller one is refused. A cell there that reads the visitor itself, such as `play(from(\rover))` met by the rover, is passed by as if empty, so a track can read one that crosses its board.
  - A board with a mistake cannot be crossed, and says so. Write `edges(\cross)` out in the track's code or the cell's, so tesserae knows the cell depends on its neighbours.
  - In the board view the visitor lights the other track's cells in its own track's colour, the boards of that section share one tile width so columns line up, and the cell is marked `⇅` with the tracks it reached.

Playheads can also travel diagonally: `turn(\downRight)`, `fork(\upLeft)` and the other two, or a start such as `head 0 0 >v` (down and right; `<^` is up and left). With bouncing edges a diagonal playhead crosses the board like a billiard ball.

```text
// in the track's code: every cell of the track is a board
pace(1/4)
lattice(1, 2)
edges(\bounce)
```

```text
// in a cell: one playhead bouncing round, sounding the cells it lands on
head 0 0 >v
note() | .      | note() | .      | .      | note()
.      | note() | .      | .      | note() | .
.      | .      | note() | note() | .      | .
note() | .      | .      | .      | note() | .
```

Moving a `note()` to another cell changes both when it sounds and what it plays, and a second `head` line sends another playhead over the same board. `examples/13-boards.tesserae` is built this way.

**Meetings.** Two playheads on the same cell at the same moment have met, and code can act on it:

- **`meet({ note(tone + 7) })`** does its instruction only when another playhead is on this cell now. A second one is the otherwise: `meet({ note(72) }, { rest() })`.
- **`met`** is how many others are here, for sums and questions: `note(60 + met)`, `if(met > 1, { stop() })`.
- **`whenMet({ turn(\back) })`** is a standing answer. From then on the playhead does it first on every cell where it finds company, then does what the cell says. Like `pace` it belongs to the playhead and can go in a track's code or the setup; `whenMet()` turns it off. With `turn(\back)` playheads bounce off each other, and with `emit( )` a meeting adds a note without taking time.

What counts as a meeting:

- Two that land on a cell together both find each other. One that arrives while another is still sounding there finds it; the one already there looked when it arrived, and was alone.
- Two that swap places pass without meeting, so on a row with an even number of cells two playheads walking towards each other never meet.
- A playhead on another track's board (`edges(\cross)`) also meets the playheads that live there. They do not notice the visitor: each track is worked out on its own, and the visitor is the one that looks.
- Two limits keep that from going round in circles. A track that reads the visitor (`from(\rover)`) is not asked where its playheads are, so the visitor meets nobody on its board. Of two tracks that both cross, the upper is worked out first, and the lower does not meet its playheads.
- The setup's `whenMet` covers the tracks' cells but not the form.

```text
// in the track's code
pace(1/4)
whenMet({ turn(\back) })
```

```text
// in a cell: two playheads walk towards each other, sound together in the middle and turn back
head 0 0 >
head 4 0 <
note(0) | . | meet({ note(4) }) | . | note(2)
```

The status line counts a cell's meetings, and the board view and the cell grid ring a cell while two playheads are on it.

`examples/14-collisions.tesserae` is built on this: four playheads cross a silent board and a note sounds only where two collide, a kick's two playheads strike in the middle and bounce apart, and the hat and bass use `chance:`, `take(visit)`, `wander` and `shuffle`.

### Meters

Levels are shown in two places, on one scale: a bar from −48 to +6 dB, filled to the level now, with a tick where it has been highest in the last second and a half.

- **Beside each track's fader**, in its header: the coloured bar is the level the track is set to, with a handle to drag (double-click it to put the level back; the decibels show while it moves), and the thin pale line under it is what comes out, after `gain( )`, the fader, mute and solo. The bars start at the same place in every row, so tracks can be compared straight down the column. A bus has a fader and a meter too, after its effects, so a whole group can be turned up or down together: drag the handle in the bus's row, or select any track that plays into it and use the slider named after it, beside **Level**. A bus's level is saved in the project under its name; put back to 0 dB it takes up nothing. The shaded end of each bar is above 0 dB.
- **At the right of the top bar**: the whole song, left over right, as it reaches the limiter. The shaded end of the bar is where the limiter starts to turn the song down, which dulls it and makes it pump; it turns red once the song has reached it. The number beside it is the highest level of late, and it reads `limiting 3.0 dB` in red, with a red frame, while the limiter is working: lower the tracks until it stops. Beside the meter the bar says whether there is sound: `Sound ready`, or why not.

They are redrawn as often as the screen is, and the sound is measured afresh about a hundred times a second. The meters keep moving after Stop while echoes and reverbs die away. They show peaks, not loudness, so a drum reads higher than a pad that sounds as loud. An exported song is limited in the same way as playing, but nothing is metered while it is written.

### The menus

Each menu is named for what it works on, and the Track, Section and Cell menus hold everything that right-clicking one offers, so all of it can be reached from the keyboard. Items with nothing to act on are greyed out. On a Mac, Ctrl is ⌘, and **Help** searches every menu.

| Menu | What is in it |
| --- | --- |
| **File** | New, Open, **Open Recent**, **Recover Unsaved Work**, Save; importing SynthDefs and the list of the project's own; **Import Audio** and the list of its named sounds; **Import MIDI**; **Export…**, with its choices of what, format, level and ending |
| **Edit** | Undo and Redo; **Find and Replace**, through all of the song's code; **Suggest While Typing**, on or off; Line Up Columns |
| **View** | The cell grid and the signal flow; the **Stage** for an audience, and how it looks; what arrangement cells show; zoom and fit; text size and accessibility |
| **Go** | To the setup, the form, the track's or section's code, and back; cell to cell; pane to pane; Describe the Selection |
| **Track** | Add, change the instrument, rename, remove; mute, solo, fold its voices; bake its generated cells; render it all to audio, or go back to code |
| **Section** | Add, duplicate, split, rename, remove; trigger it; bake the form; render it all to audio, or go back to code |
| **Cell** | Copy, paste, clear; roll its chance again or back; bake it; render it to audio, with or without its track's effects, or go back to its code; name its audio; render everything out of date |
| **Play** | Play and stop; loop the section, or any bars by number; listen for OSC, and how sections play when they are triggered; a new performance on every play, or keep this one |
| **Help** | The language reference; the next lesson and the whole course; **About tesserae**, which a Mac has in the tesserae menu |

In the arrangement, the usual copy and paste keys copy and paste the selected cell; **Cell > Copy Cell** (Ctrl+Shift+C) and **Paste Cell** (Ctrl+Shift+V) do the same from anywhere, including while typing in the code.

### Unsaved work

tesserae keeps a copy of whatever you have not saved, a few seconds behind you, with any audio rendered since. If it crashes, is force-quit or the Mac goes down, it offers that work back the next time it starts. **Recover** opens it as it was, still unsaved, so your file is not touched until you choose Save. **Not Now** leaves it in **File > Recover Unsaved Work**, where it stays until you recover or delete it.

- If the file has been saved again since, or has gone, the work opens as a separate copy, so nothing newer is written over.
- Closing a changed project, or opening another over it, asks first. **Save** (Return) saves it and carries on, **Don't Save** (Cmd+D) lets the changes go, and **Cancel** (Escape) goes back. If saving fails, or you give no name, nothing is closed.
- Saving, or choosing **Don't Save**, removes the copy. It is not a history of versions.
- The copies are in `~/Library/Application Support/tesserae/recovery`.

### The View menu

- **Arrangement Cells Show** chooses what each cell of the arrangement shows: its board with its notes underneath, its code on a dark panel with its notes underneath (the default), its notes with a caption (the cell's first line, if it is a `//` comment), or its notes alone. The choice is remembered.
- **Board and Notes** draws every cell as the grid its playheads walk: cells that play are filled in the track's colour, arrows are drawn as arrows, empty cells as dots, and a small triangle marks where each playhead sets out. While the song plays, the cell each playhead is on lights up, in every track at once. A cell left empty on a track with a rule shows the rule.
  - **The boards can be edited where they are.** Click a tile and the keys work inside that board: the arrows move the cursor, typing starts writing the tile's instruction, Delete empties it, Return or F2 opens it, and Esc leaves the board so the arrows move between cells again (F2 goes back in). While typing, Return keeps the text, Esc leaves it, and Tab or the up and down arrows keep it and go on to the next tile. Double-click also opens a tile.
  - **A board grows from its edge.** Move the cursor one past the last column or row and type: the board gains that column or row.
  - **Dragging.** Drag a tile onto another and the two change places, which moves a note in both time and pitch at once. Drag the small triangle where a playhead sets out to move its start.
  - **A rule is edited the same way.** Where an empty cell shows its track's rule, these edits rewrite the rule in the track's code, so every empty cell on the track changes with it; the status bar says so. Each edit is one undo step.
- **Help > Language Reference** (Ctrl+/) opens the reference on the right. It starts closed; the selected track's sound and its controls stay visible either way.
- **Fit the Arrangement** sizes the top pane to its tracks again after you have dragged the divider. Until then it follows the number of tracks, up to a little over half the window.

The playhead carries a flag with its bar and beat.

### Looping

**Loop section** (Cmd-L) plays the selected section round and round, and follows the selection. To loop any other bars:

- **Drag along the bar numbers** at the foot of the section headers. The loop snaps to whole bars, and it can run from one section into the next to hear a join. In the arrangement, it stops where the form does not go on to the section beside it.
- **Drag along the strip above**, which shows the song as it is played, to loop a section's second playing, or a join between sections that are not beside each other.
- **Play > Loop Bars…** (Cmd-Option-L) takes the first and last bar as numbers, counted through the whole song.

The button then says which bars they are, and turns the loop on and off. Everything outside the loop is dimmed, and Play starts at its first bar. If the song is already playing somewhere else, it goes straight there without losing the beat. Drag either end of the line that marks the loop to move that end. Double-click the looped bars' numbers, or choose **Play > Loop the Selected Section Instead**, to go back to the section.

The bars stay chosen while you select and edit other things, and they stay with their music if the song before them gets longer or shorter. A long note that began earlier in the same section is heard in the loop from where it has got to, if its sound is one that holds. A `replay` needs its `record` to have been played, so loop bars that include both, or play from before the recording once first. The loop is not saved with the song, and does not change what is exported.

### Triggering sections over OSC

Another program can play the song's sections as it likes: a game in Unreal Engine, a Pd patch, a phone or a show controller. Turn on **Play > Listen for OSC**, then send to `127.0.0.1`, port `57130`:

| Message | |
|---|---|
| `/tesserae/section Below` | Triggers a section by its name. Capitals do not matter, and a space, `_` and `-` are alike |
| `/tesserae/section 2` | The same by number, from the left |
| `/tesserae/section Below 2` | Its second playing in the form |
| `/tesserae/section Below now once` | In its own way this time, with any of the words below |
| `/tesserae/section/Below` | The name in the address, for a button that sends only a number. 0, which is the button let go, does nothing |
| `/tesserae/play`, `/tesserae/stop` | Starts the song from where Play would, and stops it |

A triggered section starts on the next bar and loops until another is triggered. If the song is stopped, it starts at once. **Play > Section Triggers…** changes this for the whole song, and for any section that should differ:

| | Choices, and their words in a message |
|---|---|
| **It starts** | immediately (`now`), on the next beat (`beat`), on the next bar (`bar`), or when the section playing ends (`end`) |
| **It plays** | in a loop until the next trigger (`loop`); once, then on with the song (`on`); once, then back to where the song was (`back`), for an interruption; or once, then stop (`once`) |
| **If it is already playing** | it starts again (`restart`), or is left playing (`keep`), for a program that sends the same message over and over |
| **Address** | each section can have one of its own, such as `/boss/appears`, for a program whose messages you cannot change. Those that begin with `/tesserae` are taken |

These choices are saved with the song. Whether to listen, and the port, are remembered on this computer. Only programs on this computer are heard unless you choose **From any computer on the network**: then anyone on it can start and stop the song, but not change it. The window shows the last message that came, which helps when nothing happens.

- A section's header says when it is waiting to start, while it loops, and while it plays once before going back or stopping. Of several that wait, the last one triggered plays.
- **Immediately** is about a twentieth of a second after the message. Notes the old section was holding end there, and its echoes ring on.
- A section plays at the tempo it has in the song. One that the form never plays cannot be triggered.
- **Section > Trigger Section** (Cmd-Shift-T) triggers the selected section in the same way, to try it without another program. Choosing a loop by hand takes over from a triggered section.

In **Pd**, `[netsend -u -b]` connected with `connect 127.0.0.1 57130` takes its messages from `[list prepend send]`, `[list trim]` and, above them, `[oscformat /tesserae/section]`, which is given `symbol Below` or a number. In **Unreal Engine**, turn on its OSC plugin, make an OSC client for `127.0.0.1` and `57130`, and send it a message with the address `/tesserae/section` and a string or an integer added.

### The stage

**View > Stage** (Ctrl+Shift+P) opens a second window for an audience, in the way live coders show their screens. It is off until you ask for it, and it only shows: you go on writing in the main window, and nothing on the stage changes the song.

- **The code**, large, is whatever you are editing, with your cursor, until the song plays. Then it follows the song: it shows every track's code for whichever section is sounding, each under its track's name in its track's colour, changing as the sections change, with no cursor, so a finished song can simply be watched. A track with nothing written in that section is left out, and one played by its track's rule shows the rule. Where there is more code than fits, each track keeps a fair share of the lines, the part that is sounding stays in view, and a `…` marks what is not shown. With the form selected it stays on the form. Each instruction lights in its track's colour while it plays, a line whose effect is running has a bar in the effect's colour beside it, and a mistake is shown underneath as it is in the editor. A line too long for the window carries on underneath.
- **The blocks** are the bar being played: a row for each track, a tile for each quarter of a beat. A note lies flat in its track's colour until the playhead reaches it, stands up while it sounds, and then sinks slowly, so that by the end of a bar its notes stand as a skyline. A block is as tall as its note was loud when it started, and keeps that height while it sinks. The field is as large as the code leaves room for: beside a line or two it has most of the window. Each row is named at its near end, and with only the blocks on show the instruction its track is on is written beside the name.
- **The light cycles.** Each note also sends a light cycle racing out over the floor from its tile, with a wall of light in its track's colour standing behind it. They use all of the window the code does not. How one runs is what its note was:

  | The note | Its light cycle |
  |---|---|
  | louder | runs further |
  | held longer | runs for at least as long as the note is held |
  | high | turns often; a low one runs long and straight |
  | a chord | sends one out for each note, in different directions |
  | the track | its colour |

  **The walls branch.** About one tile of wall in eight puts out a branch at a right angle, a few tiles long and half as high. At its end and half way along, that puts out branches half its size, and they theirs, four times over, down to fine lines of light on the floor: a tree drawn only in right angles, the same shape at every size. A branch stops at any wall already standing and keeps off the code, so in open floor the trees spread and in a crowded one they are stubs. They are only light: a later cycle runs through them.

  They turn only at right angles, go round the notes where they can, keep off the code and never cross a wall that is still alight. One with nowhere left to go crashes, in a flash with pieces thrown up; one that has run its course ends in a small ring. While its note is still held, one that crashes sets out again. A note walled in on all sides sends its cycle out from the nearest open floor. Nothing is left to chance, so a song paints much the same picture each time it is played.

  **View > Stage Options** has the choices. **Light Cycles Only** gives them the whole window, with no code, and the notes lying in the middle. **Light Cycles in Depth** puts the trails in a space of their own, with a camera going slowly round it, drawn in the large crisp dots and few flat faces of an early 1990s games console: each track has one line, the lit top of a low wall, and every note it plays draws the next piece. At the end of a line that is sounding is a slim dart, longer for a louder note, which lights the floor round it. A longer note runs further, a louder one is brighter, and the line turns where the tune turns. A line never runs through another that is still alight; where there is no way round, it climbs over. The floor and the sky are in the section's colour: mountains stand where the floor ends, and planets and a moon go by as the camera turns. Each stroke of a kick (any track with *kick* in its name or its instrument's) spreads out over it, the camera comes nearer as the song gets louder, and a track's name is shown beside its line when it comes in. It is drawn on the graphics card, and plainly where there is none. **Laser Lines in Depth** is the same space, lines and camera drawn in light, in as many dots as the screen has: each line is a beam with a white core that cools to a thread once its note has gone, a point of light stands at the end of each line that is sounding, the floor is a grid on dark glass that gives the beams back, and the mountains and planets are drawn in lines. What a song drew stays on show when it stops. **Lines Only** leaves just the trails on black and the notes they set out from, as flat tiles that light while they sound: no code, title, section names, track names, beat counter or playhead, so nothing says what the song or the program is. **Trails That Fade** (as it comes) dims the walls away over two bars. **Trails That Stay** keeps them, so each section paints a picture of its own: the floor is cleared when the next section starts, and if a note finds nowhere left to start before then, the oldest walls go. Runs are shorter, to leave room for more of them. **No Light Cycles** turns them off. `examples/23-trails.tesserae` is a song written for them, best seen with Light Cycles Only and Trails That Stay. The idea is from Evan Raskob's *TronCyclesPainting* (pixelist.info), an experiment in space-filling and performative drawing; none of its code is used.
- **Along the bottom** are the sections of the form, with the one playing marked, and the bar, beat and tempo.
- **Where it goes.** With a second screen or a projector connected it opens there, filling it, and the typing stays where it was. With one screen it opens as a window to place yourself or to capture for a stream. In the stage window, F or a double-click fills the screen, Esc leaves full screen and then closes it, and Space plays and stops.
- **View > Stage Options** chooses code and blocks, code only, blocks only, light cycles only, lines only, light cycles in depth or laser lines in depth; what becomes of the trails; colour or white on black; the size of the code; **Follow the Song**, which can be turned off to keep the stage on the code in the editor while it plays; and full screen (Ctrl+Alt+F). The choices are remembered. The stage itself never opens unasked.
- With **reduced motion** on, the blocks keep one height and only brighten for the beat they sound in, the playhead moves once a beat, and there are no light cycles, so **Lines Only** has just its tiles.

### Accessibility

**View → Accessibility…** (Ctrl+Alt+A; Ctrl is ⌘ on a Mac throughout) opens the choices. Each takes effect as you change it and is remembered. **Restore Defaults** undoes them all.

| Choice | It does |
|---|---|
| Size of text and interface | 100% to 200%. Everything scales together: menus, boxes, the code, the arrangement, the form strip and the cell grid, including what you click on. The window never grows to fit: a long title is cut short and the row of track and section controls scrolls sideways when it runs out of room. **Larger Text** and **Smaller Text** (Ctrl+Alt+= and Ctrl+Alt+−) step through the sizes. |
| Theme | **High contrast** is white on black with brighter lines and code colours. Text and code colours are at least 7:1 against their background, the strictest WCAG ratio. |
| Track and section colours | **Colour-blind safe** swaps in colours that stay apart under the common kinds of colour blindness. |
| Strong outline | A thick outline follows the keyboard focus between panes, boxes and buttons. |
| Wide text cursor | Four times as wide, in the code. |
| Reduce motion | While playing, playheads and lit cells move once a beat instead of continuously, and the meters show the highest level of late, a few times a second, in place of a moving bar. |
| Screen reader support | Off to begin with. Lets a screen reader explore what is drawn, and sends it announcements: see below. Also **View → Screen Reader Support** (Ctrl+Alt+R). |
| Speak announcements aloud | Speaks what is selected, and mistakes and fixes, in the computer's voice. |
| Sound a cue for a mistake | The system alert sounds when working code stops working. |

Nothing rests on colour alone: a meter over its limit is past the shaded mark and says `limiting`, a mistake has a `!` badge, a lit mute or solo button is ringed, the playing section in the form strip has a `▶`, and the selected cell has a heavier outline while the arrangement has the keyboard.

**Everything by keyboard.**

| Keys | They do |
|---|---|
| F6, Shift+F6 | Move between the arrangement, the code and the cell grid. |
| Arrow keys in the arrangement | Move between cells. Up from the top row reaches the section headers, left from the first column the track headers, and the corner is setup. |
| Return, Space, M, S, F in the arrangement | Edit the code, play or stop, mute, solo, open the form. |
| Shift+F10 or the Menu key | The menu a right-click would give, in the arrangement and the cell grid. |
| Ctrl+1 to Ctrl+5 | Setup, form, this track's code, this section's code, back to the cell. |
| Ctrl+Alt+arrows | The neighbouring cell, from anywhere. |
| Ctrl+Alt+M, Ctrl+Alt+S | Mute or solo the track, from anywhere. |
| Ctrl+I | Describe the selection: its track, section, length and what its code gives, and how loud its track and the song are just now. |

**Screen readers.** Everything to do with screen readers and speech is off until you turn it on. Menus, boxes and buttons are named for a screen reader either way. With **Screen reader support** on, everything drawn is also a real element a screen reader can move through, read and press, laid exactly over what it names:

| Pane | What a screen reader finds |
|---|---|
| Arrangement | A group for the headers (setup, each section, *Add a section*), then a group per track holding its header, its **Mute** and **Solo** tick boxes and one button per cell, then *Add a track*. A cell reads as `arp, Verse: 144 notes`, `empty` or `mistake. …`, with its code as the description. |
| Cell grid | A group per row, one button per cell: `Column 1, row 0: note(root)`, with arrows read as `turn right` and so on, and playhead starts and mistakes said. |
| Form strip | The **Form** button, then one button per part in playing order: `Part 2 of 6: Verse, from bar 5, 8 bars, at 0:08, 118 beats a minute`. |

Pressing an element selects it, as a click would; the selected one's name begins `Selected.` The elements follow scrolling, zooming, the text size and every edit. They draw nothing, take no Tab stops and let the mouse through, so nothing changes for anyone not using a screen reader.

Moving the selection, moving in the cell grid, a mistake appearing and a mistake being fixed are also announced, and shown at the bottom of the window.

Two limits. This version of the toolkit cannot present a true table, so a screen reader does not say "row 2, column 3" by itself; each name carries its track and section, or its column and row, instead. And the tree has been read and pressed through macOS's accessibility interface, but not listened to in VoiceOver.

| Write | It does |
|---|---|
| `note(0, step: 1/2, hold: 1, hits: 3, amp: 0.1)` | Plays, then waits `step` beats. `hold` is how long the note sounds and starts as the step. `[0, 2, 4]` is a chord, `hits` divides the step into strokes, and other settings are the SynthDef's own controls. `note()` uses the sound's own pitch, for drums. |
| `emit(0)`, `rest(1)`, `wait(1)` | Play without moving on; wait. |
| `set(step: 1/2, amp: 0.1)` | Defaults for this playhead. The step starts at 1/4. |
| `gain(-6)`, `gain(-60, beats: 8)` | Turns the whole track down 6 dB, or fades it to −60 dB over eight beats: its notes, ratchets and tails together. 0 is unchanged and −160 is silent. A fade is a straight line in decibels, and a new `gain` takes over from wherever the last one had reached. |
| `scale(\minor, root: D3)`, `chord(0, voices: 4, inversion: 1)` | Numbers are steps of the scale: C major from `C4` until `scale` says otherwise, so `note(0)` is middle C and `note(7)` the C above. `scale(\midi)` makes them piano-key numbers. Names such as `Fs3` and `Bb3` are fixed pitches whatever the scale, and `D3 + 7` is seven semitones up. |
| `>` `<` `^` `v`, `turn(\left)`, `branch(question, \down, \right)` | Steer. |
| `L` `R` `U`, `turn(\clockwise)` | Turn from the playhead's own heading: anticlockwise, clockwise, back. `\clockwise`, `\anticlockwise`, `\back` and `\ahead` work wherever a direction does, so a path made of them plays the same whichever way it is entered. |
| `fork(\down)` | A second playhead leaves this cell that way, with this one's settings; this one carries on. A fork on a looping path makes another every lap, up to 32, so guard it: `if(beat == 0, { fork(\down) })`. |
| `if(question, { note(7) }, { note(0) })` | One instruction or the other. |
| `mask([1, 0, 1], { note(0) }, rotate: 1)`, `transpose(12, { note(0) })` | Wrap an instruction. |
| `fill: note(9)`, `flow(fill, 4)`, `jump(fill)`, `stop()` | Name a place, visit it for four beats, go there, end. |
| `cell(1, 0).set(\degree, t % 8)`, `.replace({ … })`, `.transpose(12)`, `.get(\degree)` | Rewrite the grid as it runs. `here.offset(1, 0)` and place names work too. Each pass of a section starts from the written grid. |
| `k = 3` | Sets a name for this playhead. |
| `def tune = steps([0, _, 4], step: 1/2)`, `play(tune)` | A phrase, with `.transpose`, `.mirror()`, `.rotate(beats)`, `.with([beat, pitch])` and `.without(beat)`. `phrase([0, 0], [3/2, 4], beats: 4)` places notes by beat. |
| `def root = seq(bar, 0, 5, 3)` | An expression worked out at each use. |
| `def ping(k) { note(k, step: 1) }` | Your own instruction. Each value is worked out once when it is used, so `ping(rand(8))` draws one number. |
| `head 0 1` | On its own line: a playhead at column 0, row 1. Add `<`, `^` or `v` for a direction. The first `head` line replaces the default playhead. |

From HELIX come the glyphs `/` and `\` (mirrors), `#` (skip a cell), `?` (random turn), `@` (stop) and `.` (empty), and the functions `seq` `pick` `rand` `chance` (percent) `every` `euclid` `bit` `rot` `bounce` `ramp` `clamp` `wrap` `fold`. Also: `choose(list, weights: list)`, `walk(min: 0, max: 7, step: 1)`, which starts at `min` and moves one step up or down each time, and `min` `max` `abs` `floor` `sin`.

Numbers to use: `t` (quarter-beats), `beat`, `bar`, `n` (notes this playhead has played), `x`, `y`, `sectionLength`, `sectionProgress`, `beatsPerBar`, `section`, `track`, `tempo`, and `flowStep`, `flowProgress` inside a flow. All count from the start of the section. Whole-number ratios stay exact.

Three more ways to use chance:

- **`note(0, chance: 50)`** sounds half the time; its time passes either way. It works on `emit`, `chord` and `play` too, and with `hits:` each hit is drawn on its own.
- **Phrases by chance:** `tune.keep(50)` leaves each note in half the time, `tune.shuffle()` deals the same pitches over the same rhythm, and `tune.wander(2)` moves each pitch up to two steps either way (`tune.wander(2, 25)` moves a quarter of them). They draw again each time they are used.
- **`take(visit)`** gives a section different draws each time the form plays it; without it every visit draws the same. `take(3)` is simply another take. Put it in a track's code or the setup, like `pace`: as a cell on a loop it would start the same take again every lap.

### Chance with a shape

After Xenakis: say how the numbers are spread, how many notes there are and where they tend to lie, and let chance write the notes.

| | |
|---|---|
| `gauss(4, 2)` | Mostly near 4: two draws in three fall within 2 of it. |
| `cauchy(4, 1)` | Very close to 4 most of the time, with now and then a long leap. |
| `linear(0, 8)` | From 0 to 8, most often near 0 and ever more rarely towards 8. |
| `uniform(0, 8)` | Anywhere from 0 to 8, equally. |
| `expo(1/2)` | A waiting time: usually shorter than half a beat, sometimes much longer. |
| `poisson(3)` | A count of things that happen 3 times on average: a whole number. |
| `round(x)`, `round(x, 1/4)` | The nearest whole number, or the nearest multiple of a grain. |

These give decimals, and a scale step is a whole number, so round them: `note(round(gauss(4, 2)))`. For time, keep to a grid: `step: max(1/4, round(expo(1/2), 1/4))`. Chance never makes a mistake of time either: a step, hold or rest drawn at or below zero takes the shortest there is, a 480th of a beat, so a draw that falls short is heard as a grace note rather than stopping the cell. Written so, `step: 0` is still a mistake. Chance never makes a mistake of pitch: a note whose pitch a draw puts beyond the range of pitch is left out, and its time still passes. To keep such notes sounding, hold the draw in: `note(clamp(round(cauchy(4, 1)), -7, 14))`. A pitch you write beyond the range is still a mistake and says so.

**Clouds.** `cloud( )` fills a stretch of time with notes at a density rather than one by one:

```text
cloud(density: 6, around: 4, spread: 3)
cloud(density: [0, 12], around: [0, 9], spread: [0, 3], beats: 8, grain: 1/4, low: 0, high: 14)
```

- `density:` is notes a beat on average, from 0 to 64. They arrive at random, as rain does.
- `around:` and `spread:` say where the pitches lie, in steps of the scale, so a cloud stays in the key. With no `around:` it centres on the lattice's pitch for the place it stands, or on 0.
- Any of the three can be a list giving its shape from start to end, evenly spaced: `[2, 8]` rises across the cloud, `[0, 9, 2]` swells and falls back, and longer lists draw any curve you like. So the cloud thickens, climbs or widens as it goes.
- `beats:` is how long it lasts: one bar unless told.
- `grain: 1/4` moves every note back onto a grid. Without it the notes fall freely in time.
- `low:` and `high:` are walls: a pitch beyond one is thrown back inside. They can be shapes too, so the walls move: `low: [7, 0], high: [7, 14]` opens from one note into two octaves.
- `shape:` is `\gauss` (the default), `\uniform` or `\cauchy`.
- A cloud never fails by chance: a note drawn beyond the range of pitch is left out.
- `from: [0, 2, 4]` keeps the cloud to those steps of the scale, in any octave: a cloud of chord notes. `around:` and `spread:` still say which register, and notes nearer the centre are likelier. `weights: [3, 1, 2]` makes some of them commoner than others.
- `from: from(\pad)` follows another track: the cloud keeps to whichever notes the pad is sounding at that moment, in any octave, and through a silence to the notes last heard. Change the pad's chords and the cloud goes with them. A phrase works the same way, as in `from: chords` with `def chords = steps([[0, 2, 4], [3, 5, 7]], step: 4)`, and is gone round again if the cloud outlasts it.
- `hold:` and any control of the instrument are read afresh for every note, so each can be drawn: `cloud(density: 8, amp: uniform(0.02, 0.1), pan: gauss(0, 0.4), hold: max(1/8, round(expo(1/2), 1/8)))`. A list is a shape across the cloud, as it is for density: `amp: [0, 0.1]` fades it in and `amp: [0, 0.1, 0]` fades it in and out.

The form can pass a density to a section, so one cell is thin in the verse and thick in the chorus: `Verse(mass: 2) | Chorus(mass: 9)` with `cloud(density: mass)` in the cell.

**Walks between walls.** `walk(min: 0, max: 7)` moves one step up or down each time it is read and turns back at either end. `walk(min: 0, max: 14, spread: 2, start: 7)` draws each move from a bell curve instead: mostly short moves, sometimes none, sometimes a leap, as a particle drifts. Each `walk` in the code keeps its own place.

**Chains.** `chain( )` is a Markov chain: each time it is read it gives one of its states, chosen by weights that depend on the state before. It takes the states and one row of weights for each, in the same order:

```text
// after 0, mostly 2; after 2, either way; after 4, mostly back to 0 and never 4 again
note(chain([0, 2, 4], [[1, 4, 1], [3, 1, 3], [4, 1, 0]]), step: 1/2)
```

It starts on its first state, or on `start:`. A state can be anything: a pitch, a chord in `[ ]`, a length for `step:`, or in the form a section's name:

```text
a: play(chain([\Verse, \Chorus], [[1, 4], [4, 1]])) | if(n < 8, { jump(a) }, { @ })
```

A chain can also learn its table from a tune. `chain(tune)` counts which note follows which in a phrase and goes on in the same manner for as long as it is read: only moves the tune makes, as often as it makes them. `chain(from(\lead))` learns from what another track plays. Chords and rests in the tune are passed over, and its last note leads back to its first.

```text
def tune = steps([0, 2, 4, 2, 0, 2, 4, 7], step: 1/2)
note(chain(tune), step: 1/4)
```

`learn:` chooses what a chain takes from the tune. `\pitch` is the default. `\rhythm` learns the time from each note to the next and gives lengths, for `step:`; it reads every onset, so it can learn from drums. `\both` learns each single note together with its time, and a `note( )` given one takes its length from it too:

```text
note(chain(tune, learn: \both))                              // the tune's pitches in the tune's rhythm, reordered
note(chain(tune), step: chain(tune, learn: \rhythm))         // pitch and rhythm each going its own way
note(step: chain(from(\kick), learn: \rhythm))               // a drum that follows the kick's manner, not its pattern
```

`order:` is how many notes back the chain remembers, from 1 to 4. `chain(tune, order: 2)` chooses by the last two notes, so it keeps the tune's turns of phrase and sounds closer to it; a short tune leaves a high order little to choose between, and it plays the tune again. A learnt note moved up or down, `chain(tune, learn: \both) + 7`, keeps its time.

`examples/18-hearsay.tesserae` is built on learnt chains: one tune is written, a second voice retells it with `order: 2`, and a third learns each telling from its own last one with `chain(last, or: tune, learn: \both)`, so the tune drifts as it is passed on. Its bass and hat take their rhythms from the kick.

A chain with nothing to learn from rests: `chain(last)` on a section's first playing, or `chain(from(\lead))` where the lead is silent. `or:` names a tune to learn from instead, so `note(chain(last, or: tune), step: 1/4)` begins from `tune` and afterwards learns from what it played the time before, drifting further from the tune with each playing. A rest can be written as a pitch too: `note(_)` waits its step.

Each `chain` in the code remembers its own place, so the same chain written twice is two chains; put it behind a `def` to read one chain from several cells of a board. Like a walk, it begins again when its cell does.

**Sieves.** `sieve( )` builds a scale from classes `[every, from]`: `scale(sieve([3, 0], [4, 1]), root: C3)` is every third semitone from C together with every fourth from C sharp. The scale repeats where the classes line up again, which need not be an octave: `sieve(5, [7, 2])` repeats every 35 semitones, so each register has different notes. A list can be given its own repeat too: `scale([0, 3, 7, 10], period: 14)`. These are for unfamiliar scales; for music in a key, use the named ones.

`examples/16-clouds.tesserae` uses these in a key: a rain of notes whose density the form sets for each playing, a melody that is a walk with a drawn rhythm, and a hat whose strokes are counted by `poisson`.

**Roll again.** Chance is only useful if you can try it again. With a cell selected, **R** (Cell > Roll Again, Ctrl+R) gives that one cell the next take of its chance, and **Shift+R** goes back to the take before. The cell shows which take it is on, every take can be had again, and nothing else in the song changes. When one is right, **Bake the Cell** writes it out as plain notes. A cell that leaves nothing to chance says so and stays as it is. `take( )` in the code still works and combines with it.

Chance repeats exactly, and each cell keeps its own draws when tracks or sections are added or moved. Change the project's seed for another take. The glyphs also work inside `{ }`, as in `if(n == 8, { @ })`.

### Chance without a shape

Four things after John Cage, where the clouds and chains above are after Xenakis: these do not shape chance, they give it room.

**Time brackets.** `bracket( )` lets a sound begin anywhere in one window and end anywhere in another, as in Cage's late number pieces. The windows are in beats from where the playhead stands:

```text
bracket({ note(0) }, start: [0, 4], end: [6, 10])
```

The note begins somewhere in the first four beats and ends somewhere between the sixth and the tenth; what it plays is any instruction in `{ }`, which takes the drawn length as its step and hold. The playhead moves on when the bracket closes, at beat 10 here. `step: 8` moves it on sooner, so that one bracket's sound may still be going when the next one's begins. `grain: 1/2` keeps both times to a grid, and a window written as one number leaves no freedom at that end. Brackets on several tracks, each at its own tempo, give long tones that overlap differently in every take; **R** rolls a cell for another.

**Dealing.** `choose( )` may give the same thing twice running. `deal([0, 2, 4, 7])` gives every one once, in an order left to chance, before any comes again, and never the same one twice in a row. Each `deal` in the code keeps its own pack. It deals sections in the form too: `play(deal([\Verse, \Chorus, \Bridge]))`.

**A new performance on every play.** A song is the same each time it plays, until its chance seed changes. **Play > A New Performance on Every Play** (or **New each play**, beside the seed) draws the seed afresh whenever Play is pressed, so that no two performances are the same; the seed of the one playing shows beside it. **Play > Keep This Performance** turns it off again and keeps the performance you just heard. While it is on the seed is not saved with the project, so playing does not count as a change, and `--render` writes a different performance each time.

**Proportions.** In the form, `proportion([3, 2, 4], [\A, \B, \C])` sets the whole by one series of numbers, as in Cage's early pieces: nine units, each nine bars long, three of them A, two B and four C. `bars:` gives the units another length, and one section may be given for them all. Each unit is passed its number as `unit`, from 0. The same series can phrase the bars inside each unit: `group(bar, [3, 2, 4])` is which group a count falls in (0 0 0 1 1 2 2 2 2 and round again) and `within(bar, [3, 2, 4])` how far into it (0 1 2 0 1 0 1 2 3). Both count anything, so `within(beat * 2, [3, 3, 2]) == 0` is the first of each group in a rhythm of 3 + 3 + 2.

```text
// setup
series = [3, 2, 4]
unit = 0
// form
proportion(series, [\A, \B, \C]) | @
// a cell: a low note at the start of each phrase
if(within(bar, series) == 0, { note(0, step: 4) }, { rest(4) })
```

`examples/20-brackets.tesserae` uses all four: long tones in overlapping brackets, notes dealt from small packs, a form of 2 + 1 + 2 units whose bars the bass phrases by the same series, and a new performance on every play.

### One thing makes the rest

Five things after Stockhausen, whose pieces grow from one source: a tune, a series of overtones, a rule for what comes next.

**Formula.** `formula(tune, [\\A, \\B])` in the form plays a section for each note of a tune, as long in bars as the note is in beats (`bars: 2` doubles that), and passes it the note as `centre` and its number as `unit`. The same tune can then be heard small inside the sections it shapes: `tune.stretch(1/4)` makes a phrase a quarter as long, and `tune.expand(2)` makes every interval from its first note twice as wide (`expand(-1)` turns it upside down).

```text
// setup
def tune = phrase([0, 0], [1, 2], [3/2, 4], [2, 0], beats: 4)
centre = 0
// form
formula(tune, [\\A, \\B]) | @
// a cell: this section's own note, then the whole tune again, four times as fast
note(centre, step: 1) | play(tune.stretch(1/4))
```

**Moments.** Sections chosen by `deal`, `choose` or `chain` are moments in any order. Two rules from Klavierstück XI go with them. `times(\\A)` is how often the form has played A, so `if(times(was) < 3, { jump(a) }, { @ })` ends the song when any section has come a third time. `after(\\A, loud: 0.2)` makes A hand `loud: 0.2` to whichever section is played next, so each moment says how the one after it is to be played; a value the form passes itself still wins.

**A scale of harmonics.** `scale(harmonics(8), root: C2)` is the eighth to the fifteenth partials of one low note, eight to the octave, as they sound and not as a piano tunes them. `harmonics([2, 3, 4, 5, 7, 9])` takes the partials named, as in Stimmung, and comes round at the octave above the highest. Chords, clouds and brackets all work over it.

**Sound that moves.** `sway(8)` swings smoothly between -1 and 1 and comes round every 8 beats: `pan: sway(8)` carries a part from side to side, and `sway(8, 1/4)` starts a quarter of the way round. In a cloud each note is placed at its own time. It moves any control, not only `pan`.

**A scale of tempos.** `tempoStep(7)` is the song's tempo seven steps up a scale of twelve that doubles it, as pitches rise by semitones to the octave; `tempoStep(-5)` goes down, and `tempoStep(7, 60)` counts from 60. A track's `tempo(tempoStep(7))` against another's `tempo(tempoStep(4))` are tempos in the ratio of a minor third.

`examples/21-overtones.tesserae` uses the first, third and fourth: every pitch is a partial of one low A, a tune of six notes sets the lengths of the sections and is heard inside them stretched, narrowed and upside down, and the voice and bells swing from side to side.

### Tuning, touch and uncertainty

Four things after Wendy Carlos and two after Suzanne Ciani.

**Scales with no octave.** `scale(\alpha)`, `\beta` and `\gamma` are Carlos's scales from *Beauty in the Beast*: equal steps of about 78, 64 and 35 cents, chosen so that thirds and fifths come out nearly pure and the octave does not come out at all. A step is one degree, so in alpha `note(4)` is a minor third, `note(5)` a major third and `note(9)` a fifth. `scale(equal(78))` makes any such scale from the size of its step in cents.

**Just intonation.** `scale(ratios([1, 9/8, 5/4, 4/3, 3/2, 5/3, 15/8]), root: C3)` tunes each step as a ratio of the root. It comes round at the octave above the highest ratio, or at the last one if that is an octave of the first. To keep every chord pure as the harmony moves, as Carlos did, let the form pass each section its root: `Verse(home: F2)` with `scale(ratios(…), root: home)` in the cells.

**One line, several players.** `tune.share(3, 0)` is the first of three players' part of a phrase: every third note, at its own time. Give `share(3, 0)`, `share(3, 1)` and `share(3, 2)` to three tracks and the tune passes from instrument to instrument, as the lines of *Switched-On Bach* do.

**Glide.** `note(4, glide: 1/2)` starts on the pitch of the note this playhead played before and slides to its own over half a beat, never for longer than the note lasts. `set(glide: 1/4)` makes every note glide, and `play(tune, glide: 1/4)` a whole phrase; chords slide voice by voice. It is done by moving the note's pitch in small steps, so it needs no special instrument, but a few instruments fix their pitch when a note starts and will not move. The word is the language's own: an instrument's own control called `glide` is no longer set by it. Bake leaves a cell with glides as it is.

**A note called up by a value.** `tune.at(3)` is the fourth note of a phrase, counting round, as any stage of Ciani's Buchla sequencer can be called up by a voltage. Anything can do the calling: `note(tune.at(beat))`, `tune.at(walk(…))`, `tune.at(sway(8) * 4)`.

**Drift.** `drift(8)` wanders smoothly between -1 and 1 by chance and reaches somewhere new every 8 beats, like the Buchla's Source of Uncertainty: `pan: drift(8)`, `amp: 0.3 + drift(4) / 10`. It is the same each time the song plays, and another take rolls it again. `drift(8, 1)` is a second drift, apart from the first.

`examples/22-pure.tesserae` uses most of these: a just scale whose root the form moves from C to F to G, a tune that three instruments play between them, a lead that glides from note to note, and bells whose notes and place are called up by drift.

### One pattern, changed by a rule

Tools after Steve Reich, Philip Glass and Morton Feldman, all on phrases. Most take a number, and the number that makes a process of them is `visit` (how many times the form has played this section) or `bar`.

**Building up.** `tune.build(3)` is three of a phrase's notes, each in its own place with the rest silent, as Reich fills a pattern in a note at a time. `play(tune.build(visit + 1))` adds one each time round. The notes arrive spread through the phrase; `tune.build(3, [4, 0, 2, 5, 1, 3])` gives the order yourself.

**Adding on.** `tune.first(3)` is the first three notes and only as long as they are, and `tune.last(3)` the last three: Glass's 1, 1 2, 1 2 3. `play(tune.first(bar + 1))` grows by a note every bar, and the phrase gets longer as it does.

**Phasing.** `play(tune.phase(1/2, 32))` on a looping row slides the phrase later by half a beat over 32 beats of the cell, a little more each time it comes round, and then holds there. One track plays `tune` and another `tune.phase(…)`. (A stepped phase is `tune.rotate(visit / 2)`, and a track's own `tempo(tempo * 1.01)` never stops sliding.)

**What results.** `a.with(b)` is two phrases as one, so `from(\one).with(from(\two))` is everything two tracks play. `.top()` keeps the highest of the notes that start together and `.bottom()` the lowest: `play(from(\one).with(from(\two)).top())` doubles the tune that two phased patterns make between them.

**Arpeggios.** `arp([0, 2, 4], \updown, step: 1/4, octaves: 2)` spells a chord out as a phrase, going `\up`, `\down`, `\updown`, `\downup` or `\converge`. It is a phrase like any other: `arp(…).first(visit + 2)`, `.share(2, 0)`, `.stretch(2)`.

**Curves.** `amp: curve([0, 0.3, 0])` is a shape from start to end. On a note it runs across its hits, so `note([0, 2, 4], hits: 16, step: 4, amp: curve([0, 0.3, 0]))` is a pulsing chord that swells and dies; on `play(tune, amp: curve([0.1, 0.4]))` it runs across the playing.

**Other octaves.** `tune.displace(1)` moves each note up to an octave either way by chance and keeps its name, as Feldman re-voices one handful of pitches.

**Uneven breath.** `tune.pad(1)` adds a beat of silence after a phrase. `play(tune.pad(deal([0, 1/2, 3/2])))` leaves a different gap after each repeat.

`examples/19-process.tesserae` puts one eight-note pattern through all of these: it is built up a note at a time over eight rounds, phased against itself while a third part plays what results, turned into arpeggios that grow by a note a bar, and at last slowed, scattered across the octaves and left with uneven silences.

`examples/26-coming-round.tesserae` is a whole piece made of two of them. Two marimbas play one arpeggio through a cycle of eight chords, and the second plays `fig.rotate(behind / 4).phase(1/4, 24)`: `behind` is how many sixteenths it starts a section behind the first, which the form hands to each section in turn, and the phase slides it one more over four bars. After six sections it is in step again. A third part waits out each slide with `rest(24)` and then plays `result.rotate(24)`, the second half of what the two make between them. The piece also tapes itself: bar 5 of every section is recorded, and in the next section three more parts play that tape, at half speed an octave down, at twice the speed as a loop that drifts against the players (`hits: 15` in the room of 16), and through `\smear` as a cloud. In its last two slides a choir is made the same way: one track replays the tape at six pitches at once, a playhead to each, through `\smear` and then `\vocode` by a muted voice that chants four syllables to the bar. How loud such a choir is comes from the voice and not from the tapes, so it is the voice's `amp:` that grows from bar to bar. Its breakbeats are made of the tapes too, with no drum in the piece: a kick is a sixteenth of a marimba played four times slower, a snare is a thick chord through `\drive` and `\crush`, and a fourth part replays 24 slices out of order, some of them squeezed or stretched to another length with `speed: \fit`, so that their pitch bends as the rhythm does.

### Long tones, echoes and beats

**Movement inside a note.** `amp: over([0, 0.2, 0])` moves a control while the note sounds, from the start of its hold to the end: `note(0, step: 64, hold: 64, amp: over([0, 0.2, 0.05, 0.2, 0]))` is one tone that breathes for sixty-four beats, as Éliane Radigue's do. It works on any control the instrument has (`cutoff: over([200, 4000])` is a filter sweep), and beside `glide:`, which moves the pitch, so `note(7, hold: 32, glide: 32)` is Alvin Lucier's slow sweep. Like a glide it is done by moving the sounding note in small steps; an instrument that fixes a control when the note starts will not follow, and Bake leaves such cells as they are.

**Echo.** `echo(3, 3/4, { play(tune) })` plays everything in the block again three times, three quarters of a beat apart, each 0.6 as loud as the last; `fade: 0.8` dies away more slowly. It is an echo made of notes, not of sound, so it shows in the cell, can be rolled again, and the echoes of a fast line fall between its notes as they do in Göttsching and Harmonia. Echoes stop at the end of the cell.

**Beating.** `beating(0, 2)` is a note two cycles a second above note 0, wherever note 0 sounds, so `note([0, beating(0, 2)], hold: 32)` throbs twice a second; a negative rate goes below. Two beatings at different rates over one drone make the slow patterns of Lucier and Radigue.

**Phrases joined, morphed and shifted.** `a.then(b)` is one phrase after the other. `a.morph(b, 1/2)` is half way between them, note against note in time and pitch, so `tune.morph(other, bar / 8)` turns one tune into another over eight bars. `tune.shift(2)` moves a phrase up two steps of the scale, where `transpose` counts semitones: `tune.with(tune.shift(2))` is thirds that stay in the key, and a named note first takes the nearest step.

`examples/09-echoes.tesserae` uses all of these: a drone that holds one beating tone through each section while its level moves, a sequence whose echoes fall between its own notes, and a tune that morphs into another over eight bars with a second part a third above it.

### Feel, rolls and cuts

**Swing.** `swing(60)` in a track's code or a cell moves the second of every two half-beats to 60 hundredths of the way through the pair: 50 is straight, 67 is a triplet feel, and below 50 pushes ahead. Everything between swings with it, so sixteenths keep their place. `swing(60, 1/4)` swings the quarter-beats instead.

**Late and early.** `late: 1/32` on a note or a `play` sets it behind the beat, and a negative number ahead of it; `set(late: 1/24)` in a track's code lays a whole part back, which is most of J Dilla's feel.

**Loose.** `loose(1/32)` lets chance move each note up to that far either way. It is the same every time the song plays and different on another take.

**Rolls that rush.** `note(0, hits: 8, step: 2, rush: 4)` is a roll whose last gap is a quarter of its first, so it ends four times as fast as it starts; `rush: 1/4` slows to a quarter speed, like a ball coming to rest backwards.

**Cutting up.** `tune.cut(8, [0, 0, 3, 2, 7, 7, _, 1])` slices a phrase into eight and plays the slices in that order, with `_` for a silence; the result is as long as the slices listed. `tune.cut(8)` deals them by chance, each once. `tune.stutter(8, 3, 4)` plays slice 3 four times in a row in place of the three after it. On a drum pattern read from another track, `play(from(\\drums).cut(8))`, this is break-chopping with notes.

Notes moved by any of these stay inside their cell and on a grid of 1,920 to the beat.

`examples/05-feel.tesserae` plays one bar of drums three ways: straight; then swung, with the snare a little late, the hats loose and a rushing roll every fourth bar; then cut into eight slices and replayed in another order. The form sets how far each section swings.

### Accents

**Against the track's level.** `accent:` makes a note louder or softer than the level its track already has, where `amp:` replaces that level: `note(0, hits: 4, accent: [1, 0.5])` is loud, soft, loud, soft whatever the track's `set(amp: …)` says, so a track's level can change in one place. It takes a list to go round, or a `curve` across a run of hits.

**By place in the bar.** `accent([1, 0.5, 0.7, 0.5])` says how loud each beat of the bar is. It goes by where a note falls and not by how many notes there have been, so rests and rolls do not shift it, and it starts again at every bar line, in the section's metre or the track's own (see Bars of a track's own): `accent([1, 0.6, 1, 0.6, 1, 0.6, 0.6])` stresses a bar of seven two, two and three. `accent([1, 0.6], 1/2)` counts half-beats, and `accent(1)` is even again. In a track's code it covers every cell of the track, and it multiplies with a note's own `accent:`.

On `play`, a list goes round the phrase's notes, one value a note: `play(tune, accent: [1, 0.5, 0.5])`.

`examples/06-stress.tesserae` plays the same notes all the way through and moves only the weight: each section's code holds an accent pattern, in fours, in threes and in seven, and in the last the cells carry accents that slide across the bar.

### Bars of a track's own

A track need not count the section's bars. `metre(7/8, 5/8, 3/4)` gives it bars of its own, written as time signatures and going round one bar at a time: a bar of seven eighths, then five eighths, then three quarters, and round again. `metre(3/4)` is every bar in three.

| Where it is written | What keeps those bars |
| --- | --- |
| a track's code | that track, in every section |
| a cell | that cell, from there on; in a cell of several rows, the playhead that reads it, so each row can have its own |
| a section's code | every track in that section |

From there `bar` and `beatsPerBar` count in those bars and `accent( )` starts again at each of their bar lines, so `note([0, 3, 5][bar % 3], step: 1/2)` changes note when its own bar does. Bars are counted from the start of the cell. `metre( )` with nothing in it is the section's metre again.

Nothing else moves. The section is as long as it was, the other tracks keep their bars, and the bar counter at the top counts the section's. A pattern of bars that does not fill the section exactly is cut off where the section ends, as a loop is. In the grid a cell with bars of its own shows their lines in its track's colour.

A signature is a share of a whole note and a beat is a quarter of one, so `7/8` is three and a half beats and `metre(7/4)` is seven. A whole section can be in seven eighths too: set its **Beats** to 3.5.

`examples/07-odd-bars.tesserae` keeps a kick in four while a mallet goes through bars of seven, five and six eighths and a bass turns in three. One of its cells has two rows with a metre each, and one section is in seven eighths throughout.

### Wavering pitch and bending time

**Bend.** `bend:` moves a note off its pitch, in semitones. A number is a fixed detuning (`bend: drift(8) / 5` leaves every note a little out, differently each time); `bend: over([0, -0.3, 0])` dips and returns while the note sounds; and it adds to a `glide`.

**Wow.** `bend: wow(0.2, 3)` wavers the pitch a fifth of a semitone either way every three beats. The wave runs on through the song and not from the start of each note, so a whole part drifts together like a worn tape, which is much of the sound of Boards of Canada. `wow` works on any control round a centre: `cutoff: wow(400, 2, 1200)` swings between 800 and 1600 every two beats, and `amp: wow(0.05, 1/4, 0.15)` is a tremolo.

**Time that bends.** `tune.warp([0, 0.7, 1])` plays a phrase through bent time: the numbers say how far it has got at even points along the way, so here it is 70 hundredths through by half time, and the early notes spread while the late ones crowd. It stays the same length. `tune.warp(curve([0, 1, 4]))` rushes at first and then drags. Autechre and Mark Fell work this way: the pattern keeps its tempo and its bar, and only the inside moves.

**Uneven steps.** `steps([0, 2, 4, 7], step: [3/8, 3/8, 1/4])` gives each step its own length, going round the list, for patterns that sit on no even grid.

`examples/08-tape.tesserae` puts a pad and a lead on one wavering reel, plays the same tune as written and then through time bent two ways, runs a plucked figure in steps of three, three and two, and has a section in seven.

### Sampling the song itself

The song can record its own sound while it plays and play that back, whole or in pieces. This is boustro's live sampling: the recording is of the mix, not of a microphone.

**Record.** `record(\loop, beats: 4)` keeps the next four beats of everything the song sounds, on every track, under the name `loop`. It takes no time itself, so put it before the notes to be caught, or on a track of its own. With no length it keeps one bar. Recording a name again replaces it once the new recording is complete.

**Replay.** `replay(\loop)` plays a recording back on the track whose cell says so, at that track's level. It behaves as a note does: it lasts its `step:`, and is cut off if the recording is longer.

| Cell, for a four-beat recording | What is heard |
| --- | --- |
| `replay(\loop, step: 4)` | all of it, as it was |
| `replay(\loop, step: 2, speed: 2)` | all of it in two beats, an octave up |
| `replay(\loop, step: 4, speed: -1)` | all of it backwards |
| `replay(\loop, step: 4, pitch: 7)` | all of it seven semitones up, and so faster |
| `replay(\loop, step: 3, speed: \fit)` | all of it squeezed into three beats |
| `replay(\loop, slice: 3, slices: 16)` | its fourth sixteenth |
| `replay(\loop, start: 1/4, end: 1/2)` | its second quarter |
| `replay(\loop, slice: 0, slices: 8, hits: 4, step: 1)` | its first eighth, four times in a beat |

`amp:` is against the level it was recorded at, and `pan:` goes from -1 to 1. With `hits:` or `order:`, each of them, and `pitch:`, takes a list to go round or a `curve` across the strokes.

**In another order.** `replay(\loop, slices: 8, order: [0, 1, 2, 2, 5, 4, 7, 6], step: 1/2)` plays the recording's eight slices in that order, one to a step; `_` in the order is a rest.

`examples/29-sundown.tesserae` builds all its breaks this way. It tapes 13 sixteenths of its own drums once, and from then on a track of cuts replays the slices in other orders, in threes and fives, in rolls that close in, and at other pitches, and at the end of each acid section it plays a whole taped bar back slowed down. Its ending does the same to the whole band: six bars are taped, each named after its chord, and over the drums the last eight bars are single beats of those tapes, struck 2, 3, 5, 8, 13 and 21 times, one after another.

**What to know.**
- A recording holds what sounded, replays included, so a replay recorded again and again piles up on itself.
- A replay before its recording is complete is silent. While playing, that happens if you start after the recording cell; exporting never misses one for that reason, and says if a replay found nothing.
- Recordings live in the sound server, not in the project file: the file keeps the instructions, and the sound is made again each time the song plays. Up to 64 are kept at once, each a minute at most.
- Replays of a recording are drawn in a cell as hits, and those of the project's own sounds as their waveforms, and Bake leaves cells that record or replay alone.

`examples/11-resample.tesserae` has a band play four bars while a tape track records the last two. The tape track then plays only what it caught: as it was, backwards, in another order, stuttering, at half speed, and squeezed into single beats.

`examples/28-vinegar-engine.tesserae` is a whole track made this way. Two bars of drums are recorded at the start as `\plate`, and every break after that is cut from them: 32 slices reordered, reversed, rolled and slowed, with each kind of bar written once and named. It is boustro's *Vinegar Engine*, with the same notes, chops and sections, set for tesserae's own sounds and effects.

`examples/27-undertow.tesserae` records each of eight chords under a name of its own, `\c1` to `\c8`, so a list of names is a chord progression. One line in each section says which chord every bar has, `def order = seq(bar, 0, 0, 2, 2)`, and both the notes, `def now = seq(order, [4, 7, 11, 14], …)`, and the tapes, `def tape = seq(order, \c1, …)`, are read from it, so the arpeggios can play on over slowed, reversed and blurred copies of themselves and always agree with them. The second section is a twelve-bar blues at half the pace, and its chords are the same tapes in another order. The form plays it again at the end, where `visit` is 1 and not 0, so `seq(visit, leaving, ending)` gives the saxophone another way out, and the band plays over the tape it made of itself. In the third section it stacks the tapes into a wall and records that, and the last climax is built from the recording. The finale does it at speed: `record(\noir, beats: 28)` keeps seven bars of the blues, short definitions such as `chop`, `zip` and `brake` name the ways of cutting it, and four bars of that, breaks and all, are taped as `\torn` and cut again.

### Effects

An effect is a SynthDef the sound passes through. `fx(\reverb, mix: 0.3)` asks for one; where you write it says what it works on and for how long.

**On a track.** In a track's code, `fx( )` works on the whole track for the whole song. In a cell it works on that track for as long as that cell plays, and in a section's code on every track for that section. When the code that asked for it stops playing, nothing more is fed in, the track passes clean, and what is left in the effect (a reverb's tail, a delay's echoes) rings out.

**On a bus of tracks.** `bus(\drums)` in a track's code sends the whole track into a bus of that name, along with every other track that says the same. `fx(\compress, to: \drums)` then works on them together, as one sound. Each track's own effects come first, then its fader, then the bus's effects, then the bus's own fader.

**On the whole song.** `fx(\reverb, to: \all)` works on everything, after the tracks and buses.

`to:` works from anywhere: a cell can put an effect on a bus or on the whole song for as long as it plays. So the three ways an effect can last are the whole song (in a track's code or the setup), one section (in its code), or one cell.

**Settings.** Each effect has its own controls, named as in `fx(\delay, feedback: 0.6)`; `mix:` is how much of the effect is heard, from 0 to 1.
- **Changing.** Ask for the same effect again and it takes its new settings from that beat: `fx(\lowpass, cutoff: 400) | note(0, step: 2) | fx(\lowpass, cutoff: 2000) | note(0, step: 2)`.
- **Moving.** `fx(\lowpass, cutoff: over([200, 4000]))` sweeps across the stretch the effect lasts, so a filter can open over a cell or a section.
- **In beats.** An effect with a `time` control takes `beats:` instead: `fx(\delay, beats: 3/4)` is a dotted-eighth echo at whatever the tempo is there.
- **Passed by the form.** Settings are ordinary values, so `Verse(wet: 0.6)` in the form and `fx(\reverb, mix: wet)` in the section's code give each playing its own amount.

**Turning part of a sound up or down.** `fx(\eq, mid: -6, midfreq: 400)` takes 6 dB out around 400 Hz and leaves the rest alone. There are four parts, each in decibels, from −36 to 24, and each at 0 until you ask for it:

| Part | What it moves | Where | How wide |
|---|---|---|---|
| `low` | everything below | `lowfreq` 120 | |
| `mid` | a band around | `midfreq` 500 | `midwidth` 1 |
| `upper` | a band around | `upperfreq` 3000 | `upperwidth` 1 |
| `high` | everything above | `highfreq` 8000 | |

- **Frequencies are in hertz and widths in octaves.** The two bands can go anywhere, so both can be put low, or both high.
- **At the edges of a band, and at `lowfreq` and `highfreq`,** the sound has moved by half the decibels asked for.
- **Any of them can move:** `fx(\eq, mid: 9, midwidth: 1/3, midfreq: over([300, 3000]))` sweeps a narrow peak.
- **On a track, a bus or the whole song,** like any effect: `fx(\eq, low: 2, high: 1, to: \all)`. Turning a part up makes the whole louder, so watch the meters, or turn the other parts down instead.

**One track shaping another.** `fx(\vocode, by: \talk)` in a track's code gives that track the changing tone and rhythm of the track named `talk`: chords that say what a voice says, or that sound only where a drum is struck. What you hear keeps its own notes. `fx(\transfer, by: \talk)` does the same more finely and smoothly.
- **Which to use.** `\vocode` is a bank of 24 filters and answers in about 4 milliseconds, so it keeps time with drums. `\transfer` works by Fourier transform and answers in about 20, which suits voices and slow sounds. It also costs the processor under a third as much.
- **To hear only the result,** mute the track named by `by:`. It is heard before its fader, so muting it or turning it down changes nothing about how it shapes the other. Its own effects do count.
- **What works well.** Shape something bright and steady: a sound can only be shaped where it has something to shape. The other track can be anything that plays: notes, a chopped recording, or an audio file with `replay( )`.
- **Settings of both.** `gain:` makes up the level, since a quiet track gives a quiet result.
- **Settings of `\vocode`.** `release:` is how many seconds each band takes to fall: 0.2 blurs words into one another.
  - `breath: 1` mixes in noise where the other track is mostly noise, as in an s or a t, so words are clearer. It matters most when the shaped sound is dull, with little of its own up there. It makes no sound while the shaped track is silent.
  - `shift:` moves the other's tone by semitones and leaves the notes alone: `shift: 7` is a smaller voice, `shift: -7` a larger one, and `shift: over([-12, 12])` goes from one to the other.
  - `hold: 1` keeps the tone as it is at that moment, a vowel for example, however long the chord lasts; `hold: 0` lets it move again. Ask for it while the other track is sounding: held in a gap, it keeps the silence.
- **Settings of `\transfer`.** `smooth:` is how much fine detail is evened out: higher keeps less of the other track's own notes.
- **As with any effect,** `mix:` can sweep it in, `to:` puts it on a bus or the whole song, and it can last for a cell, a section or the song. Asked for again with another `by:`, it changes over from that beat.
- **What it cannot do.** Two tracks cannot shape each other in the same section, and an instrument with no `out` can neither shape nor be shaped.

**One track making room for another.** `fx(\carve, by: \kick)` in the bass's code turns the bass down only where the kick is sounding, in pitch as well as in time, so both can be heard and the bass is not made quieter as a whole. While the kick is silent the bass is untouched, and it is never late. `depth:` is the most it can be turned down, in decibels; `thresh:` is how loud the other has to be to count, lower for a quiet one; `release:` is the seconds it takes to come back.

**One track dipping under another.** `fx(\duck, by: \kick)` in the pad's code turns the whole pad down each time the kick plays, and lets it back up after: the pumping of dance music, or just a way to keep a busy mix clear.
- **`depth:`** is how far it dips, in decibels. It is the same however hard the kick is hit, so the pumping is even.
- **`release:`** is the seconds it takes to come all the way back once the kick has died away, and **`attack:`** the seconds it takes to go down. About a beat's worth of `release` pumps; 0.1 only makes room.
- **`thresh:`** is how loud the other has to be to count. Raise it if the tail of a long kick holds the sound down; lower it if a quiet track does not set it off.
- **Several tracks at once:** send them to a bus, and write `fx(\duck, by: \kick, to: \pads)`.
- **A pulse that is not heard:** mute the track named by `by:` and it still ducks, so a silent track of short notes can pump the rest in any rhythm.
- **`\duck` or `\carve`:** `\duck` moves the whole sound, so you hear it dip. `\carve` takes out only the pitches where the two meet, and is meant not to be noticed.

**Turning one track into another.** `fx(\morph, by: \voice, amount: over([0, 1]))` goes from this track at 0 to the other at 1. On the way each part of the sound is at a level between the two, so it is heard as one sound changing and not as two crossing over. Mute the other track, or it is heard as well. Where one of them is silent the middle of a morph is nearly silent too, so it works best between two sounds that are both held.

`examples/24-speaking-chords.tesserae` has the same chords shaped by a drum, by a voice both ways, by each in turn, and by a voice that is moved and then held.

**Clouds and still moments.** These two work on a track by itself.
- `fx(\smear, time: 2)` blurs everything into a cloud that takes about `time` seconds to clear. Notes keep their pitch and lose their edges. `mix:` below 1 leaves some of the notes in front of it.
- `fx(\freeze)` holds the instant it is asked for, for as long as the code plays. Ask while something is sounding: `chord(0, step: 1/2, hold: 1) | fx(\freeze) | rest(15/2)`. It listens for about a tenth of a second first. `hold: 0` lets the track through again, and `hold: 1` after that takes a new instant.

**Playing through a recording.** `fx(\imprint, sound: \piano)` plays the track through one of the project's own sounds as if that were the room it was in: a clap rings like the piano, or speaks with a word. `sound:` names a file brought in with File > Import Audio; what `record( )` makes as the song plays cannot be used. The first 6 seconds of it count. Short, sharp sounds take on the most from it, `mix:` is how much is heard, and `gain:` makes up the level. What is heard through it is 20 milliseconds late. With another `sound:` it changes over from that beat, and the one before rings out.

`examples/25-in-between.tesserae` has a section for each of these five.

`examples/29-sundown.tesserae` is a whole piece whose ending is made this way: the pad and the tune both sing the syllables of one voice that is not heard, and duck under the kick with `\carve`. Every number in its code is from the Fibonacci series, from the tempos and the lengths of the sections to the notes of the tune, except in its two slow sections, whose chords and melody are written freely.

Effects on one thing run in the order they were first asked for, and each thing has one of each kind.

| Effect | What it does | Controls and where they start |
| --- | --- | --- |
| `\bandpass` | keeps a band | `mix` 1, `cutoff` 1000, `width` 1 |
| `\carve` | makes room for another track | `by` a track, `mix` 1, `depth` 12, `thresh` 0.02, `release` 0.15 |
| `\chorus` | thickening | `mix` 0.5, `rate` 0.3, `depth` 0.004 |
| `\compress` | evens out the level | `mix` 1, `thresh` 0.2, `ratio` 4, `attack` 0.005, `release` 0.15, `gain` 1 |
| `\crush` | fewer bits and a lower sample rate | `mix` 1, `bits` 8, `rate` 8000 |
| `\delay` | echoes | `mix` 0.4, `time` 0.375, `feedback` 0.45, `tone` 4000 |
| `\drive` | distortion | `mix` 1, `gain` 4, `tone` 6000 |
| `\duck` | dips under another track | `by` a track, `mix` 1, `depth` 12, `thresh` 0.05, `attack` 0.005, `release` 0.2 |
| `\eq` | parts of the sound up or down | `mix` 1, `low` 0, `lowfreq` 120, `mid` 0, `midfreq` 500, `midwidth` 1, `upper` 0, `upperfreq` 3000, `upperwidth` 1, `high` 0, `highfreq` 8000 |
| `\freeze` | holds one instant | `mix` 1, `hold` 1 |
| `\hall` | a large, long space | `mix` 0.3, `time` 4, `damp` 0.5, `size` 1 |
| `\highpass` | takes the bottom off | `mix` 1, `cutoff` 400, `res` 0.2 |
| `\imprint` | played through a recording | `sound` one of the project's, `mix` 0.5, `gain` 1 |
| `\lowpass` | takes the top off | `mix` 1, `cutoff` 1200, `res` 0.2 |
| `\morph` | part of the way to another track | `by` a track, `mix` 1, `amount` 0.5 |
| `\pan` | moving from side to side | `mix` 1, `rate` 0.5, `depth` 1 |
| `\phaser` | a sweeping phase | `mix` 0.6, `rate` 0.25, `depth` 0.7, `feedback` 0.3 |
| `\ping` | echoes that cross from side to side | `mix` 0.4, `time` 0.375, `feedback` 0.5, `tone` 4000 |
| `\reverb` | a room | `mix` 0.3, `room` 0.7, `damp` 0.4 |
| `\ring` | ring modulation | `mix` 1, `freq` 220 |
| `\shift` | pitch moved up or down | `mix` 1, `semitones` 12, `grain` 0.1 |
| `\smear` | blurred into a cloud | `mix` 1, `time` 1 |
| `\transfer` | shaped by another track, smoothly | `by` a track, `mix` 1, `gain` 1, `smooth` 3 |
| `\tremolo` | the level wavering | `mix` 1, `rate` 6, `depth` 0.6 |
| `\vocode` | shaped by another track, in time | `by` a track, `mix` 1, `gain` 1, `release` 0.01, `breath` 0, `shift` 0, `hold` 0 |
| `\width` | wider, or narrowed to mono at 0 | `mix` 1, `amount` 1.5 |

**In the window.** Effects are drawn as bars along time, each named with its settings and coloured by the kind of thing it does: space, time, filter, dirt, movement, level or pitch.
- **A track's effects** are a band under its cells.
- **A bus** has a row of its own under the last of its tracks, with a line down the edge of the headers marking the tracks that play into it.
- **The whole song** has a row at the bottom.

A bar that runs through several sections is drawn as one. Where its settings change there is a mark and the new values; a setting that sweeps is drawn as a shape along the bar. Click a bar and the code that asks for it is selected. The rows are read-only, and each section is drawn as it first plays, as its cells are.

Below the grid, the line under the title is the path of the selected thing's sound, in order: `hat: highpass → fader → drums bus: compress, ping → fader → song: reverb → out`. For a cell or a section it lists the effects in that section; for a track or the setup, those anywhere in the song. In the code, a ring in the margin marks each line that asks for an effect, in that effect's colour, and fills while the effect is running.

**View > Signal Flow** (Ctrl+Shift+F) draws the whole of it in the arrangement's place: every track, through its effects and its fader, into its bus or the song, then the song's effects, and out. While the song plays, the effects running now are filled and the rest are dotted outlines; at rest, with a cell or section selected, the filled ones are those in that section. A track whose sound has no `out` is joined to the song by a dashed line. Click a track, an effect, a bus or the song to select the code behind it. A dotted line that ends in an arrow runs from a track to each effect that listens to it with `by:`. The choice is remembered.

**Your own.** Any SynthDef you import (see Your own SynthDefs) that reads two channels from a control named `in` and replaces what is on `out` can be used by its name; tesserae gives both the same bus. If it has a control named `on`, tesserae sets it to 0 when its code stops playing and frees it eight seconds later; without one it is freed at once. If it has a control named `by`, it listens to another track as `\vocode` does: `by:` is needed to use it, and the control is set to the bus that track is on, to read two channels from. `effects/compile.scd` builds the ones above and shows the pattern.

**What to know.** An instrument with no `out` control plays straight to the song and passes through no track or bus effects, only those on the whole song. Four of the instruments that ship are like this: `pluck`, `pulseRisset`, `sawSynth` and `waveguideFlute`. Bake leaves a cell that asks for an effect alone, since plain notes would lose it.

`examples/10-rooms.tesserae` keeps one band playing and changes what its sound passes through: a compressor on a drum bus and a room on the whole song throughout, with the form setting how much room each section gets; a filter opening over one section; echoes and bit-crushing on the drum bus for a section each; and a driven bass and a ring-modulated lead for one cell each.

## The form

The sections across the top are a set of blocks, not a timeline. Which of them play, in what order, how long and with which tracks is decided by the **form**: code opened by clicking the form's map at the left of the strip above the arrangement. With no form, the sections play once each, left to right.

**The map.** Beside the word `form`, the form is drawn as the board it is: one small tile for each cell, sections in their own colours with their first letters, arrows as arrows, `?` for a cell that decides, `↷` for a jump, `=` for one that sets a value. While the song plays, the tile each form playhead is on lights up, so you see the playhead travel the form, round its loops and down its branches, while the strip to the right shows the same thing played out in time. With the form selected, the cell grid below shows the same board at full size for editing, with section cells in their colours. `examples/13-boards.tesserae` writes its form as a ring.

The form is a grid like any cell, read by the same playheads, with the same arrows, mirrors, `branch`, `if`, `jump`, `flow`, `fork`, `head` lines and place names. The difference is what takes time: a section's name plays that section, and the playhead waits there until it ends.

```text
Intro | again: Verse | Verse(bars: 2, only: [\kick, \hat]) | Verse(transpose: 5) | if(n < 6, { jump(again) }) | Out | @
```

| | |
|---|---|
| `Verse` | Play the section called Verse, for its own length. |
| `Verse(bars: 2)` | Play it for two bars. Its cells run for that length, so a shorter visit is its opening and a longer one carries on. |
| `Verse(only: [\kick, \hat])`, `Verse(mute: \arp)` | Choose which tracks sound, by name. |
| `Verse(transpose: 5)` | Move its pitched notes by that many semitones. |
| `Verse(energy: 0.8, key: F3)` | Pass values to this playing of the section, under any names you like. See below. |
| `@` | Stop this playhead. The song ends when every playhead has stopped. A form that never stops is played for 256 bars. |
| `fork(\down)`, `head 0 1` | More than one playhead: their sections sound together. |
| `n` | How many sections this playhead has played, for `if` and `branch`; `chance(50)` and `choose` work too and repeat with the project's chance seed. |
| `play(\Verse)`, `play(choose([\Verse, \Chorus], weights: [3, 1]))` | Play the section a value names, so it can be chosen or worked out. It takes what `Verse( )` takes: `play(\Verse, bars: 2, only: \kick)`. |
| `was` | The section this playhead played last, as a name (`\none` before its first), for weights that depend on where the song has just been. |

Weighted movement uses `choose` with weights. Inside a board, `turn(choose([\right, \down], weights: [3, 1]))` turns right three times in four, and `jump(choose([a, b], weights: [1, 3]))` goes to one of two named places.

In the form, a `chain` gives a song that wanders with tendencies: it takes the sections and, for each, a row of weights for what may follow it.

```text
// after Verse, mostly Chorus; after Chorus, mostly Verse; eight sections, then stop
a: play(chain([\Verse, \Chorus], [[1, 4], [4, 1]])) | if(n < 8, { jump(a) }, { @ })
```

The song is the same every time until the project's chance seed changes, and **Bake the Form** writes the order out as plain code. `examples/17-wander.tesserae` is a whole song made this way, with three sections. For choices that depend on more than the last section, `was` is the section played last, to use in an `if` or to pick a row of weights yourself.

In a cell, `visit` is how many times the form has played that section before, so a cell can change each time round: `note(seq(visit, 0, 3, 5))`.

### Passing values to a section

Any other name in the brackets is a value handed to that playing of the section. Every cell it plays, and the shared code before them, can read it by name, so one section can be played many ways:

```text
Loop(energy: 0.1) | Loop(energy: 0.7) | Loop(energy: 1, lift: 2) | @
```

```text
if(chance(energy * 100), { note(root + lift) }, { rest(1/4) })
```

- A value can be a number, a note name such as `F3`, a `\name`, or a list of those. It can be worked out in the form: `Loop(energy: n / 4)`.
- Give each name a starting value with `energy = 0.5` in setup, a section's code or a track's code. A passed value takes that line's place, so code after it sees the passed value (`key = C4` then `scale(\major, root: key)`). Without a starting value, a playing that is not passed the name is a mistake in the cells that read it.
- The arrangement draws each section as its first playing; the strip writes the values on each block.
- A name that already means something (`beat`, `visit`, a note name, a def, a section) cannot be passed.

The strip above the arrangement shows the song played out, in real time: each section in its own colour (the same as the square by its name), layered sections on separate rows, and slower passages wider. Underneath runs the tempo, with its value wherever it settles, and the song's length at the right. Clicking a block selects that section. The playhead jumps between section columns as the form moves, and the form's own grid lights up while it is selected. **Loop section** loops the selected section's first playing; drag along the strip to loop any bars, of any playing.

A mistake in the form outlines its button in red and the sections play in order until it is fixed. A section's name has to be one word, without spaces, to be used in the form.

## Tempo

`tempo(90)` sets a tempo in beats a minute, and `tempo(140, beats: 16)` glides to it. What it changes depends on where it is written.

| Where | What it sets |
|---|---|
| The form | The song's tempo from that point in the playhead's path: `Intro | tempo(140, beats: 16) | Verse | tempo(90) | Out`. |
| A section's code | The song's tempo from each time that section starts. |
| A track's code, or the start of a cell | That track's own tempo. The cell still fills the section's time, with more or fewer of its own beats: at `tempo(180)` against a song at 120, three of its beats pass for every two of the song's. |

- The song's tempo stays until the next change, across sections, like `gain`. The Tempo box in the toolbar is where it starts.
- A track's own tempo is read against the song's tempo as the section starts. `tempo(tempo * 3/2)` keeps a fixed ratio whatever the song is doing; `tempo(90)` is 90 whatever the song is doing. If the song glides during the section, the track glides with it.
- A track's own tempo cannot glide or change part-way through a cell, and `tempo` cannot go in setup.
- While playing, the box beside Play shows the tempo at the playhead.

### Track fades

A track's `gain` stays until the next one, across sections. The level at any bar follows from the cells before it, so starting playback in the middle of the song or looping a section gives the level that playing from the top would. A white line across a cell shows the track's level there, with 0 dB at the top edge and −60 dB at the bottom.

`gain` is separate from the track's Level slider, mute and solo, which apply on top of it. It only reaches instruments with an `out` control, which is all but four of the bundled ones.

In a section's code, `gain` fades every track in that section:

```text
gain(-18) | gain(0, beats: 12)
```

### Not carried over

boustro's control ramps on a single control and modulation, effects, sampling, capture, shared harmony, Roman-numeral chords and voice leading, and changing instrument with `use`; HELIX's stack, colours, and forking walkers.

### Track rules

A track's code can end in a **rule**: an ordinary grid of notes, turns and playheads. Every cell left empty on that track plays it, in every section, for that section's length.

```text
set(step: 1/4, amp: 0.1)                  // prepares, for every cell on the track
> | note(root)     | note(root + 2) | v   // the rule starts at the first line that plays or steers
^ | note(root + 7) | note(root + 4) | <
```

- A cell with anything written in it replaces the rule there; it still gets what the lines above the rule prepared. A comment alone is enough, and leaves the cell silent.
- The rule reads `visit`, `bar`, the section's code and any values the form passed, so one rule can behave differently in each section and each playing.
- Empty cells that play the rule are drawn fainter and marked `↳ rule`. A mistake in a rule is the track's: its header is outlined in red.
- With rules and passed values together, a piece can be a handful of track rules and a form, with cells written only for the exceptions: see `examples/15-rules.tesserae`.

### Reading other cells

A cell or a rule can use what has already been worked out elsewhere, as a phrase.

| | |
|---|---|
| `from(\bass)` | What the track called bass plays in this section, this time round. |
| `last` | What this cell played the time before the form came here. Empty the first time, so start it off with `visit`. |

```text
play(from(\bass).transpose(12))                                    // double the bass an octave up
play(from(\kick).transpose(7))                                    // the kick's rhythm, as a line
def seed = steps([0, 2, 4, 7], step: 1/2)
if(visit == 0, { play(seed) }, { play(last.rotate(1/2).transpose(2)) })   // each time round grows from the last
```

- The phrase is as long as the cell it came from and holds its notes at the pitches they sounded, so `.transpose`, `.mirror()`, `.rotate` and `play(..., beats: 2)` all work on it. A sound without pitch (a kick) reads as the root of the scale, which makes its rhythm usable as a line.
- Only the notes cross over: their beats, lengths and pitches. The other instrument's controls stay behind.
- A track that is muted, or left out by the form's `only:`, can still be read. That makes a silent guide track possible.
- Nothing is listened to while playing. The whole song is worked out first, so this is repeatable and renders the same as it plays.
- Two tracks that read each other in the same section are a mistake in both (`arp and bass read each other, so neither can go first`; a longer circle names every track in it); to feed back, read `last`. A cell that reads a broken cell uses that cell's last working version if there is one.
- A cell made from others shows `⇠ bass` or `⇠ last` in its corner. Editing the cell it reads changes it straight away.
- When a section is looped on its own or drawn in the arrangement, it is its first playing, so `last` is empty there.

### Voices

A line in a track's code can play the whole track again, with other values:

```text
lift = 0
soft = 1
voice(\high, lift: 4, soft: 0.5)
voice(\low, lift: -7)
set(amp: 0.1 * soft)
note(root + lift, step: 1/2)
```

- A voice is the same code, cells and sound as its track, with those values passed in just as the form passes them. Where both pass the same name, the voice's value wins, and it can build on the form's: `voice(\high, lift: lift + 2)`. The values take hold from the `voice` line on, so put it above the lines that use them. Chance falls the same way in a voice as in its track, so the voices stay together unless a value sets them apart.
- Voices sound on their track's channel, so its level, mute, solo and fades cover them.
- Each voice has a row of its own under its track, marked `↳ high`, showing its notes in each section and outlining any mistake only it makes. The row is read-only: a voice has no code of its own, so clicking it selects the track's code or cell, and the arrow keys step over it. The rows appear and go as `voice` lines are edited.
- The `▾` at the top right of the track's header (or `V`, or Track > Fold or Unfold Its Voices, Ctrl+Alt+V) folds the voices away: their notes are then drawn inside the track's cells and the header lists them after the instrument. Folding is a view choice and is not saved.
- A voice has a name of its own: `from(\high)` reads it, and the form's `only: \high` and `mute: \high` pick it out. Naming the track in `only:` or `mute:` covers its voices too.
- `voice` belongs in a track's code, above any rule. A track can have eight.

### The form reads what was played

In the form, `count(\hat)` is how many notes the hat played in the section this playhead has just played, and `count()` is how many notes sounded in it altogether. Before anything has played, both are 0.

```text
e = 0.1 | more: Loop(energy: e) | e = e + 0.2 | if(count(\hat) < 45, { jump(more) }) | Break | @
```

Here the loop is played with more and more energy until the hat is busy enough, however many times that takes. Change the hat's rule and the form changes length.

- In a cell or a rule, `count(\hat)` is how many notes the hat plays in this section: `if(count(\kick) == 0, { ... })`.
- The count is of the notes as written, before the track's mute and solo buttons.

### Bake

Generated music is a dead end the moment you want to change one bar by hand. Bake writes it out as plain code.

| | |
|---|---|
| Cell > Roll Again (Ctrl+R, or R in the arrangement) | The selected cell plays the next take of its chance; Roll Back (Ctrl+Shift+R, or Shift+R) returns to the one before. One undo step each. |
| Cell > Bake the Cell (Ctrl+B) | The selected cell becomes the notes it plays, as one `play(phrase( ... ))` with each note's beat, pitch and settings. Works on any cell: one that plays its track's rule, one that reads other cells, or one whose chance you want to keep as it fell. Also in a cell's right-click menu. |
| Track > Bake the Track's Generated Cells (Ctrl+Shift+B) | Every cell on the selected track that plays the rule, reads other cells or crosses onto other tracks' boards. Cells written by hand are left alone. |
| Section > Bake the Form (Ctrl+Alt+B) | The form becomes the sections it played, in a row, with the values each was passed: loops, chance and `count` are played out. |

- Baking is checked: the plain version has to play exactly what was playing, or nothing is changed and the status bar says why. One undo brings the code back.
- A cell is baked as the section's first playing, which is what the arrangement draws. If it played differently on later visits or with other passed values, it no longer does.
- A baked cell no longer follows the cells it read or the rule it played. Its track's voices still play it, with these same notes.
- Not baked: fades that start part-way through a cell (those at its start are kept), pitches between semitones, and a form where sections sound together.

### Export

**File > Export…** (Ctrl+E) opens a window of choices, and then asks where to put the result. It writes in the background. Go on working or playing meanwhile: what is written is the project as it was when you asked. The bottom of the window shows how far it has got, with a **Stop** button. Nothing appears until it is complete, and a set of files appears all together, so stopping leaves no new files and any earlier ones as they were.

| Choice | What it can be |
|---|---|
| **What** | The whole song, one section, a range of bars, or each section as a file of its own. |
| **As** | One mix, a file for each track, or a file for each bus. |
| **Format** | WAV or AIFF; 16-bit, 24-bit or 32-bit float; 44.1, 48 or 96 kHz. Or a video of the stage, as an MP4, or the notes alone, as MIDI. |
| **Picture** | For a video: what the stage shows, how large it is, and 30 or 60 pictures a second. |
| **Level** | As heard, through the limiter; before the limiter; the loudest peak at −1 dB; or a loudness of −14 LUFS, which is what streaming services play at. |
| **Ending** | Until it has rung out; so many seconds after the last bar; cut at the last bar; or made to loop. |
| **Performances** | More than one, and each is a file in which chance falls another way. |

The window says how many files there will be, how long and about how large, warns if the disk has too little room to work in, and names anything that will be missing: tracks left out, and cells that are silent for a mistake in their code. Afterwards the bottom of the window gives the file's peak and its loudness in LUFS, and says so if anything was cut off for being over full scale.

- **Presets.** **Master** is the song as heard, in 24 bits, until it has rung out. **Stems for a DAW** is a file for each track in 32-bit float. **Loop** is one section made to go round. **To share** is 16-bit at 44.1 kHz and −14 LUFS. **Video** is the whole song on the stage, 1920 × 1080 at 60 pictures a second. **MIDI** is the notes of the whole song. **Keep…** keeps your own choices under a name, and the window opens with whatever you chose last.
- **A section, or a range of bars,** is the song at that point. Effects are as they are there, and recordings made earlier in the song are there to replay, but the echoes of what came before are not. A section is as the form first plays it. Bars are counted as the counter at the top counts them.
- **A file for each track** is what you hear with that track soloed: its effects, `gain( )`, its fader, its bus and the effects on the whole song. **A file for each bus** is the tracks on that bus together, and one more file for the tracks on none. Either way the files all start together and are the same length, so put them at the start of another program's timeline and they line up. Tracks that are muted, or that never play, are left out.
- **Tracks and buses are never limited,** since they are to add up to the song. Their level is either as they are, or all turned by the same amount so that the loudest peak is at −1 dB. Where there is a set for each section or performance, each set has an amount of its own. In 32-bit float nothing clips; in 16 or 24 bits, anything over full scale is cut off, and you are told.
- **Until it has rung out** goes on after the last bar for as long as anything can be heard, up to twenty seconds, and stops there. Something that never dies away is faded over the last two seconds.
- **More than one performance** is drawn afresh for each, the form too if there is chance in it. A section or a range of bars is taken from where that performance plays it, and performances that never do are passed over. A track that has code but happens to be silent still gets its file.
- **To loop,** what rings on after the last bar is laid over the start, and the file is exactly as long as the bars. Played round and round, it has no gap and no cut-off echo.
- **−14 LUFS** is measured as ITU-R BS.1770 says. A song is not turned up so far that its peaks pass −1 dB; if that stops it short, you are told how loud it came out.

- **A video** is what [the stage](#the-stage) shows while the song plays, with the same sound as a sound file would have. **Picture** chooses between Code and Blocks, Code Only, Blocks Only, Light Cycles Only, Lines Only, Light Cycles in Depth and Laser Lines in Depth, whatever the stage itself is showing; its colours, trails and size of text are as **View > Stage Options** has them. The stage does not have to be open.
  - Each picture is drawn for its own moment, so none is dropped however busy the Mac is, and the blocks are as high as their tracks are loud. It always follows the song and always moves, whatever Follow the Song and the reduced motion setting say.
  - A section or a range of bars begins with a clean floor. While the sound rings on after the last bar, the picture goes dark.
  - It can be 1920 × 1080, 3840 × 2160, square or upright. Code is cramped in the last two, which suit Lines Only.
  - At 1920 × 1080 and 60 pictures a second it takes about as long to write as it does to play, and about 70 MB a minute. 30 pictures a second takes about half of each; 3840 × 2160 takes longer and about four times the room.
  - The Mac's own encoder writes it. Elsewhere, `ffmpeg` has to be installed.
- **MIDI** is the notes and no sound, for another DAW or a notation program: one file, with a track for each of the song's. See [MIDI files](#midi-files).

Together the track files add up to the song before its limiter. The exception is a compressor, drive or anything else on a bus or the whole song that answers to how loud it is: it treats one track differently from all of them together. An instrument with chance built into its sound also varies a little from one export to the next. For the cleanest files, take such effects off before exporting.

### MIDI files

**Out.** Choose **MIDI** as the Format in **File > Export…**. The file has the notes as they are played, with the form, chance, voices and transpositions worked out. It also has the tempo and its glides, the metres, and each section's name as a marker.

- Each track's loudest note has a velocity of 100, and the rest are in proportion.
- A track that is a drum by its instrument or its name goes on the drum channel, as the General MIDI drum it is most like.
- MIDI holds twelve pitches to the octave, so a note between two semitones goes to the nearer. Glides, and controls that move while a note sounds, are left out. The bottom of the window says how many notes that was.
- Effects, recordings, `gain( )` and faders are not notes and are not in it. Muted tracks are left out.

**In.** Choose **File > Import MIDI…** (Ctrl+Shift+J), or drop a `.mid` file on the window. A window shows its tracks, to tick the ones you want, and asks where they are to go:

| Into | What happens |
|---|---|
| **A new song** | It opens as a song of its own, with the file's tempo and metres. Sections come from the file's markers, its changes of metre and tempo, and otherwise every eight bars. Bars that come again are written once, and the form plays them again. |
| **New tracks in this song** | From the section you choose, with sections added at the end if there are too few. This song's tempo and metres are kept. |
| **The selected cell** | One track's notes, as far as they fit in the section. |

The notes are ordinary code, one `play(phrase( ... ))` to a cell, as [Bake](#bake) writes them. Importing into this song is one undo step.

- **Timing** is as it is in the file, or moved to the nearest sixteenth, eighth or thirty-second note, or to sixteenths and triplets. Something played by hand has long fractions for beats until it is moved.
- **Instruments** are guessed from the file's General MIDI sounds, at levels that balance. Change any with the button above the code. A drum kit becomes a track for each kind of drum.
- A gradual change of tempo comes in as a glide where it is close to one. Otherwise a section whose tempo moves is given its average, so it lasts as long as it does in the file, and you are told.
- The sustain pedal is turned into longer notes. Pitch bends, other controllers and notes below C0 are left out.

### Render to audio

**Cell > Render to Audio** (Ctrl+Shift+A, or right-click a cell) has a cell play as a sound file in place of its code. The code is kept underneath, and **Back to Code** returns to it. It frees the processor from a heavy sound, and keeps a take of chance exactly as it was heard.

- **What is captured is the instrument alone.** The track's effects, level, mute, solo and bus come after it and stay live, and so do any `fx( )`, `gain( )` and `record( )` the cell's code asks for. Voices are included, and a note that rings past the end of the section goes on ringing.
- **A cell that plays differently each time the form comes round** has a file for each way it plays, and each playing uses its own.
- **The cell shows its sound's outline** in place of its notes, and is marked `audio`. When its notes, the tempo or the instrument change, it is marked `audio, out of date` and goes on playing the same audio until you choose **Render Again**. Changing something that makes no difference to its notes leaves it as it is.
- **Rendering goes on in the background**, while the song plays too: the audio takes over as soon as it is ready. Rendering and going back are each one undo step. Clearing a cell, or pasting over it, removes its audio.
- **Many at once.** **Track > Render the Track to Audio** and **Section > Render the Section to Audio** do every cell there, and **Cell > Render Everything Out of Date** (Ctrl+Alt+E) brings the whole song up to date. Cells whose audio is already right are left alone, and any that cannot be rendered stay as code and are named. The audio is put in place when all of it is ready, as one undo step; **Track Back to Code** and **Section Back to Code** go back, or call it off while it is under way.
- **With the effects included.** **Cell > Render with Its Track's Effects** puts the track's own `fx( )` in the audio too, whether the setup, section, track or cell asks for them. The cell then plays past those effects, so nothing is treated twice, and is marked `audio + fx`. Effects on a bus or the whole song are never included. A cell whose track is shaped by another with `by:` cannot be rendered this way, since its sound is not its own; render it without its effects. Render Again keeps to whichever way the cell was rendered; to change back, go Back to Code and render it. The track's effects go on running for its other cells.
- **Long audio is read from disk** as it plays, so a song with a great deal of it does not fill the memory. Anything over ten seconds is.
- **The files are kept beside the project**, in a folder named after it: `song.audio` for `song.tesserae`. Move the two together. If a file is missing the cell plays from its code, and is marked `audio missing`.

It cannot be done for a cell that replays a recording the song makes with `record( )`, since its sound depends on the rest of the song, or for notes on an instrument with no `out` control. A playing the form had not got when the cell was rendered is played from code. The audio is not stretched to follow the tempo. What rings on after a cell's last note is kept for up to twelve seconds; an echo or a drone still sounding then is faded out.

### Named audio

**Cell > Name This Audio…** (or **Name…** above the code) keeps a copy of a cell's audio under a name, and `replay( )` then plays it in any cell, on any track, just as it plays a recording:

```text
replay(\drums, step: 16)
replay(\drums, slices: 8, order: [0, 1, 2, 2, 5, 4, 7, 6], step: 1/2)
replay(\drums, slice: 3, slices: 16, speed: -1, step: 1)
```

- **It is cut to the length of its section**, or filled out with silence, so its slices fall on the beat. What rang on after the section is not in it. Where a cell plays in several ways over the song, it is the first of them.
- **It is ready from the start.** Unlike a recording, it does not have to have been played first.
- **It is a copy.** Rendering the cell again, or going back to its code, does not change it. Give the same name again to replace it.
- **A cell that replays named audio can itself be rendered**, and named, so sounds can be built up in layers.
- A name cannot be one the song records with `record( )`, and `record( )` will not take the name of a sound that is kept. **File > This Project's Sounds** lists them, and removes any not in use.

### Your own sounds

Drop sound files on the window, or choose **File > Import Audio…** (Ctrl+Shift+U), and each is kept in the project as a named sound that `replay( )` plays, slices and bends in any cell:

```text
replay(\rain, step: 16)
replay(\break, slices: 8, order: [0, 1, 2, 2, 5, 4, 7, 6], step: 1/2)
replay(\bell, hits: 4, pitch: [0, 3, 7, 12], step: 2)
```

- **Dropped on an empty cell**, a sound is given the code to play it there. If the two are not the same length, tesserae asks which gives way, with a picture of each to scale:
  - **Fit the cell to the file** gives the section as many bars as it takes to hold all of it, for every track, since they share it. If the file is not a whole number of bars, the rest of the last one is silent.
  - **Let the file run on past the cell** plays all of it from there, over the sections that follow, and leaves every other track just as it was. If the song is too short for it, an empty section is added at the end; a form says for itself how long the song is, so then nothing is added, and you are told how much would be heard. If the cell plays again, the sound starts again with it. It is offered for a file longer than the cell.
  - **Fit the file to the cell** speeds it up or slows it down to fill the cell, and its pitch goes with it; how far is said before you choose.
  - **Cut the file off** plays what there is room for at its own speed. For a file shorter than the cell this is **Leave both as they are**: it plays once, or round and round if a whole number of it fills the cell.

  Return fits the cell to a long file if no other track has anything in the section, and otherwise lets the file run on.

  The code says `step: sectionLength`, so a sound that was fitted or cut off stays so if you change the section's length later. **Cancel** brings nothing in, and Undo takes back the sound, the code and the bars together.
- **Dropped anywhere else**, on a cell with something in it, or several at once, it is only brought in.
- **Its name comes from its file's**: `01 Kick (hard).wav` is `\kickHard`. If the name is taken, a number is added.
- **Most kinds can be read**: WAV, AIFF, FLAC, MP3, AAC and M4A, Ogg, Opus, CAF, at any rate, one channel or two. The Mac's own converter does it; elsewhere, `ffmpeg` has to be installed. A folder brings in every sound inside it, up to 200, and one sound can be ten minutes long.
- **It is a copy**, put in the `.audio` folder beside the project when that is saved, at 48 kHz: about 23 MB a minute. The file it came from is not needed again, and not touched.
- **A long one keeps to the song.** Start playing in the middle of it, or in a later section that it runs on into, and it is joined where it would be. Take its code away and it fades out; write it while the song plays and it comes in. When its cell plays again, or another on its track starts the same sound, the new one takes the place of what is left of the old, so it never piles up. When the song ends, it ends too; only a sound of four seconds or less is left to ring out, as a last cymbal should be.
- **It is drawn as it is heard.** Its waveform fills the cell for as long as it sounds: slices in the order they play, backwards ones turned round, louder and quieter ones taller and shorter. Where it runs on into later sections it is drawn on through them, fainter, with its name and where it began.
- **It is played exactly**, from its first sample to its last, so a loop cut to length goes round without a click or a gap. A part of one, such as a slice, has 2 ms fades at its ends.
- **File > This Project's Sounds** lists them. From there one can be played in the selected cell, which asks the same question, replaced with another file while the code that uses it stays as it is, and, while nothing uses it, renamed or removed.
- `pitch:` is in semitones, and like a tape it goes faster as it goes up. `speed: \fit` fills the step instead, which holds a loop to a tempo that is not its own, and shifts its pitch.

### Shared code

The top-left corner, each section header and each track header hold code too. It runs before every cell it covers, in that order: setup, section, track. It can hold `def` lines, `scale`, `set`, `gain`, `tempo`, `name = value` and, in a track, `voice`, and nothing that plays or steers, except that a track's code can end in a rule (above). A `def` in a cell replaces a shared one with the same name. A `set` in setup or section code skips any control the track's sound lacks, so one line can cover many instruments; in track code that is an error.

## Instruments

`instruments/` holds 115 compiled SynthDefs copied from boustro: its tone, the acid bank, the SH-101 voices and SCLOrkSynths (GPL v3; licences are beside the files).

### Your own SynthDefs

Drop a file on the window, or choose **File > Import SynthDefs…** (Ctrl+Shift+I); it is also at the foot of every list of instruments, where what you import is used straight away. Dropped on a track, it becomes that track's sound.

- **Compiled SynthDefs**, `.scsyndef` (version 2, as SuperCollider writes them).
- **SuperCollider code**, `.scd`. Every `SynthDef( )` in the file is compiled by the `sclang` that comes with SuperCollider; the rest of the file is not run. A SynthDef that uses variables from elsewhere in the file will not compile on its own. It is still code that runs on your computer, so import only what you trust.
- **A folder** of either. If it holds compiled ones, those are used and the code is left.
- **Another project**, from the dialog: its own SynthDefs are copied in.

They are kept **inside the project file**, so a song can be moved or sent to someone and still plays. Importing one again replaces it, in the sound as well, so you can go back and forth with SuperCollider. A project's own SynthDef takes the place of one of the same name that tesserae has, in that project only. **File > This Project's SynthDefs** lists them and removes any not in use. Importing and removing can be undone.

A SynthDef with controls named both `in` and `out` is an effect, for `fx(\name)`; any other is an instrument. tesserae uses only the plug-ins that come with SuperCollider, and says so if a SynthDef needs more.

### How a SynthDef is played

tesserae reads the controls from the file. A `freq` control makes the instrument pitched, a `gate` control is closed when the note's hold ends, and an `out` control lets the track's level, mute and solo apply. A SynthDef without `gate` must free itself.

## Layout

| | |
|---|---|
| `tesserae/model.py` | Project, tracks, sections, cells, JSON files |
| `tesserae/soundfiles.py` | Bringing sound files in from outside |
| `tesserae/lang.py` | The cell language, tested by `python3 -m unittest discover tests` |
| `tesserae/score.py` | Cells to timed notes, cached per edit |
| `tesserae/finding.py` | Finding and replacing through all of a song's code; `tests/test_finding.py` drives it and the bar |
| `tesserae/completing.py` | What could be typed next, from the code before the cursor; `tests/test_completing.py` drives it and the list |
| `tesserae/midi.py` | MIDI files, out and in; `tests/test_midi.py` writes songs, reads them back and compares the notes |
| `tesserae/exporting.py` | Exports in the background, as the Export window's choices say: which part, in how many files, their format, level and ending; `tests/test_export.py` measures them against each other |
| `tesserae/film.py` | Videos of the stage, drawn by a second copy of tesserae with no window; `tests/test_film.py` checks that sound and picture keep together |
| `tesserae/audio.py` | OSC, the scsynth process, live playback, WAV render; `tests/test_audio.py` renders and measures levels |
| `tesserae/triggers.py` | Sections triggered over OSC: what listens, and what the messages mean; `tests/test_triggers.py` plays them against a clock of its own, and through scsynth |
| `tesserae/recovery.py` | The copy kept of unsaved work; `tests/test_recovery.py` kills the app and gets it back |
| `tesserae/stage.py` | The stage: the window for an audience; `tests/test_stage.py` drives it offscreen |
| `tesserae/depth.py` | The stage in depth: each track's line worked out from its notes, and drawn on the graphics card; `tests/test_depth.py` |
| `tesserae/laser.py` | The same drawn with lasers, at the screen's full resolution; `tests/test_depth.py` |
| `tesserae/mac.py`, `tesserae/icon.png` | Its name and icon in the Dock when run from the source, by way of a small app kept in `~/Library/Caches/tesserae`; `build_mac.sh` gives the built app the same icon |
| `tesserae/ui.py` | The window; `tests/test_ui.py` drives it offscreen and `tests/test_access.py` checks the accessibility choices and what a screen reader finds |
| `tests/test_space.py` | Pace, lattice, edges, crossing, the board view, the form map and the top bar |

## Building the Mac app

`./build_mac.sh 0.1.0` makes `dist/tesserae.app` and a zip of it for a release, for the processor of the Mac it runs on. It needs PyInstaller (`python3 -m pip install pyinstaller`). The app holds Python, Qt, the instruments and the examples; it does not hold SuperCollider, which is still needed for sound. It is signed ad hoc and not notarised, so on another Mac its first launch needs right-click → Open.

## Credits

The lines visualisation is loosely based on Evan Raskob's [TronCyclesPainting](https://pixelist.info/).

For Matt, Aglaia, and Richard.
