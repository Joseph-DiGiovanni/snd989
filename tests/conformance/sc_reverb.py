# SPDX-License-Identifier: MIT
"""Reverb: its type, memory and depth, and changes of the depth over time."""
from harness import NO_REVERB, VERSIONS, scenario

REVERB = [v for v in VERSIONS if v not in NO_REVERB]

SIZES = [0, 9920, 8000, 18496, 28640, 44512, 63168, 98368, 98368, 15360]
TOP = 0x1FFFFF          # the end of sound memory: the first reverb area is at its end
UNIT = 0x20000


def area(size):
    """What the memory of a type takes: 64-byte units."""
    return size + 63 & ~63


def writes(d, since=0):
    """The writes to the chip since a point of the trace, as (tick, what, value)."""
    out = []
    for r in d.sim.trace("set_param", "set_switch", "set_addr", "core_attr", "effect", "clear_effect")[since:]:
        out.append((r.tick, f"{r.register}[{r.where}]", r.value) if r.register else (r.tick, r.kind, tuple(r.args.values())))
    return out


def mark(d):
    return len(writes(d))


def what(d, since):
    return [(n, v) for _, n, v in writes(d, since)]


def off(core):
    return [(f"EFFECT_ENABLE[{core}]", 0), (f"EVOLL[{core}]", 0), (f"EVOLR[{core}]", 0)]


def effect(core, kind, delay=0, feedback=0):
    return "effect", (core, kind, 0, 0, delay, feedback)


def on(core, left=0, right=0):
    return [(f"EVOLL[{core}]", left), (f"EVOLR[{core}]", right), (f"EFFECT_ENABLE[{core}]", 1)]


def end_of(kind, top=TOP, reserved=None):
    """The end address given for a type whose memory is at the end of sound memory."""
    return top + 1 - area(SIZES[kind if reserved is None else reserved]) + SIZES[kind] - 1


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def types(d):
    """Every type on the second core: what is written and in which order, and the switch on in the tenth tick."""
    d.start()
    free = d.cmd(0x4A), d.cmd(0x4B)
    before = 0
    for kind in (*range(1, 10), 0, 5, 2, 0):
        m = mark(d)
        d.cmd(0x0E, 2, kind)
        wanted = (off(1) if before else [])
        if kind:
            wanted += [("EEA[1]", end_of(kind)), effect(1, kind), ("clear_effect", (1, 0, kind))]
        else:
            wanted += [effect(1, 0)]
        d.check(f"type {kind}", what(d, m), wanted)
        d.check("free sound memory", (d.cmd(0x4A), d.cmd(0x4B)))
        m, tick = mark(d), d.sim.tick
        d.ticks(9)
        d.check("nothing for nine ticks", what(d, m), [])
        d.ticks(1)
        d.check("the tenth", what(d, m), on(1) if kind else [])
        d.check("its tick", [t - tick for t, _, _ in writes(d, m)], [10] * 3 if kind else [])
        d.ticks(5)
        before = kind
    d.check("all memory back", (d.cmd(0x4A), d.cmd(0x4B)), free)


@scenario(versions=REVERB)
def off_at_first(d):
    """Type 0 when no type was set yet: only the settings are written, the second time as well."""
    d.start()
    for _ in range(2):
        m = mark(d)
        d.cmd(0x0E, 3, 0)
        d.check("writes", what(d, m), [effect(0, 0), effect(1, 0)])
        d.ticks(12)


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def both_cores(d):
    """Two cores at once: each its own memory and its own channel for the clearing; first core 0, then core 1."""
    d.start()
    d.cmd(0x0F, 3, 1000, 2000)
    m = mark(d)
    d.cmd(0x0E, 3, 3)
    w = what(d, m)
    d.check("writes", w)
    d.check("ends", [v for n, v in w if n.startswith("EEA")], [end_of(3), end_of(3, TOP - UNIT)])
    d.check("clearing", [v for n, v in w if n == "clear_effect"], [(0, 0, 3), (1, 1, 3)])
    m = mark(d)
    d.ticks(10)
    d.check("on", what(d, m), on(0, 1000, 2000) + on(1, 1000, 2000))
    d.cmd(0x0E, 0, 5)
    d.check("no core", len(what(d, m)), 6)
    d.cmd(0x0E, 1, 0)
    d.check("core 0 off", what(d, m)[6:], off(0) + [effect(0, 0)])


@scenario(versions=REVERB)
def same_type_again(d):
    """The type that is on already: its settings are sent again with depth 0, and the depth is not repeated."""
    d.start()
    d.cmd(0x0F, 2, 5000, 6000)
    d.cmd(0x0E, 2, 4)
    d.ticks(12)
    m = mark(d)
    d.cmd(0x0E, 2, 4)
    d.ticks(15)
    d.check("writes", what(d, m), [effect(1, 4)])
    d.check("core", d.core(1))
    d.cmd(0x50, 2, 4, 700, 0, 0)
    d.check("with a depth", what(d, m)[1:], [effect(1, 4), ("EVOLL[1]", 700), ("EVOLR[1]", 700)])


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def depth(d):
    """Command 0x0F: at once, with or without a type, 16 bits; held back while the memory is being cleared."""
    d.start()
    m = mark(d)
    for left, right in ((3000, 7000), (0x7FFF, 0), (-1, 0x8000), (0x12345, 0x1FFFF)):
        d.cmd(0x0F, 2, left, right)
    d.check("without a type", what(d, m),
            [(f"EVOL{s}[1]", v) for v, s in zip((3000, 7000, 0x7FFF, 0, 0xFFFF, 0x8000, 0x2345, 0xFFFF), "LRLRLRLR")])
    d.cmd(0x0F, 3, 11, 22)
    d.check("both", what(d, m)[8:], [("EVOLL[0]", 11), ("EVOLR[0]", 22), ("EVOLL[1]", 11), ("EVOLR[1]", 22)])
    d.cmd(0x0E, 2, 1)
    d.ticks(4)
    m = mark(d)
    d.cmd(0x0F, 2, 100, 200)
    d.cmd(0x0F, 2, 300, 400)
    d.check("held back", what(d, m), [])
    d.ticks(6)
    d.check("then the last", what(d, m), on(1, 300, 400))


@scenario(versions=("2.6.8", "2.8.2", "2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def type_and_depth(d):
    """Command 0x50: one depth for both sides, and the delay and feedback of the echo and delay types."""
    d.start()
    m = mark(d)
    d.cmd(0x50, 2, 7, 4000, 64, 90)
    d.check("echo", what(d, m), [("EEA[1]", end_of(7)), effect(1, 7, 64, 90), ("clear_effect", (1, 0, 7))])
    d.ticks(10)
    d.check("on", what(d, m)[3:], on(1, 4000, 4000))
    d.ticks(3)
    m = mark(d)
    d.cmd(0x50, 2, 7, 5000, 20, 30)
    d.check("other delay", what(d, m), [effect(1, 7, 20, 30), ("EVOLL[1]", 5000), ("EVOLR[1]", 5000)])
    d.cmd(0x50, 1, 8, 123, 1, 2)
    d.ticks(12)
    d.check("core 0", what(d, m)[3:])


@scenario(versions=REVERB)
def slide(d):
    """Command 0x10: the step is the difference over the time without its fraction, so the end comes when the steps
    get there; a difference below the time goes by 1 a tick."""
    d.start()
    for start, target, time in ((0, 1000, 10), (1000, 0, 100), (100, 1000, 7), (1000, 999, 5), (0, 5, 100), (5, 0, 100),
                                (0, 199, 100), (0, 100, 100), (300, 300, 20), (0x7FFF, 0, 1), (100, 777, 0),
                                (-2000, 2000, 30), (0, 10000, 9)):
        d.cmd(0x0F, 2, start, 50)
        m = mark(d)
        d.cmd(0x10, 2, target, time, 1)
        change = target - start
        step = change if not time else (abs(change) // time if abs(change) >= time else 1) * (1 if change > 0 else -1)
        values, now = [], start
        while change and now != target:
            now = min(now + step, target) if step > 0 else max(now + step, target)
            values.append(now & 0xFFFF)
        d.ticks(len(values) + 3)
        w = what(d, m)
        d.check(f"{start} to {target} in {time}", [v for n, v in w if n == "EVOLL[1]"], values)
        d.check("the other side is written with it", [v for n, v in w if n == "EVOLR[1]"], [50] * len(values))


@scenario(versions=REVERB)
def slide_sides(d):
    """Left, right and both sides, both cores; the order of the writes in a tick."""
    d.start()
    d.cmd(0x0F, 3, 100, 200)
    for side in (1, 2, 3, 0, 7):
        m = mark(d)
        d.cmd(0x10, 3, 150 + side * 10, 5, side)
        d.ticks(8)
        d.check(f"side {side}", what(d, m))
    m = mark(d)
    d.cmd(0x10, 2, 77, 0, 3)
    d.check("at once", what(d, m))


@scenario(versions=REVERB)
def slide_changed(d):
    """A new slide of a side replaces the old one, of the other side does not; a depth stops both, and so does a
    new type; a slide to the present depth only stops the old one."""
    d.start()
    for change in ("same", "other", "depth", "type", "nothing"):
        d.cmd(0x0F, 2, 0, 0)
        d.cmd(0x10, 2, 1000, 50, 3)
        d.ticks(5)
        m = mark(d)
        if change == "same":
            d.cmd(0x10, 2, 0, 10, 1)
        elif change == "other":
            d.cmd(0x10, 2, 5000, 20, 2)
        elif change == "depth":
            d.cmd(0x0F, 2, 10, 20)
        elif change == "type":
            d.cmd(0x0E, 2, 1)
        else:
            d.cmd(0x10, 2, d.core(1)["effect_left"] if "effect_left" in d.core(1) else 100, 10, 1)
        d.ticks(60)
        d.check(change, what(d, m))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def slide_while_clearing(d):
    """A slide runs on during the ten ticks without being written; the depth it has reached is written at their end."""
    d.start()
    d.cmd(0x0E, 2, 2)
    m = mark(d)
    d.cmd(0x10, 2, 3000, 30, 3)
    d.ticks(9)
    d.check("nothing yet", what(d, m), [])
    d.ticks(1)
    d.check("the tenth tick", what(d, m), on(1, 900, 900) + [("EVOLL[1]", 1000), ("EVOLR[1]", 900), ("EVOLL[1]", 1000),
                                                             ("EVOLR[1]", 1000)])
    d.ticks(30)
    d.check("its end", what(d, m)[-1], ("EVOLR[1]", 3000))


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def ends_before_slides(d):
    """In a tick the end of a change of type comes first, of either core, then the depths that slide, core 0 first."""
    d.start()
    for new, sliding in ((2, 1), (1, 2), (3, 3), (2, 3)):
        d.cmd(0x0F, 3, 500, 600)
        d.cmd(0x0E, new, 1 + new)
        d.cmd(0x10, sliding, 1600, 100, 3)
        d.ticks(9)
        m = mark(d)
        d.ticks(1)
        wanted = []
        for core in (0, 1):
            if new >> core & 1:
                wanted += on(core, *((599, 690) if sliding >> core & 1 else (500, 600)))
        for core in (0, 1):
            if sliding >> core & 1:
                before, after = (599, 690), (610, 700)
                wanted += [(f"EVOLL[{core}]", after[0]), (f"EVOLR[{core}]", before[1]),
                           (f"EVOLL[{core}]", after[0]), (f"EVOLR[{core}]", after[1])]
        d.check(f"tick {new} {sliding}", what(d, m), wanted)
        d.ticks(100)
        d.cmd(0x0E, 3, 0)
        d.ticks(12)


@scenario(versions=REVERB)
def first_type_0_stops_a_slide(d):
    """No type yet is not type 0: the first type 0 stops a slide, the second, being the same type, does not."""
    d.start()
    for name, count in (("first", 0), ("second", 5)):
        d.cmd(0x10, 1, 30000, 1000, 1)
        d.ticks(2)
        m = mark(d)
        d.cmd(0x0E, 1, 0)
        d.ticks(5)
        d.check(name, len([n for n, _ in what(d, m) if n == "EVOLL[0]"]), count)


@scenario(versions=REVERB)
def reserved_memory(d):
    """Command 0x51: memory kept for a type and all that need less, whatever is loaded; more is refused."""
    d.start()
    free = d.cmd(0x4A)
    m = mark(d)
    d.cmd(0x51, 2, 4)
    d.check("nothing is written", what(d, m), [])
    d.check("memory", free - d.cmd(0x4A), area(SIZES[4]))
    for kind in (2, 4, 0, 1):
        m = mark(d)
        d.cmd(0x0E, 2, kind)
        d.check(f"end of {kind}", [v for n, v in what(d, m) if n == "EEA[1]"], [end_of(kind, reserved=4)] if kind else [])
        d.ticks(12)
        d.check("memory stays", free - d.cmd(0x4A), area(SIZES[4]))
    m = mark(d)
    d.cmd(0x50, 2, 5, 999, 0, 0)
    d.check("too large: only the depth", what(d, m), [("EVOLL[1]", 999), ("EVOLR[1]", 999)])
    d.cmd(0x0E, 2, 1)
    d.check("the old type is still on", what(d, m)[2:], [effect(1, 1)])
    d.cmd(0x51, 2, 5)
    d.check("reserving anew switches off", what(d, m)[3:], off(1) + [effect(1, 0)])
    d.check("more memory", free - d.cmd(0x4A), area(SIZES[5]))
    d.cmd(0x51, 3, 2)
    d.check("both cores", free - d.cmd(0x4A), 2 * area(SIZES[2]))
    d.cmd(0x51, 3, 0)
    d.check("given back", d.cmd(0x4A), free)


@scenario(versions=REVERB)
def no_memory(d):
    """Without sound memory for a type the old one is off, and the depth of command 0x50 is kept all the same."""
    d.start()
    d.cmd(0x0E, 2, 1)
    d.ticks(12)
    while d.cmd(0x4B) >= 0x4000:
        d.check("taken", d.cmd(0x47, 0x4000) != 0, True)
    m = mark(d)
    d.cmd(0x50, 2, 7, 1234, 0, 0)
    d.check("writes", what(d, m), off(1) + [("EVOLL[1]", 1234), ("EVOLR[1]", 1234)])
    d.ticks(12)
    d.cmd(0x0E, 2, 0)
    d.check("off", what(d, m)[5:], [effect(1, 0)])
    d.cmd(0x51, 2, 8)
    d.cmd(0x0E, 2, 2)
    d.ticks(12)
    d.check("a small one fits", what(d, m)[6:])


@scenario(versions=("2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def first_core_into_reverb(d):
    """PAL's command 0x64: the first core into the second's reverb, without touching the voices' ranges."""
    d.start()
    d.cmd(0x4E, 0, 5, 6)
    m = mark(d)
    for word in (1, 0, 9):
        d.cmd(0x64, word)
    d.check("mixer", what(d, m), [("MMIX[1]", v) for v in (0xF0F, 0xF0C, 0xF0F)])
    d.check("range", d.cmd(0x44, 0, 126), 5)


@scenario(versions=("2.9.3", "2.9.5", "2.9.8", "2.9.13", "3.0.0", "3.0.1", "3.1.3", "3.1.4"))
def shutdown(d):
    """Shutdown with a reverb on, and a start after it."""
    d.start()
    d.cmd(0x0E, 3, 1)
    d.cmd(0x0F, 3, 500, 600)
    d.ticks(12)
    m = mark(d)
    d.cmd(1)
    d.check("writes", what(d, m))
    d.start()
    m = mark(d)
    d.cmd(0x0E, 2, 1)
    d.ticks(12)
    d.check("again", what(d, m))
