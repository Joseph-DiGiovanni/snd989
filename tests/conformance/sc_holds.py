# SPDX-License-Identifier: MIT
"""When a tick can run within a function (10-module.md, "Which functions let go of the tick"). In each scenario a tick comes due
at one point of the function after another, every few instructions. Which point is where differs from driver to driver, so only
the orders that occur are checked. The scenarios need no other thread, and nobody waits for the voice lock."""

from grains import SHORT, bank, child, play, release_part, sound, tone, wait
from harness import SINCE_282, scenario

STEP = 11                               # instructions
KINDS = "set_param", "set_switch", "set_addr", "core_attr"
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
            d.cmd(0x22, ramp, 1024, 0, 0)       # the ramp of a sound that is stopped is lost for good
        d.cmd(0x18)
        d.ticks(2)


def switched(writes):
    """The key-offs and key-ons, how many voices each, in groups of one tick."""
    found = [(tick, name, value.bit_count()) for tick, name, value in writes if name in ("KON", "KOFF") and value]
    return tuple(tuple(x[1:] for x in found if x[0] == tick) for tick in sorted({x[0] for x in found}))


ON, OFF = "KON", "KOFF"


def with_a_ramp(d, b):
    """The first sound of the bank, to be changed; another plays on voice 0, with a volume ramp that writes in each tick."""
    d.ramping = play(d, d.ramp, 0, volume=200)
    d.ticks(2)
    h = play(d, b, 0)
    d.ticks(3)
    d.cmd(0x22, d.ramping, 1024, 30, 0)     # steps of one would be lost in the rounding of some versions
    return h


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
    """The key-offs of a family come in one tick, and so do the key-ons of a release part. A driver fails that lets go
    between two voices."""
    d.start()
    b = d.bank(bank(sound([tone(), child(1), child(1), wait()]), sound(LEAF), sound([tone(), wait(), release_part(), tone(SHORT), tone(SHORT, volume=60)])))
    cases = [("a family", 0, lambda h: (0x15, h), (((OFF, 3),),)), ("a release part", 2, lambda h: (0x15, h), (((OFF, 1), (ON, 2)),))]
    for name, index, words, want in cases:
        def prepare():
            h = play(d, b, index)
            d.ticks(3)
            return h

        found = {switched([x for x in w if x[2]]) for w in each_tick(d, prepare, lambda h: d.cmd(*words(h)), 6000)}
        d.check(name, sorted(found), [want])
