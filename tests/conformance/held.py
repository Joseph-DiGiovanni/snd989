#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Counts what the exports of a driver of version 3.1.3 or later run while they hold the tick, in the simulator.

    python3 tests/conformance/held.py --reference ORIGINAL.IRX --module build/989snd.irx --version 3.1.4p24

For each call: the driver's own instructions, and how many of them run while it holds the tick (docs/spec, 10-module.md,
"How long the tick is held"). A function that holds the tick several times has the sum of its holds. What the kernel
and libsd run is not counted, so these are no times."""
import argparse
import struct

import grains
import harness
import makebank

WAIT, SIGNAL = ("thsemap", 8), ("thsemap", 6)      # what begins and ends a hold, and the voice lock within one
IMPORTS = 0x41E00000


class Counter:
    def __init__(self, module, version):
        self.d = harness.Driver(module, version)
        makebank.driver = version
        self.d._load()
        self.d.start()
        sim, loaded = self.d.sim, self.d.sim.modules[0]
        text = sim.read(loaded.base, loaded.text_size)
        self.imports = {}
        at = text.find(struct.pack("<I", IMPORTS))
        while at >= 0:
            library = text[at + 12:at + 20].rstrip(b"\0").decode("latin-1")
            at += 20
            while struct.unpack_from("<H", text, at + 6)[0] == 0x2400 and text[at:at + 4] != bytes(4):
                self.imports[loaded.base + at] = library, struct.unpack_from("<H", text, at + 4)[0]
                at += 8
            at = text.find(struct.pack("<I", IMPORTS), at)
        for address in range(loaded.base, loaded.base + loaded.text_size, 4):
            sim.hook(address)

    def count(self, ordinal, *words):
        sim = self.d.sim
        before = len(sim.trace("hook"))
        result = sim.call("snd989", ordinal, *words)
        records = sim.trace("hook")[before:]
        run = [r.pc for r in records if r.context == records[0].context]
        held = depth = begin = 0
        for i, pc in enumerate(run):
            called = self.imports.get(pc)
            if called == WAIT:
                begin = i if depth == 0 else begin
                depth += 1
            elif called == SIGNAL and depth:
                depth -= 1
                held += i - begin if depth == 0 else 0
        return result, (len(run), held)


def rows(module, version):
    c, out = Counter(module, version), {}
    d = c.d
    data = grains.bank(grains.sound([grains.tone(), grains.wait()]),
                       grains.sound([grains.tone(), grains.tone(volume=60), grains.wait()], flags=8))
    b = d.bank(grains.limited(data, [0, 1]))

    def call(name, *words):
        result, out[name] = c.count(*words)
        return result

    two = call("24 two tones, limit 1, volume 0", 24, b, 1, 0, 0, 0, 0)
    call("29 the same, before a tick", 29, two)
    d.cmd(0x18)
    d.ticks(3)
    h = call("24 one tone", 24, b, 0, 1024, 0, 0, 0)
    d.ticks(3)
    call("25", 25, h)
    call("26", 26, b, 0)
    call("35", 35, h)
    call("32", 32, h, 500, 30)
    call("33", 33, h, 8000)
    call("36", 36, h, 3000)
    call("38", 38, h, 300)
    call("40, 60 ticks", 40, h, 900, 60, 2)
    call("40, 0 ticks", 40, h, 700, 0, 2)
    call("41, 60 ticks", 41, h, 90, 0, 60, 2)
    call("42, 60 ticks", 42, h, 7000, 60, 2)
    call("43, 60 ticks", 43, h, 9000, 60, 2)
    call("126 volume and pan", 126, h, 3, 600, 40, 0, 0)
    call("126 all four", 126, h, 27, 500, 20, 100, 2000)
    call("27", 27, h)
    call("28", 28, h)
    call("71, without a wait", 71, 0, 1)
    call("74", 74)
    call("29 one voice", 29, h)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reference", required=True, help="the original module")
    p.add_argument("--module", help="the module to compare with it")
    p.add_argument("--version", type=harness.Version, choices=[v for v in harness.VERSIONS if v >= "3.1.3"], default="3.1.4p24")
    a = p.parse_args()
    found = [rows(m, a.version) for m in (a.reference, a.module) if m]
    print(f"{'export':32}" + "  instructions   held" * len(found))
    for name in found[0]:
        print(f"{name:32}" + "".join(f"{f[name][0]:14}{f[name][1]:7}" for f in found))


if __name__ == "__main__":
    main()
