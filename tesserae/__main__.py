import argparse
import sys
from pathlib import Path


def main():
    p = argparse.ArgumentParser(prog="tesserae", description="A grid of code cells that plays through scsynth.")
    p.add_argument("project", nargs="?", type=Path)
    p.add_argument("--render", type=Path, metavar="WAV", help="write the project to a WAV file and exit")
    p.add_argument("--film", type=Path, help=argparse.SUPPRESS)        # what tesserae starts itself with to draw a video
    a = p.parse_args()
    if a.film:
        from . import film
        return film.run(a.film)
    if a.render:
        if not a.project:
            p.error("--render needs a project")
        from . import audio, frozen, instruments
        from .model import Project
        from .score import Score
        project = Project.load(a.project)
        library, effects = instruments.for_project(project)
        if project.indeterminate:       # a new performance each time it is written out, too
            import random
            project.seed = random.randint(1, 99999)
            print(f"performance {project.seed}")
        score = Score(project, library, effects)
        score.files = frozen.Store(a.project)
        for t in project.tracks:
            for s in project.sections:
                if score.audio_state(t, s) == "lost":
                    print(f"{t.name} × {s.name}: its audio is missing, so its code plays", file=sys.stderr)
        failed = False
        if score.form_result.error:
            failed = True
            print(f"form: {score.form_result.error}", file=sys.stderr)
        for t in project.tracks:
            for s in project.sections:
                e = score.result(t, s).error
                if e:
                    failed = True
                    print(f"{t.name} × {s.name}: {e}", file=sys.stderr)
        seconds = audio.render(project, score, library, a.render)
        for name in getattr(audio.render, "missed", []):
            print(f"replay(\\{name}) came before any recording of it was complete, so it was silent there", file=sys.stderr)
        print(f"wrote {seconds:.1f} s to {a.render}")
        sys.exit(1 if failed else 0)
    from . import mac
    mac.start_as_itself(sys.argv[1:])
    from .ui import launch
    launch(a.project)


if __name__ == "__main__":
    main()
