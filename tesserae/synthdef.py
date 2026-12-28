"""Read the name and controls of a compiled SuperCollider SynthDef (version 2)."""

import math
import struct
from pathlib import Path


class SynthDefError(Exception):
    pass


def read(path):
    """The name and controls of a compiled SynthDef in a file: see parse."""
    return parse(Path(path).read_bytes())


def parse(data):
    """Return (name, {control: (default, fixed)}).

    `fixed` is true for initial-rate controls, which cannot change after the
    note starts.
    """
    data = memoryview(data)
    pos = 0

    def take(n):
        nonlocal pos
        if n < 0 or pos + n > len(data):
            raise SynthDefError("truncated SynthDef")
        part = data[pos:pos + n]
        pos += n
        return part

    def number(fmt):
        return struct.unpack(">" + fmt, take(struct.calcsize(">" + fmt)))[0]

    def count():
        n = number("i")
        if not 0 <= n <= len(data):
            raise SynthDefError("invalid SynthDef")
        return n

    def text():
        return bytes(take(number("B"))).decode("utf8")

    if bytes(take(4)) != b"SCgf" or number("i") != 2 or number("h") != 1:
        raise SynthDefError("needs a version 2 .scsyndef holding one SynthDef")
    name = text()
    take(4 * count())
    values = [number("f") for _ in range(count())]
    names = {}
    for _ in range(count()):
        key = text()
        index = count()
        if index >= len(values):
            raise SynthDefError("invalid SynthDef control")
        names[key] = index
    fixed = set()
    for _ in range(count()):
        ugen = text()
        rate = number("B")
        inputs, outputs = count(), count()
        index = number("h")
        take(8 * inputs)
        take(outputs)
        if ugen == "Control" and rate == 0:
            fixed.update(range(index, index + outputs))
    return name, {k: (values[i] if math.isfinite(values[i]) else 0.0, i in fixed)
                  for k, i in names.items()}
