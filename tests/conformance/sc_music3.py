# SPDX-License-Identifier: MIT
"""Music in the build of 3.1.7 that has it, and in part in 3.0.0, where it differs from 2.9.8 (docs/spec/50-midi.md, "3.0.0"
and "3.1.7 with music"). The
scenarios of sc_midi.py hold too."""
import functools
import struct
import tempfile

import harness
import makebank as mb
import sc_library as library
from sc_banks import files, name
from sc_banks3 import catch_errors, disc, errors, export
from sc_midi import KEY, LONG, SLOW, bank, control, end, key_ons, off, on, play, playing, program, script, ticks_of, tone

scenario = functools.partial(harness.scenario, versions=("3.1.7m",))
WITH_3_0 = ("3.0.0", "3.0.1", "3.1.7m")
FREE = 0x1FAFC0


def with_group_version(data, version):
    data = bytearray(data)
    struct.pack_into("<h", data, data.index(b"MMID") + 4, version)
    return bytes(data)


# ---- the format ----

@scenario()
def version_of_a_group(d):
    """The s16 at +4 of a group has to be 2 or more; that of a sequence block is not looked at."""
    d.start()
    catch_errors(d)
    music = bank([on() + end()])
    for version in (-1, 0, 1, 2, 3, 0x7FFF):
        at = d.bank(with_group_version(music, version), link=False)
        d.check(f"version {version}", (at != 0, d.cmd(0x52)), (True, 0) if version >= 2 else (False, 0x107))
        errors(d, "errors", *([0x79, 0x13] if version < 2 else []))
        if at:
            d.cmd(6, at)
        d.check("memory", d.cmd(0x4A), FREE)
    for alone in (False, True):
        for version in (1, 0x7F):
            data = bytearray(bank([on() + end()], kind=4 if alone else 5, alone=alone))
            data[data.index(b"MID ") + 4] = version
            play(d, bytes(data), start=False)
            d.ticks(3)
            d.check("sounds", ticks_of(d), [1])


@scenario()
def where_the_events_begin(d):
    """The offset at +0x18 counts; the byte at 0xE4 of a part is set to 0, that of a lone sequence is not."""
    d.start()
    track = on(100) + end()
    for gap, alone, first in ((0, False, 1), (0, True, 19), (16, False, 19), (16, True, 19)):
        data = bytearray(bank([track], kind=4 if alone else 5, alone=alone))
        if gap:
            moved = bank([bytes(gap) + track], kind=4 if alone else 5, alone=alone)
            data = bytearray(moved)
            struct.pack_into("<I", data, data.index(b"MID ") + 0x18, 0xE4 + gap)
        play(d, bytes(data), start=False)
        d.ticks(25)
        d.check(f"first note, {gap} {alone}", ticks_of(d), [first])


# ---- playing ----

def squared(x):
    return x * x // 127


def level(velocity, channel, tones, instrument, sound):
    a = 258 * squared(velocity * channel // 127) * squared(tones) // 127
    return min(a * squared(instrument) // 127 * squared(sound) // 127, 0x7FFE)


@scenario()
def levels(d):
    """Each volume is squared by itself, but velocity and the channel's volume as one."""
    d.start()
    d.cmd(0xB, 1)
    for velocity, channel, tones, instrument, record, volume in (
            (77, 90, 60, 80, 113, 700), (127, 127, 127, 127, 127, 1024), (127, 127, 127, 127, 127, 3000), (1, 127, 127, 127, 127, 1024),
            (100, 100, 100, 100, 100, 1000), (90, 12, 127, 33, 127, 555)):
        programs = [mb.program([tone(volume=tones)], instrument)]
        events = control(0, 7, channel) + on(velocity=velocity) + end()
        play(d, bank([events], volume=record, programs=programs), start=False, volume=volume)
        d.ticks(3)
        v = d.voice(d.playing()[0])
        wanted = level(velocity, channel, tones, instrument, min(volume * record >> 10, 127)) >> 1
        d.check("volume", (v["volume_left"], v["volume_right"]), (wanted, wanted))
        d.cmd(0x1B, d.h, 300, 0)
        wanted = level(velocity, channel, tones, instrument, 300 * record >> 10) >> 1
        d.check("set", d.voice(d.playing()[0])["volume_left"], wanted)


@scenario()
def end_met_twice_in_a_tick(d):
    """Ends the sequence with error 0x80, however often it is to be repeated and although time passes in it."""
    d.start()
    catch_errors(d)
    for kind, times, pulses in ((5, 0, 0), (4, 0, 0), (4, 128, 5), (4, 200, 5), (4, 0, 2), (4, 2, 0), (4, 1, 0)):
        play(d, bank([on(pulses) + off(0) + end(0)], kind=kind, times=times), start=False)
        d.ticks(40)
        d.check(f"{kind} {times} {pulses}: notes", key_ons(d))
        playing(d, False)
        errors(d, "errors", *([0x80] if times != 1 else []))
    play(d, bank([on(12) + off(0) + end(0)], kind=4, times=0), start=False)
    d.ticks(300)
    playing(d, True)
    errors(d, "none with time enough")


@scenario(versions=WITH_3_0)
def ramps_by_speed(d):
    """Mode 4 of 0x22: the time is that for 127."""
    d.start()
    for first, goal in ((1024, 0), (1024, 512), (300, 1024)):
        play(d, bank([on() + end()], kind=4), start=False, volume=first)
        d.ticks(3)
        d.cmd(0x22, d.h, goal, 240, 4)
        seen = [d.voice(d.playing()[0])["volume_left"]]
        for _ in range(250):
            d.ticks(1)
            seen.append(d.voice(d.playing()[0])["volume_left"])
        moved = [i for i in range(250) if seen[i + 1] != seen[i]]
        d.check(f"{first} to {goal}", (seen[-1], moved[-1] if moved else 0))


@scenario()
def fades_and_stops(d):
    """The handle is stale at once. A fade to -4 of a group stops its parts too."""
    d.start()
    two = [script(0x12, 1) + on() + end(), on(0, 72) + end()]
    slow = [mb.program([tone(adsr2=SLOW)])]
    for how in ((0x15,), (0x22, -4, 0, 0), (0x22, -4, 20, 0), (0x18,), (0x61, 2), (0x16, 2)):
        play(d, bank(two, programs=slow), start=False)
        d.ticks(4)
        d.check("both", len(d.playing()), 2)
        d.cmd(how[0], *(how[1:] if how[0] in (0x18, 0x61, 0x16) else (d.h, *how[1:])))
        d.check(f"{how}: at once", (d.cmd(0x19, d.h) != 0, len(d.playing())))
        d.ticks(30)
        d.check("later", (d.cmd(0x19, d.h) != 0, len(d.playing()), [d.voice(v) for v in d.playing()]))
        d.cmd(0x17, 2)


@scenario()
def commands_that_wait_for_the_lock(d):
    """As for block sounds that go on, those that change music wait while another thread has the lock."""
    d.start()
    lock, unlock = (d.sim.function("snd989", n) for n in (library.LOCK, library.UNLOCK))
    hold = library.caller(d, (lock, 1), (d.sim.function("thbase", 33), 30000), (unlock, 0))
    for kind in (5, 4):
        for command in ((0x11, "bank", 0, 0x400, 0, 0, 0), (0x13, "h"), (0x14, "h"), (0x15, "h"), (0x16, 2), (0x17, 2), (0x18,),
                        (0x61, 2), (0x19, "h"), (0x1B, "h", 500, 0), (0x1D, "h"), (0x1E, "h", 5), (0x20, "h", 5), (0x22, "h", 0, 0, 0),
                        (0x21, "h", 0, 0, 0, 0, 0),
                        (0x21, "h", 1, 500, 0, 0, 0), (0x21, "h", 2, 0, 9, 0, 0), (0x21, "h", 4, 0, 0, 9, 0),
                        (0x21, "h", 8, 0, 0, 9, 0), (0x21, "h", 16, 0, 0, 0, 9), (0x1F, "h", 5),
                        (0x23, "h", 5, 0, 0, 0), (0x23, "h", 5, 0, 9, 0), (0x24, "h", 5, 0, 0),
                        (0x25, "h", 5, 0, 0),
                        (0x22, "h", 0, 9, 0), (0x28, "h", 1), (0x29, "h", 1, 2), (0x5D, "h", 1), (0x5E, "h", 1, 2), (0x27, 5),
                        (6, "bank")):
            at = d.bank(bank([on() + end()], kind=kind))
            h = d.cmd(0x11, at, 0, 0x400, 0, 0, 0)
            d.ticks(2)
            thread = d.sim.start_call(hold)
            d.run(0.001)
            words = [{"bank": at, "h": h}.get(x, x) & 0xFFFFFFFF for x in command[1:]]
            call = d.sim.rpc_start(harness.COMMANDS, command[0], words, 12)
            d.run(0.02)
            waiting = d.sim.rpc_poll(call) is None
            d.check(f"{kind}: {command}", waiting)
            d.sim.finish_call(thread)
            d.sim.rpc_result(call) if waiting else None
            d.cmd(0x18)
            d.cmd(6, at) if command[0] != 6 else None
            d.ticks(2)


@scenario()
def music_ducks(d):
    """A group's channel triggers a ducker, but not while the group is paused."""
    d.start()
    block = d.bank(mb.block_bank([mb.sound([mb.play(mb.tone(0))])]))
    d.cmd(0x60, 0, 1, 1, 0x8000, 0x10000, 0x10000, 0)
    d.cmd(0x11, block, 0, 0x400, 0, 0, 0)
    play(d, bank([on() + end()]), start=False)
    d.ticks(60)
    d.check("ducked", d.voice(0)["volume_left"] < 0x2D40, True)
    d.cmd(0x13, d.h)
    d.ticks(60)
    d.check("paused", d.voice(0)["volume_left"], 0x2D40)


# ---- loading ----

def sound(d, at):
    d.cmd(8)
    h = d.cmd(0x11, at, 0, 0x400, 0, 0, 0)
    d.ticks(2)
    d.check("plays", (h != 0, len(d.playing())), (True, 1))
    d.cmd(0x15, h)
    d.ticks(3)


@scenario()
def in_pieces(d):
    """Command 0x6A: 1 for every piece but the last, also among the sequences."""
    d.start()
    catch_errors(d)
    data = bank([on() + end()] * 3)
    parts = struct.unpack_from("<8I", data)
    samples, music = parts[4], parts[6]
    room, free = d.sim.alloc(len(data)), d.sim.call("sysmem", 8)
    d.sim.write(room, data)
    for cuts in ((), (samples,), (samples + 17,), (music,), (music + 8,), (music + 32,), (music + 200, music + 300), (100, music + 40)):
        got = [d.load(0x6A, room + a, b - a, 0, 0) for a, b in zip((0, *cuts), (*cuts, len(data)))]
        d.check(f"pieces to {cuts}", (got[:-1], got[-1] & 0xFFFFFFFF > 0x1000), ([1] * len(cuts), True))
        errors(d, "no errors")
        sound(d, got[-1])
        d.cmd(6, got[-1])
        d.check("memory", (d.cmd(0x4A), free - d.sim.call("sysmem", 8)), (FREE, 0))
        d.load(0x6A, room, music + 40, 0, 0)
        d.load(0x6A, 0, 0, 0, 0)
        d.check("given up", (d.cmd(0x4A), free - d.sim.call("sysmem", 8)), (FREE, 0))


@scenario()
def in_pieces_of_version_1(d):
    """0x79 is all that is said."""
    d.start()
    catch_errors(d)
    data = with_group_version(bank([on() + end()]), 1)
    room = d.sim.alloc(len(data))
    d.sim.write(room, data)
    d.check("refused", (d.load(0x6A, room, len(data), 0, 0), d.cmd(0x52)), (0, 0x107))
    errors(d, "errors", 0x79)
    d.load(0x6A, 0, 0, 0, 0)
    d.check("memory", d.cmd(0x4A), FREE)


@scenario(options=dict(root=tempfile.gettempdir()))
def places(d):
    """The caller's place, and what the bank hook hears."""
    d.start()
    catch_errors(d)
    data = bank([on() + end()])
    d.sim.write(at := d.sim.alloc(8), [d.sim.callback(2, args=2), 0])
    export(d, 107, at)
    room, free = d.sim.alloc(len(data)), d.sim.call("sysmem", 8)
    d.sim.write(room, data)
    mine = d.cmd(0x47, 0x1000)
    for ordinal, words in ((111, (d.ee_data(data),)), (113, (room,)), (129, (room, len(data)))):
        seen = len(d.sim.trace("callback"))
        b = export(d, ordinal, *words, mine, 0, 1)
        d.check("taken", FREE - d.cmd(0x4A), 0x1000)
        sound(d, b)
        d.cmd(6, b)
        d.check("hook", [(r.a0 == b & 0xFFFFFFFF, r.a1) for r in d.sim.trace("callback")[seen:] if r.id == 2],
                [(True, 1), (True, 0)] if ordinal != 129 else [(True, 0)])
        d.check("memory", (FREE - d.cmd(0x4A), free - d.sim.call("sysmem", 8)), (0x1000, 0))


@scenario(versions=WITH_3_0, options=dict(root=tempfile.gettempdir()), iso=disc)
def sequence_files_by_export(d):
    """Exports 12 to 14 and commands 0x04, 0x05 and 0x07; the bank hook hears nothing of them."""
    d.start()
    catch_errors(d)
    d.sim.write(at := d.sim.alloc(8), [d.sim.callback(2, args=2), 0])
    export(d, 107, at)
    part = mb.sequence(on() + end(), "SONG", "MORE")
    free = d.sim.call("sysmem", 8)
    with files(more=mb.sequence_file(part)) as folder:
        title = name(folder, "more")
        d.sim.write(at := d.sim.alloc(len(title)), title)
        for load in (lambda: export(d, 12, at, 0), lambda: d.cmd(4, 0, title), lambda: d.load(4, 0, title), lambda: export(d, 13, 60, 0),
                     lambda: d.cmd(5, 60, 0), lambda: d.load(5, 60, 0)):
            sequence = load()
            d.check("loaded", sequence != 0, True)
            errors(d, "no bank for it", (0x5B, struct.unpack("<I", b"SONG")[0]))
            export(d, 14, sequence)
    d.sim.free(at)
    d.check("memory", free - d.sim.call("sysmem", 8), 0)
    d.check("hook", [r for r in d.sim.trace("callback") if r.id == 2], [])


@scenario(versions=WITH_3_0)
def shutdown(d):
    """With a group that plays, and sequences of their own."""
    d.start()
    play(d, bank([on() + end()], programs=[mb.program([tone(adsr2=SLOW)])]), start=False)
    d.ticks(4)
    since = d.sim.time + 1e-6
    d.cmd(1)
    d.check("writes", [(r.register, r.where, r.value) for r in d.sim.trace("set_param", "set_switch") if r.time >= since])
    d.start()
    d.at = 0
    play(d, bank([on() + end()]), start=False)
    d.ticks(3)
    d.check("again", (len(d.playing()), d.cmd(0x4A) < FREE), (1, True))


@scenario()
def ramps_of_music(d):
    """A new volume and a step to 0 do not end a volume ramp. The ramps of music that ends are given back."""
    d.start()
    level = lambda: d.voice(d.playing()[0])["volume_left"]
    for kind in (4, 5):
        for first, goal, set_to in ((0x400, 0, 700), (0x400, 0, -90), (-800, 500, None)):
            h = d.cmd(0x11, d.bank(bank([on() + end()], kind=kind)), 0, first, 0, 0, 0)
            d.ticks(2)
            d.cmd(0x22, h, goal, 100, 0)
            d.ticks(20)
            if set_to is not None:
                d.cmd(0x1B, h, set_to, 0)
            now = level()
            d.ticks(20)
            d.check(f"{kind}: {first} to {goal}, {set_to}: goes on", level() != now or (kind == 5 and first < 0), True)
            d.ticks(80)
            d.check("arrives", level())
            d.cmd(0x18)
            d.ticks(20)
        at = d.bank(bank([on() + end()], kind=kind))
        for _ in range(70):
            h = d.cmd(0x11, at, 0, 0x400, 0, 0, 0)
            d.ticks(2)
            d.cmd(0x22, h, 0, 5000, 0)
            d.cmd(0x15, h)
            d.ticks(12)
        h = d.cmd(0x11, at, 0, 0x400, 0, 0, 0)
        d.ticks(2)
        d.cmd(0x22, h, 0, 5000, 0)
        d.ticks(2)
        d.check("a ramp is free", level() > 0, True)
        d.cmd(0x18)
        d.ticks(20)
