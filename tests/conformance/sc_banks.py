# SPDX-License-Identifier: MIT
"""Loading, linking and unloading banks (docs/spec/40-banks.md)."""
import os
import struct
import tempfile

import makebank as mb
from harness import SINCE_293, scenario

# Sectors of a music bank and of a block bank.
DISC = {"2.6.8": (126459, 123171), "2.8.2": (6863, 38210), "2.9.3": (771764, 771966), "2.9.8": (477618, 417181), "3.0.0": (694514, 683717), "3.0.1": (694514, 683717)}
SEQUENCES_AT = {"2.6.8": 0x863C0, "2.8.2": 0x5AB78, "2.9.3": 0x5AB78, "2.9.8": 0x5AB78, "3.0.0": 0x60B30,
                "3.0.1": 0x60B30}       # where the third part of that music bank begins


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


def song(release=0, **options):
    """A music bank whose one group holds two notes for seconds."""
    return mb.music_bank([mb.program([mb.tone(0, adsr2=0x1FC0 | release)])], [NOTES], samples=waves(1), id="SONG", **options)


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


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.4", "3.1.4p24"))
def load_music_bank(d):
    d.start()
    bank = load(d, song())
    state(d, "loaded")
    d.check("group", play(d, bank))
    d.ticks(240)
    d.check("unload", d.cmd(6, bank))
    d.ticks(4)
    state(d, "unloaded")


@scenario(versions=SINCE_293)
def load_unaligned(d):
    """A bank at any multiple of 4, whose parts end anywhere."""
    d.start()
    for shift in (4, 8, 12):
        data = noise(0x200 + 16 * shift)
        file = mb.block_bank([mb.sound([mb.play(mb.tone(0))] * (shift // 4))], [data])
        bank = d.load(0x57, d.ee_data(bytes(shift) + file) + shift)
        d.cmd(8)
        sound_memory(d, data, f"samples {shift}")
        d.check(f"sound {shift}", play(d, bank))
        d.ticks(3)
        d.cmd(6, bank)
        d.ticks(3)


@scenario()
def load_large_from_main_memory(d):
    """More than one transfer of the main processor's memory (0x3FFF0 bytes)."""
    d.start()
    data = noise(0x48000)
    bank = load(d, effects(samples=[data]))
    sound_memory(d, data)
    state(d, "loaded")
    d.cmd(6, bank)


@scenario(versions=SINCE_293)
def load_by_either_service(d):
    """0x57 as a command and on the loading service do the same."""
    d.start()
    at = d.ee_data(effects())
    bank = d.cmd(0x57, at)
    d.check("loaded", bank != 0)
    d.check("sound", play(d, bank))
    d.ticks(2)
    d.check("unknown function", d.load(0x20, at))


@scenario(versions=SINCE_293)
def load_from_iop_memory(d):
    """0x59 copies what it keeps: the caller's memory can go."""
    d.start()
    data = song()
    at = d.sim.alloc(len(data))
    d.sim.write(at, data)
    bank = d.load(0x59, at)
    d.sim.write(at, bytes(len(data)))
    d.sim.free(at)
    d.cmd(8)
    d.check("loaded", bank != 0)
    state(d, "loaded")
    d.check("group", play(d, bank))
    d.ticks(240)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def refused_containers(d):
    d.start()
    good = effects()
    for kind in (0, 2, 4, 0xFFFFFFFF):
        for source in ("ee", "iop"):
            d.check(f"kind {kind:#x} from {source}", d.bank(patched(good, 0, kind), source), 0)
            d.check(f"kind {kind:#x} from {source}: last error", d.cmd(0x52), 0x107 if d.version >= "2.9.13" else 0)
    state(d, "after")


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.4", "3.1.4p24"))
def container_kind_does_not_choose(d):
    """The tag tells the banks apart, not the container's kind."""
    d.start()
    block = load(d, effects(kind=1))
    music = load(d, song(kind=3))
    d.check("block", play(d, block))
    d.check("music", play(d, music))
    d.ticks(4)


@scenario()
def part_count(d):
    """Only a count of exactly 3 has sequences."""
    d.start()
    bank = load(d, patched(song(), 4, 2))
    d.check("group without its sequences", play(d, bank))
    d.cmd(6, bank)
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
    """An empty part 2: refused in US, a bank like others in PAL."""
    d.start()
    bank = d.bank(mb.block_bank([mb.sound([mb.grain(0)])], []))
    d.check("loaded", bank != 0, d.version >= "2.9.5")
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


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.4", "3.1.4p24"))
def shutdown_unloads(d):
    d.start()
    load(d, effects(2))
    bank = load(d, song())
    play(d, bank)
    d.ticks(10)
    d.cmd(1)
    d.start()
    state(d, "started again")


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.4", "3.1.4p24"), skip=("callback",))
def bank_hook(d):
    """Export 107: the game's function hears of every bank that comes and goes; export 110 repeats the block banks."""
    d.start()
    table = d.sim.alloc(8)
    d.sim.write(table, [d.sim.callback(1, args=2), 0])
    d.sim.call("snd989", 107, table)
    block, music = load(d, effects()), load(d, song())
    d.check("refused", d.bank(patched(effects(), 0, 2)), 0)
    d.sim.call("snd989", 110)
    d.cmd(6, block)
    d.cmd(6, 0)
    d.cmd(6, music)
    d.sim.call("snd989", 107, 0)
    load(d, effects())
    d.check("block and music", (d.handle(block), d.handle(music)))
    d.check("calls", [(d.handle(r.a0), r.a1) for r in d.sim.trace("callback")],
            [("#1", 1), ("#2", 1), ("#1", 1), ("#1", 0), ("#2", 0)])


@scenario(skip=("callback",))
def allocator_that_refuses(d):
    """Export 97: another pair of functions is asked for memory, with the purpose; 0 brings the driver's own back."""
    d.start()
    d.sim.call("snd989", 97, d.sim.callback(1, args=2), d.sim.callback(2, args=1))
    d.check("bank", d.bank(effects()), 0)
    d.check("bank: last error", d.cmd(0x52), 0x102)
    d.check("0x39", d.cmd(0x39, 100), 0)
    d.check("ring", d.cmd(0x3B, 0x400, *([0] if d.version >= "2.9.5" else []), 0x400, 0, 2, 2), 0)
    calls = d.sim.trace("callback")
    ring = d.version != "3.1.4p24"
    d.check("asked", [(r.id, r.a1) for r in calls], [(1, 1), (1, 7)] + [(1, 6)] * ring)
    d.check("sizes", [r.a0 for r in calls][1:], [100] + [0x400] * ring)
    d.sim.call("snd989", 97, 0, 0)
    load(d, effects())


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
    if d.version >= "2.9.3":         # 2.8.2 looks at the address, which is a fault
        d.check("-1", d.cmd(6, 0xFFFFFFFF))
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


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.4", "3.1.4p24"))
def unload_releases_music(d):
    """Music that came with its bank is keyed off, not cut. 2.8.2 cuts it."""
    d.start()
    bank = load(d, song(release=0x0C))
    handle = play(d, bank)
    d.ticks(20)
    d.cmd(6, bank)
    d.check("gone", d.cmd(0x19, handle))
    d.ticks(20)


# ---- names and user data ----

NAMES = ["alpha", "beta", "alphb", "ablpha", "a name of sixteen"[:16], "zz"]      # "alpha" and "alphb" share a hash


@scenario(versions=SINCE_293)
def names(d):
    """Names that share a hash, one of full length, and the data by name and by index."""
    d.start()
    load(d, effects(2, name="FIRST", names=[("other", 0), ("beta", 1)], user=[bytes(16)] * 2))
    bank = load(d, effects(len(NAMES), name="SECOND", names=[(n, i) for i, n in enumerate(NAMES)],
                           user=[bytes([0x30 + i]) * 16 for i in range(len(NAMES))]))
    title = struct.unpack("<2I", b"SECOND\0\0")
    at = d.ee_data(bytes(16))

    def look(what, *words):
        d.sim.ee[at:at + 16] = bytes(16)
        d.check(what, d.cmd(0x56, *words, at))
        d.check(f"{what}: data", bytes(d.sim.ee[at:at + 16]))

    for name in NAMES + ["nothing", "alpha2"]:
        words = struct.unpack("<4I", name.encode().ljust(16, b"\0"))
        look(f"{name} by handle", bank, -1, 0, 0, *words)
        look(f"{name} by bank name", 0, -1, *title, *words)
        look(f"{name} anywhere", 0, -1, 0, 0, *words)
    for index in range(len(NAMES)):
        look(f"index {index}", bank, index, 0, 0, 0, 0, 0, 0)


# ---- links ----

@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def not_linked(d):
    """Before command 8 a group has no music."""
    d.start()
    bank = load(d, song(), link=False)
    d.check("before", play(d, bank), 0)
    d.cmd(8)
    d.check("after", play(d, bank) != 0, d.version.music)
    d.ticks(4)


def linked_banks():
    """A bank with two tone sounds, and one with a record of every kind of link to it."""
    programs = [mb.program([mb.tone(n)]) for n in range(4)]
    target = [mb.tone_record(1, 60, vol=100, channel=2, pan=30), mb.tone_record(2, 64, vol=90, channel=3, pan=300, kind=2)]
    own = dict(vol=50, channel=1, pan=10)
    links = [mb.tone_record(3, 40, kind=6, bank="AAAA", index=1, **own), mb.tone_record(3, 50, kind=7, bank="AAAA", index=1, **own),
             mb.tone_record(3, 40, kind=8, bank=1, index=0, **own), mb.tone_record(3, 50, kind=9, bank=1, index=0, **own),
             mb.tone_record(3, 50, kind=10, bank=1, **own), mb.tone_record(3, 52, kind=11, bank=1, **own),
             mb.tone_record(0, 53, kind=12, bank=1, **own), mb.tone_record(1, 55, bank="????", **own),
             mb.tone_record(kind=6, bank="AAAA", index=5), mb.tone_record(kind=6, bank="AAAA", index=2)]
    return (mb.music_bank(programs, records=target, samples=waves(4, 5), id="AAAA", number=1),
            mb.music_bank(programs, records=links, samples=waves(4, 15), id="BBBB", number=2))


@scenario()
def links_between_banks(d):
    """Every kind of link; then the other bank goes."""
    d.start()
    target, linking = linked_banks()
    a, b = load(d, target), load(d, linking)
    for i in range(10):
        d.check(f"record {i}", play(d, b, i))
        d.check(f"record {i} loops", d.cmd(0x1A, b, i))
        d.check(f"record {i} note", d.cmd(0x1C, b, i))
        d.ticks(2)
    d.cmd(0x18)
    d.cmd(6, a)
    d.cmd(8)
    d.check("own", play(d, b, 7))
    for i in range(7):
        d.check(f"record {i}, its bank gone", play(d, b, i), 0)
    d.ticks(2)


@scenario()
def first_bank_of_a_name(d):
    """Of banks with the same id or number the one loaded first is linked."""
    d.start()
    target, linking = linked_banks()
    load(d, target)
    load(d, target)
    b = load(d, linking)
    for i in (0, 2, 5):
        d.check(f"record {i}", play(d, b, i))
        d.ticks(2)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.4", "3.1.4p24"))
def link_keeps_music(d):
    """Command 8 does not disturb what plays."""
    d.start()
    bank = load(d, song())
    handle = play(d, bank)
    d.ticks(5)
    d.cmd(8)
    other = load(d, effects())
    d.ticks(5)
    d.cmd(6, other)
    d.cmd(8)
    d.check("still plays", d.cmd(0x19, handle) == handle, True)
    d.check("only once", play(d, bank), 0)
    d.ticks(5)


# ---- sequences of their own ----

def held(id, key):
    return mb.group([mb.sequence(mb.track((0, mb.note_on(0, key, 100)), (0x4000, mb.end())), id)], id)


def sequences(d, block):
    """Command 0x05 needs a disc and 0x04 a file; this is one of a folder that lives as long as the call."""
    with files(sequences=mb.sequence_file(block)) as folder:
        return d.load(4, 0, name(folder, "sequences"))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), options=dict(root=tempfile.gettempdir()))
def separate_sequences(d):
    """Two groups of two banks: one goes, the other plays on; another with its id takes its place at command 8."""
    d.start()
    banks = [load(d, mb.music_bank([mb.program([mb.tone(0)])], samples=waves(1, n), id=id, records=[mb.music_record(sequence=id)]))
             for n, id in enumerate(("AAAA", "BBBB"))]
    d.check("without music", [play(d, b) for b in banks], [0, 0])
    a, b = (sequences(d, held(id, key)) for id, key in (("AAAA", 60), ("BBBB", 64)))
    d.check("music", [d.handle(a), d.handle(b)], ["#1", "#2"])
    d.check("not linked", [play(d, x) for x in banks], [0, 0])
    d.cmd(8)
    music, sounds = int(d.version.music), [play(d, x) for x in banks]
    d.check("started", [int(h != 0) for h in sounds], [music, music])
    d.ticks(5)
    d.cmd(7, a)
    d.check("one gone", [int(d.cmd(0x19, h) != 0) for h in sounds], [0, music])
    d.check("cannot start", play(d, banks[0]), 0)
    d.ticks(5)
    a = sequences(d, held("AAAA", 72))
    d.cmd(8)
    d.check("new music", play(d, banks[0]) != 0, d.version.music)
    d.ticks(5)
    d.check("the other still", d.cmd(0x19, sounds[1]) != 0, d.version.music)
    d.check("voices", [d.voice(n) for n in d.playing()])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), options=dict(root=tempfile.gettempdir()))
def group_parts_by_record(d):
    """Records of kind 4 play a part of a group; its number may be too high."""
    d.start()
    records = [mb.music_record(kind=4, index=i) for i in (0, 1, 2)]
    bank = load(d, mb.music_bank([mb.program([mb.tone(0)])], samples=waves(1), records=records))
    music = sequences(d, mb.group([mb.sequence(mb.track((0, mb.note_on(0, key)), (0x4000, mb.end()))) for key in (50, 70)]))
    d.cmd(8)
    handles = [play(d, bank, i) for i in range(3)]
    d.check("started", [int(h != 0) for h in handles], [int(d.version.music)] * 2 + [0])
    d.ticks(5)
    d.check("voices", [d.voice(n) for n in d.playing()])
    d.cmd(7, music)
    d.ticks(3)
    d.check("stopped", [d.cmd(0x19, h) for h in handles[:2]] + [d.playing()], [0, 0, []])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), options=dict(root=tempfile.gettempdir()))
def single_sequence(d):
    """A sequence block without a group."""
    d.start()
    bank = load(d, mb.music_bank([mb.program([mb.tone(0)])], samples=waves(1), records=[mb.music_record(kind=4, sequence="ONE ")]))
    music = sequences(d, mb.sequence(mb.track((0, mb.note_on(0, 60)), (0x4000, mb.end())), id="ONE "))
    d.cmd(8)
    h = play(d, bank)
    d.check("started", h != 0, d.version.music)
    d.ticks(5)
    d.cmd(7, music)
    d.check("stopped", d.cmd(0x19, h), 0)
    d.ticks(3)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), options=dict(root=tempfile.gettempdir()))
def shutdown_with_separate_sequences(d):
    d.start()
    bank = load(d, mb.music_bank([mb.program([mb.tone(0)])], samples=waves(1), records=[mb.music_record()]))
    sequences(d, held("TEST", 60))
    sequences(d, held("TEST", 62))
    sequences(d, mb.sequence(mb.track((0, mb.end())), id="ONE "))
    d.cmd(8)
    d.check("started", play(d, bank) != 0, d.version.music)
    d.ticks(5)
    d.cmd(1)
    d.start()
    state(d, "started again")
    d.check("block bank", play(d, load(d, effects())) != 0, True)
    d.ticks(5)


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


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), options=dict(root=tempfile.gettempdir()))
def bank_files(d):
    """0x02 on both services, at the beginning of a file and inside it."""
    d.start()
    with files(first=song(), second=bytes(301) + effects(2)) as folder:
        music = d.load(2, 0, name(folder, "first"))
        d.cmd(8)
        d.check("music", (music != 0, play(d, music) != 0), (True, d.version.music))
        block = d.cmd(2, 301, name(folder, "second"))
        d.check("block", block != 0 and play(d, block, 1) != 0, True)
        d.check("steps", file_steps(d))
        state(d, "loaded")
        d.ticks(10)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), options=dict(root=tempfile.gettempdir()))
def no_such_file(d):
    """0x02 says so in 0x52, 0x04 leaves there what was before."""
    d.start()
    with files(bad=patched(effects(), 0, 2)) as folder:
        d.check("sequences", d.load(4, 0, name(folder, "none")), 0)
        d.check("sequences: last error", d.cmd(0x52), 0)
        d.check("bank", d.load(2, 0, name(folder, "none")), 0)
        d.check("bank: last error", d.cmd(0x52), 0x100)
        d.check("not a bank", d.load(2, 0, name(folder, "bad")), 0)
        d.check("not a bank: last error", d.cmd(0x52), 0x107 if d.version >= "2.9.13" else 0)
        d.check("steps", [s[0] for s in file_steps(d)][-3:], [1, 2, 0])
    state(d, "after")


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), options=dict(root=tempfile.gettempdir()))
def files_that_end_too_soon(d):
    """In the container, in each part, in the header of the sequences and in the sequences."""
    d.start()
    data = song()
    body, samples, music = struct.unpack_from("<I", data, 8)[0], struct.unpack_from("<I", data, 16)[0], struct.unpack_from("<I", data, 24)[0]
    for size in (0, 31, body, body + 40, samples, samples + 100, music, music + 15, music + 16, len(data) - 1):
        with files(short=data[:size]) as folder:
            d.check(f"{size}", d.load(2, 0, name(folder, "short")), 0)
            d.check(f"{size}: last error", d.cmd(0x52), 0x101)
            d.check(f"{size}: free", d.cmd(0x4A))
    with files(short=data[:-1]) as folder:
        for offset in (music, len(data) - 10, len(data)):
            d.check(f"sequences at {offset}", d.load(4, offset, name(folder, "short")), 0)
            d.check(f"sequences at {offset}: last error", d.cmd(0x52), 0x101)
    d.check("a good one", play(d, load(d, song())) != 0, d.version.music)
    d.ticks(4)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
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


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"), options=dict(root=tempfile.gettempdir()))
def no_memory_for_sequences(d):
    """Of a bank, which goes again with its samples, and alone."""
    d.start()
    long = mb.sequence(mb.track((0, mb.end())) + bytes(0x3000))
    data = mb.music_bank([mb.program([mb.tone(0)])], samples=waves(1), music=mb.group([long]))
    leave(d, 0x1000)
    d.check("bank", d.bank(data), 0)
    d.check("bank: last error", d.cmd(0x52), 0x102)
    state(d, "after")
    d.check("alone", sequences(d, long), 0)
    d.check("alone: last error", d.cmd(0x52), 0x102)
    d.check("free again", still_free(d, 0x1000), True)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def little_iop_memory_for_music(d):
    """The samples' buffer is given back before the sequences need the memory."""
    d.start()
    data = mb.music_bank([mb.program([mb.tone(0)])], [NOTES + bytes(0x800)], samples=[noise(0x4000)], id="SONG")
    leave(d, 0x1000)
    bank = load(d, data)
    d.check("group", play(d, bank) != 0, d.version.music)
    d.ticks(4)


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def no_samples_from_iop_memory(d):
    """0x59 with an empty part 2."""
    d.start()
    bank = d.bank(mb.block_bank([mb.sound([mb.grain(0x1E, 0, 0, 1), mb.grain(0, 400)])], []), "iop")
    d.check("loaded", bank != 0, True)
    state(d, "loaded")
    d.cmd(6, bank)
    state(d, "unloaded")


# ---- PAL: the place of the samples, and exports ----

@scenario(versions=("2.9.8",), options=dict(root=tempfile.gettempdir()), iso=True)
def place_of_the_samples(d):
    """The exports 9, 10, 111 and 113 with an address, a size, both or neither."""
    d.start()
    data = effects()
    main, iop = d.ee_data(data), d.sim.alloc(len(data))
    d.sim.write(iop, data)
    with files(bank=data) as folder:
        title = name(folder, "bank")
        at = d.sim.alloc(len(title))
        d.sim.write(at, title)
        for what, words in (("file", (9, at, 0)), ("main memory", (111, main)), ("IOP memory", (113, iop)), ("disc", (10, DISC["2.9.8"][1], 0))):
            for address, size in ((0, 0), (0x100000, 0), (0, 0x90000), (0x123400, 0xA0000)):
                bank = d.sim.call("snd989", *words, address, size)
                d.cmd(8)
                case = f"{what} {address:#x} {size:#x}"
                d.check(case, bank != 0, True)
                d.check(f"{case}: size", d.sim.call("snd989", 118, bank))
                state(d, case)
                d.check(f"{case}: sound", play(d, bank) != 0)
                d.ticks(2)
                d.cmd(6, bank)
                d.ticks(2)
                state(d, f"{case} unloaded")


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def place_of_the_samples_taken(d):
    """An address in use fails; one that the header names is not looked at when another is given."""
    d.start()
    first = load(d, effects(2, flags=0, spu=0x80000))
    at = d.ee_data(effects(flags=0, spu=0x80000))
    d.check("taken", d.sim.call("snd989", 111, at, 0x80000, 0), 0)
    d.check("taken: last error", d.cmd(0x52), 0x103)
    d.check("elsewhere", d.sim.call("snd989", 111, at, 0x90000, 0) != 0, True)
    state(d, "elsewhere")
    d.check("first", play(d, first, 1) != 0, True)
    d.ticks(2)


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.4", "3.1.4p24"))
def size_of_the_samples_too_small(d):
    """The load goes on with the size given; part 2 is sent whole."""
    d.start()
    for data in (effects(3), song()):
        bank = d.sim.call("snd989", 111, d.ee_data(data), 0x100000, 0x40)
        d.check("loaded", bank != 0, True)
        d.check("last error", d.cmd(0x52), 0)
        d.check("size", d.sim.call("snd989", 118, bank), 0x40)
        state(d, "loaded")
        d.cmd(6, bank)
        state(d, "unloaded")


@scenario(versions=("2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.4", "3.1.4p24"))
def packet_for_music(d):
    """0x5C and export 114 with a music bank: by index only; the volume of the flags."""
    d.start()
    bank = load(d, song())
    at = d.sim.alloc(44)
    for flags in (3, 3 | 4, 3 | 8, 3 | 16, 3 | 4 | 8 | 16 | 32 | 64):
        packet = struct.pack("<i4xiih14xhh4sI", bank, 500, 90, 0, 300, 1000, b"\1\2\3\4", flags)
        d.sim.write(at, packet)
        for h in (d.cmd(0x5C, packet), d.sim.call("snd989", 114, at)):
            d.ticks(3)
            d.check(f"flags {flags}", [int(h != 0), [d.voice(n) for n in d.playing()]])
            d.cmd(0x15, h)
            d.ticks(3)


# ---- export 106 ----

@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.4", "3.1.4p24"))
def data_of_a_sound(d):
    """By index and by name, in one bank or, without a bank's name, in all; and what is not found."""
    d.start()
    first = load(d, effects(2, name="FIRST", names=[("one", 1)], user=[b"first 0", b"first 1"]))
    load(d, effects(2, name="SECOND", names=[("one", 0), ("two", 1)], user=[b"second 0", b"second 1"]))
    music = load(d, song())
    at = d.sim.alloc(64)
    for what, bank, title, index, sound in (
            ("index", first, "", 0, ""), ("index before name", first, "", 0, "one"), ("name", first, "", -1, "one"),
            ("bank by name", 0, "SECOND", 1, ""), ("both names", 0, "SECOND", -1, "one"), ("any bank", 0, "", -1, "two"),
            ("first of any bank", 0, "", -1, "one"), ("no such sound", first, "", -1, "two"), ("nowhere", 0, "", -1, "three"),
            ("no such bank", 0, "THIRD", 0, ""), ("index without a bank", 0, "", 0, ""), ("music bank", music, "", 0, "")):
        d.sim.write(at, sound.encode().ljust(16, b"\0") + title.encode().ljust(16, b"\0") + b"\xEE" * 32)
        result = d.sim.call("snd989", 106, bank, at + 16 if title else 0, index & 0xFFFFFFFF, at if sound else 0, at + 32)
        d.check(what, [result, bytes(d.sim.ram[at + 32:at + 64])])


# ---- the disc ----

@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
def disc_reads_of_a_music_bank(d):
    """Which sectors are read, in how many reads, for a bank in three parts."""
    d.start()
    music, _ = DISC[d.version]
    bank = d.load(3, music, 0)
    d.cmd(8)
    state(d, "loaded")
    d.check("group", play(d, bank))
    d.ticks(480)
    d.cmd(6, bank)
    d.ticks(10)
    state(d, "unloaded")


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
def disc_reads_of_a_block_bank(d):
    d.start()
    _, block = DISC[d.version]
    bank = d.load(3, block, 0)
    d.cmd(8)
    d.check("sound", play(d, bank))
    d.ticks(60)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
def disc_byte_offsets(d):
    """A sector less and 2048 bytes more is the same place."""
    d.start()
    music, _ = DISC[d.version]
    for back in (1, 3):
        bank = d.load(3, music - back, 2048 * back)
        d.check(f"back {back}", bank != 0)
        d.cmd(6, bank)
        d.ticks(4)
    if d.version < "3.0.0":         # which go by numbers that are none
        d.check("somewhere else", d.load(3, music, 4))
    d.check("last error", d.cmd(0x52))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
def disc_sequence_file(d):
    """Sequences alone: useless before their bank is there; the sector in the buffer is not read twice."""
    d.start()
    music, _ = DISC[d.version]
    early = d.load(5, music, SEQUENCES_AT[d.version])
    d.check("early", early != 0)
    d.cmd(7, early)
    bank = d.load(3, music, 0)
    d.check("bank", bank != 0)
    late = d.load(5, music, SEQUENCES_AT[d.version])
    again = d.load(5, music, SEQUENCES_AT[d.version])
    d.check("late", late != 0 and again != 0 and late != again)
    d.cmd(7, again)
    d.cmd(7, late)
    d.cmd(8)
    d.check("group", play(d, bank))
    d.ticks(100)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
def disc_errors(d):
    """A read fails in each part of a load; the load after it is good."""
    d.start()
    music, _ = DISC[d.version]
    for sector, error in ((0, 0x30), (1, 0x14), (2, 0x31), (181, 0x15), (182, 0x13)):
        d.sim.cd_fault(music + sector, 1, error, 1)
        d.check(f"fault at {sector}", d.load(3, music, 0))
        d.check(f"fault at {sector}: last error", d.cmd(0x52))
    bank = d.load(3, music, 0)
    d.check("good", bank != 0)
    d.check("good: last error", d.cmd(0x52))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
def disc_reads_with_streaming_on(d):
    """With command 0x2A the reads are cut into halves of its buffer."""
    d.start()
    _, block = DISC[d.version]
    d.check("disc", d.cmd(0x2A, 1, 0x2000, 1, 1))
    bank = d.load(3, block, 0)
    d.cmd(8)
    d.check("sound", play(d, bank))
    d.ticks(10)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "3.0.0", "3.0.1"), iso=True)
def disc_byte_reader(d):
    """Export 98 at every kind of place and size."""
    d.start()
    music, _ = DISC[d.version]
    at = d.sim.alloc(0x3000)
    for sector, offset, size in ((0, 0, 32), (0, 100, 5000), (0, 2047, 2), (1, 0, 2048), (1, 0, 4096),
                                 (0, 4100, 10), (3, 0, 4097), (0, 1, 2048)):
        d.check(f"{sector} {offset} {size}", d.sim.call("snd989", 98, music + sector, offset, size, at))
        d.check(f"{sector} {offset} {size}: data", bytes(d.sim.ram[at:at + size]))
