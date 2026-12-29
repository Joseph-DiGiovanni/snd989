# SPDX-License-Identifier: MIT
"""The ring the main processor feeds (docs/spec/80-ring.md)."""
import math
import struct

import harness
from harness import VERSIONS

VOICE = 3           # the format whose data is ADPCM; any other is PCM
CHANNEL = 2         # volume channel
SIZE, SLOT = 0x6000, 0x400


RING = tuple(v for v in VERSIONS if v != "3.1.4p24")        # that build has no ring
SINCE_293 = tuple(v for v in RING if v >= "2.9.3")          # those before have neither 0x58 nor the format


def scenario(versions=RING, **options):
    return harness.scenario(versions=versions, **options)


def open_ring(d, size=SIZE, volume=0x400, pan=0, channel=CHANNEL, format=2, spu_size=0):
    words = [size, volume, pan, channel, format]
    if d.version == "2.9.5" and format == VOICE:       # which does not take 0 for four times the size
        spu_size = spu_size or 4 * size
    if d.version < "2.9.3":
        words.pop()
    if d.version >= "2.9.5":
        words.insert(1, spu_size)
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


def open_voices(d, channels=2, volume=0x400, pan=0, **options):
    ring = open_ring(d, SLOT, volume, pan, format=VOICE, **options)
    for slot in range(4):
        for channel in range(channels):
            feed(d, ring, slot, channel)
    return ring


def start_voices(d, ring, channels=2, rate=44100):
    d.cmd(0x3E, ring, 4 * SLOT, 0, rate, channels)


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


# ---- volume and pan ----

STEPS = [(0x400, 0), (0x400, 90), (0x400, 200), (0x400, -90), (341, 45), (7, 0), (0x400, 180), (0x3FF, 360), (0x200, 314), (0, 30),
         (0x100, 135), (0x100, 225), (0x400, 500), (0x400, 270), (0x180, -400), (8, 0), (9, 0)]


@scenario(versions=SINCE_293)
def volume_and_pan(d):
    """0x58 in every output mode and with either pan table, which the ring does not follow."""
    d.start()
    for mode in (0, 1, 2):
        d.cmd(0x0B, mode)
        for table in (0, 1):
            d.cmd(0x53, table)
            ring = open_ring(d, 0x1000, 0x400, 180)
            start_pcm(d, ring, size=0x1000)
            for volume, pan in STEPS:
                d.cmd(0x58, volume, pan)
            d.cmd(0x3C)
            d.ticks(1)


@scenario(versions=SINCE_293)
def volume_at_start(d):
    """The values given when opening, or by 0x58 before the start, hold from the start on; the signs begin anew."""
    d.start()
    ring = open_ring(d, 0x1000, 0x300, 200)
    d.ticks(1)
    start_pcm(d, ring, size=0x1000)
    d.cmd(0x3D)
    d.cmd(0x58, 0x280, 160)
    d.ticks(1)
    start_pcm(d, ring, size=0x1000)
    d.cmd(0x3F)
    start_pcm(d, ring, size=0x1000)
    d.cmd(0x3C)


@scenario(versions=SINCE_293)
def volume_after_pause(d):
    """After 0x3F a change of volume still writes, after 0x3D none does."""
    d.start()
    ring = open_ring(d, 0x1000)
    start_pcm(d, ring, size=0x1000)
    d.cmd(0x3F)
    d.cmd(0x58, 0x200, 90)
    d.cmd(0x09, CHANNEL, 0x300)
    d.cmd(0x3D)
    d.cmd(0x58, 0x300, 10)
    d.cmd(0x09, CHANNEL, 0x200)
    d.cmd(0x3C)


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


@scenario(versions=SINCE_293)
def unlimited_channel(d):
    """Channel 7 has no volume: no scaling, no square."""
    d.start()
    ring = open_ring(d, 0x1000, 0x155, 45, channel=7)
    start_pcm(d, ring, size=0x1000)
    d.cmd(0x58, 0x155, 200)
    d.cmd(0x3C)


# ---- ADPCM ----

@scenario(versions=SINCE_293)
def voices_play(d):
    """Two channels: memory, voices, registers, order, end."""
    d.start()
    d.check("free before", d.cmd(0x4A))
    ring = open_voices(d)
    d.check("free", d.cmd(0x4A))
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)))
    d.ticks(2)
    start_voices(d, ring)
    d.ticks(60)
    d.cmd(0x3D)
    d.ticks(3)
    d.cmd(0x3C)
    d.check("free after", d.cmd(0x4A))
    d.check("voices after", (d.cmd(0x42, 0), d.cmd(0x42, 1)))
    d.ticks(3)


@scenario(versions=SINCE_293)
def voices_mono(d):
    """One channel plays on both sides; two voices are taken all the same."""
    d.start()
    ring = open_voices(d, 1, 0x300, 40)
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)))
    start_voices(d, ring, 1, 22050)
    d.ticks(20)
    d.cmd(0x58, 0x200, 200)
    d.ticks(5)
    d.cmd(0x3C)
    d.ticks(2)


@scenario(versions=SINCE_293)
def voices_rates(d):
    d.start()
    ring = open_voices(d)
    for rate in (48000, 44100, 32000, 11025, 8000, 1, 96000):
        start_voices(d, ring, 2, rate)
        d.ticks(3)
        d.cmd(0x3D)
        d.ticks(2)
    d.cmd(0x3C)


@scenario(versions=SINCE_293)
def voices_position(d):
    """0x5B counts from the start of the first channel's region and goes around."""
    d.start()
    ring = open_voices(d)
    start_voices(d, ring)
    for i in range(20):
        d.ticks(5)
        d.check(f"position {i}", d.cmd(0x5B))
    d.cmd(0x3C)


@scenario(versions=SINCE_293)
def voices_feeding(d):
    """Slots are written again as they have been played."""
    d.start()
    ring = open_voices(d)
    start_voices(d, ring)
    slot = 0
    for _ in range(30):
        d.ticks(4)
        while d.cmd(0x5B) // SLOT != slot:
            for channel in (0, 1):
                feed(d, ring, slot, channel)
            slot = (slot + 1) % 4
    d.check("slot", slot)
    d.cmd(0x3C)


@scenario(versions=SINCE_293)
def voices_pause(d):
    """0x3F keeps the place for the next start, 0x3D does not change what was kept."""
    d.start()
    ring = open_voices(d)
    start_voices(d, ring)
    d.ticks(10)
    d.check("place", d.cmd(0x3F))
    d.ticks(10)
    start_voices(d, ring)
    d.ticks(10)
    d.cmd(0x3D)
    d.ticks(5)
    start_voices(d, ring)
    d.ticks(10)
    d.cmd(0x3C)


@scenario(versions=SINCE_293)
def voices_volume(d):
    d.start()
    ring = open_voices(d)
    for channels in (1, 2):
        start_voices(d, ring, channels)
        for volume, pan in STEPS:
            d.cmd(0x58, volume, pan)
        d.cmd(0x09, CHANNEL, 0x200)
        d.cmd(0x09, CHANNEL, 0x400)
        d.ticks(2)
        d.cmd(0x3D)
        d.ticks(2)
    d.cmd(0x3C)


@scenario(versions=SINCE_293)
def voices_of_the_channel(d):
    """The voices come from the volume channel's range; pausing and stopping by channel does not reach them."""
    d.start()
    d.cmd(0x4E, CHANNEL, 30, 33)
    ring = open_voices(d)
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)))
    start_voices(d, ring)
    d.ticks(5)
    d.cmd(0x16, 1 << CHANNEL)
    d.ticks(5)
    d.cmd(0x17, 1 << CHANNEL)
    d.ticks(5)
    d.cmd(0x3C)
    d.ticks(2)


@scenario(versions=SINCE_293)
def voices_and_stop_all(d):
    """0x18 silences the ring's voices, which stay taken."""
    d.start()
    ring = open_voices(d)
    start_voices(d, ring)
    d.ticks(10)
    d.cmd(0x18)
    d.ticks(3)
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)))
    d.cmd(0x3C)
    d.ticks(2)


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def voices_region_size(d):
    """PAL's second word: the region of each channel."""
    d.start()
    before = d.cmd(0x4A)
    ring = open_ring(d, SLOT, format=VOICE, spu_size=0x2000)
    d.check("taken", before - d.cmd(0x4A))
    for slot in range(4):
        for channel in (0, 1):
            feed(d, ring, slot, channel, 0x2000)
    start_voices(d, ring)
    d.ticks(20)
    d.cmd(0x3C)
    d.ticks(2)


# ---- limits ----

@scenario(versions=("2.9.3", "2.9.5", "2.9.8"))
def refused(d):
    """Each reason, with nothing kept."""
    d.start()
    words = [] if d.version < "2.9.5" else [0x100000] if d.version == "2.9.5" else [0]
    d.check("size 6", d.cmd(0x3B, 6, *words, 0x400, 0, CHANNEL, 2))
    d.check("no IOP memory", d.cmd(0x3B, 0x400000, *words, 0x400, 0, CHANNEL, 2))
    d.check("no sound memory", d.cmd(0x3B, 0x40000, *words, 0x400, 0, CHANNEL, VOICE))
    d.cmd(0x4E, CHANNEL, 5, 5)
    d.check("one voice", d.cmd(0x3B, SLOT, *words, 0x400, 0, CHANNEL, VOICE))
    d.check("voices", (d.cmd(0x42, 0), d.cmd(0x42, 1)))
    d.check("free", d.cmd(0x4A))
    ring = open_ring(d)
    start_pcm(d, ring)
    d.ticks(2)
    d.cmd(0x3C)


@scenario(versions=SINCE_293)
def not_open(d):
    """Stopping and setting the volume of no ring does nothing; the volume is not kept for the next one."""
    d.start()
    d.cmd(0x3D)
    d.cmd(0x58, 0x100, 90)
    ring = open_ring(d, 0x1000)
    start_pcm(d, ring, size=0x1000)
    d.cmd(0x3C)


@scenario(versions=SINCE_293)
def closed_by_shutdown(d):
    d.start()
    ring = open_ring(d, 0x1000)
    start_pcm(d, ring, size=0x1000)
    d.ticks(3)
    d.cmd(1)
    d.start()
    d.check("free", d.cmd(0x4A))
