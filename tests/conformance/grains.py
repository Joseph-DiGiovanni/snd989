# SPDX-License-Identifier: MIT
"""The grains of block sounds by name, on top of makebank. docs/spec/60-blocks.md says what each does.

A sound is sound([grain, ...], volume=..., ...); a grain takes its delay as the keyword `delay`."""
import struct

import makebank

LOOPED, ONE_SHOT, SHORT = 0, 1, 2       # the samples of every bank: endless, 0.6 s and 23 ms at 48000 Hz
SAMPLES = [makebank.square(), makebank.square(frames=1030, loop=False), makebank.square(frames=40, loop=False)]
ALWAYS = 30000                          # a delay longer than any scenario
KEEP_VOLUME, KEEP_PAN = 0x7FFFFFFF, -2


def grain(kind, *shorts, delay=0, data=None):
    """A grain with up to three 16-bit arguments, or with the bytes of its arguments."""
    return kind, delay, struct.pack(f"<{len(shorts)}h", *shorts) if data is None else data


def tone(sample=LOOPED, volume=127, pan=0, priority=64, center=-60, fine=0, down=2, up=2, adsr1=0x00FF, adsr2=0x1FC6, flags=0, delay=0):
    return grain(1, delay=delay, data=makebank.tone(sample, volume, pan, priority, center, fine, down, up, adsr1, adsr2, flags))


def lfo(number, target, shape, depth, step, width=1024, other=0, flags=0, start=0, delay=0):
    return grain(4, delay=delay, data=struct.pack("<BBBBHHBBHI", number, target, other, shape, width, depth, flags, 0, start, step))


def child(index, volume=127, pan=0, delay=0, name=""):
    return grain(5, delay=delay, data=struct.pack("<iiii", volume, pan, 0, index) + name.encode())


def stop_child(index, delay=0, name=""):
    return grain(6, delay=delay, data=struct.pack("<iiii", 0, 0, 0, index) + name.encode())


def wait(ticks=ALWAYS): return grain(0x14, delay=ticks)
def loop_start(delay=0): return grain(0x15, delay=delay)
def loop_end(delay=0): return grain(0x16, delay=delay)
def loop_exit(delay=0): return grain(0x17, delay=delay)
def end(delay=0): return grain(0x18, delay=delay)
def random_play(choices, size=1, delay=0): return grain(0x19, choices, size, 0, delay=delay)
def random_delay(most, delay=0): return grain(0x1A, most, delay=delay)
def random_bend(percent, delay=0): return grain(0x1B, percent, delay=delay)
def set_bend(amount, delay=0): return grain(0x1C, amount, delay=delay)
def add_bend(amount, delay=0): return grain(0x1D, amount, delay=delay)
def set_register(register, value, delay=0): return grain(0x1E, register, value, delay=delay)
def random_register(register, low, high, delay=0): return grain(0x1F, register, low, high, delay=delay)
def increment(register, delay=0): return grain(0x20, register, delay=delay)
def decrement(register, delay=0): return grain(0x21, register, delay=delay)
def test(register, how, value, delay=0): return grain(0x22, register, how, value, delay=delay)
def mark(number, delay=0): return grain(0x23, number, delay=delay)
def goto(number, delay=0): return grain(0x24, number, delay=delay)
def goto_random(low, high, delay=0): return grain(0x25, low, high, delay=delay)
def wait_for_voices(delay=0): return grain(0x26, delay=delay)
def play_in_turn(choices, size=1, delay=0): return grain(0x27, choices, size, 0, delay=delay)
def add_register(register, amount, delay=0): return grain(0x28, amount, register, delay=delay)
def key_off(delay=0): return grain(0x29, delay=delay)
def silence(delay=0): return grain(0x2A, delay=delay)
def release_part(delay=0): return grain(0x2B, delay=delay)


def sound(grains, volume=127, channel=0, pan=0, flags=0):
    return makebank.sound(grains, volume, channel, pan, flags)


def bank(*sounds, number=0, names=None):
    """The bytes of a block bank with these sounds, for d.bank; names is a list of (name, index)."""
    return makebank.block_bank(sounds, SAMPLES, number=number, names=names)


def play(d, handle, index, volume=0x400, pan=0, pitch=0, bend=0):
    """Starts a sound of a bank; its handle, which is also checked for being one."""
    h = d.cmd(0x11, handle, index, volume, pan, pitch, bend)
    d.check(f"start {index}", h != 0)
    return h


def alive(d, name, h, expected=None):
    d.check(name, d.cmd(0x19, h) == h, expected)


def limited(data, limits):
    """A bank with the limits of its sounds set, byte 5 of each record."""
    out = bytearray(data)
    part = struct.unpack_from("<I", out, 8)[0]
    records = part + struct.unpack_from("<I", out, part + 0x1C)[0]
    for i, n in enumerate(limits):
        struct.pack_into("<b", out, records + 12 * i + 5, n)
    return bytes(out)
