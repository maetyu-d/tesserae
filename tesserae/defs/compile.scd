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
0.exit;
)
