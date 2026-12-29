# SPDX-License-Identifier: MIT
"""Banks of the versions from 3.1.3 on where they differ from 2.9.8 (docs/spec/40-banks.md): block banks of format 3, loads
in pieces, places of the caller's own, and what is left of music banks."""
import atexit
import os
import struct
import tempfile

import harness
import makebank as mb
from harness import scenario
from sc_banks import effects, files, name, patched, play, sound_memory, state

NEW = ("3.1.3", "3.1.4", "3.1.4p24")
FROM_13 = ("2.9.13", "3.1.3", "3.1.4", "3.1.4p24")
# Sectors of banks of effects. Those of 3.1.4 are of the demo on the European disc of Sly 2.
DISC = {"3.1.3": (340384, 359232), "3.1.4": (2181308, 2210097), "3.1.4p24": (826445, 826845)}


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

@scenario(versions=("3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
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


@scenario(versions=("3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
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


@scenario(versions=NEW, skip=("callback",))
def not_a_container(d):
    """0x52 tells a wrong kind of container."""
    d.start()
    catch_errors(d)
    data = effects(1)
    room = d.sim.alloc(len(data))
    for kind in (0, 2, 4):
        bad = patched(data, 0, kind)
        d.sim.write(room, bad)
        for what, load in (("main memory", lambda: d.load(0x57, d.ee_data(bad))), ("IOP", lambda: d.cmd(0x59, room)),
                           ("pieces", lambda: d.load(0x6A, room, len(bad), 0, 0))):
            d.check(f"{kind} {what}", (load(), d.cmd(0x52)), (0, 0x107))
            d.sim.trace()
            records = d.sim.trace("callback")
            d.check("error", [r.a0 for r in records[d.seen:]], [0x54])
            d.seen = len(records)
            d.check("reset", (d.bank(data) != 0, d.cmd(0x52)), (True, 0))


# ---- in pieces ----

@scenario(versions=NEW)
def pieces_of_a_bank(d):
    """Command 0x6A: 0 for a failure, 1 (2 among the samples) for more, else the bank."""
    d.start()
    catch_errors(d)
    data = effects(3)
    parts = struct.unpack_from("<6I", data)
    body, samples = parts[2], parts[4]
    second = 2 if d.version <= "3.1.4" else 1
    for cuts, wanted in (((), []), ((body,), [1]), ((body + 10, samples), [1, 1]), ((samples - 1,), [1]),
                         ((samples + 16,), [second]), ((body, samples, samples + 64, len(data) - 16), [1, 1, second, second]),
                         ((samples + 5, samples + 16), [second, second])):
        for service in "loads", "commands":
            got = pieces(d, data, *cuts, service=service)
            d.check(f"pieces to {cuts}", got[:-1], wanted)
            bank = got[-1]
            d.check("a bank", bank & 0xFFFFFFFF > 0x1000, True)
            sound_memory(d, data[samples:])
            sounds(d, bank)
            d.cmd(6, bank)
            d.ticks(3)
    sent = len(d.sim.trace("voice_trans"))
    bank = pieces(d, data + b"after the end", samples + 32, samples + 64)[-1]
    d.check("more than the bank", bank & 0xFFFFFFFF > 0x1000, True)
    d.check("a transfer for each piece", [r.size for r in d.sim.trace("voice_trans")[sent:]],
            [32, 32, len(data) - samples - 64])
    sound_memory(d, data[samples:])
    d.cmd(6, bank)
    d.check("memory", d.cmd(0x4A), 0x1FAFC0)
    errors(d, "errors")


@scenario(versions=NEW)
def one_load_for_both_services(d):
    """A piece belongs to the load that has begun, whichever service it comes to. Place and size count with the piece
    that brings the first samples."""
    d.start()
    data = effects(3)
    samples = struct.unpack_from("<6I", data)[4]
    room = d.sim.alloc(len(data))
    d.sim.write(room, data)
    for middle in samples - 1, samples:
        d.check("begun", d.load(0x6A, room, 100, 0x100000, 0x800), 1)
        d.check("goes on", d.cmd(0x6A, room + 100, middle - 100), 1)
        d.load(0x6A, room + middle, samples + 16 - middle, 0x140000, 0x1000)
        d.check("taken", 0x1FAFC0 - d.cmd(0x4A), 0x1000)
        bank = d.load(0x6A, room + samples + 16, len(data) - samples - 16, 0, 0)
        d.check("loaded", bank & 0xFFFFFFFF > 0x1000, True)
        sound_memory(d, data[samples:], at=0x140000)
        d.check("taken", 0x1FAFC0 - d.cmd(0x4A), 0x1000)
        d.cmd(6, bank)


@scenario(versions=NEW)
def pieces_without_samples(d):
    """With an empty part 2 one more piece is wanted, which may be of no size."""
    d.start()
    data = mb.block_bank([mb.sound([mb.grain(0)])], [])
    room = d.sim.alloc(len(data))
    d.sim.write(room, data)
    bank = d.load(0x6A, room, len(data), 0, 0)
    if d.version <= "3.1.4":
        d.check("more", bank, 1)
        bank = d.load(0x6A, room, 0, 0, 0)
    d.check("loaded", bank & 0xFFFFFFFF > 0x1000, True)
    d.cmd(6, bank)
    d.check("memory", d.cmd(0x4A), 0x1FAFC0)


@scenario(versions=("3.1.3", "3.1.4"))
def pieces_with_a_rest(d):
    """After a piece that leaves a rest of less than 16 bytes, 3.1.3 and 3.1.4 take only the bytes that fill it up; the load
    wants the others once more."""
    d.start()
    data = effects(3)
    samples = struct.unpack_from("<6I", data)[4]
    room = d.sim.alloc(len(data))
    for rest in 17, 47:
        filled = samples + (rest + 15 & ~15)
        d.sim.write(room, data)
        d.check("a rest", d.load(0x6A, room, samples + rest, 0, 0), 2)
        d.check("the others are lost", d.load(0x6A, room + samples + rest, len(data) - samples - rest, 0, 0), 2)
        bank = d.load(0x6A, room + filled, len(data) - filled, 0, 0)
        d.check("once more", bank & 0xFFFFFFFF > 0x1000, True)
        sound_memory(d, data[samples:])
        d.cmd(6, bank)
        sound_memory(d, data[samples:])


@scenario(versions=("3.1.3",))
def pieces_with_sequences(d):
    """3 while the header of the sequences comes, 4 among their data."""
    d.start()
    catch_errors(d)
    data = song()
    music = struct.unpack_from("<8I", data)[6]
    free = d.sim.call("sysmem", 8)
    for cuts, wanted in (((music,), [2]), ((music + 8,), [3]), ((music + 32,), [4]), ((music + 8, music + 100), [3, 4]),
                         ((music, music + 100, music + 104), [2, 4, 4])):
        got = pieces(d, data, *cuts)
        d.check(f"pieces to {cuts}", (got[:-1], got[-1] & 0xFFFFFFFF > 0x1000), (wanted, True))
        d.cmd(8)
        errors(d, "linked")
        d.cmd(6, got[-1])
        d.check("memory", (d.cmd(0x4A), free - d.sim.call("sysmem", 8)), (0x1FAFC0, 0))


@scenario(versions=("3.1.4p24",))
def pieces_of_any_size(d):
    """Pre-release 24 of 3.1.4 takes pieces that end anywhere among the samples, if each brings the bytes that the last
    one lacks of 16."""
    d.start()
    data = effects(3)
    samples = struct.unpack_from("<6I", data)[4]
    for cuts in ((samples + 17,), (samples + 1, samples + 30, samples + 45), (samples + 100, samples + 201)):
        got = pieces(d, data, *cuts)
        d.check(f"pieces to {cuts}", got[:-1], [1] * len(cuts))
        sound_memory(d, data[samples:])
        sounds(d, got[-1])
        d.cmd(6, got[-1])
        d.ticks(3)


@scenario(versions=NEW)
def pieces_given_up(d):
    """An address of 0 ends a load at any point and gives back all it had."""
    d.start()
    catch_errors(d)
    data = effects(1, samples=[mb.square(frames=1200)])
    parts = struct.unpack_from("<6I", data)
    free = d.sim.call("sysmem", 8)
    for cut in (parts[2], parts[2] + 20, parts[4], parts[4] + 4096):
        room = d.sim.alloc(cut)
        d.sim.write(room, data[:cut])
        d.check(f"begun to {cut}", d.load(0x6A, room, cut, 0, 0) in (1, 2), True)
        d.sim.free(room)
        d.check("given up", d.load(0x6A, 0, 0, 0, 0), 0)
        d.check("memory", (d.cmd(0x4A), d.sim.call("sysmem", 8) - free), (0x1FAFC0, 0))
    d.check("nothing to give up", d.load(0x6A, 0, 0, 0, 0), 0)
    bank = pieces(d, data, parts[4] + 4096)[-1]
    sounds(d, bank)
    errors(d, "errors")


@scenario(versions=NEW)
def pieces_without_the_hook(d):
    """The game is not told of a bank that came in pieces, but of its end; the last error is not reset."""
    d.start()
    d.sim.write(at := d.sim.alloc(8), [d.sim.callback(2, args=2), 0])
    export(d, 107, at)
    data = effects(1)
    d.cmd(0x59, d.sim.alloc(32))        # not a container
    bank = pieces(d, data)[0]
    d.check("not called", len(d.sim.trace("callback")), 0)
    d.check("last error", d.cmd(0x52), 0x107)
    d.cmd(6, bank)
    d.check("called", [(r.a0 == bank & 0xFFFFFFFF, r.a1) for r in d.sim.trace("callback")], [(True, 0)])


@scenario(versions=NEW)
def pieces_to_a_place(d):
    """An address and a size for the samples, on the loading service and by export 129."""
    d.start()
    catch_errors(d)
    data = effects(1)
    size = struct.unpack_from("<6I", data)[5]
    room = d.sim.alloc(len(data))
    d.sim.write(room, data)
    whole = 0x1FAFC0
    for place, taken, wanted in (((0x100000, 0), size, []), ((0x100000, 0x1000), 0x1000, []), ((0, 0x2000), 0x2000, []),
                                 ((0x100000, 16), 64, [(0x69, 16, size)])):
        for how in "loads", "export":
            bank = d.load(0x6A, room, len(data), *place) if how == "loads" else \
                export(d, 129, room, len(data), *place, 0)
            errors(d, f"errors at {place}", *wanted)
            d.check("taken", whole - d.cmd(0x4A), taken)
            sound_memory(d, data[-size:], at=place[0] or 0x5040)
            d.check("size", export(d, 118, bank), place[1] or size)
            d.cmd(6, bank)
            d.check("given back", d.cmd(0x4A), whole)
    d.check("not free", d.load(0x6A, room, len(data), 0x5000, 0), 0)
    d.check("reason", d.cmd(0x52), 0x103)
    errors(d, "errors", 0x23, (0x1B, size, 0x5000), 0x12)
    d.check("memory", d.cmd(0x4A), whole)


@scenario(versions=("3.1.4", "3.1.4p24"), iso=disc, options=dict(root=tempfile.gettempdir()))
def sound_memory_of_the_caller(d):
    """The last argument of exports 9, 10, 111, 113 and 129: the sound chip's memory is the caller's, neither taken nor
    given back."""
    d.start()
    catch_errors(d)
    data = effects(1)
    size = struct.unpack_from("<6I", data)[5]
    main, room = d.ee_data(data), d.sim.alloc(len(data))
    d.sim.write(room, data)
    whole = 0x1FAFC0
    mine = d.cmd(0x47, 0x1000)
    for place in (mine, 0x3000):        # one that nobody could have been given
        for ordinal, words in ((111, (main,)), (113, (room,)), (129, (room, len(data)))):
            bank = export(d, ordinal, *words, place, 0, 1)
            d.check(f"loaded by {ordinal}", bank != 0, True)
            d.check("free", d.cmd(0x4A), whole - 0x1000)
            sound_memory(d, data[-size:], at=place)
            sounds(d, bank)
            d.cmd(6, bank)
            d.check("still taken", d.cmd(0x4A), whole - 0x1000)
    with files(bank=data) as folder:
        title = name(folder, "bank")
        d.sim.write(at := d.sim.alloc(len(title)), title)
        for words in (9, at, 0), (10, 20, 0):
            bank = export(d, *words, mine, 0, 1)
            d.check(f"loaded by {words[0]}", (bank != 0, d.cmd(0x4A)), (True, whole - 0x1000))
            d.cmd(6, bank)
            d.check("still taken", d.cmd(0x4A), whole - 0x1000)
    data = effects(1, flags=0, spu=0x3000)      # the place in the header counts as well
    d.sim.write(room, data)
    bank = export(d, 113, room, 0, 0, 1)
    d.check("at the header's place", (bank != 0, d.cmd(0x4A)), (True, whole - 0x1000))
    sound_memory(d, data[-size:], at=0x3000)
    d.cmd(6, bank)
    d.check("still taken", d.cmd(0x4A), whole - 0x1000)
    errors(d, "errors")


@scenario(versions=NEW, options=dict(other_fault=harness.EE_DATA + 1000))
def main_memory_that_can_not_be_read(d):
    """A bank whose fetch from the main processor is refused: the container, the body, the samples."""
    d.start()
    catch_errors(d)
    data = effects(4)
    parts = struct.unpack_from("<6I", data)
    fault = harness.EE_DATA + 1000
    for what, at, wanted in (("container", 0, [(0xE, 0x101)]), ("body", parts[2] + 16, [(0x11, 0x101)]),
                             ("samples", parts[4] + 64, [(0xE, 0x101)])):
        begin = fault - at & ~15
        d.sim.ee[begin:begin + len(data)] = data
        d.check(what, (d.load(0x57, begin), d.cmd(0x52)), (0, 0x101))
        errors(d, "errors", *wanted)
        d.check("sound memory", d.cmd(0x4A), 0x1FAFC0)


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


@scenario(versions=("3.1.3",))
def old_group_is_not_announced(d):
    """The hook hears nothing of a bank that is refused for its group. In pieces only 0x79 is reported, and the load can
    be given up."""
    d.start()
    catch_errors(d)
    d.sim.write(at := d.sim.alloc(8), [d.sim.callback(2, args=2), 0])
    export(d, 107, at)
    for source in "ee", "iop":
        d.check("refused", d.bank(song(1), source, link=False), 0)
        errors(d, "errors", 0x79, 0x13)
    d.check("in pieces", (pieces(d, song(1)), d.cmd(0x52)), ([0], 0x107))
    errors(d, "error", 0x79)
    d.check("given up", d.load(0x6A, 0, 0, 0, 0), 0)
    d.check("hook", [r.id for r in d.sim.trace("callback") if r.id == 2], [])
    d.check("sound memory", d.cmd(0x4A), 0x1FAFC0)
    sounds(d, pieces(d, effects(1))[0])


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


@scenario(versions=("3.1.4", "3.1.4p24"), music=False)
def music_banks_without_sequences(d):
    """The third part of a bank is left out with error 0x82; the rest loads and can not be played."""
    d.start()
    catch_errors(d)
    for title, data in ("single", song(single=True)), ("group", song()), ("old group", song(1)):
        bank = d.bank(data, link=False)
        d.check(title, bank != 0, True)
        errors(d, "errors", 0x82)
        d.cmd(8)
        errors(d, "link", (0x5A, struct.unpack("<I", b"SONG")[0]))
        d.check("starts", play(d, bank), 0)
        d.cmd(6, bank)
        d.check("sound memory", d.cmd(0x4A), 0x1FAFC0)
    data = song()
    d.check("in pieces", pieces(d, data, len(data) - 100), [0, 0])
    errors(d, "errors", 0x82, 0x82)
    d.check("given up", (d.load(0x6A, 0, 0, 0, 0), d.cmd(0x4A)), (0, 0x1FAFC0))
    d.check("sequence files", (d.load(4, 0, b"x\0\0\0"), d.cmd(5, 100, 0)), (0, 0))
    errors(d, "no errors")


@scenario(versions=("2.9.13", "3.0.0", "3.1.3", "3.1.4", "3.1.4p24"))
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

@scenario(versions=("3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"), iso=disc, skip=("callback",))
def loads_from_sectors(d):
    """Commands 0x03 and 0x05, export 10 with a place, and the hook after a load and by export 110."""
    d.start()
    catch_errors(d)
    d.sim.write(at := d.sim.alloc(8), [d.sim.callback(2, args=2), 0])
    export(d, 107, at)
    first = d.load(3, 20, 0)
    second = export(d, 10, 18, 4096, 0x100000, 0)       # and from 3.1.4 on an argument that is not 0 by chance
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


@scenario(versions=NEW)
def pieces_without_memory(d):
    """The errors of a load in pieces: no memory for the body, none in the sound chip."""
    d.start()
    catch_errors(d)
    data = effects(1)
    size = struct.unpack_from("<6I", data)[3]
    room = d.sim.alloc(len(data))
    refuse = d.sim.callback(3, 0, 3)
    export(d, 97, refuse, 0)
    d.sim.write(room, data)
    d.check("refused", (d.load(0x6A, room, len(data), 0, 0), d.cmd(0x52)), (0, 0x102))
    d.check("asked", [(r.a0, r.a1) for r in d.sim.trace("callback") if r.id == 3], [(size, 1)])
    errors(d, "errors", (0xF, size))
    export(d, 97, 0, 0)
    d.cmd(0x47, 0x1FAFC0)
    d.check("refused", (d.load(0x6A, room, len(data), 0, 0), d.cmd(0x52)), (0, 0x103))
    errors(d, "errors", (0x20, 128), (0x1A, 128), 0x12)
    d.cmd(0x49, 0x5040, 0x1FAFC0)
    d.check("and then", d.load(0x6A, room, len(data), 0, 0) != 0, True)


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


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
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


@scenario(versions=NEW, options=dict(root=tempfile.gettempdir()))
def files_that_end_too_soon(d):
    """0x0E and 0x11 say why with 0x101."""
    d.start()
    catch_errors(d)
    data = effects(2)
    parts = struct.unpack_from("<6I", data)
    for size, code in (10, 0xE), (parts[2] + 40, 0x11), (parts[4] + 100, 0xE):
        with files(short=data[:size]) as folder:
            d.check(f"{size}", (d.load(2, 0, name(folder, "short")), d.cmd(0x52)), (0, 0x101))
            errors(d, "error", (code, 0x101))
