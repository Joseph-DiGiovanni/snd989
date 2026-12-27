# SPDX-License-Identifier: MIT
"""Loading, linking and unloading banks (docs/spec/40-banks.md)."""
import os
import struct
import tempfile

import makebank as mb
from harness import scenario

# Sectors of a music bank and of a block bank.
DISC = (126459, 123171)


def waves(count, seed=0):
    """Different looping samples of 128 bytes."""
    return [mb.square(period=28 + 4 * ((seed + n) % 40), amplitude=0x1000 + 0x100 * seed + 0x40 * n) for n in range(count)]


def noise(size):
    """One sample of any size, of bytes that never repeat for long."""
    return bytes((i * 13 + (i >> 8) * 7 + (i >> 16)) & 0xFF for i in range(size))


def effects(count=1, release=0, samples=None, **options):
    """A block bank whose sound n loops sample n; `release` is the last field of ADSR2."""
    sounds = [mb.sound([mb.play(mb.tone(n, adsr2=0x1FC0 | release))], flags=1) for n in range(count)]
    return mb.block_bank(sounds, waves(count) if samples is None else samples, **options)


NOTES = mb.track((0, mb.note_on(0, 60, 100)), (0x1000, mb.note_on(0, 64, 100)), (0x1000, mb.end()))


def patched(data, at, *words):
    return data[:at] + struct.pack(f"<{len(words)}I", *words) + data[at + 4 * len(words):]


def sound_memory(d, data, name="samples", at=0x5040):
    d.check(name, bytes(d.sim.spu[at:at + len(data)]) == data, True)


def load(d, data, link=True):
    bank = d.bank(data, link=link)
    d.check("loaded", bank != 0, True)
    return bank


def state(d, name):
    d.check(name + ": last error", d.cmd(0x52))
    d.check(name + ": free sound memory", d.cmd(0x4A))
    d.check(name + ": largest piece", d.cmd(0x4B))


def play(d, bank, index=0):
    return d.cmd(0x11, bank, index, 0x400, 0, 0, 0)


# ---- loading ----

@scenario()
def load_block_bank(d):
    """The samples arrive, the sample addresses move with them, the bank leaves nothing behind."""
    d.start()
    bank = load(d, effects(3))
    state(d, "loaded")
    sound_memory(d, b"".join(waves(3)))
    for i in range(3):
        d.check(f"sound {i}", play(d, bank, i))
    d.ticks(24)
    d.check("unload", d.cmd(6, bank))
    d.ticks(4)
    state(d, "unloaded")


@scenario()
def load_large_from_a_file(d):
    """More than one transfer of the main processor's memory (0x3FFF0 bytes)."""
    d.start()
    data = noise(0x48000)
    bank = load(d, effects(samples=[data]))
    sound_memory(d, data)
    state(d, "loaded")
    d.cmd(6, bank)


@scenario()
def refused_containers(d):
    d.start()
    good = effects()
    for kind in (0, 2, 4, 0xFFFFFFFF):
        d.check(f"kind {kind:#x}", d.bank(patched(good, 0, kind)), 0)
        d.check(f"kind {kind:#x}: last error", d.cmd(0x52), 0)
    state(d, "after")


@scenario()
def no_sound_memory(d):
    """Too large: refused, nothing kept; the next load resets the error."""
    d.start()
    d.check("too large", d.bank(effects(spu_size=0x200000)), 0)
    state(d, "refused")
    bank = load(d, effects())
    state(d, "good one")
    d.check("sound", play(d, bank))
    d.ticks(2)


@scenario()
def allocated_size(d):
    """The header's size counts, in units of 64, not that of the samples."""
    d.start()
    for size in (1, 64, 65, 0x1000):
        bank = load(d, effects(spu_size=size))
        d.check(f"{size}", d.cmd(0x4A))
        d.cmd(6, bank)
        d.check(f"{size} given back", d.cmd(0x4A))


@scenario()
def fixed_address(d):
    """Without flag 4 the samples go where the header says, if that is free."""
    d.start()
    bank = load(d, effects(2, flags=0, spu=0x80000))
    state(d, "at 0x80000")
    d.check("sound", play(d, bank, 1))
    d.ticks(2)
    d.check("taken", d.bank(effects(flags=0, spu=0x80000)), 0)
    state(d, "taken")
    d.cmd(6, bank)
    d.ticks(2)
    d.check("free again", d.bank(effects(flags=0, spu=0x80000)) != 0, True)
    state(d, "free again")


@scenario()
def reused_hole(d):
    """A bank goes to the smallest free piece that holds it."""
    d.start()
    a = load(d, effects(2))
    b = load(d, effects(1))
    c = load(d, effects(3))
    d.cmd(6, a)
    e = load(d, effects(1))
    d.check("in the hole", play(d, e))
    f = load(d, effects(2))
    d.check("behind", play(d, f, 1))
    d.ticks(2)
    state(d, "all")
    for bank in (b, c, e, f):
        d.cmd(6, bank)
    d.ticks(2)
    state(d, "none")


@scenario()
def no_samples(d):
    """An empty part 2: refused."""
    d.start()
    bank = d.bank(mb.block_bank([mb.sound([mb.grain(0)])], []))
    d.check("loaded", bank != 0, False)
    state(d, "after")
    if bank:
        d.check("unload", d.cmd(6, bank))
        state(d, "unloaded")


@scenario()
def little_iop_memory(d):
    """The samples pass in pieces through what memory there is."""
    d.start()
    data = noise(0x30000)
    most = d.sim.call("sysmem", 7)      # QueryMaxFreeMemSize
    d.sim.call("sysmem", 4, 0, most - 0x10000, 0)
    bank = load(d, effects(samples=[data]))
    sound_memory(d, data)
    d.check("sound", play(d, bank))
    d.ticks(2)


# ---- unloading ----

@scenario()
def unload_nothing(d):
    d.start()
    good = load(d, effects())
    at = d.sim.alloc(64)
    for name, words in (("not a bank", [1, 2, 3, 4]), ("a tag alone", [0x6B6C4253, 1, 4, 0])):
        d.sim.write(at, words + [0] * 12)
        d.check(name, d.cmd(6, at))
    d.check("0", d.cmd(6, 0))
    d.check("still there", play(d, good))
    d.ticks(2)


@scenario()
def unload_cuts_effects(d):
    """The volume falls to 0 at once, the key-off comes with the tick, other banks play on."""
    d.start()
    a = load(d, effects(release=0x10))
    b = load(d, effects(release=0x10))
    ha, hb = play(d, a), play(d, b)
    d.ticks(10)
    d.cmd(6, a)
    d.check("gone", d.cmd(0x19, ha))
    d.check("other", d.cmd(0x19, hb))
    d.ticks(10)
    d.cmd(0x15, hb)
    d.ticks(10)


# ---- sequences of their own ----

def held(id, key):
    return mb.group([mb.sequence(mb.track((0, mb.note_on(0, key, 100)), (0x4000, mb.end())), id)], id)


# ---- files ----

class files:
    """A folder with files in the simulator's root, for the time of a `with`."""
    def __init__(self, **contents):
        self.contents = contents

    def __enter__(self):
        self.folder = tempfile.TemporaryDirectory()
        for title, data in self.contents.items():
            with open(os.path.join(self.folder.name, title), "wb") as f:
                f.write(data)
        return os.path.basename(self.folder.name)

    def __exit__(self, *_):
        self.folder.cleanup()


def name(folder, title):
    return f"host:{folder}/{title}".encode() + b"\0"


def file_steps(d):
    """How the files were opened, read and closed so far, without the moves in between."""
    return [(r.what, r.argument, r.result if r.what == 2 else 0) for r in d.sim.trace("file") if r.what != 3]


@scenario(iso=True)
def files_of_the_disc(d):
    """cdrom0: names. The disc has no bank as a file."""
    d.start()
    for title in (b"cdrom0:\\SYSTEM.CNF;1\0", b"cdrom0:\\NOTHING.BNK;1\0"):
        d.check(f"{title}", d.load(2, 0, title), 0)
        d.check(f"{title}: last error", d.cmd(0x52))
        d.check(f"{title} from 0x7000", d.load(2, 0x7000, title), 0)
        d.check(f"{title} from 0x7000: last error", d.cmd(0x52))
    d.check("steps", file_steps(d))


# ---- memory that does not suffice ----

def leave(d, size):
    """Takes all of the IOP's memory but one piece of `size` bytes. Calls of exports then have no stack."""
    gap, piece = d.sim.alloc(size), 0x100000
    while piece >= 0x100:
        try:
            d.sim.alloc(piece)
        except MemoryError:
            piece //= 2
    d.sim.free(gap)


def still_free(d, size):
    try:
        d.sim.free(d.sim.alloc(size))
    except MemoryError:
        return False
    return True


@scenario()
def no_memory_for_a_bank(d):
    d.start()
    data = effects(60)
    leave(d, 0x800)
    d.check("bank", d.bank(data), 0)
    d.check("bank: last error", d.cmd(0x52), 0x102)
    state(d, "after")


@scenario()
def no_memory_for_the_samples(d):
    """The bank itself takes the last piece."""
    d.start()
    data = effects()
    leave(d, 0x100)
    d.check("bank", d.bank(data), 0)
    d.check("bank: last error", d.cmd(0x52), 0x102)
    state(d, "after")
    d.check("free again", still_free(d, 0x100), True)


@scenario(iso=True)
def disc_reads_of_a_block_bank(d):
    d.start()
    _, block = DISC
    bank = d.load(3, block, 0)
    d.cmd(8)
    d.check("sound", play(d, bank))
    d.ticks(60)


@scenario(iso=True)
def disc_reads_with_streaming_on(d):
    """With command 0x2A the reads are cut into halves of its buffer."""
    d.start()
    _, block = DISC
    d.check("disc", d.cmd(0x2A, 1, 0x2000, 1, 1))
    bank = d.load(3, block, 0)
    d.cmd(8)
    d.check("sound", play(d, bank))
    d.ticks(10)


@scenario(iso=True)
def disc_byte_reader(d):
    """Export 98 at every kind of place and size."""
    d.start()
    music, _ = DISC
    at = d.sim.alloc(0x3000)
    for sector, offset, size in ((0, 0, 32), (0, 100, 5000), (0, 2047, 2), (1, 0, 2048), (1, 0, 4096),
                                 (0, 4100, 10), (3, 0, 4097), (0, 1, 2048)):
        d.check(f"{sector} {offset} {size}", d.sim.call("snd989", 98, music + sector, offset, size, at))
        d.check(f"{sector} {offset} {size}: data", bytes(d.sim.ram[at:at + size]))
