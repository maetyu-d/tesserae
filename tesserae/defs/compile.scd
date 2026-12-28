(
// amp is the track's fader. The trim is the language's gain( ): a line in decibels
// from trimFrom to trimTo over trimTime seconds, restarted by t_trim.
// What leaves it is measured for the meters: its peak, the louder of left and right, falling about 24 dB a second, is
// kept on the control bus `meter`.
SynthDef(\tesseraeStrip, { |in=16, out=0, amp=1, trimFrom=0, trimTo=0, trimTime=0, t_trim=0, meter=16000|
    var phase = Sweep.kr(t_trim, 1 / trimTime.max(0.001)).clip(0, 1);
    var trim = (trimFrom + ((trimTo - trimFrom) * phase)).dbamp;
    var sig = In.ar(in, 2) * Lag.kr(amp, 0.05) * Lag.kr(trim, 0.01);
    Out.kr(meter, A2K.kr(Amplitude.ar(sig[0].abs.max(sig[1].abs), 0, 0.85)));
    Out.ar(out, sig)
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
// The song's left and right peaks as they reach the limiter, before it turns anything down, go to `meter` and the bus after.
SynthDef(\tesseraeLimiter, { |out=0, meter=0|
    var sig = In.ar(out, 2);
    Out.kr(meter, A2K.kr(Amplitude.ar(sig, 0, 0.85)));
    ReplaceOut.ar(out, Limiter.ar(sig, 0.95, 0.01))
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
// Live sampling. The recorder sits after the strips and before the limiter, and writes the
// song's own stereo mix into a buffer. A replay reads part of a buffer, from `from` to `to` of
// its length, at `rate` (negative runs backwards), for `dur` seconds, into its track's bus. It fades in over fadeIn and
// out over fadeOut, or starts and ends hard where those are 0; closing the gate fades it over `release`. It starts on its
// exact sample, so that a loop is joined to itself without a seam.
SynthDef(\tesseraeRecord, { |buf=0, in=0|
    RecordBuf.ar(In.ar(in, 2), buf, loop: 0, doneAction: 2)
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
SynthDef(\tesseraeReplay, { |out=0, buf=0, from=0, to=1, rate=1, dur=1, amp=1, pan=0, fadeIn=0.002, fadeOut=0.002, release=0.03, gate=1|
    var frames = BufFrames.kr(buf);
    var first = Select.kr(rate < 0, [from * frames, (to * frames) - 1]);
    var sig = PlayBuf.ar(2, buf, rate * BufRateScale.kr(buf), 1, first, 0);
    var whole = EnvGen.ar(Env([fadeIn <= 0, 1, 1, 0], [fadeIn, (dur - fadeIn - fadeOut).max(0.001), fadeOut]), doneAction: 2);
    var held = EnvGen.ar(Env([1, 1, 0], [0, release], \lin, 1), gate, doneAction: 2);
    OffsetOut.ar(out, Balance2.ar(sig[0], sig[1], pan, 2.sqrt) * amp * whole * held)
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
// A cell rendered to audio: a stereo buffer played as it is, from `from` seconds in, for `dur` seconds, into its
// track's bus. fade is a fade-in for one joined part-way; closing the gate fades it out quickly.
SynthDef(\tesseraeTake, { |out=0, buf=0, from=0, dur=1, fade=0, gate=1|
    var sig = PlayBuf.ar(2, buf, BufRateScale.kr(buf), 1, from * BufSampleRate.kr(buf), 0, doneAction: 2);
    var whole = EnvGen.ar(Env([1, 1, 0], [dur, 0.02]), doneAction: 2);
    var held = EnvGen.ar(Env.asr(fade, 1, 0.03, \lin), gate, doneAction: 2);
    Out.ar(out, sig * whole * held)
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
// The same for a long one, read from disk as it plays, through a small buffer cued at the place it begins.
// rate is the file's frames a second over the server's.
SynthDef(\tesseraeStream, { |out=0, buf=0, rate=1, dur=1, fade=0, gate=1|
    var sig = VDiskIn.ar(2, buf, rate);
    var whole = EnvGen.ar(Env([1, 1, 0], [dur, 0.02]), doneAction: 2);
    var held = EnvGen.ar(Env.asr(fade, 1, 0.03, \lin), gate, doneAction: 2);
    Out.ar(out, sig * whole * held)
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
0.exit;
)
