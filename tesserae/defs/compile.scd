(
// amp is the track's fader. The trim is the language's gain( ): a line in decibels
// from trimFrom to trimTo over trimTime seconds, restarted by t_trim.
SynthDef(\tesseraeStrip, { |in=16, out=0, amp=1, trimFrom=0, trimTo=0, trimTime=0, t_trim=0|
    var phase = Sweep.kr(t_trim, 1 / trimTime.max(0.001)).clip(0, 1);
    var trim = (trimFrom + ((trimTo - trimFrom) * phase)).dbamp;
    Out.ar(out, In.ar(in, 2) * Lag.kr(amp, 0.05) * Lag.kr(trim, 0.01))
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
SynthDef(\tesseraeLimiter, { |out=0|
    ReplaceOut.ar(out, Limiter.ar(In.ar(out, 2), 0.95, 0.01))
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
// Live sampling. The recorder sits after the strips and before the limiter, and writes the
// song's own stereo mix into a buffer. A replay reads part of a buffer, from `from` to `to` of
// its length, at `rate` (negative runs backwards), for `dur` seconds, into its track's bus.
SynthDef(\tesseraeRecord, { |buf=0, in=0|
    RecordBuf.ar(In.ar(in, 2), buf, loop: 0, doneAction: 2)
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
SynthDef(\tesseraeReplay, { |out=0, buf=0, from=0, to=1, rate=1, dur=1, amp=1, pan=0|
    var frames = BufFrames.kr(buf);
    var first = Select.kr(rate < 0, [from * frames, (to * frames) - 1]);
    var sig = PlayBuf.ar(2, buf, rate * BufRateScale.kr(buf), 1, first, 0);
    var whole = EnvGen.ar(Env([0, 1, 1, 0], [0.002, (dur - 0.004).max(0.001), 0.002]), doneAction: 2);
    Out.ar(out, Balance2.ar(sig[0], sig[1], pan, 2.sqrt) * amp * whole)
}).writeDefFile(thisProcess.nowExecutingPath.dirname);
0.exit;
)
