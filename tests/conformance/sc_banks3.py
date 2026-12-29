# SPDX-License-Identifier: MIT
"""Banks of the versions from 3.1.3 on where they differ from 2.9.8 (docs/spec/40-banks.md): block banks of format 3, loads
in pieces, and what is left of music banks."""
import atexit
import os
import struct
import tempfile

import harness
import makebank as mb
from harness import scenario
from sc_banks import effects, files, name, patched, play, sound_memory, state

NEW = ("3.1.3",)
FROM_13 = ("2.9.13", "3.1.3")
# Sectors of banks of effects
DISC = {"3.1.3": (340384, 359232)}


def group(parts, id="SONG", version=2):
    """A group block whose version is the s16 at +4."""
    block = mb.group(parts, id)
    return block[:4] + struct.pack("<h", version) + block[6:]


def song(version=2, single=False, **options):
    notes = mb.track((0, mb.note_on(0, 60, 100)), (480, mb.end()))
    part = mb.sequence(notes, "SONG", "SONG" if single else 0)
    return mb.music_bank([mb.program([mb.tone(0)])], music=part if single else group([part], version=version),
                         records=[mb.music_record(sequence="SONG")], id="SONG", **options)


def catch_errors(d):
    d.sim.call("snd989", 100, d.sim.callback(1))
    d.seen = 0


def errors(d, name, *expected):
    """The errors since the last call of this, each (code, number, number)."""
    records = d.sim.trace("callback")
    d.check(name, [(r.a0, r.a1, r.a2) for r in records[d.seen:] if r.id == 1],
            [(*e, 0, 0)[:3] if isinstance(e, tuple) else (e, 0, 0) for e in expected])
    d.seen = len(records)


def export(d, ordinal, *arguments):
    return harness.signed(d.sim.call("snd989", ordinal, *arguments))


def pieces(d, data, *cuts, service="loads", place=(0, 0)):
    """Loads data with command 0x6A in pieces that end at `cuts` and at the end; the results."""
    out, room = [], d.sim.alloc(len(data))
    for begin, end in zip((0, *cuts), (*cuts, len(data))):
        d.sim.write(room, data[begin:end])
        out.append(d.load(0x6A, room, end - begin, *place) if service == "loads" else d.cmd(0x6A, room, end - begin))
    d.sim.free(room)
    return out


def sounds(d, bank):
    d.cmd(8)
    h = play(d, bank)
    d.ticks(2)
    d.check("sounds", d.voice(0, "phase") if d.playing() else None)
    d.check("one voice", d.playing(), [0])
    d.cmd(0x15, h)
    d.ticks(3)


# ---- from an image of our own ----

_image = None


def disc():
    """The path of an image with a bank of effects at sector 20, one of music at 40 and sequences at 60, made once."""
    global _image
    if _image is None:
        handle, _image = tempfile.mkstemp(suffix=".iso", prefix="banks-")
        with os.fdopen(handle, "wb") as f:
            f.truncate(100 * 2048)
            part = mb.sequence(mb.track((0, mb.end())), "SONG", "MORE")
            for sector, data in ((20, effects(4)), (40, song()), (60, mb.sequence_file(group([part], "MORE")))):
                f.seek(sector * 2048)
                f.write(data)
        atexit.register(os.unlink, _image)
    return _image


# ---- the format ----

@scenario(versions=("3.0.0", "3.0.1", "3.1.3"))
def format_number(d):
    """The number after "SBlk": below 2 is refused before the samples are read; others are not told apart."""
    d.start()
    catch_errors(d)
    data = effects(2)
    at = struct.unpack_from("<I", data, 8)[0] + 4
    for number in (0, 1, 2, 3, 4, 0xFFFFFFFF):
        sent = len(d.sim.trace("voice_trans"))
        bank = d.bank(patched(data, at, number))
        d.check(f"{number} from main memory", bank != 0, number >= 2)
        d.check("last error", d.cmd(0x52), 0)
        errors(d, "errors", *([0x71] if number < 2 else []))
        d.check("memory", d.cmd(0x4A) == 0x1FAFC0, bank == 0)
        d.check("samples", len(d.sim.trace("voice_trans")) > sent, bank != 0)
        if bank:
            d.cmd(6, bank)
            bank = d.bank(patched(data, at, number), "iop")
            d.check(f"{number} from IOP memory", bank != 0, True)
            d.cmd(6, bank)
        errors(d, "no errors")


@scenario(versions=("3.0.0", "3.0.1", "3.1.3"))
def grain_data(d):
    """The tone of a grain lies where its argument says, and gets the address of its sample. The upper half of the delay
    is not read."""
    d.start()
    data = bytearray(effects(2))
    at = 24
    grains, tones = struct.unpack_from("<2I", data, at + 0x20)[0], struct.unpack_from("<I", data, at + 0x34)[0]
    words = [struct.unpack_from("<Ii", data, at + grains + 8 * i) for i in range(2)]
    d.check("grains", words, [(0x01000000, 0), (0x01000018, 0)])
    struct.pack_into("<IhH", data, at + grains, 0x01000018, 0, 0x55AA)      # the first sound plays the second tone
    struct.pack_into("<IhH", data, at + grains + 8, 0x01000000, 3, 0x7FFF)
    bank = d.bank(bytes(data))
    for i, sample in enumerate((0x5040 + 128, 0x5040)):
        since = d.sim.time
        h = play(d, bank, i)
        d.ticks(6)
        starts = [r.value for r in d.sim.trace("set_addr") if r.time >= since and r.register == "SSA"]
        d.check(f"sound {i}", starts, [sample])
        d.check("its voice", d.voice(0))
        d.cmd(0x15, h)
        d.ticks(2)


# ---- music ----

@scenario(versions=("3.1.3",))
def music_banks(d):
    """A bank with sequences loads if they are a single one or a group of format 2, and can be linked and unloaded, but
    starts nothing."""
    d.start()
    catch_errors(d)
    for title, data in (("single", song(single=True)), ("group", song())):
        for source in "ee", "iop":
            bank = d.bank(data, source)
            d.check(f"{title} from {source}", bank != 0, True)
            d.check("loops", d.cmd(0x1A, bank, 0), 1)
            d.check("starts", (play(d, bank), d.cmd(0x5C, struct.pack("<i12xi24xI", bank, 0, 3))), (0, 0))
            d.cmd(6, bank)
            d.check("memory", d.cmd(0x4A), 0x1FAFC0)
    errors(d, "errors")
    for source in "ee", "iop":
        d.check("old group", (d.bank(song(1), source), d.cmd(0x52)), (0, 0x107))
        errors(d, "refused", 0x79, 0x13)
        d.check("memory", d.cmd(0x4A), 0x1FAFC0)
    d.check("below 0", d.bank(song(-1)), 0)
    errors(d, "refused", 0x79, 0x13)
    data = bytearray(song())
    data[data.index(b"MMID"):data.index(b"MMID") + 4] = b"ABCD"
    bank = d.bank(bytes(data))
    d.check("neither kind", bank != 0, True)
    errors(d, "not found", (0x5A, struct.unpack("<I", b"SONG")[0]))
    d.cmd(6, bank)
    d.check("memory", d.cmd(0x4A), 0x1FAFC0)


@scenario(versions=("3.1.3",), options=dict(root=tempfile.gettempdir()))
def sequence_files(d):
    """Commands 0x04 and 0x07 still work on sequences, which nothing can play. A group of format 1 is refused."""
    d.start()
    catch_errors(d)
    part = mb.sequence(mb.track((0, mb.end())), "SONG", "MORE")
    free = d.sim.call("sysmem", 8)
    with files(good=mb.sequence_file(group([part], "MORE")), single=mb.sequence_file(part),
               old=mb.sequence_file(group([part], "MORE", 1))) as folder:
        for title in ("good", "single"):
            sequence = d.load(4, 0, name(folder, title))
            d.check(title, sequence != 0, True)
            errors(d, "no bank for it", (0x5B, struct.unpack("<I", b"SONG")[0]))
            d.cmd(7, sequence)
            d.check("memory", d.sim.call("sysmem", 8) - free, 0)
        d.check("old", (d.cmd(4, 0, name(folder, "old")), d.cmd(0x52)), (0, 0x107))
        errors(d, "refused", 0x79)
    d.check("memory", d.sim.call("sysmem", 8) - free, 0)


@scenario(versions=("2.9.13", "3.0.0", "3.1.3"))
def tones_do_not_play(d):
    """A music bank without sequences loads; its records start nothing."""
    d.start()
    bank = d.bank(mb.music_bank([mb.program([mb.tone(0)])], records=[mb.tone_record()]))
    d.check("loaded", bank != 0, True)
    state(d, "loaded")
    d.check("starts", play(d, bank), 0)
    d.check("first bank", d.cmd(0x11, -1, 0, 0x400, 0, 0, 0), 0)
    d.cmd(6, bank)
    d.check("memory", d.cmd(0x4A), 0x1FAFC0)


# ---- from the disc, and what goes wrong ----

@scenario(versions=("3.0.0", "3.0.1", "3.1.3"), iso=disc, skip=("callback",))
def loads_from_sectors(d):
    """Commands 0x03 and 0x05, export 10 with a place, and the hook after a load and by export 110."""
    d.start()
    catch_errors(d)
    d.sim.write(at := d.sim.alloc(8), [d.sim.callback(2, args=2), 0])
    export(d, 107, at)
    first = d.load(3, 20, 0)
    second = export(d, 10, 18, 4096, 0x100000, 0)
    d.check("loaded", (first != 0, second != 0), (True, True))
    sound_memory(d, effects(4)[-512:], at=0x100000)
    export(d, 110)
    calls = [(r.a0 == first & 0xFFFFFFFF, r.a0 == second & 0xFFFFFFFF, r.a1) for r in d.sim.trace("callback") if r.id == 2]
    d.check("hook", calls, [(True, False, 1), (False, True, 1)] * 2)
    d.seen = len(d.sim.trace("callback"))
    music = d.cmd(3, 40, 0)
    if d.version == "3.1.3":
        d.check("music", music != 0, True)
        sequences = d.load(5, 60, 0)
        d.check("sequences", sequences != 0, True)
        errors(d, "no errors")
        d.cmd(7, sequences)
    d.check("reads", [(r.sector, r.count) for r in d.sim.trace("cd_read")])
    d.cmd(6, music)
    d.cmd(1)


# ---- the disc ----

@scenario(versions=NEW, iso=True)
def banks_of_the_disc(d):
    """Two of the game's banks, some of their sounds, and one of them in pieces."""
    d.start()
    first, second = DISC[d.version]
    banks = [d.load(3, first, 0)]
    d.check("loaded", (banks[0] != 0, d.cmd(0x52)), (True, 0))
    d.check("free", d.cmd(0x4A))
    d.cmd(8)
    for i in range(0, 180, 7):
        h = d.cmd(0x11, banks[0], i, 0x400, -1, 0, 0)
        d.ticks(12)
        d.check(f"sound {i}", (d.cmd(0x19, h) != 0 if h else None, d.playing()))
        d.cmd(0x15, h) if h else None
    d.cmd(0x18)
    d.cmd(6, banks[0])
    d.check("free again", d.cmd(0x4A), 0x1FAFC0)
    bank = d.cmd(3, second, 0)
    d.check("the other", bank != 0, True)
    d.check("records", d.sim.words(d.sim.words(bank + 0x1C, 1)[0], 2))


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def waits_for_a_channel(d):
    """With both transfer channels taken a load waits until one is given back; commands go on meanwhile."""
    d.start()
    data = effects(1)
    at = d.ee_data(data)
    d.check("channels", [export(d, 88) for _ in range(2)], [0, 1])
    call = d.sim.rpc_start(harness.LOADS, 0x57, [at], 4)
    d.ticks(20)
    d.check("waits", d.sim.rpc_poll(call) is None, True)
    export(d, 89, 1)
    before = d.sim.time
    d.sim.rpc_result(call)
    d.check("within 34 ms", d.sim.time - before < 0.034, True)
    d.check("transfer", [(r.channel, r.size) for r in d.sim.trace("voice_trans")],
            [(1, len(data) - struct.unpack_from("<6I", data)[4])])
