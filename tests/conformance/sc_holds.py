# SPDX-License-Identifier: MIT
"""When a tick can run within a function (10-module.md, "Which functions let go of the tick"). In each scenario a tick comes due
at one point of the function after another, every few instructions. Which point is where differs from driver to driver, so only
the orders that occur are checked. The scenarios need no other thread, and nobody waits for the voice lock."""

import harness
import makebank
from grains import (SHORT, bank, child, limited, play, release_part, sound, tone, wait)
from harness import SINCE_282, VERSIONS, scenario

STEP = 11                               # instructions
KINDS = "set_param", "set_switch", "set_addr", "core_attr"
OLDEST = 0x28                           # limited, and the oldest gives way
LEAF = [tone(volume=60), wait()]


def each_tick(d, prepare, call, instructions, step=STEP):
    """The writes in and after each call that a tick falls into: (tick, register, voice or voices). instructions: more than the call
    takes in any driver. prepare() gives what call() gets."""
    for n in range(1, instructions, step):
        ready = prepare()
        d.sim.clear_trace()
        _, came = d.with_a_tick_in(lambda: call(ready), n, "tick_at")
        d.ticks(3 if came else 4)       # so that the same time goes by for each driver
        yield [(r.tick, r.register, r.value if r.kind == "set_switch" else r.where) for r in d.sim.trace(*KINDS)]
        if ramp := getattr(d, "ramping", 0):
            d.cmd(0x22, ramp, 1024, 0, 0)       # up to 3.0.1 the ramp of a sound that is stopped is lost for good
        d.cmd(0x18)
        d.ticks(2)


def switched(writes):
    """The key-offs and key-ons, how many voices each, in groups of one tick."""
    found = [(tick, name, value.bit_count()) for tick, name, value in writes if name in ("KON", "KOFF") and value]
    return tuple(tuple(x[1:] for x in found if x[0] == tick) for tick in sorted({x[0] for x in found}))


ON, OFF = "KON", "KOFF"


FROM_313 = tuple(v for v in VERSIONS if v >= "3.1.3")   # before, a replacement may hold the tick over the whole
PAIR = [tone(), tone(volume=60), wait()]


def orders(d, wanted, scan):
    """The set that scan(driver, step) finds with a tick at every STEP-th instruction. If a wanted one is not in it, the driver may
    let go for less, so a fresh one is then tried at each instruction; the time of d is not touched by that."""
    found = scan(d, STEP)
    if wanted <= found:
        return found
    fresh = harness.Driver(d._module, d.version)
    fresh._load()
    fresh.start()
    found |= scan(fresh, 1)
    fresh.sim.close()
    return found


def starts(d, data, twice=False, instructions=5000, wanted=frozenset()):
    """The key-offs and key-ons that occur when a tick comes due within the start of the bank's first sound; twice: while it plays
    already."""
    def scan(d, step):
        b = d.bank(data)

        def prepare():
            if twice:
                play(d, b, 0)
                d.ticks(3)

        return {switched(w) for w in each_tick(d, prepare, lambda _: d.cmd(0x11, b, 0, 1024, 0, 0, 0), instructions, step)}
    return sorted(orders(d, wanted, scan))


STOPPED_BEFORE = {(((OFF, 1),), ((ON, 1),)), (((OFF, 1), (ON, 1)),)}


@scenario(versions=FROM_313, skip=KINDS)
def a_tick_between_a_stop_by_flag_2_and_the_start(d):
    """The sound that plays can be keyed off a tick before the new one is keyed on. A driver fails that holds the tick once over
    both."""
    d.start()
    d.check("orders", starts(d, bank(sound([tone(), wait()], flags=2)), True, wanted=STOPPED_BEFORE), sorted(STOPPED_BEFORE))


@scenario(versions=FROM_313, skip=KINDS)
def no_tick_within_a_start(d):
    """All tones of a start, those of a child as well, are keyed on in one tick, and a sound that gives way to a limit is keyed off
    in the same. A driver fails that lets go of the tick anywhere in between."""
    d.start()
    d.check("two tones", starts(d, bank(sound(PAIR))), [(((ON, 2),),)])
    family = bank(sound([tone(), child(1), tone(volume=50), wait()]), sound(LEAF))
    d.check("a child", starts(d, family, False, 7000), [(((ON, 3),),)])
    d.check("a limit", starts(d, limited(bank(sound(PAIR, flags=OLDEST)), [1]), True), [(((OFF, 2), (ON, 2)),)])


def with_a_ramp(d, b):
    """The first sound of the bank, to be changed; another plays on voice 0, with a volume ramp that writes in each tick."""
    d.ramping = play(d, d.ramp, 0, volume=200)
    d.ticks(2)
    h = play(d, b, 0)
    d.ticks(3)
    d.cmd(0x22, d.ramping, 1024, 30, 0)     # steps of one would be lost in the rounding of some versions
    return h


@scenario(versions=FROM_313, skip=KINDS)
def a_tick_between_the_parts_of_command_0x21(d):
    """Volume with pan, the modifier and the bend are set one after another, by export 126 as well, and a tick can come between any
    two. A driver fails that holds the tick once over all parts."""
    d.start()
    whole, words = ("VOLL", "PITCH", "PITCH"), (27, 600, 40, 100, 2000)
    wanted = {(*whole[:i], "ramp", *whole[i:]) for i in range(3)}
    for name, call in (("command 0x21", lambda d, h: d.cmd(0x21, h, *words)),
                       ("export 126", lambda d, h: d.sim.call("snd989", 126, h, *words, priority=100))):
        def scan(d, step):
            d.ramp, b = d.bank(bank(sound([tone(), wait()]))), d.bank(bank(sound(LEAF)))
            return {tuple("ramp" if where == 0 else register for _, register, where in w if register in ("VOLL", "PITCH"))[:4]
                    for w in each_tick(d, lambda: with_a_ramp(d, b), lambda h: call(d, h), 6000, step)}

        found = orders(d, wanted, scan)
        for i in range(3):
            d.check(f"{name}: the tick after {i} parts", (*whole[:i], "ramp", *whole[i:]) in found, True)


@scenario(skip=KINDS)
def no_tick_within_other_changes(d):
    """The volume, the pause and the channel's volume of a family are written without a tick in between; 2.6.8 has none, so there it is
    a sound with three voices. A driver fails that lets go between two voices."""
    d.start()
    d.ramp = d.bank(bank(sound([tone(), wait()])))
    if d.version >= "2.8.2":
        b = d.bank(bank(sound([tone(), child(1), child(1), wait()], channel=1), sound(LEAF, channel=1)))
    else:
        b = d.bank(bank(sound([tone(volume=60), tone(volume=50), tone(volume=40), wait()], channel=1)))
    levels = iter(range(300, 3000))
    for name, words in (("volume", lambda h: (0x1B, h, 500, 30)), ("pause", lambda h: (0x13, h)), ("channel volume", lambda h: (9, 1, next(levels)))):
        between = 0
        for w in each_tick(d, lambda: with_a_ramp(d, b), lambda h: d.cmd(*words(h)), 7000):
            own = [i for i, (_, register, where) in enumerate(w) if register in ("VOLL", "VOLR", "PITCH") and where != 0]
            between += len({where for _, _, where in w[own[0]:own[-1]]}) > 3
        d.check(f"{name}: a tick in between", between, 0)


@scenario(versions=SINCE_282, skip=KINDS)
def no_tick_within_a_stop(d):
    """The key-offs of a family, and of all sounds of a channel, come in one tick; so do the key-ons of a release part. A
    driver fails that lets go between two voices or sounds."""
    d.start()
    b = d.bank(bank(sound([tone(), child(1), child(1), wait()]), sound(LEAF), sound([tone(), wait(), release_part(), tone(SHORT), tone(SHORT, volume=60)])))
    cases = [("a family", 0, lambda h: (0x15, h), (((OFF, 3),),)), ("a release part", 2, lambda h: (0x15, h), (((OFF, 1), (ON, 2)),))]
    if d.version >= "3.1.3":
        cases.append(("a channel", 0, lambda h: (0x61, 1), (((OFF, 3),),)))
    for name, index, words, want in cases:
        def prepare():
            h = play(d, b, index)
            d.ticks(3)
            return h

        found = {switched([x for x in w if x[2]]) for w in each_tick(d, prepare, lambda h: d.cmd(*words(h)), 6000)}
        d.check(name, sorted(found), [want])


@scenario(versions=("3.1.4", "3.1.4p24", "3.1.7"), skip=KINDS)
def a_tick_in_the_search_for_a_name_is_owed(d):
    """A tick that comes due while export 106 looks for a sound by its name does not run before the end of the call. A driver fails that
    does not hold the tick in the search."""
    d.start()

    def scan(d, step):
        names = [(f"T{i:03}", 0) for i in range(40)] + [("TWO", 0)]       # all in one entry of the table
        b = d.bank(makebank.block_bank([sound(LEAF)], user=[b"0123456789abcdef"], names=names))
        name = d.sim.alloc(32)
        d.sim.write(name, b"TWO".ljust(32, b"\0"))
        found = set()
        for n in range(1, 2000, step):
            before = d.sim.call("snd989", 70)
            result, came = d.with_a_tick_in(lambda: d.sim.call("snd989", 106, b, 0, -1, name, name + 16, priority=100), n, "tick_at")
            if came and result and d.sim.call("snd989", 70) == before:
                found.add("owed")
            d.ticks(2 if came else 3)
        return found

    d.check("a tick that is owed", sorted(orders(d, {"owed"}, scan)), ["owed"])
