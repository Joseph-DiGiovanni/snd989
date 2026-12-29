#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Counts what commands cost a driver: the instructions that it runs itself for each, in the simulator.

    python3 tests/conformance/cost.py --reference ORIGINAL.IRX --module build/989snd.irx

A game that sends several batches in a frame sees whether an answer comes before it looks again. So a driver that is
much faster than the original can differ from it, too. What the kernel and libsd do is not counted; "calls" are the
records that they leave in the simulator's trace, which have to be the same. The last rows are for a tick.

The load of 1 MB from the main processor's memory shows how a driver waits for the sound chip: in a loop up to 2.9.8,
which costs more than 60,000, and asleep from 2.9.13 on (docs/spec, 40-banks.md)."""
import argparse
import sys
import tempfile

import grains
import harness
import makebank

FLAGS = {"volume": 1, "pan": 2, "volume, pan": 3, "smooth pan": 4, "modifier": 8, "bend": 16,
         "volume, modifier, bend": 25, "all four": 27}
VOICES = 1, 3, 8


class Meter:
    def __init__(self, module, version):
        self.d, self.rows = harness.Driver(module, version), {}
        self.d._load()
        self.d.start()

    def cost(self, name, *command, times=5):
        """The least of some calls in a row: a tick may fall into one."""
        d, found = self.d, []
        for _ in range(times):
            d.sim.run(1 / 2400)
            begin, calls = d.sim.instructions, len(d.sim.trace())
            d.cmd(*command)
            found.append((d.sim.instructions - begin, len(d.sim.trace()) - calls))
        self.rows[name] = min(found)

    def tick(self, name, count=100):
        self.d.ticks(8)
        begin, calls = self.d.sim.instructions, len(self.d.sim.trace())
        self.d.ticks(count)
        self.rows["tick: " + name] = ((self.d.sim.instructions - begin) // count,
                                      (len(self.d.sim.trace()) - calls) // count)

    def sound(self, voices):
        return makebank.sound([grains.tone() for _ in range(voices)] + [grains.wait()])

    def commands(self):
        self.cost("no command", 0x4D, 0)
        self.cost("0x19 stale handle", 0x19, 0x12345)
        self.cost("0x21 stale handle", 0x21, 0x12345, 31, 500, 20, 5, 5)
        self.cost("0x15 stale handle", 0x15, 0x12345)
        for voices in VOICES:
            bank = self.d.bank(makebank.block_bank([self.sound(voices)]))
            handle = self.d.cmd(0x11, bank, 0, 0x400, 0, 0, 0)
            self.d.ticks(6)
            what = f"{voices} voice{'s' * (voices > 1)}: "
            for name, flags in FLAGS.items():
                self.cost(what + "0x21 " + name, 0x21, handle, flags, 700, 90, 10, 100)
            self.cost(what + "0x1B", 0x1B, handle, 600, 30)
            self.cost(what + "0x1F", 0x1F, handle, 50)
            self.cost(what + "0x20", 0x20, handle, 50)
            self.cost(what + "0x19", 0x19, handle)
            self.cost(what + "0x11", 0x11, bank, 0, 0x400, 0, 0, 0, times=2)
            self.cost(what + "0x15", 0x15, handle, times=1)
            self.end()
        if self.d.version >= "2.8.2":        # 2.6.8 has none
            self.families()
        samples = [bytes(range(1, 17)) * 0x10000]
        if self.d.version >= "2.9.3":
            self.cost("load of 1 MB", 0x57, self.d.ee_data(makebank.block_bank([self.sound(1)], samples)), times=1)

    def end(self):
        self.d.cmd(0x18)
        self.d.ticks(20)

    def families(self):
        g, one = grains, [grains.tone(), grains.wait()]
        bank = self.d.bank(makebank.block_bank([makebank.sound(x) for x in (
            [g.wait()], one, [g.child(0), g.child(0), g.wait()], [g.child(1), g.child(1), *one])]))
        for index, what in enumerate(("no voice: ", "paused, 1 voice: ", "0 + 0 + 0 voices: ", "1 + 1 + 1 voices: ")):
            handle = self.d.cmd(0x11, bank, index, 0x400, 0, 0, 0)
            self.d.ticks(6)
            if index == 1:
                self.d.cmd(0x13, handle)
            self.cost(what + "0x1B", 0x1B, handle, 600, -2, times=1)
            self.cost(what + "0x1F", 0x1F, handle, 50)
            self.cost(what + "0x21 volume, modifier, bend", 0x21, handle, 25, 700, 90, 10, 100, times=1)
            if index != 1:
                self.cost(what + "0x13", 0x13, handle, times=1)
                self.cost(what + "0x14", 0x14, handle, times=1)
            self.cost(what + "0x15", 0x15, handle, times=1)
            self.end()

    def ticks(self):
        d = self.d
        bank = d.bank(makebank.block_bank([self.sound(3), makebank.sound([
            grains.tone(), grains.lfo(0, 1, 1, 200, 5000), grains.wait()])]))
        self.tick("no sound")
        sounds = [d.cmd(0x11, bank, 0, 0x400, 0, 0, 0)]
        self.tick("1 sound, 3 voices")
        sounds += [d.cmd(0x11, bank, 0, 0x400, 0, 0, 0) for _ in range(5)]
        self.tick("6 sounds, 18 voices")
        d.cmd(0x11, bank, 1, 0x400, 0, 0, 0)
        self.tick("and one with an oscillator")
        d.cmd(0x22, sounds[0], 100, 200, 0)
        self.tick("and a volume ramp")


def measure(path, version):
    with open(path, "rb") as f:
        module = f.read()
    rows = {}
    for part in Meter.commands, Meter.ticks:
        meter = Meter(module, version)
        part(meter)
        rows |= meter.rows
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reference", required=True, help="the original module")
    p.add_argument("--module", help="the module to compare with it")
    p.add_argument("--version", type=harness.Version, choices=harness.VERSIONS, default="3.1.4p24",
                   help="which build the reference is")
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="cost-") as tempfile.tempdir:
        original = measure(a.reference, a.version)
        own = measure(a.module, a.version) if a.module else {}
    print(f"{'':46} original{'   own  own/original' if own else ''}  calls")
    for name, (cost, calls) in original.items():
        line = f"{name:46} {cost:8}"
        if own:
            line += f"{own[name][0]:6} {own[name][0] / cost:13.2f}"
        print(line + f"  {calls}" + (f", {own[name][1]}" if own and own[name][1] != calls else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
