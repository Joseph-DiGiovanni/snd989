# SPDX-License-Identifier: MIT
"""The module itself (docs/spec/10-module.md): arguments, startup and shutdown, the tick, the remote calls and their
reply words, the batch command, sound chip memory, exports by number, extensions, callbacks, status packets."""
import random
import struct

import harness

COMMANDS, LOADS = 0x123456, 0x123457
ERROR = 100                                     # the number of the callback that stands for the error handler
SOUND_MEMORY = 0x200000 - 0x5040
# Sectors of a bank of effects and of a stream on the games' discs, for 2.9.13 the first edition of Going Commando
EFFECTS = {"2.6.8": 123171, "2.8.2": 38210, "2.9.3": 771966, "2.9.8": 417181, "2.9.13": 1283744, "3.0.0": 683717, "3.0.1": 683717}
STREAM = {"2.6.8": 186638, "2.8.2": 37923, "2.9.3": 12345, "2.9.8": 12345, "2.9.13": 1225458, "3.0.0": 19353}
LOOPING = 5                                     # one of its sounds, which goes on until it is stopped


# ---- helpers ----

def scenario(name=None, **options):
    """The harness's, without the comparison of the calls of callbacks: they are checked with the arguments that mean
    something, for the other registers hold whatever was left in them."""
    return harness.scenario(name, skip=("callback",), **options)


def words(data):
    return list(struct.unpack(f"<{len(data) // 4}I", data))


def reply(d, number, *arguments, size=12):
    """A command's reply, all words of it."""
    return words(d.sim.rpc(COMMANDS, number, [a & 0xFFFFFFFF for a in arguments], size))


def pack(commands, version):
    """The argument of command 0x4D for commands given as (number, word...) or (number, bytes)."""
    out = struct.pack("<i", len(commands))
    for number, *arguments in commands:
        if arguments and isinstance(arguments[0], bytes):
            data = arguments[0]
        else:
            data = b"".join(struct.pack("<I", a & 0xFFFFFFFF) for a in arguments)
        if version < "2.9.3":
            out += struct.pack("<28sI", data, number)
            continue
        out += struct.pack("<HH", number, len(data)) + data + bytes(-len(data) % 4)
    return out


def batch(d, commands, extra=0):
    return words(d.sim.rpc(COMMANDS, 0x4D, pack(commands, d.version), 4 * (len(commands) + 2 + extra)))


def export(d, ordinal, *arguments):
    return d.sim.call("snd989", ordinal, *arguments)


def signed(value):
    return value - (1 << 32) if value >> 31 else value


def catch_errors(d):
    export(d, 100, d.sim.callback(ERROR))


def new_records(d, *kinds):
    """The records of these kinds since the last call for them."""
    records = d.sim.trace(*kinds)
    seen = d.__dict__.setdefault("seen", {})
    first, seen[kinds] = seen.get(kinds, 0), len(records)
    return records[first:]


def called(d, name, number, count):
    """Checks the calls of callbacks since the last look, with the arguments that mean something."""
    d.check(name, [[r.a0, r.a1, r.a2, r.a3][:count] for r in new_records(d, "callback") if r.id == number])


def errors(d, name):
    called(d, name, ERROR, 4)


def memory(d, name):
    d.check(name, (d.cmd(0x4A), d.cmd(0x4B)))


# ---- loading ----

@scenario()
def loading_leaves_the_sound_chip_alone(d):
    d.check("records", [r.kind for r in d.sim.trace("sd_init", "set_param", "set_switch", "core_attr", "timer")])
    d.check("started", export(d, 6))


@scenario(args=("tick_priority=11", "rpc_priority 70"))
def arguments_with_and_without_equals_sign(d):
    d.start()
    priorities = {t.priority for t in d.sim.threads()}
    d.check("priorities", [p in priorities for p in (11, 70, 71)])


@scenario(args=("tick_priority12", "rpc_priority=x=-3,71", "Do_rpc=0", "nonsense", "limit_2meg=0"))
def arguments_take_the_first_number_and_unknown_ones_are_ignored(d):
    # the first number of the second argument is -3, which is no valid priority: the commands are not served
    d.check("command thread", any(t.priority == 71 for t in d.sim.threads()))
    d.check("startup by export", export(d, 4, 0))
    d.check("tick thread", any(t.priority == 12 for t in d.sim.threads()))


def no_remote_calls(d):
    try:
        d.sim.rpc(COMMANDS, 0x41, [], 12)
        served = True
    except RuntimeError:
        served = False
    d.check("served", served)
    d.check("startup by export", export(d, 4, 0))
    d.ticks(3)
    d.check("ticks", export(d, 70) >= 3)
    d.check("volume", export(d, 17, 3))


scenario("do_rpc_0", args=("do_rpc=0",))(no_remote_calls)
scenario("do_rpc_2_is_off_too", args=("do_rpc=2",))(no_remote_calls)
scenario("do_rpc_without_a_number", args=("do_rpc",))(no_remote_calls)


# ---- startup and shutdown ----

@scenario()
def startup(d):
    d.start()
    d.check("started", export(d, 6))
    d.check("volumes", [d.cmd(0x0A, c) for c in range(7)] + [d.cmd(0x0A, 8 if d.version < "2.9.8" else 16)])
    d.check("mode", d.cmd(0x0C))
    d.check("free voices", [d.cmd(0x42, c) for c in (0, 1)])
    memory(d, "sound memory")
    d.ticks(5)


@scenario()
def startup_twice(d):
    d.start()
    d.cmd(9, 2, 0x111)
    d.cmd(0x47, 0x1000)
    d.start()
    d.check("by export", signed(export(d, 4, 0)))
    d.check("volume kept", d.cmd(0x0A, 2))
    memory(d, "memory kept")


@scenario()
def startup_by_export(d):
    d.check("result", export(d, 4, 0))
    d.check("started", export(d, 6))
    d.ticks(4)


@scenario()
def shutdown(d):
    d.start()
    d.cmd(9, 2, 0x111)
    d.ticks(20)
    reply(d, 1)
    d.check("started", export(d, 6))
    d.sim.run(0.1)


@scenario()
def shutdown_and_startup(d):
    d.start()
    d.cmd(0x47, 0x1000)
    d.cmd(9, 2, 0x111)
    d.cmd(0x0B, 1)
    d.cmd(0x27, 55)
    d.ticks(30)
    ticks = d.cmd(0x41)
    d.check("shutdown by export", export(d, 5))
    d.check("ticks stand still", d.cmd(0x41) == ticks)
    d.start()
    d.check("again", (export(d, 6), d.cmd(0x0A, 2), d.cmd(0x0C)))
    d.check("global register kept", d.cmd(0x26))
    d.check("ticks go on", 0 <= d.cmd(0x41) - ticks <= 1)
    memory(d, "all sound memory free")
    d.ticks(5)


@scenario()
def shutdown_with_reverb(d):
    d.start()
    d.cmd(0x0E, 3, 2)
    d.cmd(0x0F, 3, 0x1000, 0x2000)
    d.ticks(12)             # the reverb area is cleared by then
    reply(d, 1)
    d.start()
    memory(d, "all sound memory free")


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), iso=True)
def shutdown_unloads_banks_and_stops_their_sounds(d):
    d.start()
    bank = d.load(3, EFFECTS[d.version], 0)
    d.cmd(8)
    d.cmd(0x11, bank, LOOPING, 0x400, 0, 0, 0)
    d.ticks(10)
    reply(d, 1)
    d.start()
    memory(d, "all sound memory free")


@scenario(versions=("2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def startup_flags(d):
    d.start(3)
    catch_errors(d)
    d.cmd(0x47, 0x400000)
    errors(d, "the handler is called although messages are off")


# ---- the tick ----

@scenario()
def tick_rate(d):
    d.start()
    before = d.cmd(0x41)
    d.sim.run(1)
    d.check("ticks in a second", d.cmd(0x41) - before)


@scenario()
def held_ticks_are_made_up_for(d):
    d.start()
    d.ticks(3)
    d.check("lock", (d.cmd(0x43), d.cmd(0x43)))
    held = d.cmd(0x41)
    export(d, 90, 1, 5)
    d.ticks(10)
    d.check("counter while held", d.cmd(0x41) - held)
    d.check("no key-on while held", len(d.sim.trace("set_switch")))
    d.cmd(0x46)
    d.ticks(1)
    d.check("counter after", d.cmd(0x41) - held)
    d.check("free again", d.cmd(0x43))
    d.cmd(0x46)


@scenario()
def key_requests_wait_for_the_tick(d):
    d.start()
    d.ticks(2)
    export(d, 90, 0, 3)             # on, then taken back by the off
    export(d, 91, 0, 3)
    export(d, 90, 0, 4)
    export(d, 91, 0, 9)             # off, then on: both are written
    export(d, 90, 0, 9)
    d.check("nothing yet", len(d.sim.trace("set_switch")))
    d.ticks(2)
    export(d, 91, 1, 23)            # only one core: both are written
    d.ticks(2)
    export(d, 90, 1, 0)
    d.ticks(2)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), iso=True, options={"cd_seek": 30.0})
def disc_that_does_not_answer(d):
    """The driver breaks a read off after 2400 ticks; the watch starts anew with each read. 2.8.2 does not."""
    d.start()
    catch_errors(d)
    d.cmd(0x2A, 1, 0x2000, 1, 1)
    d.sim.write(d.packet, [1, 0, 0, 0, 0, 0, 0, 0], d.sim.ee)
    d.cmd(0x38, 1000, 4, 0x200000)
    d.ticks(2395)
    d.check("before", (d.packet_words()[0], d.cmd(0x36, 0)))
    d.ticks(20)
    d.check("after", (d.packet_words()[0], d.packet_words()[4], d.cmd(0x36, 0)))
    d.check("error", [(r.a0, r.a1, r.a2) for r in new_records(d, "callback")])
    d.ticks(100)
    d.cmd(0x38, 2000, 4, 0x200000)
    d.ticks(2425)


# ---- replies ----

@scenario()
def reply_marks(d):
    d.start()
    d.cmd(0x0A, 3)
    d.check("one", reply(d, 0x0A, 3))
    d.check("a third of it", reply(d, 0x0A, 3, size=8))
    d.check("no commands", words(d.sim.rpc(COMMANDS, 0x4D, struct.pack("<I", 0), 8)))
    d.check("less than none", words(d.sim.rpc(COMMANDS, 0x4D, struct.pack("<i", -5), 8)))


HARMLESS = {    # arguments for a driver without banks, sounds or streams; None: not sent
    0x00: None, 0x01: None, 0x02: (0, 0x747572, 0), 0x04: (0, 0x747572, 0), 0x07: None, 0x09: (1, 0x200),
    0x0E: (3, 0), 0x3E: None, 0x3F: None, 0x40: None, 0x44: None, 0x45: None, 0x4D: None, 0x57: None, 0x59: None,
    0x5A: None, 0x5B: None, 0x2A: None, 0x41: None, 0x03: None, 0x05: None, 0x38: None, 0x35: None,
}


@scenario()
def which_commands_leave_the_reply_word(d):
    d.start()
    d.cmd(9, 3, 0x155)
    kept = []
    for number in range(0x53 if d.version < "2.8.2" else 0x54 if d.version < "2.9.3" else 0x5C if d.version < "2.9.5" else 0x60 if d.version < "2.9.8" else 0x65):
        arguments = HARMLESS.get(number, (0,) * 12)
        if arguments is None:
            continue
        d.cmd(0x0A, 3)              # its result, 0x155, stays in the word if the command has none
        value = d.cmd(number, *arguments)
        kept.append((number, value))
    d.check("reply words", kept)


@scenario()
def reply_words_of_commands_that_change_something(d):
    d.start()
    d.cmd(9, 3, 0x155)
    for name, commands in (
            ("a voice", [(0x44, 1, 5), (0x0A, 3), (0x45, 47)]),
            ("a look at a missing file", [(0x0A, 3), (0x38, 0, 0, 0), (0x0A, 3), (0x35,)]),
            ("memory of the IOP", [(0x0A, 3), (0x3A, 0)])):
        d.check(name, batch(d, commands)[1:-1])
    if d.version >= "2.9.3":
        d.check("load that finds no bank", d.cmd(0x59, d.sim.alloc(64)))
    address = d.cmd(0x39, 1000)
    d.check("memory of the IOP", (d.handle(address), address & 0xFF))
    d.check("freed", reply(d, 0x3A, address)[1] == address)
    d.check("given again", d.cmd(0x39, 1000) == address)


# ---- many commands in one call ----

@scenario()
def batch_results_in_order(d):
    d.start()
    d.check("results", batch(d, [(9, 1, 100), (0x0A, 1), (9, 1, 200), (0x0A, 1), (0x0C,), (0x19, -1)]))
    d.check("words of an earlier reply stay", batch(d, [(9, 1, 1), (9, 2, 2), (9, 3, 3), (0x0A, 3)]))
    d.check("the word after the end mark", batch(d, [(0x0A, 1)], extra=2))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def batch_pads_arguments_to_words(d):
    d.start()
    d.check("results", batch(d, [
        (9, struct.pack("<IB", 2, 77)), (0x0A, b"\x02"),            # 5 bytes and 1
        (9, struct.pack("<IH", 3, 88)), (0x0A, b"\x03\x00"),        # 6 and 2
        (9, struct.pack("<IHB", 4, 99, 0)), (0x0A, b"\x04\x00\x00"), (0x0A, 2)]))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def batch_in_a_batch(d):
    d.start()
    inner = pack([(0x0A, 1), (9, 1, 300), (0x0A, 1)], d.version)
    d.check("results", batch(d, [(0x4B,), (0x4D, inner), (0x0A, 2)], extra=2))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def batch_of_256(d):
    d.start()
    commands = [(9, i // 2 % 7, i) if i % 2 == 0 else (0x0A, i // 2 % 7) for i in range(256)]
    d.check("results", batch(d, commands)[1::2])
    d.check("marks", (lambda r: (r[0], r[-1]))(batch(d, commands)))


@scenario()
def batch_runs_within_a_tick(d):
    d.start()
    d.ticks(2)
    batch(d, [(9, 8 if d.version < "2.9.8" else 16, v) for v in (0x400, 0x300, 0x200, -5, 0x500)])
    d.ticks(1)


@scenario()
def unknown_function_of_the_load_service(d):
    d.start()
    d.check("results", [d.load(n, 0, 0) for n in (0, 1, 6, 0x11, 0x56, 0x58, 0x5A)])


# ---- argument words ----

@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), iso=True)
def halfword_arguments_ignore_the_high_half(d):
    d.start()
    bank = d.load(3, EFFECTS[d.version], 0)
    d.cmd(8)
    for high in (0, 0x7FFF0000, 0xFFFF0000):
        sound = d.cmd(0x11, bank, LOOPING, 0x400, 90, high | 0x0123, high | 0xF000)
        d.ticks(3)
        d.cmd(0x1F, sound, high | 0x4000)
        d.cmd(0x20, sound, high | 0xFF00)
        d.ticks(2)
        d.cmd(0x21, sound, 0x18, 0, 0, high | 0x0200, high | 0x8000)
        d.ticks(2)
        d.cmd(0x22, sound, high | 0x0100, high | 24, high)
        d.ticks(30)
        d.cmd(0x15, sound)
        d.ticks(5)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), iso=True)
def fade_out_and_stop_with_sign_extension(d):
    d.start()
    bank = d.load(3, EFFECTS[d.version], 0)
    d.cmd(8)
    for word in (0xFFFFFFFC, 0x0000FFFC):       # -4 either way
        sound = d.cmd(0x11, bank, LOOPING, 0x400, 0, 0, 0)
        d.ticks(4)
        d.cmd(0x22, sound, word, 20, 0)
        d.ticks(40)
        d.check("ended", d.cmd(0x19, sound))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0"), iso=True)
def stream_arguments_are_packed_in_halves(d):
    d.start()
    d.check("set up", d.cmd(0x2A, 1, 0x2000, 1, 0xF0))      # any nonzero word becomes a result of 1
    last = [2, 0] + ([0] if d.version >= "2.9.8" else []) + [0]
    sound = d.cmd(0x2C, STREAM[d.version], 0, 0x300 << 16, 90 << 16, *last)
    d.sim.run(1)
    d.cmd(0x2F, sound)
    d.sim.run(0.2)
    sound = d.cmd(0x2C, STREAM[d.version], 0, 0x100 << 16, 270 << 16, *last)
    d.sim.run(0.7)
    d.check("begun", d.cmd(0x4F, sound))


@scenario(versions=("2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def pal_commands(d):
    d.start()
    catch_errors(d)
    d.cmd(9, 3, 0x155)
    for number in (0x2B, 0x54, 0x55, 0x5D, 0x5E, 0x5F, 0x61, 0x62, 0x63):
        d.cmd(0x0A, 3)
        d.check(f"{number:#x}", d.cmd(number, *(0,) * 8))
    errors(d, "errors")
    d.cmd(0x64, 1)
    d.cmd(0x64, 0)
    d.check("function that is gone", export(d, 120))
    errors(d, "its error")


# ---- sound chip memory ----

@scenario()
def sound_memory_sizes(d):
    d.start()
    catch_errors(d)
    for size in (0, 1, 63, 64, 65, 100, 0x1000, 0x12345):
        d.check(f"{size} bytes", d.cmd(0x47, size))
    memory(d, "left")
    d.check("too much", d.cmd(0x47, SOUND_MEMORY))
    d.check("just all that is left", d.cmd(0x47, d.cmd(0x4B)))
    memory(d, "nothing left")
    d.check("one more", d.cmd(0x47, 1))
    errors(d, "errors")


@scenario()
def sound_memory_is_joined(d):
    d.start()
    pieces = [d.cmd(0x47, 0x1000) for _ in range(6)]
    for i in (1, 3, 5, 2, 0, 4):            # alone, alone, before the rest, between two, before one, last gap
        d.cmd(0x49, pieces[i], 0x1000)
        memory(d, f"after piece {i}")


@scenario()
def sound_memory_best_fit(d):
    d.start()
    pieces = []
    for size in (0x3000, 0x1000, 0x2000, 0x1000, 0x1000, 0x4000):
        pieces.append((d.cmd(0x47, size), size))
        d.cmd(0x47, 0x40)
    for i in (5, 3, 0, 1, 4, 2):            # of the equal ones the first freed is taken first
        d.cmd(0x49, *pieces[i])
    d.check("places", [d.cmd(0x47, size) for size in (0x1000, 0xFC0, 0x1000, 0x40, 0x1800, 0x2FC0, 0x40, 0x800,
                                                    0x40)])
    memory(d, "left")


@scenario()
def sound_memory_equal_rests(d):
    # a piece that has become smaller counts from then on, not from when it was freed
    d.start()
    pieces = []
    for size in (0x2000, 0x1000, 0x3000, 0x1000):
        pieces.append((d.cmd(0x47, size), size))
        d.cmd(0x47, 0x40)
    d.cmd(0x49, *pieces[0])
    d.cmd(0x49, *pieces[1])
    d.check("begin of the larger", d.cmd(0x48, pieces[0][0], 0x1000))
    d.cmd(0x49, *pieces[3])
    d.check("order", [d.cmd(0x47, 0x1000) for _ in range(4)])


@scenario()
def sound_memory_at_an_address(d):
    d.start()
    catch_errors(d)
    d.check("inside", d.cmd(0x48, 0x10000, 0x1000))
    d.check("taken", d.cmd(0x48, 0x10800, 0x40))
    d.check("beginning", d.cmd(0x48, 0x5040, 100))
    d.check("end", d.cmd(0x48, 0x200000 - 0x800, 0x7C1))
    d.check("up to a taken one", d.cmd(0x48, 0x10000 - 0x80, 0x80))
    d.check("exactly a gap", d.cmd(0x48, 0x50C0, 0x10000 - 0x80 - 0x50C0))
    d.check("below the first", d.cmd(0x48, 0x5000, 0x40))
    d.check("not on a multiple of 64", d.cmd(0x48, 0x20008, 0x40))
    memory(d, "left")
    d.check("next", d.cmd(0x47, 0x100))
    d.cmd(0x49, 0x20008, 0x40)
    memory(d, "joined again")
    d.cmd(0x49, 0x30000, 0)
    errors(d, "errors")


@scenario()
def sound_memory_list_is_full(d):
    d.start()
    catch_errors(d)
    pieces = [d.cmd(0x47, 0x40) for _ in range(262)]
    d.cmd(0x47, d.cmd(0x4B))
    for piece in pieces[::2]:               # 131 separate pieces, of which 129 fit
        d.cmd(0x49, piece, 0x40)
    memory(d, "129 pieces")
    errors(d, "errors")
    d.cmd(0x49, pieces[1], 0x40)            # joins three into one
    d.cmd(0x49, pieces[5], 0x40)
    memory(d, "after joining")
    d.check("places", [d.cmd(0x47, size) for size in (0xC0, 0x40, 0x80, 0x40)])
    errors(d, "no more errors")


@scenario()
def sound_memory_at_random(d):
    d.start()
    for seed in range(4):
        rng = random.Random(seed)
        used, log = {}, []
        for _ in range(220):
            what = rng.random()
            if used and what < 0.42:
                address = rng.choice(sorted(used))
                d.cmd(0x49, address, used.pop(address))
            elif what < 0.5 and used:
                # a place at an address right behind a used one, if it is free: 0 or the address
                address = rng.choice(sorted(used))
                behind = address + (used[address] + 63 & ~63)
                if behind + 0x40 <= 0x200000:
                    got = d.cmd(0x48, behind, 0x40)
                    log.append(got)
                    if got:
                        used[got] = 0x40
            else:
                size = rng.choice((1, 0x40, 0x80, 0x100, 0x100, 0x1000, 0x7FF, 0x8000, 0x20000,
                                   rng.randrange(1, 0x30000)))
                got = d.cmd(0x47, size)
                log.append(got)
                if got:
                    used[got] = size
        d.check(f"places {seed}", log)
        memory(d, f"left {seed}")
        for address in sorted(used, key=lambda a: a * 7919 % 10007):
            d.cmd(0x49, address, used[address])
        memory(d, f"all free {seed}")


@scenario()
def reverb_memory_ends_at_128_kilobytes(d):
    d.start()
    catch_errors(d)
    for kind in (1, 9, 5, 2):               # the area leaves holes behind it once the end of memory is taken
        d.cmd(0x47, 0x40)
        d.cmd(0x51, 2, kind)
        memory(d, f"kind {kind} on core 1")
    d.cmd(0x51, 1, 4)
    memory(d, "core 0 below")
    d.cmd(0x0E, 3, 1)
    d.ticks(12)
    d.cmd(0x48, 0x1C0000, 0x40)
    d.cmd(0x51, 1, 3)
    memory(d, "split")
    d.cmd(0x51, 3, 0)
    memory(d, "given back")
    errors(d, "errors")


@scenario()
def reverb_memory_of_the_smallest_piece(d):
    d.start()
    catch_errors(d)
    d.cmd(0x48, 0x90000, 0x40)      # leaves 0x5040-0x90000, 0x90040-0xF0000 and the rest
    d.cmd(0x48, 0xF0000, 0x40)
    d.cmd(0x51, 2, 4)
    d.check("places", [d.cmd(0x47, size) for size in (0x40, 0x9000, 0x20000)])
    memory(d, "left")
    errors(d, "no errors")


@scenario()
def reverb_memory_in_the_wrong_place(d):
    d.start()
    catch_errors(d)
    for end in range(0x20000, 0x200001, 0x20000):       # what is below each boundary is taken
        d.cmd(0x48, end - 0x40, 0x40)
    d.cmd(0x51, 2, 4)
    errors(d, "enough, but not in one place")
    memory(d, "nothing taken")


# ---- exports ----

@scenario()
def exports_do_what_the_commands_do(d):
    d.start()
    catch_errors(d)
    d.check("volume", (export(d, 16, 2, 300), d.cmd(0x0A, 2), export(d, 17, 2))[1:])
    export(d, 18, 2)
    d.check("mode", (d.cmd(0x0C), export(d, 19)))
    export(d, 46, 200)
    d.check("global register", (d.cmd(0x26), export(d, 47)))
    export(d, 20, 1, 1)
    d.check("reserved voices", [d.cmd(0x44, c, 1) for c in (0, 1, 2)])
    export(d, 96, 0, 10, 11)
    d.check("range", [d.cmd(0x44, 0, 1) for _ in range(3)])
    d.check("voice by export", export(d, 72, 3, 1))
    d.check("states", [export(d, 69, v) != 0 for v in (0, 10, 11, 12, 24, 47)])
    export(d, 73, 10)
    d.check("given back", export(d, 69, 10))
    d.check("lock", (export(d, 71, 0), d.cmd(0x43), export(d, 71, 0)))
    export(d, 74)
    d.check("free", d.cmd(0x43))
    d.cmd(0x46)
    export(d, 21, 2, 3)
    export(d, 22, 2, 0x1000, 0x1100)
    d.ticks(12)
    export(d, 23, 2, 0, 4, 3)
    d.ticks(6)
    export(d, 101, 2, 4, 0x800, 1, 2)
    d.ticks(12)
    export(d, 102, 1, 2)
    memory(d, "sound memory")
    d.check("ticks", export(d, 70) == d.cmd(0x41))
    errors(d, "errors")


@scenario()
def exports_for_sounds_that_are_not_there(d):
    d.start()
    for ordinal in (25, 34, 35, 37, 39, 45, 53, 58, 59, 60, 99):
        d.check(f"{ordinal}", signed(export(d, ordinal, 0, 0)))
    for ordinal in (27, 28, 29, 32, 33, 36, 38, 50, 52, 54, 55):
        export(d, ordinal, 0, 0, 0)
    for ordinal in (1, 2, 3, 31, 51):
        export(d, ordinal)
    d.check("playing", signed(export(d, 25, -1)))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def sound_memory_by_export(d):
    d.start()
    first = export(d, 75, 0x100)
    d.check("places", (first, export(d, 76, 0x8000, 0x100), export(d, 76, 0x8000, 0x100)))
    d.check("free", (export(d, 78), export(d, 79)))
    export(d, 77, first, 0x100)
    d.check("free after", (export(d, 78), export(d, 79)))
    place = d.sim.alloc(4)
    d.sim.write(place, [0x123])
    d.check("first piece", (export(d, 108, 0, place), d.sim.words(place, 1)))
    d.sim.write(place, [0x123])
    d.check("none", (export(d, 108, 128, place), d.sim.words(place, 1), export(d, 108, 129, place)))


@scenario()
def small_exports(d):
    d.check("not started", export(d, 6))
    d.check("registered again", export(d, 0))
    d.start()
    d.check("pitch for a speed", [signed(export(d, 80, v)) for v in (0, 1, -1, 100, -100, 741, 1482, -741, 370)])
    d.check("pan", [export(d, 84, v & 0xFFFFFFFF) for v in (0, 1, 32, 63, 64, 65, 96, 126, 127, 0x140)])
    d.check("transfer channels", [signed(export(d, 88)) for _ in range(3)])
    export(d, 89, 0)
    d.check("the one given up", signed(export(d, 88)))
    export(d, 89, 1)
    export(d, 89, 0)


@scenario()
def timer_by_export(d):
    d.start()
    d.ticks(5)
    export(d, 8)
    d.sim.run(0.1)
    ticks = d.cmd(0x41)
    d.sim.run(0.1)
    d.check("ticks stand still", d.cmd(0x41) - ticks)
    d.check("started", export(d, 7))
    d.sim.run(0.5)
    d.check("ticks", d.cmd(0x41) - ticks)


# ---- memory functions, extensions, callbacks, errors ----

@scenario()
def memory_functions_of_the_game(d):
    d.start()
    given = d.sim.alloc(64)
    export(d, 97, d.sim.callback(1, given), d.sim.callback(2))
    d.check("address", d.cmd(0x39, 99) == given)
    called(d, "alloc", 1, 3)
    d.cmd(0x3A, 0x1234)
    called(d, "free", 2, 1)
    export(d, 97, 0, 0)
    address = d.cmd(0x39, 99)
    d.check("the driver's own again", address not in (0, given))
    d.cmd(0x3A, address)
    d.check("no more than there is", d.cmd(0x39, 0x400000))


@scenario()
def startup_puts_the_memory_functions_back(d):
    d.start()
    export(d, 97, d.sim.callback(1, 0x1234), d.sim.callback(2))
    reply(d, 1)
    d.start()
    d.check("address", d.cmd(0x39, 99) != 0x1234)


def extension(d, number, *results):
    record = d.sim.alloc(16 + 4 * len(results))
    functions = [d.sim.callback(10 * number + i, r) for i, r in enumerate(results)]
    d.sim.write(record, [number, len(results), 0x55, 0x55] + functions)
    return record


@scenario()
def extensions(d):
    d.start()
    catch_errors(d)
    one, two, three = extension(d, 1, 11, 12), extension(d, 2, 21), extension(d, 3, 31)
    d.check("registered", [export(d, 93, r) for r in (one, two, three)])
    d.check("twice", (export(d, 93, two), export(d, 93, extension(d, 3, 0))))
    d.check("found", [export(d, 95, n) == r for n, r in ((1, one), (2, two), (3, three), (4, 0))])
    d.check("results", [d.cmd(0x4C, *a, 5, 6, 7, 8, 9) for a in ((1, 0), (1, 1), (3, 0), (2, 0))])
    d.check("not there", [d.cmd(0x4C, *a, 5, 6, 7, 8, 9) for a in ((1, 2), (4, 0))])
    d.check("removed", (export(d, 94, two), export(d, 94, two)))
    d.check("the others stay", [export(d, 95, n) == r for n, r in ((1, one), (2, 0), (3, three))])
    d.check("removed", (export(d, 94, one), export(d, 94, three), export(d, 95, 3)))
    d.check("and again", (export(d, 93, two), d.cmd(0x4C, 2, 0, 0, 0, 0, 0, 0)))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4", "3.1.4p24"))
def callback_for_volumes(d):
    d.start()
    table = d.sim.alloc(8)
    d.sim.write(table, [0, d.sim.callback(2)])
    export(d, 107, table)
    reserved, master = (7, 8) if d.version < "2.9.8" else (15, 16)
    for channel, volume in ((0, 5000), (3, -3), (master, 0x200), (reserved, 0x100)):
        d.cmd(9, channel, volume)
    called(d, "calls", 2, 2)
    reply(d, 1)
    d.start()
    called(d, "over a new start", 2, 2)
    export(d, 107, 0)
    d.cmd(9, 0, 5)
    called(d, "removed", 2, 2)


@scenario(versions=("2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), iso=True)
def callback_for_banks(d):
    d.start()
    table = d.sim.alloc(8)
    d.sim.write(table, [d.sim.callback(1), 0])
    export(d, 107, table)
    bank = d.load(3, EFFECTS[d.version], 0)

    def calls(name):
        d.check(name, [(r.a0 == bank, r.a1) for r in new_records(d, "callback")])

    calls("loaded")
    export(d, 110)
    calls("asked for")
    d.cmd(9, 1, 3)
    d.check("unloaded", d.cmd(6, bank))
    calls("before the unload")
    export(d, 110)
    calls("none left")


@scenario()
def error_handler(d):
    d.start()
    catch_errors(d)
    texts = len(d.sim.printed())
    for number, arguments in ((9, (7 if d.version < "2.9.8" else 15, 0)), (6, (0,)), *([(6, (-1,))] if d.version >= "2.9.3" else []), (0x19, (-1,)),
                              (0x13, (-1,)), (0x19, (0x85FF0000,)), (0x36, (0,)), (0x2C, (0,) * 8),
                              (0x38, (0, 1, 0))):
        d.cmd(number, *arguments)
    d.check("nothing printed", len(d.sim.printed()) == texts)
    errors(d, "errors")
    export(d, 100, 0)
    d.cmd(6, 0)
    d.check("printed", len(d.sim.printed()) > texts)
    called(d, "handler removed", ERROR, 4)


# ---- the status packet ----

@scenario()
def packet_of_refused_reads(d):
    d.start()
    catch_errors(d)
    for name, setup in (("no streaming", None), ("no buffer", (1, 0x2000, 1, 0))):
        if setup:
            d.check("set up", d.cmd(0x2A, *setup))
        d.sim.write(d.packet, [1, 9, 9, 9, 0, 9, 9, 9], d.sim.ee)
        d.cmd(0x38, 100, 1, 0x200000)
        d.sim.run(0.01)
        d.check(name, d.packet_words())
    errors(d, "errors")


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), iso=True)
def packet_of_a_read(d):
    d.start()
    d.cmd(0x2A, 1, 0x2000, 1, 1)
    for name, sector, count in (("one", 16, 1), ("some", 16, 5), ("none", 16, 0)):
        d.sim.write(d.packet, [1, 9, 9, 9, 0, 9, 9, 9], d.sim.ee)
        d.cmd(0x38, sector, count, 0x200000)
        d.sim.run(0.5)
        d.check(name, (d.packet_words()[0], d.packet_words()[4]))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), iso=True)
def packet_of_a_failed_read(d):
    d.start()
    catch_errors(d)
    d.cmd(0x2A, 1, 0x2000, 1, 1)
    d.sim.cd_fault(20, error=0x30)
    d.sim.write(d.packet, [1, 0, 0, 0, 0, 0, 0, 0], d.sim.ee)
    d.cmd(0x38, 16, 8, 0x200000)
    d.sim.run(1)
    d.check("packet", (d.packet_words()[0], d.packet_words()[4]))
    d.check("over", d.cmd(0x36, 0))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), iso=True)
def packet_of_a_bank_load(d):
    d.start()
    d.sim.write(d.packet, [7, 0, 0, 0, 7, 0, 0, 0], d.sim.ee)
    d.check("loaded", d.load(3, EFFECTS[d.version], 0) != 0)
    d.check("packet", (d.packet_words()[0], d.packet_words()[4]))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.8", "2.9.13", "3.0.0", "3.0.1"), iso=True)
def no_packet_at_address_0(d):
    d.sim.rpc(COMMANDS, 0, [0, 0], 12)
    d.check("loaded", d.load(3, EFFECTS[d.version], 0) != 0)
    d.check("nothing sent", len(d.sim.trace("sif_dma")))
