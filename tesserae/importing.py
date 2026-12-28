"""Bringing SynthDefs in from files: compiled ones, SuperCollider code, folders of either, and other projects.

What comes back is compiled SynthDefs as bytes, ready to be kept inside a project. SuperCollider code is compiled
by sclang. Only the SynthDef( ) expressions in it are run, not the rest of the file; they are still code, so they
can do whatever sclang can."""

import base64
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import synthdef

KINDS = (".scsyndef", ".scd", ".sc", ".txt", ".tesserae", ".tessera")
MOST = 2000             # files looked at in a folder, so that a whole disk is not read by mistake


class ImportProblem(Exception):
    pass


def sclang_binary():
    found = shutil.which("sclang")
    if found:
        return found
    for p in ("/Applications/SuperCollider.app/Contents/MacOS/sclang",
              str(Path.home() / "Applications/SuperCollider.app/Contents/MacOS/sclang")):
        if Path(p).is_file():
            return p
    raise ImportProblem("compiling SuperCollider code needs sclang, which comes with SuperCollider and was not found")


def skip(text, i):
    """If a comment, string, symbol or character starts at i, the place just after it; else i."""
    two = text[i:i + 2]
    if two == "//":
        end = text.find("\n", i)
        return len(text) if end < 0 else end
    if two == "/*":
        depth, i = 1, i + 2
        while i < len(text) and depth:          # they nest in SuperCollider
            step = text[i:i + 2]
            depth += (step == "/*") - (step == "*/")
            i += 2 if step in ("/*", "*/") else 1
        return i
    c = text[i]
    if c in "\"'":
        i += 1
        while i < len(text) and text[i] != c:
            i += 2 if text[i] == "\\" else 1
        return min(len(text), i + 1)
    if c == "$":
        return min(len(text), i + (3 if text[i + 1:i + 2] == "\\" else 2))
    return i


def closing(text, i):
    """The place just after the bracket that closes the one at i, or None."""
    depth = 0
    while i < len(text):
        after = skip(text, i)
        if after != i:
            i = after
            continue
        depth += (text[i] in "([{") - (text[i] in ")]}")
        i += 1
        if depth == 0:
            return i
    return None


def expressions(text):
    """Each SynthDef( ) in SuperCollider code, as [(line, code)], without what is done to it afterwards."""
    found, i = [], 0
    start = re.compile(r"SynthDef\s*(?:\.\s*new\s*)?\(")
    while i < len(text):
        after = skip(text, i)
        if after != i:
            i = after
            continue
        m = start.match(text, i) if text[i] == "S" and not (i and (text[i - 1].isalnum() or text[i - 1] in "_\\")) else None
        if not m:
            i += 1
            continue
        end = closing(text, m.end() - 1)
        if end is None:
            raise ImportProblem(f"line {text.count(chr(10), 0, i) + 1}: a SynthDef's brackets do not close")
        body = re.compile(r"\s*\{").match(text, end)            # SynthDef(\name) { ... } has its function outside
        if body:
            end = closing(text, body.end() - 1) or end
        found.append((text.count("\n", 0, i) + 1, text[i:end]))
        i = end
    return found


SCRIPT = r"""(
var dir = "FOLDER";
COUNT.do { |i|
    var name, code = File.readAllString(dir +/+ i ++ ".scd");
    var func = code.compile;
    if(func.isNil) {
        ("TESSERAE" + i + "bad it is not valid SuperCollider code").postln;
    } {
        try {
            var def = func.value;
            File.mkdir(dir +/+ "out" ++ i);
            def.writeDefFile(dir +/+ "out" ++ i);
            ("TESSERAE" + i + "ok").postln;
        } { |e|
            ("TESSERAE" + i + "bad" + e.errorString.replace("\n", " ")).postln;
        };
    };
};
"TESSERAE done".postln;
0.exit;
)
"""


def compile_code(text, seconds=60):
    """Compile the SynthDefs in SuperCollider code: ([compiled bytes, ...], [what went wrong, ...])."""
    found = expressions(text)
    if not found:
        raise ImportProblem("there is no SynthDef( ) in it")
    binary = sclang_binary()
    with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp:
        tmp = Path(tmp).resolve()
        for i, (_, code) in enumerate(found):
            (tmp / f"{i}.scd").write_text(code, encoding="utf8")
        script = tmp / "compile.scd"
        script.write_text(SCRIPT.replace("FOLDER", str(tmp).replace("\\", "\\\\").replace('"', '\\"')).replace("COUNT", str(len(found))),
                          encoding="utf8")
        # sclang has a Qt of its own, which must not be pointed at this program's
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("QT_", "QML", "DYLD_", "PYTHON", "_PYI", "_MEI"))}
        try:
            ran = subprocess.run([binary, str(script)], cwd=str(tmp), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=seconds, env=clean)
        except subprocess.TimeoutExpired:
            raise ImportProblem("SuperCollider took too long to compile it")
        except OSError as e:
            raise ImportProblem(f"sclang could not be started: {e}")
        said = dict(re.findall(r"^TESSERAE (\d+) (.*)$", ran.stdout.decode("utf8", "replace"), re.M))
        made, wrong = [], []
        for i, (line, _) in enumerate(found):
            files = sorted((tmp / f"out{i}").glob("*.scsyndef"))
            if files:
                made += [f.read_bytes() for f in files]
            else:
                why = said.get(str(i), "bad SuperCollider did not compile it")[3:].strip()
                wrong.append(f"line {line}: {why.replace('ERROR: ', '')}")
        return made, wrong


def gather(paths):
    """The files to read: those given, and in a folder every compiled SynthDef, or its code if it has none compiled."""
    files, wrong = [], []
    for path in map(Path, paths):
        if not path.is_dir():
            files.append(path)
            continue
        inside = []
        for root, folders, names in os.walk(path):
            folders[:] = sorted(f for f in folders if not f.startswith("."))
            inside += [Path(root) / n for n in sorted(names) if n.lower().endswith((".scsyndef", ".scd"))]
            if len(inside) > MOST:
                break
        if len(inside) > MOST:
            wrong.append((path.name, f"holds more than {MOST} files; choose a folder further in"))
            continue
        compiled = [f for f in inside if f.suffix.lower() == ".scsyndef"]
        if not inside:
            wrong.append((path.name, "has no SynthDefs in it"))
        files += compiled or inside
    return files, wrong


def holds(folder):
    """Whether a folder has anything in it that looks like a SynthDef or SuperCollider code."""
    looked = 0
    for _, inner, names in os.walk(folder):
        inner[:] = [n for n in inner if not n.startswith(".")]
        if any(Path(n).suffix.lower() in (".scsyndef", ".scd") for n in names):
            return True
        looked += len(names)
        if looked > MOST:
            break
    return False


def read(paths):
    """Every SynthDef in some files: ({name: compiled bytes}, [(file, what went wrong), ...])."""
    from .model import Project
    files, wrong = gather(paths)
    found = {}
    for path in files:
        try:
            kind = path.suffix.lower()
            if kind == ".scsyndef":
                made = [path.read_bytes()]
            elif kind in (".tesserae", ".tessera"):
                made = [base64.b64decode(d) for d in Project.load(path).synths.values()]
                if not made:
                    raise ImportProblem("that project has no SynthDefs of its own")
            elif kind in KINDS:
                made, bad = compile_code(path.read_text(encoding="utf8", errors="replace"))
                wrong += [(path.name, b) for b in bad]
            else:
                raise ImportProblem("is not a SynthDef: tesserae reads .scsyndef and .scd files")
            for data in made:
                found[synthdef.parse(data)[0]] = data
        except (ImportProblem, synthdef.SynthDefError, OSError, ValueError, TypeError, KeyError) as e:
            wrong.append((path.name, str(e)))
    return found, wrong
