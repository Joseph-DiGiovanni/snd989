# SPDX-License-Identifier: MIT
"""The module in versions 3.1.3 to 3.1.7 where it differs from 2.9.8 (docs/spec/10-module.md): start-up, commands and
exports that are new, changed or gone."""
import harness
import makebank as mb
import sc_library as library
import sc_streams3 as streams
from harness import scenario
from sc_banks3 import catch_errors, errors, export
from sc_banks import effects, play

NEW = ("3.1.3", "3.1.4", "3.1.4p24", "3.1.7")
SINCE_2913 = ("2.9.13", "3.0.0", "3.0.1", *NEW)
EE = 0x300000


def registers(d, since=0):
    names = {"sd_init": lambda r: ("sceSdInit", r.args["flag"]), "effect": lambda r: ("effect", r.core, r.args["mode"])}
    return [names[r.kind](r) if r.kind in names else (f"{r.register}[{r.where}]", r.value)
            for r in d.sim.trace("sd_init", "set_param", "set_switch", "core_attr", "effect") if r.time >= since]


CHIP = [("sceSdInit", 0), ("MMIX[0]", 0xF00), ("MMIX[1]", 0xF0C), ("MVOLL[0]", 0x3FFF), ("MVOLR[0]", 0x3FFF),
        ("EVOLL[0]", 0), ("EVOLR[0]", 0), ("EVOLL[1]", 0), ("EVOLR[1]", 0), ("AVOLL[1]", 0x7FFF), ("AVOLR[1]", 0x7FFF)]
MASTER = [("MVOLL[1]", 0x3FFF), ("MVOLR[1]", 0x3FFF)]


# ---- start and end ----

def started_with(flags, digital):
    def run(d):
        d.start(flags)
        output = [("SPDIF_MODE[0]", digital), ("EFFECT_ENABLE[0]", 0)] + [("EFFECT_ENABLE[1]", 0)] * (d.version >= "3.0.0")
        d.check("writes", registers(d), CHIP + output + MASTER)
        d.check("volumes", [d.cmd(0x0A, c) for c in [*range(15), 16]], [0x400] * 16)
    return run


for _flags, _digital in ((0, 0x80), (3, 0x80), (8, 0x880), (16, 0), (24, 0x800)):
    scenario(f"flags_{_flags}", versions=SINCE_2913)(started_with(_flags, _digital))


@scenario(versions=SINCE_2913)
def flag_4_leaves_the_chip_alone(d):
    """Neither sceSdInit nor the first registers, only the master volume; the driver works on a chip made ready before."""
    d.sim.call("libsd", 4, 0)
    d.sim.call("libsd", 5, 0x801, 0xF0C)
    since = d.sim.time
    d.run(0.001)
    d.start(4)
    d.check("writes", registers(d, since + 0.0005), MASTER)
    h = play(d, d.bank(effects(1)))
    d.ticks(3)
    d.check("plays", (d.cmd(0x19, h) != 0, d.playing()), (True, [0]))


@scenario(versions=SINCE_2913)
def shutdown(d):
    """The order of the end, with a sound and reverb on; the driver starts again."""
    d.start()
    bank = d.bank(effects(1))
    d.cmd(0x50, 2, 1, 0x1000, 0, 0)
    d.ticks(20)
    play(d, bank)
    d.ticks(3)
    since = d.sim.time + 1e-6
    d.cmd(1)
    d.check("order", registers(d, since)[-19:])
    ends = {r.register: r.time for r in d.sim.trace("set_switch", "set_param") if r.time >= since}
    d.check("33 ms between KOFF and VMIXL", ends["VMIXL"] - ends["KOFF"] > 0.0329, d.version < "3.1.3")
    d.run(0.01)
    d.check("silence", d.playing(), [])
    d.check("threads", sorted(t.priority for t in d.sim.threads()), [58, 59])
    since = d.sim.time + 1e-6
    d.start()
    d.check("once more", registers(d, since)[:len(CHIP)], CHIP)
    h = play(d, d.bank(effects(1)))
    d.ticks(2)
    d.check("plays", d.cmd(0x19, h) != 0, True)


def shutdown_with(command, silenced):
    def run(d):
        """Whether the shutdown writes 0 to the volumes of a sound that plays, is paused, or is being stopped."""
        d.start()
        handle = play(d, d.bank(effects(1)))
        d.ticks(4)
        if command:
            d.cmd(command, handle)
        since = d.sim.time + 1e-6
        d.cmd(1)
        d.check("volumes", [(r.register, r.where, r.value) for r in d.sim.trace()
                            if r.time >= since and r.register in ("VOLL", "VOLR")],
                [("VOLL", 0, 0), ("VOLR", 0, 0)] if d.version in silenced or d.version.number in silenced else [])
    return run


SILENT = ("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4p24", "3.1.7")
for _name, _command, _silenced in (("plays", 0, SILENT), ("is paused", 0x13, SILENT),
                                   ("is being stopped", 0x15, ("3.1.4", "3.1.4p24", "3.1.7"))):
    scenario(f"shutdown while a sound {_name}", versions=SINCE_2913)(shutdown_with(_command, _silenced))


@scenario(streams=True, versions=NEW, iso=streams.disc)
def streams_end_with_the_shutdown(d):
    """The tick goes on while the streams are ended, so that a shutdown with a stream does not take ten seconds."""
    streams.setup(d, 2)
    streams.play(d, "long")
    d.ticks(20)
    before = d.sim.time
    d.cmd(1)
    d.check("soon", d.sim.time - before < 0.2, True)
    d.start()
    d.check("again", d.cmd(0x2A, 1, 0x4000, 1, 1), 1)


@scenario(versions=NEW)
def ticks_held_for_long(d):
    """After every 480 ticks that are owed the driver prints something, whether messages are off or not. All of them are
    made up for."""
    d.start(2)
    before = d.cmd(0x41)
    d.cmd(0x43)
    first, printed, when = d.sim.tick, len(d.sim.trace("printf")), []
    for _ in range(1000):
        d.ticks(1)
        if len(d.sim.trace("printf")) > printed:
            when.append(d.sim.tick - first)
            printed = len(d.sim.trace("printf"))
    d.check("messages", when, [480, 960])
    d.cmd(0x46)
    d.ticks(1)
    d.check("ticks", d.cmd(0x41) - before, 1001)


def assembled(d, *code):
    at = d.sim.alloc(4 * len(code))
    d.sim.write(at, code)
    return at


@scenario(streams=True, versions=NEW, iso=streams.disc)
def one_thread_holds_the_tick(d):
    """A ring's function runs while the tick is held: calls of its own thread go through, those of another one wait."""
    streams.setup(d, 2)
    sound = play(d, d.bank(effects(1))) & 0xFFFFFFFF
    d.ticks(2)
    pause, go_on = d.sim.function("snd989", 27), d.sim.function("snd989", 28)
    slow = library.caller(d, (pause, sound), (d.sim.callback(5, args=1), 0), (d.sim.function("thbase", 33), 20000))
    source = streams.Source(d, streams.FILES["two"][1], before=slow)
    d.sim.rpc_start(harness.COMMANDS, 0x2C, [source.at, 0, 1024 << 16, 0, 2, 0, 0, streams.RING_IOP], 12)
    d.sim.run_until(lambda: any(r.id == 5 for r in d.sim.trace("callback")))
    d.check("paused by the function", d.playing(), [0])
    d.check("in its thread", d.voice(0)["volume_left"], 0)
    thread, tick = d.sim.start_call(go_on, sound), d.sim.tick
    d.run(0.01)
    d.check("another thread waits", library.returned(d, thread), None)
    d.run(0.2)
    d.check("and goes on", library.returned(d, thread) is not None, True)


@scenario(versions=("2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def interrupts_stay_off(d):
    """A function of the library that is called with interrupts off comes back with them off."""
    d.start()
    off, on = (d.sim.function("intrman", n) for n in (8, 9))
    room, suspend = d.sim.alloc(4), d.sim.function("intrman", 17)
    for ordinal, argument in ((75, 64), (76, 64), (74, 0)):
        code = library.caller(d, (off, 0), (d.sim.function("snd989", ordinal), argument), (suspend, room, True), (on, 0))
        d.check(f"after {ordinal}", harness.signed(d.sim.call_address(code)), -102)


# ---- commands ----

@scenario(versions=SINCE_2913)
def commands_gone(d):
    """What a command that is gone answers: 0 without a word about it, or nothing."""
    d.start()
    catch_errors(d)
    d.cmd(9, 3, 0x155)
    answers = {}
    gone = [0x28, 0x29, 0x54, 0x55] + ([0x04, 0x05, 0x07] if d.version >= "3.1.4" else [])
    for number in gone:
        d.cmd(0x0A, 3)
        answers[number] = d.cmd(number, 0, 0, 0)
    d.check("answers", answers, {n: 0x155 if n in (0x29, 0x55, 0x07) else 0 for n in gone})
    errors(d, "errors")
    d.cmd(0x0A, 3)
    d.check("2B", d.cmd(0x2B), 0)
    errors(d, "2B's error", 0x6C)


@scenario(versions=NEW, skip=("callback",))
def last_commands(d):
    """0x65: the drive's state. 0x68: an extension's function with the address of the data that follows."""
    d.start()
    catch_errors(d)
    d.check("drive", d.cmd(0x65), d.sim.call("cdvdman", 28) if d.version.streams else 32)
    record = d.sim.alloc(32)
    d.sim.write(record, [7, 2, 0, 0, d.sim.callback(5, 99), d.sim.callback(6, -3)])
    export(d, 93, record)
    seen = len(d.sim.trace("callback"))
    d.check("result", d.cmd(0x68, 7, 1, 12, b"twelve bytes"), -3)
    call = d.sim.trace("callback")[seen]
    d.check("arguments", (call.id, call.a0, call.a2, call.a3), (6, 12, 0, 0))
    d.check("data", d.sim.read(call.a1, 12), b"twelve bytes")
    d.check("size is not checked", d.cmd(0x68, 7, 0, 100000), 99)
    fifth = assembled(d, 0x8FA20010, 0, 0x03E00008, 0)      # returns its fifth argument
    d.sim.write(record + 16, [fifth])
    d.check("fifth argument", d.cmd(0x68, 7, 0, 5, 1, 2, 3, 4, 5, 6), 0)
    d.seen = len(d.sim.trace("callback"))
    d.check("no extension", d.cmd(0x68, 8, 0, 0), 0)
    d.check("no function", d.cmd(0x68, 7, 2, 0), 0)
    errors(d, "errors", (3, 8, 8), (4, 7))


@scenario(versions=SINCE_2913)
def global_registers(d):
    """0x66 and 0x67, exports 124 and 125: 32 registers, from 1 on. The reply of 0x66 is a byte in the word that was there."""
    d.start()
    d.check("at the start", [export(d, 124, i) for i in range(34)], [0] * 34)
    for number, value in ((1, 100), (32, -7), (16, 0x155), (0, 1), (33, 2), (-1, 3)):
        d.cmd(0x67, number, value)
    d.check("all", [export(d, 124, i) for i in (0, 1, 16, 32, 33, -1)], [0, 100, 0x55, -7, 0, 0])
    export(d, 125, 2, 0x1FF)
    d.check("by export", export(d, 124, 2), -1)
    d.cmd(9, 3, 0x155)
    d.cmd(0x0A, 3)
    d.check("replies", [d.cmd(0x66, i) for i in (1, 32, 99)], [0x164, 0x1F9, 0x100])
    d.cmd(1)
    d.start()
    d.check("kept over a shutdown", export(d, 124, 1), 100)


@scenario(versions=NEW)
def ducker_off(d):
    """0x60 with -1 as its second word is a null pointer to export 119."""
    d.start()
    bank = d.bank(mb.block_bank([mb.sound([mb.play(mb.tone(0))], channel=c) for c in (0, 1)]))
    d.cmd(0x60, 0, 1, 1, 0, 0x10000, 0x10000, 0)
    play(d, bank, 0)
    play(d, bank, 1)
    d.ticks(30)
    held = d.voice(0)["volume_left"]
    d.check("turned down", held < 0x2D40, True)
    d.cmd(0x60, 0, -1)
    d.ticks(4)
    d.check("back at once", d.voice(0)["volume_left"], 0x2D40)


@scenario(versions=SINCE_2913)
def batch_with_new_commands(d):
    """They take their places in a batch like the others."""
    d.start()
    d.check("results", d.batch((0x67, 3, 40), (0x0A, 0), (0x66, 3), (0x65,), (0x28, 0, 0), (0x66, 3))[1:],
            [0x400, 40, d.cmd(0x65), 0, 40])


# ---- exports ----

@scenario(versions=SINCE_2913, music=False)
def exports_gone(d):
    """Functions of music that are still in the table."""
    d.start()
    catch_errors(d)
    gone = {39: 0, 45: 0, 120: 0} if d.version <= "3.1.3" else {12: 0, 13: 0, 39: 0, 45: 0, 120: 0}
    d.check("results", {n: export(d, n, 0, 0, 0) for n in gone}, gone)
    for number in (44, 81, 82, 83, 85, 86) + ((14,) if d.version >= "3.1.4" else ()):
        export(d, number, 0, 0, 0)
    errors(d, "errors", *[0x6C] * d.version.streams)
    d.check("one more", len(d.sim.exports("snd989")), {"2.9.13": 126, "3.1.3": 130, "3.1.4": 133, "3.1.4p24": 133, "3.1.7": 134}[d.version.number])


@scenario(versions=SINCE_2913)
def exports_that_stay(d):
    """The global register of 0x26, the speed's pitch, the loader's error, the size of a bank."""
    d.start()
    for value, wanted in ((50, 50), (200, 127), (-4, 0)):
        export(d, 46, value)
        d.check("register", (export(d, 47), d.cmd(0x26)), (wanted, wanted))
    d.check("speeds", [export(d, 80, v) for v in (0, 1, 100, -100, 741)], [0, 2, 205, -205, 1524])
    bank = d.bank(effects(3))
    d.check("size", export(d, 118, bank), 384)
    d.check("error", export(d, 103), 0)
    d.check("started", export(d, 6), 1)
    d.check("free pieces", [export(d, 108, i, 0) for i in (128, 129, 1000)], [0, 0, 0])
    d.check("module's version", d.sim.modules[0].version, 0x301 if d.version >= "3.1.3" else 0x300 if d.version >= "3.0.0" else 0x209)


@scenario(versions=NEW)
def key_off_by_export(d):
    """Export 128: the sound's voices are let go and it runs none of the grains that are left but its release part."""
    d.start()
    bank = d.bank(mb.block_bank([mb.sound([mb.play(mb.tone(0)), mb.play(mb.tone(0), 20), (0x2B, 0),
                                           mb.play(mb.tone(1), 0)])]))
    h = play(d, bank)
    d.ticks(3)
    export(d, 128, h)
    d.ticks(1)
    d.check("key off", [r.value for r in d.sim.trace("set_switch") if r.register == "KOFF"][-2:], [1, 0])
    starts = d.voice(0)["starts"]
    d.ticks(40)
    d.check("nothing more", (d.playing(), d.voice(0)["starts"] - starts, d.voice(1)["starts"]), ([], 0, 1))
    d.check("ended", d.cmd(0x19, h), 0)
    export(d, 128, h)


@scenario(versions=("3.1.7",))
def main_memory_by_export(d):
    """Export 133 reads any bytes of the main processor's memory and waits; its result is the size, or 0."""
    d.start()
    data = bytes(i * 7 & 0xFF for i in range(5000))
    d.sim.ee[EE:EE + len(data)] = data
    room = d.sim.alloc(6000)
    for offset, size in ((0, 16), (0, 5), (3, 13), (3, 4000), (16, 33)):
        d.sim.write(room, b"\xEE" * 6000)
        seen = len(d.sim.trace("other_data"))
        d.check(f"{size} from {offset}", export(d, 133, EE + offset, room, size), size)
        got = d.sim.read(room, size + 1)
        d.check("bytes", got == data[offset:offset + size] + b"\xEE", True)
        d.check("transfers", [(r.ee - EE, r.size) for r in d.sim.trace("other_data")[seen:]])
    d.sim.option("other_fault", EE + 100)
    d.check("refused", export(d, 133, EE, room, 200), 0)


# ---- the main processor's memory that can not be read ----

@scenario(streams=True, versions=NEW, iso=streams.disc)
def control_block_that_can_not_be_read(d):
    """Cause 0x72 and then 0x6E, and the stream ends."""
    streams.setup(d, 2)
    streams.errors(d)
    source = streams.Source(d, streams.FILES["two"][1], block_in_ee=True, data_in_ee=True)
    d.sim.option("other_fault", source.at)
    h = streams.start_source(d, source, streams.RING_EE)
    d.ticks(5)
    d.check("causes", streams.causes(d))
    d.check("ended", d.cmd(0x4F, h), -1)


@scenario(streams=True, versions=NEW, iso=streams.disc)
def ring_that_can_not_be_read(d):
    """Cause 0x7D with the kernel's result, and the stream ends."""
    streams.setup(d, 2)
    streams.errors(d)
    source = streams.Source(d, streams.FILES["two"][1], block_in_ee=True, data_in_ee=True)
    d.sim.option("other_fault", source.ring + 0x1200)
    h = streams.start_source(d, source, streams.RING_EE)
    d.ticks(5)
    d.check("causes", streams.causes(d)[:1], [(0x7D, 0xFFFFFFFF)])
    d.check("ended", d.cmd(0x4F, h), -1)
