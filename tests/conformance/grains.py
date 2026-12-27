# SPDX-License-Identifier: MIT
"""The grains of block sounds by name, on top of makebank. docs/spec/60-blocks.md says what each does.

A sound is sound([grain, ...], volume=..., ...); a grain takes its delay as the keyword `delay`."""
import struct

import makebank
SAMPLES = [makebank.square(), makebank.square(frames=1030, loop=False), makebank.square(frames=40, loop=False)]


def grain(kind, *shorts, delay=0, data=None):
    """A grain with up to three 16-bit arguments, or with the bytes of its arguments."""
    return kind, delay, struct.pack(f"<{len(shorts)}h", *shorts) if data is None else data
def loop_start(delay=0): return grain(0x15, delay=delay)
def end(delay=0): return grain(0x18, delay=delay)
def mark(number, delay=0): return grain(0x23, number, delay=delay)


def sound(grains, volume=127, channel=0, pan=0, flags=0):
    return makebank.sound(grains, volume, channel, pan, flags)


def bank(*sounds, number=0, names=None):
    """The bytes of a block bank with these sounds, for d.bank; names is a list of (name, index)."""
    return makebank.block_bank(sounds, SAMPLES, number=number, names=names)
