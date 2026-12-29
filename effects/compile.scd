(
// tesserae's effects. Each is an ordinary SynthDef that reads two channels from `in` and
// replaces what is on `out`; tesserae gives both the same bus. Any SynthDef in this folder
// that does the same can be used with fx( ). Two controls are tesserae's own, if present:
//   mix  how much of the effect is heard, from 0 to 1
//   on   1 while the code that asked for it plays, then 0: nothing more is fed in, the
//        sound passes clean, and what is left in the effect rings out before it is freed
// and one is where an effect that listens to another track hears it:
//   by   the bus that track is on: fx(\vocode, by: \talk) sets it. Read two channels from it
var dir = thisProcess.nowExecutingPath.dirname;
var make = { |name, mix, func|
    SynthDef(name, { |in=0, out=0, on=1|
        var dry = In.ar(in, 2);
        var open = Lag.kr(on, 0.02);
        var amount = \mix.kr(mix).clip(0, 1);
        var wet = SynthDef.wrap(func, prependArgs: [dry * open]);
        ReplaceOut.ar(out, (dry * (1 - (amount * open))) + (wet * amount));
    }).writeDefFile(dir);
};
make.(\reverb, 0.3, { |sig, room=0.7, damp=0.4|
    FreeVerb2.ar(sig[0], sig[1], 1, room.clip(0, 1), damp.clip(0, 1)) });
make.(\hall, 0.3, { |sig, time=4, damp=0.5, size=1|
    GVerb.ar(sig.sum * 0.5, (size * 80).clip(10, 300), time.clip(0.1, 60), damp.clip(0, 1), drylevel: 0, earlyreflevel: 0.4, taillevel: 0.6) * 0.3 });
make.(\delay, 0.4, { |sig, time=0.375, feedback=0.45, tone=4000|
    var back = LocalIn.ar(2);
    var line = DelayC.ar(sig + (back * feedback.clip(0, 0.98)), 4, Lag.kr(time, 0.05).clip(0.001, 4) - ControlDur.ir);
    LocalOut.ar(LPF.ar(line, tone.clip(100, 18000)));
    line });
make.(\ping, 0.4, { |sig, time=0.375, feedback=0.5, tone=4000|
    var back = LocalIn.ar(2);
    var line = DelayC.ar([sig.sum * 0.7 + (back[1] * feedback.clip(0, 0.98)), back[0] * feedback.clip(0, 0.98)], 4,
        Lag.kr(time, 0.05).clip(0.001, 4) - ControlDur.ir);
    LocalOut.ar(LPF.ar(line, tone.clip(100, 18000)));
    line });
make.(\lowpass, 1, { |sig, cutoff=1200, res=0.2|
    RLPF.ar(sig, Lag.kr(cutoff, 0.02).clip(20, 18000), (1 - res).clip(0.05, 1)) });
make.(\highpass, 1, { |sig, cutoff=400, res=0.2|
    RHPF.ar(sig, Lag.kr(cutoff, 0.02).clip(20, 18000), (1 - res).clip(0.05, 1)) });
make.(\bandpass, 1, { |sig, cutoff=1000, width=1|
    BPF.ar(sig, Lag.kr(cutoff, 0.02).clip(20, 18000), width.clip(0.05, 4)) * 2 });
make.(\drive, 1, { |sig, gain=4, tone=6000|
    LPF.ar((sig * gain.clip(1, 200)).tanh, tone.clip(200, 18000)) / gain.clip(1, 200).sqrt.max(1) });
make.(\crush, 1, { |sig, bits=8, rate=8000|
    Latch.ar(sig, Impulse.ar(rate.clip(100, 48000))).round(0.5 ** (bits.clip(1, 24) - 1)) });
make.(\chorus, 0.5, { |sig, rate=0.3, depth=0.004|
    Mix.fill(3, { |i| DelayC.ar(sig, 0.05, 0.012 + (SinOsc.kr(rate * (1 + (i * 0.13)), i * 2.1) * depth.clip(0, 0.01))) }) / 2 });
make.(\phaser, 0.6, { |sig, rate=0.25, depth=0.7, feedback=0.3|
    var back = LocalIn.ar(2) * feedback.clip(0, 0.9);
    var sweep = SinOsc.kr(rate, [0, 0.5]).range(1 - depth.clip(0, 1), 1) * 0.004 + 0.0002;
    var out = (sig + back);
    4.do { out = AllpassC.ar(out, 0.01, sweep, 0) };
    LocalOut.ar(out);
    out });
make.(\tremolo, 1, { |sig, rate=6, depth=0.6|
    sig * (1 - (depth.clip(0, 1) * SinOsc.kr(rate).range(0, 1))) });
make.(\pan, 1, { |sig, rate=0.5, depth=1|
    Balance2.ar(sig[0], sig[1], SinOsc.kr(rate) * depth.clip(0, 1), 2.sqrt) });
make.(\ring, 1, { |sig, freq=220|
    sig * SinOsc.ar(Lag.kr(freq, 0.02)) });
make.(\shift, 1, { |sig, semitones=12, grain=0.1|
    PitchShift.ar(sig, grain.clip(0.01, 0.5), semitones.midiratio.clip(0.125, 8), 0, 0.004) });
make.(\compress, 1, { |sig, thresh=0.2, ratio=4, attack=0.005, release=0.15, gain=1|
    Compander.ar(sig, sig, thresh.clip(0.001, 1), 1, 1 / ratio.clip(1, 100), attack.clip(0.0005, 1), release.clip(0.005, 4)) * gain });
make.(\width, 1, { |sig, amount=1.5|
    var mid = (sig[0] + sig[1]) * 0.5, side = (sig[0] - sig[1]) * 0.5 * amount.clip(0, 4);
    [mid + side, mid - side] });
// The two that give a track the changing spectrum of another. Each first takes out the sound's own, so that what
// comes out has its pitch, the other's tone, and about the other's level. The least that each divides by keeps a
// sound that is only just starting, or is nearly silent, from being thrown up to many times its level.
// A bank of filters: about four milliseconds late, so it keeps time with drums. It needs more
// wires than scsynth has unless told otherwise, so tesserae starts it with -w 256.
//   shift   semitones to move the other's tone by, without moving the notes: each band listens lower or higher
//   hold    1 keeps the tone as it was at that moment, until it is 0 again
//   breath  noise mixed in where the other is mostly noise, as in an s or a t, which few sounds have enough top for.
//           It has the upper bands to itself, so it is as loud as the other's, and is heard only while the sound is
make.(\vocode, 1, { |sig, gain=1, release=0.01, shift=0, hold=0, breath=0|
    var key = In.ar(\by.kr(0), 2).sum * 0.5, sum = 0, bands = 24;
    var ratio = (11000 / 90) ** (1 / (bands - 1)), rq = (ratio.sqrt - ratio.sqrt.reciprocal) * 1.25;
    var falls = Lag.kr(release, 0.02).clip(0.002, 4), moved = shift.clip(-36, 36).neg.midiratio, open = hold < 0.5;
    var high = Amplitude.ar(HPF.ar(key, 4000), 0.002, 0.02), low = Amplitude.ar(LPF.ar(key, 1500), 0.002, 0.02);
    var hiss = Gate.ar(((high / (high + low).max(0.0001)) - 0.3 * 4).clip(0, 1), open);
    var air = WhiteNoise.ar([1, 1]) * hiss * (Amplitude.ar(sig, 0.005, 0.1).reduce(\max) * 50).clip(0, 1) * breath.clip(0, 4);
    bands.do { |i|
        var freq = 90 * (ratio ** i), slow = falls.max(1.5 / freq), from = (freq * moved).clip(20, 18000);
        var other = Amplitude.ar(BPF.ar(BPF.ar(key, from, rq), from, rq), (slow * 0.3).min(0.01), slow);
        var own = BPF.ar(BPF.ar(sig, freq, rq), freq, rq);
        other = Gate.ar(other, open);
        sum = sum + (own * (other / Amplitude.ar(own, 0, 0.05).reduce(\max).max(0.003)));
        if(freq > 2500) { sum = sum + (BPF.ar(BPF.ar(air, freq, rq), freq, rq) * other * (SampleRate.ir / 2 / (freq * rq)).sqrt) };
    };
    sum * gain.clip(0, 20) * 2 });
// The same by Fourier transform: finer and smoother, and about twenty milliseconds late.
make.(\transfer, 1, { |sig, gain=1, smooth=3|
    var key = In.ar(\by.kr(0), 2).sum * 0.5, size = 1024;
    sig.collect { |ch|
        var own = FFT(LocalBuf(size), ch, 0.25, 1), other = FFT(LocalBuf(size), key, 0.25, 1);
        var tone = PV_MagSmear(PV_Copy(own, LocalBuf(size)), smooth.clip(0, 40));
        IFFT(PV_MagMul(PV_MagDiv(own, tone, 0.5), PV_MagSmear(other, smooth.clip(0, 40))), 1)
    } * gain.clip(0, 20) * 0.6 });
0.exit;
)
