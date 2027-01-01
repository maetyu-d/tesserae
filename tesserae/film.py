"""A film of the stage, as an MP4: what an audience would see, with the sound that was exported.

It is drawn by a second copy of tesserae with no window, so the first goes on working and playing meanwhile, and picture by
picture, each for its own moment of the song, so none is late or left out however long it takes to draw. The Mac's own encoder
writes it, which every Mac has; elsewhere it is ffmpeg."""

import ctypes
import ctypes.util
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

SIZES = {"1080": (1920, 1080), "4k": (3840, 2160), "square": (1080, 1080), "tall": (1080, 1920)}
RATES = (30, 60)            # pictures a second
DARK = 4.0                  # seconds, at most, that the last picture takes to go dark while the sound rings on
STUCK = 60.0                # seconds the encoder may take nothing in for before it is given up
SOUND_BITS = 256000


class FilmError(Exception):
    pass


def bits(size, fps):
    """The bits a second the picture is given."""
    w, h = SIZES[size]
    return round(w * h * fps * 0.07)


# -- asking for one ----------------------------------------------------------------

def make(job, progress=None, stop=None):
    """Draw and write a film, away from here. job: dict(project=, seed=, name=, span=(first beat, last beat), body= the seconds
    those take, seconds= how long it all is, sound= a WAV that long, traces= the folder of the tracks' levels, look= the
    stage's choices, size=, fps=, out=). Returns whether it was finished: not, if `stop` was set."""
    with tempfile.TemporaryDirectory(prefix="tesserae-") as tmp:
        asked = Path(tmp) / "film.json"
        asked.write_text(json.dumps({**job, **{k: str(job[k]) for k in ("sound", "traces", "out")}}), encoding="utf8")
        own = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "tesserae"]
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
        if job["look"].get("shows") in ("depth", "laser") and sys.platform == "darwin":
            # The graphics card can only be reached through the Mac's own display. Nothing is shown there, nor in the Dock.
            del env["QT_QPA_PLATFORM"]
            env["QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM"] = "1"
        env["PYTHONPATH"] = os.pathsep.join(x for x in (str(Path(__file__).resolve().parent.parent), env.get("PYTHONPATH")) if x)
        said = ""
        with open(Path(tmp) / "log", "w+", encoding="utf8", errors="replace") as log:
            run = subprocess.Popen([*own, "--film", str(asked)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=env,
                                   text=True, errors="replace")
            try:
                for line in run.stdout:
                    if stop is not None and stop.is_set():
                        return False
                    word, _, rest = line.strip().partition(" ")
                    if word == "part" and progress:
                        progress(float(rest))
                    elif word == "failed":
                        said = rest
                code = run.wait()
            finally:
                if run.poll() is None:
                    run.kill()
                run.wait()
                run.stdin.close()
                run.stdout.close()
            if code:
                log.seek(0)
                raise FilmError(said or (log.read().strip().splitlines() or ["it stopped part-way"])[-1][:300])
    return True


# -- drawing it --------------------------------------------------------------------

def watched(job):
    """What the stage asks of the window, for a song that is not playing: it is at whichever moment is being drawn."""
    from PySide6.QtCore import QObject
    from . import audio, instruments, ui
    from .model import Project
    from .score import Score

    class Main(QObject):
        FX_ASK, FX_TO = ui.Main.FX_ASK, ui.Main.FX_TO
        stage_scene, effect_running = ui.Main.stage_scene, ui.Main.effect_running
        by_id, sel_track, sel_section, show_where = ui.Main.by_id, ui.Main.sel_track, ui.Main.sel_section, ui.Main.show_where

        def __init__(self):
            super().__init__()
            self.project = Project.from_json(job["project"])
            self.project.seed = job["seed"]
            library, effects = instruments.for_project(self.project)
            self.score = Score(self.project, library, effects)
            self.path, self.edits, self.selection, self.stage_kept = job["name"] + ".tesserae", 0, ("setup",), None
            self.server, self.acc, self.now, self.seconds = True, {"motion": False}, 0.0, 0.0
            self.grid = types.SimpleNamespace(beat=lambda: self.now)
            self.stage_follow = types.SimpleNamespace(isChecked=lambda: True)       # it is the song's code, not the editor's
            self.words = ""
            self.where = types.SimpleNamespace(setText=lambda text: setattr(self, "words", text), text=lambda: self.words)
            self.traces = {}
            for track in self.project.tracks:
                kept = Path(job["traces"]) / f"{track.id}.wav"
                if kept.is_file():
                    self.traces[track.id] = audio.trace(kept)

        def go(self, beat, seconds):
            self.now, self.seconds = beat, seconds
            self.show_where(beat)

        def level(self, key):
            got, i = self.traces.get(key[1]), int(self.seconds * 48000 / 64)
            return (ui.decibels(got[i]),) * 2 if got and i < len(got) else None
    return Main()


def draw(job, told=None):
    """Draw a film and write it, in the program that `make` started for it."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    from . import stage
    w, h = SIZES[job["size"]]
    fps, body, seconds = job["fps"], job["body"], job["seconds"]
    main = watched(job)
    view = stage.Stage(main, **job["look"])
    view.setAttribute(Qt.WA_DontShowOnScreen)
    view.setMinimumSize(1, 1)
    view.resize(w, h)
    view.show()
    tempo, first, last = main.score.tempo_map, *job["span"]
    begin = tempo.seconds(first)
    many, dark = max(1, math.ceil(seconds * fps - 1e-6)), min(DARK, seconds - body)
    picture = QImage(w, h, QImage.Format_RGB32)
    picture.fill(QColor("#000000"))
    still = None
    out = writer(job["out"], w, h, fps, job["sound"], bits(job["size"], fps))
    try:
        for n in range(many):
            t = (n + 0.5) / fps             # the middle of the time that it is on show
            if t < body:
                beat = min(float(tempo.beat(begin + t)), last - 1e-6)
                main.go(beat, t)
                view.drawn_at = 0.0         # it is not to keep to a screen's pace
                view.frame()
                view.render(picture, QPoint(0, 0))
                out.add(picture.bits(), picture.bytesPerLine())
            else:
                still = still or picture.copy()
                late = still.copy()
                q = QPainter(late)
                q.fillRect(late.rect(), QColor(0, 0, 0, max(0, min(255, round(255 * (t - body) / max(dark, 1e-6))))))
                q.end()
                out.add(late.bits(), late.bytesPerLine())
            if told and n % 6 == 0:
                told(n / many)
        out.close()
    except BaseException:
        out.give_up()
        raise


def run(asked):
    """What --film does: draw the film that a file from `make` asks for, and say on the way how far it has got."""
    from PySide6.QtWidgets import QApplication
    try:
        os.nice(5)              # the song may be playing in the window meanwhile
    except (OSError, AttributeError):
        pass
    app = QApplication(sys.argv[:1])

    def told(part):
        print(f"part {part:.4f}", flush=True)
    try:
        draw(json.loads(Path(asked).read_text(encoding="utf8")), told)
    except BrokenPipeError:         # the window has gone, and nobody wants it
        code = 1
    except Exception as e:
        print("failed", " ".join(str(e).split()) or type(e).__name__, flush=True)
        code = 1
    else:
        code = 0
    try:
        sys.stdout.flush()
    except OSError:
        pass
    del app
    os._exit(code)


# -- writing it --------------------------------------------------------------------

def writer(*args):
    """Something to give pictures to, in order: add(where its bytes are, how many a line takes), then close() or give_up()."""
    if sys.platform == "darwin" and not os.environ.get("TESSERAE_FFMPEG"):
        return Mac(*args)
    return Ffmpeg(*args)


class Ffmpeg:
    def __init__(self, path, w, h, fps, sound, rate):
        tool = shutil.which("ffmpeg")
        if not tool:
            raise FilmError("writing a video needs ffmpeg, which was not found")
        self.h, self.log = h, tempfile.TemporaryFile()
        colours = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
        self.run = subprocess.Popen(
            [tool, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-i", str(sound),
             "-map", "0:v", "-map", "1:a", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "h264", "-b:v", str(rate),
             *colours, "-c:a", "aac", "-b:a", str(SOUND_BITS), "-movflags", "+faststart", "-f", "mp4", str(path)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.log)

    def add(self, data, line):
        try:
            self.run.stdin.write(data)
        except BrokenPipeError:
            raise FilmError(self.why()) from None

    def why(self):
        self.run.wait()
        self.log.seek(0)
        return (self.log.read().decode("utf8", "replace").strip().splitlines() or ["ffmpeg stopped"])[-1]

    def close(self):
        self.run.stdin.close()
        if self.run.wait():
            raise FilmError(self.why())

    def give_up(self):
        if self.run.poll() is None:
            self.run.kill()
            self.run.wait()


class Time(ctypes.Structure):
    """A CMTime: value / scale seconds."""
    _fields_ = [("value", ctypes.c_int64), ("scale", ctypes.c_int32), ("flags", ctypes.c_uint32), ("epoch", ctypes.c_int64)]


class Mac:
    """AVFoundation's AVAssetWriter, spoken to through the Objective-C runtime, so there is nothing to install."""

    def __init__(self, path, w, h, fps, sound, rate):
        self.fps, self.h, self.n = fps, h, 0
        load = lambda name: ctypes.CDLL(ctypes.util.find_library(name) or f"/System/Library/Frameworks/{name}.framework/{name}")
        self.objc = ctypes.CDLL(ctypes.util.find_library("objc") or "/usr/lib/libobjc.dylib")
        self.av, self.video, self.media, self.core = load("AVFoundation"), load("CoreVideo"), load("CoreMedia"), load("CoreFoundation")
        for name, result, takes in ((("objc_getClass"), ctypes.c_void_p, [ctypes.c_char_p]), ("sel_registerName", ctypes.c_void_p, [ctypes.c_char_p]),
                                    ("objc_autoreleasePoolPush", ctypes.c_void_p, []), ("objc_autoreleasePoolPop", None, [ctypes.c_void_p])):
            f = getattr(self.objc, name)
            f.restype, f.argtypes = result, takes
        for f, result, takes in ((self.video.CVPixelBufferLockBaseAddress, ctypes.c_int32, [ctypes.c_void_p, ctypes.c_uint64]),
                                 (self.video.CVPixelBufferUnlockBaseAddress, ctypes.c_int32, [ctypes.c_void_p, ctypes.c_uint64]),
                                 (self.video.CVPixelBufferGetBaseAddress, ctypes.c_void_p, [ctypes.c_void_p]),
                                 (self.video.CVPixelBufferGetBytesPerRow, ctypes.c_size_t, [ctypes.c_void_p]),
                                 (self.video.CVPixelBufferPoolCreatePixelBuffer, ctypes.c_int32,
                                  [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]),
                                 (self.core.CFRelease, None, [ctypes.c_void_p])):
            f.restype, f.argtypes = result, takes
        self.kinds, self.names = {}, {}
        pool = self.objc.objc_autoreleasePoolPush()
        try:
            self.begin(str(path), w, h, fps, str(sound), rate)
        finally:
            self.objc.objc_autoreleasePoolPop(pool)

    # Objective-C, in as few words as will do: `ask` returns an object, a number or nothing, as `result` says
    def ask(self, target, what, *args, takes=(), result=ctypes.c_void_p):
        kind = (result, tuple(takes))
        if kind not in self.kinds:
            self.kinds[kind] = ctypes.CFUNCTYPE(result, ctypes.c_void_p, ctypes.c_void_p, *takes)(("objc_msgSend", self.objc))
        if what not in self.names:
            self.names[what] = self.objc.sel_registerName(what.encode())
        return self.kinds[kind](target, self.names[what], *args)

    def of(self, name):
        return self.objc.objc_getClass(name.encode())

    def text(self, words):
        return self.ask(self.of("NSString"), "stringWithUTF8String:", words.encode(), takes=[ctypes.c_char_p])

    def number(self, n):
        return self.ask(self.of("NSNumber"), "numberWithLongLong:", n, takes=[ctypes.c_longlong])

    def name(self, key, library=None):
        """One of a framework's own strings."""
        return ctypes.c_void_p.in_dll(library or self.av, key).value

    def table(self, pairs):
        made = self.ask(self.of("NSMutableDictionary"), "dictionary")
        for key, value in pairs:
            self.ask(made, "setObject:forKey:", value, key, takes=[ctypes.c_void_p] * 2, result=None)
        return made

    def why(self, thing, usual):
        error = self.ask(thing, "error") if thing else None
        if not error:
            return usual
        code = self.ask(error, "code", result=ctypes.c_long)
        if code == -11807:
            return "the disk is full"
        said = self.ask(self.ask(error, "localizedDescription"), "UTF8String", result=ctypes.c_char_p)
        return f"{(said or usual.encode()).decode('utf8', 'replace').rstrip('.')} ({code})"

    def begin(self, path, w, h, fps, sound, rate):
        P, one = ctypes.c_void_p, lambda what, target, *a: self.ask(target, what, *a, takes=[ctypes.c_void_p] * len(a))
        url = lambda where: one("fileURLWithPath:", self.of("NSURL"), self.text(where))
        kept = lambda thing: one("retain", thing)
        self.file = kept(self.ask(self.of("AVAssetWriter"), "assetWriterWithURL:fileType:error:", url(path), self.name("AVFileTypeMPEG4"), None,
                                  takes=[P, P, P]) or 0)
        if not self.file:
            raise FilmError("the Mac's video encoder would not start")
        self.ask(self.file, "setShouldOptimizeForNetworkUse:", True, takes=[ctypes.c_bool], result=None)
        v = self.name
        look = self.table([
            (v("AVVideoCodecKey"), v("AVVideoCodecTypeH264")), (v("AVVideoWidthKey"), self.number(w)), (v("AVVideoHeightKey"), self.number(h)),
            (v("AVVideoColorPropertiesKey"), self.table([
                (v("AVVideoColorPrimariesKey"), v("AVVideoColorPrimaries_ITU_R_709_2")),
                (v("AVVideoTransferFunctionKey"), v("AVVideoTransferFunction_ITU_R_709_2")),
                (v("AVVideoYCbCrMatrixKey"), v("AVVideoYCbCrMatrix_ITU_R_709_2"))])),
            (v("AVVideoCompressionPropertiesKey"), self.table([
                (v("AVVideoAverageBitRateKey"), self.number(rate)), (v("AVVideoExpectedSourceFrameRateKey"), self.number(fps)),
                (v("AVVideoMaxKeyFrameIntervalKey"), self.number(2 * fps)), (v("AVVideoProfileLevelKey"), v("AVVideoProfileLevelH264HighAutoLevel"))]))])
        making = "assetWriterInputWithMediaType:outputSettings:"
        self.sight = kept(one(making, self.of("AVAssetWriterInput"), v("AVMediaTypeVideo"), look))
        hear = self.table([(v("AVFormatIDKey"), self.number(int.from_bytes(b"aac ", "big"))), (v("AVSampleRateKey"), self.number(48000)),
                           (v("AVNumberOfChannelsKey"), self.number(2)), (v("AVEncoderBitRateKey"), self.number(SOUND_BITS))])
        self.sound = kept(one(making, self.of("AVAssetWriterInput"), v("AVMediaTypeAudio"), hear))
        for each in (self.sight, self.sound):
            self.ask(each, "setExpectsMediaDataInRealTime:", False, takes=[ctypes.c_bool], result=None)
            self.ask(self.file, "addInput:", each, takes=[P], result=None)
        pixels = self.table([(v("kCVPixelBufferPixelFormatTypeKey", self.video), self.number(int.from_bytes(b"BGRA", "big"))),
                             (v("kCVPixelBufferWidthKey", self.video), self.number(w)), (v("kCVPixelBufferHeightKey", self.video), self.number(h))])
        self.pixels = kept(one("assetWriterInputPixelBufferAdaptorWithAssetWriterInput:sourcePixelBufferAttributes:",
                               self.of("AVAssetWriterInputPixelBufferAdaptor"), self.sight, pixels))
        # the sound, read back from its file a piece at a time
        asset = one("assetWithURL:", self.of("AVAsset"), url(sound))
        tracks = one("tracksWithMediaType:", asset, v("AVMediaTypeAudio"))
        track = one("firstObject", tracks) if tracks else None
        self.reader = kept(one("assetReaderWithAsset:error:", self.of("AVAssetReader"), asset, None)) if track else None
        if not self.reader:
            raise FilmError("the sound for it could not be read")
        plain = self.table([(v("AVFormatIDKey"), self.number(int.from_bytes(b"lpcm", "big")))])
        self.heard = kept(one("assetReaderTrackOutputWithTrack:outputSettings:", self.of("AVAssetReaderTrackOutput"), track, plain))
        self.ask(self.reader, "addOutput:", self.heard, takes=[P], result=None)
        if not self.ask(self.reader, "startReading", result=ctypes.c_bool):
            raise FilmError(self.why(self.reader, "the sound for it could not be read"))
        if not self.ask(self.file, "startWriting", result=ctypes.c_bool):
            raise FilmError(self.why(self.file, "the Mac's video encoder would not start"))
        self.ask(self.file, "startSessionAtSourceTime:", self.at(0), takes=[Time], result=None)
        self.piece, self.ended = None, False

    def at(self, n):
        scale = 600 if 600 % self.fps == 0 else self.fps
        return Time(n * scale // self.fps, scale, 1, 0)

    def ready(self, given):
        return self.ask(given, "isReadyForMoreMediaData", result=ctypes.c_bool)

    def listen(self):
        """Give it as much of the sound as it will take."""
        while not self.ended and self.ready(self.sound):
            piece = self.ask(self.heard, "copyNextSampleBuffer")
            if not piece:
                if self.ask(self.reader, "status", result=ctypes.c_long) == 3:
                    raise FilmError(self.why(self.reader, "the sound for it could not be read"))
                self.ended = True
                self.ask(self.sound, "markAsFinished", result=None)
                return
            took = self.ask(self.sound, "appendSampleBuffer:", piece, takes=[ctypes.c_void_p], result=ctypes.c_bool)
            self.core.CFRelease(piece)
            if not took:
                raise FilmError(self.why(self.file, "the sound could not be written"))

    def wait(self, until):
        since = time.monotonic()
        while not until():
            if self.ask(self.file, "status", result=ctypes.c_long) == 3:
                raise FilmError(self.why(self.file, "the video could not be written"))
            if time.monotonic() - since > STUCK:
                raise FilmError("the Mac's video encoder stopped answering")
            time.sleep(0.001)
            self.listen()

    def add(self, data, line):
        pool = self.objc.objc_autoreleasePoolPush()
        try:
            self.listen()
            self.wait(lambda: self.ready(self.sight))
            made, source = ctypes.c_void_p(), self.ask(self.pixels, "pixelBufferPool")
            if not source or self.video.CVPixelBufferPoolCreatePixelBuffer(None, source, ctypes.byref(made)):
                raise FilmError(self.why(self.file, "there is not enough memory for the picture"))
            try:
                self.video.CVPixelBufferLockBaseAddress(made, 0)
                to, wide = self.video.CVPixelBufferGetBaseAddress(made), self.video.CVPixelBufferGetBytesPerRow(made)
                start = ctypes.addressof(ctypes.c_char.from_buffer(data))
                if wide == line:
                    ctypes.memmove(to, start, line * self.h)
                else:
                    for y in range(self.h):
                        ctypes.memmove(to + y * wide, start + y * line, min(line, wide))
                self.video.CVPixelBufferUnlockBaseAddress(made, 0)
                if not self.ask(self.pixels, "appendPixelBuffer:withPresentationTime:", made, self.at(self.n), takes=[ctypes.c_void_p, Time],
                                result=ctypes.c_bool):
                    raise FilmError(self.why(self.file, "the picture could not be written"))
            finally:
                self.core.CFRelease(made)
            self.n += 1
        finally:
            self.objc.objc_autoreleasePoolPop(pool)

    def close(self):
        pool = self.objc.objc_autoreleasePoolPush()
        try:
            self.ask(self.sight, "markAsFinished", result=None)
            self.wait(lambda: self.ended)
            self.ask(self.file, "endSessionAtSourceTime:", self.at(self.n), takes=[Time], result=None)
            done = []
            last = threading.Thread(target=lambda: done.append(self.ask(self.file, "finishWriting", result=ctypes.c_bool)))
            last.start()                # which it asks not to be done where a window's events are
            last.join()
            if not (done and done[0]):
                raise FilmError(self.why(self.file, "the video could not be finished"))
        finally:
            self.objc.objc_autoreleasePoolPop(pool)

    def give_up(self):
        if self.ask(self.file, "status", result=ctypes.c_long) == 1:
            self.ask(self.file, "cancelWriting", result=None)
