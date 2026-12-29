# SPDX-License-Identifier: MIT
"""What only another module on the IOP can do with the library: wait for the voice lock, release it from an
interrupt handler or with interrupts off, press keys, do the next event of a piece of music by hand, and load the
driver a second time (docs/spec/10-module.md, 20-voices.md, 50-midi.md)."""
import re
import struct

import grains
import harness
import makebank

ERROR = 100                             # the number of the callback that stands for the error handler
LOCK, UNLOCK, KEY_ON, KEY_OFF = 71, 74, 90, 91


# ---- helpers ----

def scenario(**options):
    """The harness's; errors are checked by their arguments."""
    return harness.scenario(skip=("callback",), **options)


def export(d, ordinal, *arguments):
    return harness.signed(d.sim.call("snd989", ordinal, *arguments))


def catch_errors(d):
    export(d, 100, d.sim.callback(ERROR))


def errors(d, name, expected=None):
    seen = d.__dict__.get("seen_errors", 0)
    records = [r for r in d.sim.trace("callback") if r.id == ERROR]
    d.seen_errors = len(records)
    return d.check(name, [[r.a0, r.a1, r.a2, r.a3] for r in records[seen:]], expected)


def caller(d, *calls):
    """A function in the IOP's memory that calls others, each given as (address, argument), one after another and
    returns the result of the one that has a third member."""
    code = [0x27BDFFE0, 0xAFBF0018, 0xAFA00014]                     # room on the stack, ra kept, result 0
    for address, argument, *keep in calls:
        code += [0x3C020000 | address >> 16, 0x34420000 | address & 0xFFFF,         # lui, ori v0
                 0x3C040000 | argument >> 16, 0x34840000 | argument & 0xFFFF,       # lui, ori a0
                 0x0040F809, 0]                                                     # jalr v0
        if keep:
            code += [0xAFA20014]                                    # the result to return
    code += [0x8FBF0018, 0x8FA20014, 0x03E00008, 0x27BD0020]
    at = d.sim.alloc(4 * len(code))
    d.sim.write(at, code)
    return at


def with_interrupts_off(d, ordinal, argument=0):
    off, on = (d.sim.function("intrman", n) for n in (8, 9))
    return caller(d, (off, 0), (d.sim.function("snd989", ordinal), argument, True), (on, 0))


def in_an_interrupt(d, address):
    """Runs a function once, from the handler of a timer, 0.1 ms from now."""
    timer = d.sim.call("timrman", 4, 1, 32, 1)
    d.sim.call("timrman", 20, timer, 3686, caller(d, (address, 0)), 0)
    d.sim.call("timrman", 22, timer, 1, 0, 1)
    d.sim.call("timrman", 23, timer)
    d.run(0.001)
    d.sim.call("timrman", 24, timer)
    d.sim.call("timrman", 6, timer)


def wait_for_lock(d):
    return d.sim.start_call(d.sim.function("snd989", LOCK), 1)


def returned(d, thread):
    """The result of a call in another thread, or None while it waits."""
    try:
        return d.sim.finish_call(thread, timeout=0.0005)
    except TimeoutError:
        return None


# ---- the voice lock between threads ----

@scenario()
def a_thread_waits_for_the_lock(d):
    d.start()
    catch_errors(d)
    d.check("taken", d.cmd(0x43), 1)
    before = d.cmd(0x41)
    thread = wait_for_lock(d)
    d.ticks(3)
    d.check("waits", returned(d, thread))
    d.cmd(0x46)
    d.check("has it", returned(d, thread), 1)
    d.check("nobody else", d.cmd(0x43), 0)
    d.ticks(3)
    d.check("no tick under either", d.cmd(0x41) - before, 0)
    export(d, UNLOCK)
    d.ticks(1)
    d.check("ticks made up for", d.cmd(0x41) - before, 7)
    d.check("free", d.cmd(0x43), 1)
    d.cmd(0x46)
    errors(d, "errors", [])


@scenario()
def two_threads_wait_for_the_lock(d):
    d.start()
    d.cmd(0x43)
    threads = [wait_for_lock(d), wait_for_lock(d)]
    d.run(0.001)
    for i in range(2):
        d.cmd(0x46)
        got = [returned(d, t) if t else None for t in threads]
        d.check(f"release {i + 1}", got)
        threads = [None if g is not None else t for t, g in zip(threads, got)]
        d.check("taken again", d.cmd(0x43), 0)
    d.cmd(0x46)
    d.check("free", d.cmd(0x43), 1)
    d.cmd(0x46)


@scenario()
def a_call_waits_for_the_lock(d):
    """A volume set by one module's thread while the game (0x43) or another module's thread (71) has the lock comes after the
    release. A driver fails that writes it at once; it needs only 0x43 and 0x46, or 71 and 74."""
    d.start()
    bank = d.bank(grains.bank(grains.sound([grains.tone(), grains.wait()])))
    sound = d.cmd(0x11, bank, 0, 0x400, 0, 0, 0)
    d.ticks(3)
    lock, volume, unlock = (d.sim.function("snd989", n) for n in (LOCK, 32, UNLOCK))
    keep = caller(d, (lock, 1), (d.sim.function("thbase", 33), 20000), (unlock, 0))
    for level, name in (300, "the game"), (400, "a module"):
        holder = d.sim.start_call(keep, priority=5) if name == "a module" else d.cmd(0x43) and 0
        d.run(1 / 2400)
        before = len(d.sim.trace("set_param"))
        thread = d.sim.start_call(volume, sound, level, 0, priority=20)
        d.run(1 / 240)
        written = lambda: [r.where for r in d.sim.trace("set_param")[before:] if r.register == "VOLL"]
        d.check(f"{name} has the lock", written(), [])
        if holder:
            d.sim.finish_call(holder)
        else:
            d.cmd(0x46)
        d.sim.finish_call(thread)
        d.check("released", written(), [0])
        d.ticks(8)


@scenario()
def shutdown_while_calls_wait_for_the_lock(d):
    """A module has the lock, two calls of equal priority wait for it, and then a less urgent thread shuts the driver down (export
    5). After the release all come back, and the driver starts again. A driver fails in which one of them never ends."""
    d.start()
    data = grains.bank(grains.sound([grains.tone(), grains.wait()]))
    bank = d.bank(data)
    sounds = [d.cmd(0x11, bank, 0, 0x400, 0, 0, 0) for _ in range(2)]
    d.ticks(3)
    lock, volume, stop, unlock = (d.sim.function("snd989", n) for n in (LOCK, 32, 5, UNLOCK))
    keep = caller(d, (lock, 1), (d.sim.function("thbase", 33), 20000), (unlock, 0))
    threads = [d.sim.start_call(keep, priority=5)]
    d.run(1 / 2400)
    for address, *words, priority in (volume, sounds[0], 300, 0, 20), (volume, sounds[1], 300, 0, 20), (stop, 25):
        threads.append(d.sim.start_call(address, *words, priority=priority))
        d.run(1 / 2400)
    for thread in threads:
        d.sim.finish_call(thread, timeout=5)
    d.start()
    sound = d.cmd(0x11, d.bank(data), 0, 0x400, 0, 0, 0)
    d.ticks(3)
    d.check("plays again", (d.cmd(0x19, sound) == sound, len(d.playing())), (True, 1))


@harness.scenario(skip=("callback", "set_param"))
def what_goes_on_while_a_call_waits_for_the_lock(d):
    """The game has the lock (0x43) and a module's call waits for it. Commands that only ask, 0x08 and the load of a bank go on
    all the same. A driver fails in which one of them waits. Whether the module's call waits is
    checked by a_call_waits_for_the_lock alone."""
    d.start()
    data = grains.bank(grains.sound([grains.tone(), grains.wait()]))
    sound = d.cmd(0x11, d.bank(data), 0, 0x400, 0, 0, 0)
    d.ticks(3)
    d.check("the lock", d.cmd(0x43), 1)
    thread = d.sim.start_call(d.sim.function("snd989", 32), sound, 300, 0, priority=20)
    d.run(1 / 2400)
    d.check("0x19", d.cmd(0x19, sound), sound)
    d.check("0x0A", d.cmd(0x0A, 0), 0x400)
    ticks = d.cmd(0x41)
    d.check("0x4A", d.cmd(0x4A) > 0, True)
    d.cmd(8)
    d.check("a bank", d.bank(data) != 0, True)
    d.ticks(4)
    d.check("ticks", d.cmd(0x41), ticks)
    d.cmd(0x46)
    d.sim.finish_call(thread)
    d.check("free", d.cmd(0x19, sound), sound)


@scenario()
def order_of_calls_that_wait_for_the_lock(d):
    """Three threads set a volume while a fourth has the lock. Up to 3.0.1 the most urgent goes first, later the one that
    came first, and only then the most urgent. A driver fails that lets them go in another order, and one that does not
    let them wait at all (a_call_waits_for_the_lock)."""
    d.start()
    data = grains.bank(grains.sound([grains.tone(), grains.wait()]))
    bank = d.bank(data)
    sounds = [d.cmd(0x11, bank, 0, 0x400, 0, 0, 0) for _ in range(3)]
    d.ticks(3)
    lock, volume, unlock = (d.sim.function("snd989", n) for n in (LOCK, 32, UNLOCK))
    keep = caller(d, (lock, 1), (d.sim.function("thbase", 33), 20000), (unlock, 0))
    late = d.version >= "3.1.3"
    for level, priorities, came, went in ((300, (10, 20, 30), (2, 1, 0), (2, 0, 1) if late else (0, 1, 2)),
                                          (400, (30, 20, 10), (0, 1, 2), (0, 2, 1) if late else (2, 1, 0)),
                                          (500, (20, 20, 20), (2, 0, 1), (2, 0, 1))):
        holder = d.sim.start_call(keep, priority=5)
        d.run(1 / 2400)
        before, threads = len(d.sim.trace("set_param")), []
        for i in came:
            threads.append(d.sim.start_call(volume, sounds[i], level, 0, priority=priorities[i]))
            d.run(1 / 2400)
        for thread in (holder, *threads):
            d.sim.finish_call(thread)
        d.check("order", [r.where for r in d.sim.trace("set_param")[before:] if r.register == "VOLL"], list(went))
        d.ticks(8)


@scenario()
def releases_do_not_add_up(d):
    """Releases of a free lock leave nothing behind that a later wait could take for its own."""
    d.start()
    for _ in range(3):
        d.cmd(0x46)
    d.check("taken", d.cmd(0x43), 1)
    thread = wait_for_lock(d)
    d.run(0.001)
    d.check("waits all the same", returned(d, thread))
    d.cmd(0x46)
    d.check("has it", returned(d, thread), 1)
    d.cmd(0x46)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8"))
def an_interrupt_handler_releases_the_lock(d):
    d.start()
    catch_errors(d)
    unlock = d.sim.function("snd989", UNLOCK)
    d.cmd(0x43)
    in_an_interrupt(d, unlock)
    d.check("free", d.cmd(0x43), 1)
    thread = wait_for_lock(d)
    d.run(0.001)
    in_an_interrupt(d, unlock)
    d.check("a waiting thread has it", returned(d, thread), 1)
    d.check("nobody else", d.cmd(0x43), 0)
    d.cmd(0x46)
    errors(d, "errors", [])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def the_lock_with_interrupts_off(d):
    """Taking and releasing it when nobody waits."""
    d.start()
    catch_errors(d)
    for wait in 0, 1:
        d.check("taken", d.sim.call_address(with_interrupts_off(d, LOCK, wait)), 1)
        d.check("not twice", d.sim.call_address(with_interrupts_off(d, LOCK, 0)), 0)
        d.sim.call_address(with_interrupts_off(d, UNLOCK))
        d.check("free", d.cmd(0x43), 1)
        d.cmd(0x46)
    errors(d, "errors")
    d.ticks(2)
    d.check("ticks go on", d.cmd(0x41) > 0, True)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1"))
def waiting_with_interrupts_off(d):
    """It is reported, and the thread waits like any other."""
    d.start()
    catch_errors(d)
    d.cmd(0x43)
    thread = d.sim.start_call(with_interrupts_off(d, LOCK, 1))
    d.check("waits", returned(d, thread))
    errors(d, "errors", [] if d.version >= "2.9.13" else [[0x4F, 0, 0, 0]])
    d.cmd(0x46)
    d.check("has it", returned(d, thread), 1)
    d.check("nobody else", d.cmd(0x43), 0)
    d.cmd(0x46)
    d.ticks(2)


# ---- keys ----

@scenario()
def keys_of_voices_that_nobody_has(d):
    """Export 90 has a third argument only in PAL: whether the voice goes to the reverb."""
    d.start()
    for arguments in ((0, 0, 1), (0, 23, 0), (1, 0, 1), (1, 23, 1)):
        export(d, KEY_ON, *arguments)
    d.ticks(1)
    export(d, KEY_ON, 0, 0, 0)
    export(d, KEY_ON, 1, 5, 1)
    d.ticks(1)
    for core, voice in ((0, 0), (0, 23), (1, 0), (1, 5), (1, 23)):
        export(d, KEY_OFF, core, voice)
    d.ticks(2)


def block(**options):
    tone = makebank.tone(prio=50, **options)
    return makebank.block_bank([makebank.sound([makebank.play(tone)])])


# ---- music by hand: exports 81 to 86 ----

def events(*bytes_):
    return bytes(bytes_)


def part_of(d, parts, programs=None):
    """Plays a group of these event streams; the place in the IOP's memory of the first part's state, which begins
    with the word at +0x28 of its sequence block. The block is found by its id."""
    name = "HAND"
    blocks = [makebank.sequence(p, name, 0x5EED0 + i, 342857, 480) for i, p in enumerate(parts)]
    programs = programs or [makebank.program([makebank.tone(prio=50, bend_up=12, adsr2=0x1FCD)])]
    d.h = d.cmd(0x11, d.bank(makebank.music_bank(programs, id=name, music=makebank.group(blocks, name))), 0,
                0x400, 0, 0, 0)
    ram, at = bytes(d.sim.ram), -1
    while (at := ram.find(struct.pack("<I", 0x5EED0), at + 1)) >= 0:
        if at % 4 == 0 and ram[at - 8:at - 4] in (b"MID ", b" DIM"):
            return at - 8 + 0x28
        if at % 4 == 0 and ram[at - 12:at - 8] in (b"MID ", b" DIM"):
            return at - 12 + 0x28
    raise LookupError("the part is not in the memory")


# Events without a status of their own have that of the one before. While the first waits, the status is known and
# the place in the events is at the data of the next: that is what the functions work on.
LATER = makebank.pulses(2000)


@scenario(music=True)
def music_note_on_by_hand(d):
    d.start()
    q = part_of(d, [events(0, 0x90, 60, 100, *LATER, 64, 90, 0, 0xFF, 0x2F, 0)])
    d.ticks(3)
    export(d, 81, q)
    d.check("second voice", d.cmd(0x42, 0), 3)
    export(d, 81, q)
    d.check("third voice", d.cmd(0x42, 0), 7)
    d.ticks(3)


@scenario(music=True)
def music_note_off_by_hand(d):
    d.start()
    q = part_of(d, [events(0, 0x90, 60, 100, 0, 64, 100, 0, 0x91, 60, 100, 0, 0xD0, 50,
                           *LATER, 60, 0, 0xFF, 0x2F, 0)])
    d.ticks(3)
    export(d, 82, q)
    d.ticks(3)
    d.check("one key only, of one channel", [v.number for v in d.sim.voices() if v.phase != "release"], [1, 2])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def music_bend_by_hand(d):
    d.start()
    q = part_of(d, [events(0, 0x90, 60, 100, 0, 0x91, 60, 100, 0, 0xE0, 0, 64, *LATER, 5, 100, 0, 0xFF, 0x2F, 0)])
    d.ticks(3)
    export(d, 83, q)
    d.ticks(1)
    d.check("pitches", [d.voice(v)["pitch"] for v in (0, 1)])


@scenario(music=True)
def music_pedal_by_hand(d):
    """Export 85 lets go of the notes held on the channel of the last event, and ends the holding there."""
    d.start()
    q = part_of(d, [events(0, 0x90, 60, 100, 0, 62, 100, 0, 0x91, 60, 100, 0, 0xB1, 64, 127, 0, 0xB0, 64, 127,
                           0, 0xD1, 60, 0, 0xD0, 60, *LATER, 62, 0, 0xFF, 0x2F, 0)])
    d.ticks(3)
    export(d, 85, q)
    d.ticks(3)
    d.check("held", [v.number for v in d.sim.voices() if v.phase != "release"], [1, 2])
    export(d, 82, q)            # the pedal is up now
    d.ticks(3)
    d.check("then", [v.number for v in d.sim.voices() if v.phase != "release"], [2])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3"))
def music_channels_reset_by_hand(d):
    d.start()
    programs = [makebank.program([makebank.tone(prio=50, vol=v, bend_up=12)]) for v in (127, 40)]
    q = part_of(d, [events(0, 0xC0, 1, 0, 0xB0, 7, 50, 0, 10, 0, 0, 0xE0, 0, 100, 0, 0x90, 60, 100,
                           *makebank.pulses(200), 60, 100, 0, 0xFF, 0x2F, 0)], programs)
    d.ticks(3)
    export(d, 86, q)
    d.check("the voice stays as it is", d.voice(0))
    d.ticks(50)
    d.check("the next one", {k: v for k, v in d.voice(1).items() if k in ("volume_left", "volume_right", "pitch")})


@scenario(music=True)
def script_in_music_without_a_group(d):
    """Operations that need no group are harmless there: unknown ones, and none at all."""
    d.start()
    track = makebank.track((0, makebank.script()), (0, makebank.script(8, 0x42)),
                           (24, makebank.note_on(0, 60, 100)), (2000, makebank.end()))
    bank = d.bank(makebank.music_bank([makebank.program([makebank.tone(prio=50)])], id="ONE",
                                      records=[makebank.music_record(4, "ONE")],
                                      music=makebank.sequence(track, "ONE", "ONE", 342857, 480)))
    h = d.cmd(0x11, bank, 0, 0x400, 0, 0, 0)
    d.ticks(10)
    d.check("plays", d.cmd(0x19, h) != 0, True)


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"), music=True)
def register_16_of_no_music(d):
    d.start()
    catch_errors(d)
    d.cmd(0x29, 0, 15, 5)
    d.cmd(0x29, 0, 16, 0x1FFFF)
    d.cmd(0x29, 0, -1, 7)
    errors(d, "errors", [[0x5C, 16, 0xFFFFFFFF, 0], [0x5C, 0xFFFFFFFF, 7, 0]])


@scenario(versions=("2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"), music=True)
def register_16_of_music(d):
    """The error is all that happens to what can be seen."""
    d.start()
    catch_errors(d)
    part_of(d, [events(0, 0x90, 60, 100, *LATER, 0xFF, 0x2F, 0)])
    d.ticks(2)
    for number in 0, 15, 16:
        d.cmd(0x29, d.h, number, 33)
    d.check("registers", [d.cmd(0x28, d.h, n) for n in range(16)], [33] + [0] * 14 + [33])
    errors(d, "errors", [[0x5C, 16, 33, 0]])
    d.ticks(3)
    d.cmd(0x15, d.h)
    d.ticks(3)


# ---- other ----

@scenario()
def list_of_free_sound_memory_is_printed(d):
    d.start()
    for address in (0x9000, 0x20000, 0x100000):
        d.cmd(0x48, address, 0x400)
    before = len(d.sim.printed())
    export(d, 104)
    text = d.sim.printed()[before:]
    pieces = [(0x5040, 0x3FC0), (0x9400, 0x16C00), (0x20400, 0xDFC00), (0x100400, 0xFFC00)]
    numbers = re.findall(r"\b(?:0x)?[0-9a-f]+\b", text)
    d.check("addresses in both bases, and sizes", [[s in numbers for s in (str(a), f"{a:#x}", str(n))]
                                                   for a, n in pieces], [[True] * 3] * 4)
    d.check("no others", sum(n in numbers for n in ("0x9000", "0x20000", "0x100000")), 0)


@scenario()
def transfer_channel_taken_by_a_module(d):
    """With one channel gone, reverb and banks use the other; given back, the first is used again."""
    d.start()
    d.check("taken", export(d, 88), 0)
    d.cmd(0x0E, 2, 1)
    d.ticks(12)
    d.check("bank", d.bank(block()) != 0, True)
    export(d, 89, 0)
    d.cmd(0x0E, 2, 2)
    d.ticks(12)
    d.check("both free", [export(d, 88), export(d, 88), export(d, 88)], [0, 1, -1])
    export(d, 89, 1)
    d.check("the one given back", export(d, 88), 1)
    for channel in 0, 1:
        export(d, 89, channel)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def reverb_waits_for_a_transfer_channel(d):
    d.start()
    export(d, 88)
    export(d, 88)
    call = d.sim.rpc_start(harness.COMMANDS, 0x0E, [2, 1], 12)
    d.ticks(5)
    d.check("waits", d.sim.rpc_poll(call))
    export(d, 89, 1)
    d.sim.rpc_result(call)
    d.ticks(12)
    export(d, 89, 0)


# ---- loading ----

@scenario(streams=True, args=("stream_priority=80",))
def stream_priority(d):
    d.start()
    before = {t.id for t in d.sim.threads()}
    d.check("set up", d.cmd(0x2A, 1, 0x2000, 1, 0), int(d.version >= "2.8.2"))       # 2.6.8 gives no answer
    added = [t.priority for t in d.sim.threads() if t.id not in before]
    d.check("priorities", (min(added), max(added) <= 83), (80, True))


def fill(d, leave):
    """Takes all of the IOP's memory but one piece."""
    kept = d.sim.alloc(leave) if leave else 0
    size = 0x100000
    while size >= 0x100:
        try:
            d.sim.alloc(size)
        except MemoryError:
            size //= 2
    if kept:
        d.sim.free(kept)


@scenario(args=("limit_2meg",))
def limit_2meg_does_nothing_with_less(d):
    """With less than 2 MB free a load takes what there is, in pieces of 16 bytes at least."""
    d.start()
    samples = [makebank.square(frames=2000)]
    data = makebank.block_bank([makebank.sound([makebank.play(makebank.tone(prio=50))])], samples)
    fill(d, 0x3000)
    at = d.bank(data)
    d.check("loaded", at != 0, True)
    d.check("largest piece", max(r.size for r in d.sim.trace("voice_trans")) < 0x3000, True)
    d.cmd(0x11, at, 0, 0x400, 0, 0, 0)
    d.ticks(3)


def second_copy(d, leave):
    """Starts a second copy of the module, without arguments, when one piece of memory is left; its result and the
    error it prints."""
    copy = d.sim.load(d._module, name="989SND.IRX", start=False)
    delay = d.sim.function("thbase", 33)
    thread = d.sim.start_call(caller(d, (delay, 1000), (copy.entry, 1, True)), gp=copy.gp)
    fill(d, leave)
    result = d.sim.finish_call(thread)
    errors = [line for line in d.sim.printed().splitlines() if "error" in line.lower()]
    return result, [int(re.search(r"\d+", line.split("rror", 1)[1])[0]) for line in errors]


@scenario()
def no_memory_for_commands(d):
    d.check("result", second_copy(d, 0), (1, [5]))


@scenario()
def no_memory_for_replies(d):
    d.check("result", second_copy(d, 0x1100 if d.version < "2.9.3" else 0x1000), (1, [6]))


@scenario()
def loaded_twice(d):
    """The second copy can not register the library, which stays the first's, and loads all the same."""
    d.start()
    first = d.sim.function("snd989", 6)
    copy = d.sim.load(d._module, ("do_rpc=0",), name="989SND.IRX")
    d.check("result", copy.result, 0)
    d.check("library", (d.sim.function("snd989", 6) == first, export(d, 6)), (True, 1))
    d.ticks(5)


@scenario(versions=("2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def first_core_into_reverb_alone(d):
    """Command 0x64 leaves the voices of the channels alone, which 0x0D gives back to all."""
    d.start()
    d.cmd(0x4E, 0, 10, 12)
    d.cmd(0x64, 1)
    d.check("range", d.cmd(0x44, 0, 1), 10)
    d.cmd(0x64, 0)
    d.cmd(0x0D, 0, 1)
    d.check("range", d.cmd(0x44, 0, 1), 0)


# ---- parts of the driver that other files leave out ----

@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def reverb_memory_when_there_is_too_little(d):
    """Only the error of who asks: that of a wrong place is for enough memory in all."""
    d.start()
    catch_errors(d)
    d.cmd(0x47, 0x1FA000)
    d.cmd(0x51, 2, 4)
    errors(d, "errors", [[0x55, 0, 0, 0]])
    d.check("free", d.cmd(0x4A), 0xFC0)


def equal_pieces(d, *freed):
    """Frees pieces of one size, each with a place for a reverb area, after all memory was taken, and has an area
    reserved; a negative address takes the piece again."""
    d.start()
    d.cmd(0x47, 0x200000 - 0x5040)
    for address in freed:
        if address < 0:
            d.check("taken again", d.cmd(0x48, -address, 0x18000), -address)
        else:
            d.cmd(0x49, address, 0x18000)
    d.cmd(0x51, 2, 2)
    d.check("free at the end of the lower and the upper",
            [d.cmd(0x48, end - 0x1000, 0x40) != 0 for end in (0x40000, 0xA0000)])


@scenario()
def reverb_memory_of_equal_pieces(d):
    equal_pieces(d, 0x30000, 0x90000)


@scenario()
def reverb_memory_of_equal_pieces_upper_first(d):
    equal_pieces(d, 0x90000, 0x30000)


@scenario()
def reverb_memory_of_equal_pieces_one_freed_again(d):
    """The one that has the first place in the list is taken, not the one that is free for longer."""
    equal_pieces(d, 0x30000, 0x90000, -0x30000, 0x30000)


def free_list(d, *steps):
    """Takes (0x48) and frees (0x49) parts, and checks after each which place of the list each free piece has."""
    d.start()
    at = d.sim.alloc(4)
    for name, number, address, size in steps:
        d.cmd(number, address, size)
        found = []
        for place in range(12):
            size = export(d, 108, place, at)
            found.append((d.sim.words(at, 1)[0], size) if size else None)
        d.check(name, found)


CUTS = (("cut in two", 0x48, 0x20000, 0x1000), ("again", 0x48, 0x40000, 0x1000),
        ("and lower", 0x48, 0x10000, 0x1000))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def places_in_the_list_of_free_memory(d):
    free_list(d, *CUTS, ("beginning", 0x48, 0x41000, 0x1000), ("end", 0x48, 0x1F000, 0x1000),
              ("all of a piece", 0x48, 0x11000, 0xE000), ("joined to what is after", 0x49, 0x40000, 0x2000),
              ("alone, in the first empty place", 0x49, 0x18000, 0x100),
              ("joined to what is before", 0x49, 0x18100, 0x100), ("joined on both sides", 0x49, 0x10000, 0x8000),
              ("and once more", 0x49, 0x18200, 0x8E00))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def a_piece_that_grows_moves_to_an_empty_place(d):
    free_list(d, *CUTS, ("end", 0x48, 0x1F000, 0x1000), ("second place empty", 0x48, 0x21000, 0x1F000),
              ("joined to what is before", 0x49, 0x1F000, 0x1000), ("end", 0x48, 0x5040, 0xAFC0),
              ("joined to what is after", 0x49, 0x40000, 0x1000))


@scenario()
def pan_ramps_to_new_goals(d):
    """In the time between the goals, up, down, and half a circle either way."""
    d.start()
    bank = d.bank(block())
    for start, *goals in ((0, 90, 150), (350, 200, 120), (0, 180, 0), (180, 0, 180), (10, 190, 191), (90, 300, 90)):
        for direction in 0, 1, -1:
            h = d.cmd(0x11, bank, 0, 0x400, start, 0, 0)
            d.ticks(2)
            for goal in goals:
                d.cmd(0x23, h, goal, direction, 24, 3)
                d.ticks(9)
            d.ticks(40)
            d.cmd(0x15, h)
            d.ticks(3)


@scenario()
def two_pieces_of_the_same_size(d):
    """A cut in the middle of a free piece leaves two of the same size: the lower one is given first, whether 0x48 or
    a reverb area made the cut. A piece that has had that size before the cut still goes before both."""
    d.start()
    d.cmd(0x47, d.cmd(0x4B))
    for size, cut, length in ((0x8000, 0x3000, 0x2000), (0x2000, 0x800, 0x1000)):
        d.cmd(0x49, 0x10000, size)
        d.check("cut", d.cmd(0x48, 0x10000 + cut, length), 0x10000 + cut)
        half = (size - length) // 2
        d.check("lower, upper", (d.cmd(0x47, half), d.cmd(0x47, half)), (0x10000, 0x10000 + cut + length))
        d.check("none left", d.cmd(0x4A), 0)
    d.cmd(0x49, 0x50000, 0x3000)
    d.cmd(0x49, 0x10000, 0x8000)
    d.cmd(0x48, 0x13000, 0x2000)
    d.check("older, lower, upper", [d.cmd(0x47, 0x3000) for _ in range(3)], [0x50000, 0x10000, 0x15000])
    if d.version in harness.NO_REVERB:
        return
    d.cmd(0x49, 0x10000, 0x20000)
    free = d.cmd(0x4A)
    d.cmd(0x51, 1, 1)
    area = free - d.cmd(0x4A)
    d.check("reverb area", area > 0, True)
    d.cmd(0x49, 0x20000 - area, area)
    d.cmd(0x47, d.cmd(0x4B))
    d.cmd(0x49, 0x20000 - area - 0x800, area + 0x1000)
    d.cmd(0x51, 2, 1)
    d.check("around a reverb area", [d.cmd(0x47, 0x800) for _ in range(2)], [0x20000 - area - 0x800, 0x20000])
