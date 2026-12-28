# SPDX-License-Identifier: MIT
"""The ring the main processor feeds (docs/spec/80-ring.md)."""
import math
import struct

from harness import VERSIONS, scenario
CHANNEL = 2         # volume channel
SIZE, SLOT = 0x6000, 0x400


SINCE_293 = VERSIONS[2:]        # those before have neither 0x58 nor the format


def open_ring(d, size=SIZE, volume=0x400, pan=0, channel=CHANNEL, format=2, spu_size=0):
    words = [size, volume, pan, channel, format]
    if d.version < "2.9.3":
        words.pop()
    ring = d.cmd(0x3B, *words)
    d.check("opened", ring != 0)
    return ring


def pcm(size):
    """Blocks of 256 left and 256 right samples."""
    out = b""
    for block in range(size // 0x400):
        for step in (0.05, 0.08):
            out += struct.pack("<256h", *(round(9000 * math.sin(step * (block * 256 + i))) for i in range(256)))
    return out


def start_pcm(d, ring, at=0, size=SIZE):
    d.cmd(0x3E, ring, size, ring + at, 0, 0)


def frames(slot, channel):
    """One slot of ADPCM; the first frame of the region and the last carry the loop flags."""
    out = bytearray()
    for f in range(SLOT // 16):
        flags = 4 if slot == 0 and f == 0 else 3 if slot == 3 and f == SLOT // 16 - 1 else 0
        out += bytes([0x09, flags]) + bytes((slot * 31 + channel * 57 + f * 5 + i * 23) & 0xFF for i in range(14))
    return bytes(out)


def feed(d, ring, slot, channel, region=4 * SLOT):
    d.sim.write(ring, frames(slot, channel))
    d.cmd(0x5A, SLOT, slot * SLOT + channel * region)


# ---- PCM ----

@scenario()
def pcm_play(d):
    """Open, fill, start, stop, close."""
    d.start()
    ring = open_ring(d)
    if d.version >= "2.9.3":
        d.check("cleared", not any(d.sim.ram[ring:ring + SIZE]))
    d.check("no sound memory taken", d.cmd(0x4A))
    d.check("no voices taken", (d.cmd(0x42, 0), d.cmd(0x42, 1)))
    d.ticks(2)
    d.sim.write(ring, pcm(SIZE))
    start_pcm(d, ring)
    d.ticks(80)
    d.cmd(0x3D)
    d.ticks(3)
    d.cmd(0x3C)
    d.ticks(3)


@scenario()
def pcm_position(d):
    """0x40 is an address in the ring that goes around."""
    d.start()
    ring = open_ring(d)
    d.sim.write(ring, pcm(SIZE))
    start_pcm(d, ring)
    for i in range(12):
        d.ticks(7)
        d.check(f"position {i}", (d.cmd(0x40) & 0xFFFFFF) - ring)
    d.cmd(0x3C)


@scenario()
def pcm_feeding(d):
    """What the games do: a block of 0x400 bytes stays free before the position."""
    d.start()
    data = pcm(4 * SIZE)
    ring = open_ring(d)
    d.sim.write(ring, data[:SIZE])
    start_pcm(d, ring)
    written = SIZE
    while written < len(data):
        d.ticks(4)
        free = ((d.cmd(0x40) & 0xFFFFFF) - ring - written - 0x400) % SIZE
        for _ in range(free // 0x400):
            d.sim.write(ring + written % SIZE, data[written:written + 0x400])
            written += 0x400
            if written >= len(data):
                break
        d.check("written", written)
    d.cmd(0x3C)


@scenario()
def pcm_pause(d):
    """0x3F gives the place, a start from there goes on; 0x3D forgets it."""
    d.start()
    ring = open_ring(d)
    d.sim.write(ring, pcm(SIZE))
    start_pcm(d, ring)
    d.ticks(10)
    place = d.cmd(0x3F)
    d.check("place", place - ring)
    d.ticks(10)
    start_pcm(d, ring, place - ring)
    d.ticks(10)
    d.cmd(0x3D)
    d.ticks(5)
    start_pcm(d, ring)
    d.ticks(5)
    d.cmd(0x3C)


@scenario()
def pcm_other_sizes(d):
    """The first write is 0x400 bytes for any size; any format but 3 is PCM."""
    d.start()
    for size, format in ((0x400, 0), (0x1000, 1), (0x2000, 4), (0x8000, 0x10)):
        ring = open_ring(d, size, format=format)
        d.ticks(2)
        d.sim.write(ring, pcm(size))
        start_pcm(d, ring, size=size)
        d.ticks(9)
        d.check(f"{size:#x}", (d.cmd(0x40) & 0xFFFFFF) - ring)
        d.cmd(0x3C)
        d.ticks(2)


@scenario()
def channel_volume(d):
    """The ring follows its own volume channel only."""
    d.start()
    ring = open_ring(d, 0x1000, 0x380, 30)
    d.cmd(0x09, CHANNEL, 0x200)
    start_pcm(d, ring, size=0x1000)
    for channel in range(9):
        if channel != 7:
            d.cmd(0x09, channel, 0x100 + channel)
    d.cmd(0x0B, 1)
    d.ticks(1)
    d.cmd(0x09, CHANNEL, 0x400)
    d.cmd(0x3C)
