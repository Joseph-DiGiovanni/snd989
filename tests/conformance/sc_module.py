# SPDX-License-Identifier: MIT
"""The module itself (docs/spec/10-module.md): arguments, startup and shutdown, the tick, the remote calls and their
reply words, the batch command, sound chip memory, exports by number, extensions, callbacks, the status of disc reads."""
import struct

import harness

COMMANDS, LOADS = 0x123456, 0x123457
ERROR = 100                                     # the number of the callback that stands for the error handler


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


def pack(commands):
    """The argument of command 0x4D for commands given as (number, word...) or (number, bytes)."""
    out = struct.pack("<i", len(commands))
    for number, *arguments in commands:
        if arguments and isinstance(arguments[0], bytes):
            data = arguments[0]
        else:
            data = b"".join(struct.pack("<I", a & 0xFFFFFFFF) for a in arguments)
        out += struct.pack("<28sI", data, number)
    return out


def batch(d, commands, extra=0):
    return words(d.sim.rpc(COMMANDS, 0x4D, pack(commands), 4 * (len(commands) + 2 + extra)))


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


# ---- loading ----

@scenario()
def loading_leaves_the_sound_chip_alone(d):
    d.check("records", [r.kind for r in d.sim.trace("sd_init", "set_param", "set_switch", "core_attr", "timer")])
    d.check("started", export(d, 6))


@scenario(args=("tick_priority12", "rpc_priority=x=-3,71", "Do_rpc=0", "nonsense"))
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


@scenario()
def startup_by_export(d):
    d.check("result", export(d, 4, 0))
    d.check("started", export(d, 6))
    d.ticks(4)


# ---- the tick ----

@scenario()
def tick_rate(d):
    d.start()
    before = d.cmd(0x41)
    d.sim.run(1)
    d.check("ticks in a second", d.cmd(0x41) - before)


# ---- replies ----

@scenario()
def reply_marks(d):
    d.start()
    d.cmd(0x0A, 3)
    d.check("one", reply(d, 0x0A, 3))
    d.check("a third of it", reply(d, 0x0A, 3, size=8))
    d.check("no commands", words(d.sim.rpc(COMMANDS, 0x4D, struct.pack("<I", 0), 8)))
    d.check("less than none", words(d.sim.rpc(COMMANDS, 0x4D, struct.pack("<i", -5), 8)))


@scenario()
def batch_runs_within_a_tick(d):
    d.start()
    d.ticks(2)
    batch(d, [(9, 8, v) for v in (0x400, 0x300, 0x200, -5, 0x500)])
    d.ticks(1)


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
