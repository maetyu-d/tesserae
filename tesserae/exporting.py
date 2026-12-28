"""Writing a project out as sound files, away from the window: the whole song, one section of it, or each track by itself.

An export is of the project as it was when it was asked for. It works from a copy, so editing can go on meanwhile."""

import concurrent.futures
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import audio
from .model import Project
from .score import Score

AT_ONCE = 3             # tracks rendered at the same time


class Kept:
    """Where the project's sound files were when the export was asked for."""

    def __init__(self, project, files):
        self.files = files
        self.found = {name: files.find(name) for name in project.audio_files()} if files else {}

    def find(self, name):
        path = self.found.get(name)
        if path and not Path(path).is_file():       # saving moves those the project has stopped using
            path = self.files.find(name)
        return path


@dataclass
class Done:
    files: list = field(default_factory=list)       # what was written
    seconds: float = 0.0
    left_out: list = field(default_factory=list)    # [(a track's name, why it has no file)]
    missed: list = field(default_factory=list)      # recordings replayed before they were complete
    mistakes: list = field(default_factory=list)    # the cells that are silent for having one


def file_name(text):
    """A track's or a section's name as part of a file's."""
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", text)).strip(" .")[:80] or "untitled"


def tracks_of(project, score, library):
    """The tracks that get a file, and those that do not: ([(track, its file's name without its folder)], [(name, why)])."""
    given, left = [], []
    heard = {t.id for _, t, e, _ in score.placed(0, score.length) if not (e.sample and e.sample[0] == "record")}
    heard |= {t.id for _, t, *_ in score.takes_between(0, score.length)}
    for i, t in enumerate(project.tracks):
        if not project.audible(t):
            left.append((t.name, "muted" if t.mute else "another track is soloed"))
        elif t.id not in heard:
            left.append((t.name, "nothing plays on it"))
        elif t.instrument not in library:
            left.append((t.name, f"{t.instrument} is not installed"))
        else:
            given.append((t, f"{i + 1:02d} {file_name(t.name)}.wav"))
    return given, left


class Export:
    def __init__(self, project, files, library, effects=None):
        copy = Project.from_json(project.to_json())
        copy.seed = project.seed            # the performance that is showing, which a file does not keep
        self.project, self.library = copy, dict(library)
        self.score = Score(copy, self.library, None if effects is None else dict(effects))
        self.score.files = Kept(copy, files)

    def mistakes(self):
        return [f"{t.name}, {s.name}" for t in self.project.tracks for s in self.project.sections if self.score.result(t, s).error]

    def write_song(self, path, section=None, progress=None, stop=None):
        """Write the song, or the section with this id as it first plays, to a WAV file."""
        span = None
        if section is not None:
            found = next(s for s in self.project.sections if s.id == section)
            part = self.score.first(found)
            if part is None:
                raise audio.AudioError(f"the form never plays {found.name}")
            span = part.start, part.end
        with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp:
            tape = Path(tmp) / "mix.wav" if span and self.recalls(*span) else None
            half = lambda first: progress and (lambda part: progress((part + (not first)) / 2 if tape else part))
            if tape:            # it replays what was recorded before it, so the song is played up to there first
                audio.mixdown(self.project, self.score, self.library, tape, span=(0.0, span[1]), progress=half(True), stop=stop)
            job = audio.prepare(self.project, self.score, self.library, span=span, tape=tape)
            self.check(stop)
            audio.write(job, path, progress=half(False), stop=stop)
        return Done([Path(path)], job.seconds, [], list(job.missed), self.mistakes())

    def recalls(self, start, end):
        """Whether a stretch of the song replays something that was recorded before it."""
        played = {e.sample[1] for beat, _, e, _ in self.score.replays() if beat < end and beat + e.hold > start} - set(self.score.sounds())
        return bool(played) and any(e.sample and e.sample[0] == "record" and e.sample[1] in played
                                    for _, _, e, _ in self.score.placed(0, start))

    def write_tracks(self, folder, prefix="", progress=None, stop=None):
        """Write each track to a WAV file of its own, as it is heard with the others silent: through its effects, its fader,
        its bus and the effects on the whole song, but not the limiter. All begin where the song does and are as long as
        each other, so they line up. They are files of floats, which cannot clip. All appear together at the end, or none."""
        folder, (tracks, left) = Path(folder), tracks_of(self.project, self.score, self.library)
        if not tracks:
            raise audio.AudioError("there is no track to write: " + "; ".join(f"{name} ({why})" for name, why in left[:4]))
        done, score = Done(left_out=left, mistakes=self.mistakes()), self.score
        events = [e.sample for _, _, e, _ in score.placed(0, score.length) if e.sample]
        own = score.sounds()
        taped = any(s[0] == "record" for s in events) and any(s[0] == "replay" and s[1] not in own for s in events)
        steps = [0.0] * (len(tracks) + taped)

        def told(i):
            def tell(part):
                steps[i] = part
                if progress:
                    progress(sum(steps) / len(steps))
            return tell
        with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp, \
                tempfile.TemporaryDirectory(prefix=".tesserae-", dir=folder) as ready, \
                concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
            tape = None
            if taped:           # a recording is of every track, so it cannot be made again from one: it is read from the mix
                tape = Path(tmp) / "mix.wav"
                audio.mixdown(self.project, score, self.library, tape, progress=told(len(tracks)), stop=stop)
            under_way, missed = [], set()
            try:
                for i, (track, name) in enumerate(tracks):
                    self.check(stop)
                    job = audio.prepare(self.project, score, self.library, only=track, limited=False, tape=tape)
                    missed.update(job.missed)
                    done.seconds = job.seconds
                    path = Path(ready) / (prefix + name)
                    done.files.append(folder / path.name)
                    under_way.append(pool.submit(audio.write, job, path, kind="float", progress=told(i), stop=stop))
                for each in under_way:
                    each.result()
                self.check(stop)
                for path in done.files:
                    (Path(ready) / path.name).replace(path)
            except BaseException:
                for each in under_way:
                    each.cancel()
                raise
        done.missed = sorted(missed)
        return done

    @staticmethod
    def check(stop):
        if stop is not None and stop.is_set():
            raise audio.Stopped()
