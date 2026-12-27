# SPDX-License-Identifier: MIT
"""Commands and exports one by one, batches, unloading, music, pauses and shutdowns: 10-module.md, 20-voices.md, 40-banks.md
and 50-midi.md."""
import re

import grains
import harness
import makebank as mb
import sc_streams as streams
from harness import scenario
from sc_banks import files, held, name
from sc_midi import bank, end, event, key_ons, on
from sc_reverb import mark, on as switched_on, what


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


@scenario()
def what_there_is(d):
    """The library has 105 functions, the module version 2.6 and three threads."""
    d.start()
    d.check("exports", len(d.sim.exports("snd989")), 105)
    d.check("version", d.sim.modules[0].version, 0x206)
    d.check("threads", [t.priority for t in d.sim.threads()], [9, 58, 59])


@scenario(args=("nonsense",))
def unknown_argument(d):
    """One that begins with no known name is reported."""
    d.start()
    d.check("reported", re.search(r"(cause|error) 7\b", d.sim.printed()) is not None, True)


@scenario()
def batches_of_commands(d):
    """Each command has 28 bytes of arguments and then its number."""
    d.start()
    results = d.batch((9, 3, 0x155), (0x0A, 3), (0x41,), (9, 3, 0x200), (0x0A, 3))
    d.check("results", (results[1], results[4]), (0x155, 0x200))
    d.check("tick", results[2] == d.cmd(0x41), True)
    for count in 1, 2, 38:
        for i in range(count):
            d.cmd(9, i % 7, 5 * i)
        d.check(f"{count}", d.batch(*((0x0A, i % 7) for i in range(count))), [d.cmd(0x0A, i % 7) for i in range(count)])
    d.check("marks", (d.batch((0x0A, 0)) and d.reply), [-1, 5 * 35, -1])


@scenario()
def unloading_leaves_the_result_of_the_last_command(d):
    """0x06 has no result."""
    d.start()
    data = mb.block_bank([mb.sound([mb.play(mb.tone(0))])])
    at = d.bank(data)
    d.cmd(9, 3, 0x155)
    d.cmd(0x0A, 3)
    d.check("unloaded", d.cmd(6, at), 0x155)


@scenario()
def unloading_cuts_music(d):
    """The sounds are silenced before their sequences go, and the memory is all given back."""
    d.start()
    free = d.sim.call("sysmem", 8), d.cmd(0x4A)
    for kind in (5, 4):
        for paused in (False, True):
            at = d.bank(bank([on() + end()], kind=kind))
            h = d.cmd(0x11, at, 0, 0x400, 0, 0, 0)
            d.ticks(4)
            if paused:
                d.cmd(0x13, h)
            d.check("plays", len(d.playing()), 1)
            d.cmd(6, at)
            d.check("silent", [d.voice(v)["volume_left"] for v in d.playing()], [0])
            d.check("over", d.cmd(0x19, h), 0)
            d.ticks(3)
            d.check("memory", (d.sim.call("sysmem", 8), d.cmd(0x4A)) == free, True)


@scenario()
def slides_of_both_sides(d):
    """0x10 with both sides takes the number of a core for a mask: core 1 slides core 0, and core 0 none."""
    d.start()
    for mask, slides in ((1, []), (2, [0]), (3, [0])):
        d.cmd(0x0F, 3, 0, 0)
        since = mark(d)
        d.cmd(0x10, mask, 1000, 10, 3)
        d.ticks(12)
        written = what(d, since)
        d.check(f"cores of {mask}", sorted({int(n[-2]) for n, _ in written}), slides)
        d.check("the last", written[-2:], [("EVOLL[0]", 1000), ("EVOLR[0]", 1000)] if slides else [])
    for side, name in ((1, "EVOLL"), (2, "EVOLR")):
        d.cmd(0x0F, 3, 0, 0)
        since = mark(d)
        d.cmd(0x10, 2, 1000, 10, side)
        d.ticks(12)
        d.check(f"side {side} of core 1", [v for n, v in what(d, since) if n == f"{name}[1]"][-1], 1000)


@scenario()
def events_that_are_not_known(d):
    """Only the status is passed over. What follows it is read as the next delta time, and the music goes on."""
    d.start()
    catch_errors(d)
    for name, data, ticks in (("A0", [0xA0, 60, 1], [1, 16]), ("F1", [0xF1, 1], [1, 6]), ("FE", [0xFE], [1, 6]),
                              ("text", [0xFF, 1, 1, 65], None), ("key", [0xFF, 0x59, 2, 0, 0], None),
                              ("exclusive", [0xF0, 1, 2, 3, 0xF7], [1, 6]), ("empty exclusive", [0xF0, 0xF7], [1, 6])):
        at = d.bank(bank([on() + event(12, *data) + on(12, 61) + end()]))
        d.since = d.sim.tick
        h = d.cmd(0x11, at, 0, 0x400, 0, 0, 0)
        d.ticks(60)
        d.check(name, [t for t, _ in key_ons(d)], ticks)
        d.check("plays", d.cmd(0x19, h) != 0, True)
        d.cmd(6, at)
        d.ticks(3)
    errors(d, "no errors")


@scenario()
def shutdown_leaves_the_reverb(d):
    """It writes nothing for it."""
    d.start()
    d.cmd(0x0E, 1, 3)
    d.ticks(12)
    d.cmd(0x0F, 1, 0x4000, 0x3000)
    since = mark(d)
    d.cmd(1)
    d.check("not switched off", [n for n, _ in what(d, since) if n.startswith("EFFECT_ENABLE") or n.startswith("EVOL") or n == "effect"], [])


@scenario()
def sound_memory_by_the_library(d):
    d.start()
    first = export(d, 75, 0x100)
    d.check("places", (first, export(d, 76, 0x8000, 0x100), export(d, 76, 0x8000, 0x100)), (0x5040, 0x8000, 0))
    d.check("free", (export(d, 78), export(d, 79)), (0x200000 - 0x5040 - 0x200, 0x200000 - 0x8100))
    export(d, 77, first, 0x100)
    d.check("free after", (export(d, 78), export(d, 79)), (0x200000 - 0x5040 - 0x100, 0x200000 - 0x8100))


def by_name(d, folder, title):
    text = name(folder, title)
    at = d.sim.alloc(len(text))
    d.sim.write(at, text)
    return at


@scenario()
def banks_by_the_library(d):
    """Exports 9, 11, 12, 14, 15 and 103 do what the commands do."""
    d.start()
    free = d.sim.call("sysmem", 8), d.cmd(0x4A)
    song = mb.music_bank([mb.program([mb.tone(0)])], id="SONG", records=[mb.music_record(5, "SONG")])
    with files(bank=song, music=mb.sequence_file(held("SONG", 60))) as folder:
        paths = [by_name(d, folder, x) for x in ("bank", "music", "none")]
        bank_at = export(d, 9, paths[0], 0)
        music = export(d, 12, paths[1], 0)
        d.check("loaded", (bank_at != 0, music != 0), (True, True))
        d.check("not linked", export(d, 24, bank_at, 0, 0x400, 0, 0, 0), 0)
        export(d, 15)
        d.check("linked", export(d, 24, bank_at, 0, 0x400, 0, 0, 0) != 0, True)
        d.ticks(2)
        export(d, 14, music)
        d.check("music gone", export(d, 24, bank_at, 0, 0x400, 0, 0, 0), 0)
        d.check("no file", (export(d, 9, paths[2], 0), export(d, 103), export(d, 12, paths[2], 0)), (0, 0x100, 0))
    export(d, 11, bank_at)
    d.ticks(2)
    for at in paths:
        d.sim.free(at)
    d.check("all given back", (d.sim.call("sysmem", 8), d.cmd(0x4A)) == free, True)


@scenario(iso=True)
def loads_from_the_disc_by_either_service(d):
    """And by the library; the sequences of a bank alone, too."""
    d.start()
    for load in (lambda n, *w: d.cmd(n, *w), lambda n, *w: d.load(n, *w), lambda n, *w: export(d, {3: 10, 5: 13}[n], *w)):
        at = load(3, 126459, 0)
        music = load(5, 126459, 0x863C0)
        d.check("loaded", (at != 0, music != 0), (True, True))
        d.cmd(7, music)
        d.cmd(6, at)


def pitches_and_volumes(d, since):
    return [(n, v) for n, v in what(d, since) if n[:3] in ("VOL", "PIT")]


def effect_with_a_free_voice(d):
    """An effect that waits in its grains, its only voice, 0, free again."""
    b = d.bank(grains.bank(grains.sound([grains.tone(2, volume=100, center=-48), grains.wait()])))
    h = d.cmd(0x11, b, 0, 1024, 30, 0, 0)
    d.ticks(80)
    d.check("waits", d.cmd(0x19, h) == h, True)
    return h


SILENT = [("VOLL[0]", 0), ("VOLR[0]", 0), ("PITCH[0]", 0)]


@scenario()
def pause_writes_to_a_reserved_voice(d):
    d.start()
    h = effect_with_a_free_voice(d)
    for name, voice, paused, continued in (("free", False, [], []), ("reserved", True, SILENT, [("VOLL[0]", 2519), ("VOLR[0]", 7558), ("PITCH[0]", 8192)])):
        if voice:
            d.check("the voice", d.cmd(0x44, 2, 64), 0)
        for number, wanted in ((0x13, paused), (0x14, continued)):
            since = mark(d)
            d.cmd(number, h)
            d.check(f"{name}, {number:#x}", pitches_and_volumes(d, since), wanted)
    d.cmd(0x45, 0)
    since = mark(d)
    d.cmd(0x13, h)
    d.check("given back", pitches_and_volumes(d, since), [])


@scenario(iso=streams.disc)
def pause_writes_to_the_voice_of_a_stream(d):
    """With the volumes of the stream, and the pitch the voice had in the effect."""
    streams.setup(d)
    h = effect_with_a_free_voice(d)
    x = streams.play(d, "long", volume=700)
    while d.cmd(0x4F, x) == 0:
        d.ticks()
    d.ticks(20)

    def written(name, number, wanted, *words):
        since = mark(d)
        d.cmd(number, *words)
        d.check(name, pitches_and_volumes(d, since), wanted)
    written("paused", 0x13, SILENT, h)
    written("the stream's pan", 0x1B, [("VOLL[0]", 2451), ("VOLR[0]", 5001)], x, 700, 20)
    written("continued", 0x14, [("VOLL[0]", 2451), ("VOLR[0]", 5001), ("PITCH[0]", 8192)], h)
    written("the stream paused", 0x2D, SILENT, x)
    written("the stream continued", 0x2E, [("PITCH[0]", 4096), ("VOLL[0]", 2451), ("VOLR[0]", 5001)], x)
    d.cmd(0x2F, x)
    for i in range(12):
        d.ticks()
        since = mark(d)
        d.cmd(0x14, h)
        d.check(f"{i + 1} ticks after the stop", pitches_and_volumes(d, since))


@scenario()
def shutdown_keeps_depths_and_slides(d):
    d.start()
    d.cmd(0x0F, 3, 1000, 2000)
    d.cmd(0x10, 2, 9000, 100, 1)
    d.ticks(10)
    d.cmd(1)
    d.start()
    since = mark(d)
    d.ticks(4)
    lefts = [v for n, v in what(d, since) if n == "EVOLL[1]"]
    d.check("the slide goes on", (lefts[0] > 1000 + 10 * 80 - 1, [b - a for a, b in zip(lefts, lefts[1:])]), (True, [80] * 3))
    d.cmd(0x0F, 2, 500, 600)
    d.cmd(1)
    d.start()
    since = mark(d)
    d.cmd(0x10, 2, 700, 2, 1)
    d.ticks(2)
    d.check("from the old depth", what(d, since), [("EVOLL[1]", 600), ("EVOLR[1]", 600), ("EVOLL[1]", 700), ("EVOLR[1]", 600)])
    d.cmd(1)
    d.start()
    since = mark(d)
    d.cmd(0x0E, 2, 3)
    d.ticks(12)
    d.check("a type with it", what(d, since)[-3:], switched_on(1, 700, 600))


@scenario(iso=streams.disc)
def pause_goes_by_the_place_of_a_sound(d):
    """The old sound has ended, and a new one has its place. The bank of the old one is still loaded."""
    streams.setup(d)
    effect_with_a_free_voice(d)
    d.cmd(0x18)
    d.ticks(5)
    x = streams.play(d, "long", volume=700)
    while d.cmd(0x4F, x) == 0:
        d.ticks()
    b = d.bank(grains.bank(grains.sound([grains.tone(0, center=-70), grains.wait()])))
    h = d.cmd(0x11, b, 0, 1024, 0, 0, 0)
    d.ticks(2)
    for number, wanted in ((0x13, [("PITCH[0]", 0), ("PITCH[1]", 0)]), (0x14, [("PITCH[0]", 8192), ("PITCH[1]", 2299)])):
        since = mark(d)
        d.cmd(number, h)
        d.check(f"{number:#x}", [w for w in what(d, since) if w[0].startswith("PITCH")], wanted)


@scenario()
def shutdown_keeps_type_0(d):
    """The first type 0 for a core that never had a type ends a slide. For one that has type 0 already it does not, also
    after a shutdown."""
    for name, count in (("never set", 0), ("set before the shutdown", 5)):
        d.start()
        d.cmd(0x0F, 2, 0, 0)
        d.cmd(0x10, 2, 30000, 1000, 1)
        d.ticks(2)
        since = mark(d)
        d.cmd(0x0E, 2, 0)
        d.ticks(5)
        d.check(name, len([n for n, _ in what(d, since) if n == "EVOLL[1]"]), count)
        d.cmd(1)


SET_REGISTER = 0x80000001


@scenario(iso=streams.disc)
def reads_are_told_by_commands(d):
    """The error goes to the main processor's software register 9, and after it the state to register 8. The packet's address is not
    used."""
    d.start()
    d.sim.ee[d.packet:d.packet + 32] = b"\xAA" * 32
    d.cmd(0x2A, 1, 0x2000, 1, 1)
    d.check("nothing yet", len(d.sim.trace("sif_command")), 0)
    d.cmd(0x38, 1100, 4, harness.EE_DATA)
    d.cmd(0x36, 1)
    sent = [(r.command, r.size, r.ee, r.more, r.data.hex()) for r in d.sim.trace("sif_command")]
    d.check("sent", sent, [(SET_REGISTER, 24, 0, 0, "0900000000000000"), (SET_REGISTER, 24, 0, 0, "0800000000000000")])
    d.check("status", d.status(), (0, 0))
    d.check("packet", bytes(d.sim.ee[d.packet:d.packet + 32]), b"\xAA" * 32)


@scenario()
def digital_output_leaves_the_mixer(d):
    d.start()
    for flags in (0, 0), (0, 1), (1, 0), (1, 1), (2, 1):
        since = mark(d)
        d.cmd(0x0D, *flags)
        d.check(f"{flags}", what(d, since), [])


@scenario()
def first_voice_reserved(d):
    """Voice 0 is in state 2 when it is reserved, the others in state 3. It is given back like the others."""
    d.start()
    d.check("reserved", [d.cmd(0x44, 2, 5) for _ in range(3)], [0, 1, 2])
    d.check("states", [export(d, 69, n) for n in range(4)], [2, 3, 3, 0])
    for n in range(3):
        d.cmd(0x45, n)
    d.check("free", [export(d, 69, n) for n in range(4)], [0] * 4)


def written(d, since):
    return [(n, v) for n, v in what(d, since) if n[:3] in ("VOL", "PIT")]


@scenario()
def paused_effect_is_written(d):
    """What is set in a pause goes to the voices at once, so that the sound can be heard again."""
    d.start()
    h = d.cmd(0x11, d.bank(grains.bank(grains.sound([grains.tone(), grains.wait()]))), 0, 1024, 0, 0, 0)
    d.ticks(3)
    d.cmd(0x13, h)
    for name, words, wanted in (
            ("volume", (0x1B, h, 500, 30), [("VOLL[0]", 968), ("VOLR[0]", 2905)]), ("note", (0x1E, h, 70 * 128), [("PITCH[0]", 7298)]),
            ("bend", (0x1F, h, 2000), [("PITCH[0]", 7348)]), ("modifier", (0x20, h, 100), [("PITCH[0]", 7687)]),
            ("channel", (9, 0, 700), [("VOLL[0]", 452), ("VOLR[0]", 1357)]),
            ("continued", (0x14, h), [("VOLL[0]", 452), ("VOLR[0]", 1357), ("PITCH[0]", 4314)])):
        since = mark(d)
        d.cmd(*words)
        d.check(name, written(d, since), wanted)


@scenario()
def paused_music_is_written(d):
    d.start()
    h = d.cmd(0x11, d.bank(bank([on(0) + on(300) + end()])), 0, 1024, 0, 0, 0)
    d.ticks(3)
    d.cmd(0x13, h)
    for name, words, wanted in (("volume", (0x1B, h, 500, 30), [("VOLL[0]", 372), ("VOLR[0]", 1116)]),
                                ("modifier", (0x20, h, 100), [("PITCH[0]", 4285)]), ("channel", (9, 0, 700), []),
                                ("continued", (0x14, h), [("VOLL[0]", 372), ("VOLR[0]", 1116), ("PITCH[0]", 4285)])):
        since = mark(d)
        d.cmd(*words)
        d.check(name, written(d, since), wanted)


@scenario()
def memory_of_size_0(d):
    """0x47 gives the place that a piece would get, and takes nothing. 0x49 does so for a size of 0 without an error."""
    d.start()
    catch_errors(d)
    free = d.cmd(0x4A)
    d.check("place", (d.cmd(0x47, 0), d.cmd(0x47, 0), d.cmd(0x4A) == free), (0x5040, 0x5040, True))
    d.check("a piece", d.cmd(0x47, 64), 0x5040)
    d.cmd(0x49, 0x5040, 0)
    d.check("still taken", free - d.cmd(0x4A), 64)
    d.cmd(0x49, 0x5040, 64)
    d.check("given back", d.cmd(0x4A) == free, True)
    errors(d, "no errors")


@scenario()
def registers_of_music_are_not_checked(d):
    """0x29 for no music does nothing, whatever the register, and tells nothing."""
    d.start()
    catch_errors(d)
    for number in 15, 16, -1:
        d.cmd(0x29, 0, number, 5)
    errors(d, "no errors")
