# SPDX-License-Identifier: MIT
"""Banks from version 2.9.13 on where they differ from 2.9.8 (docs/spec/40-banks.md)."""
import atexit
import os
import struct
import tempfile

import harness
import makebank as mb
from harness import scenario
from sc_banks import effects, play, state

FROM_13 = ("2.9.13",)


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


@scenario(versions=("2.9.13", "3.0.0"))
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


@scenario(versions=("2.9.13", "3.0.0"))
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
