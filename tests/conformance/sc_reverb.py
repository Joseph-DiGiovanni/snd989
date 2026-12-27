# SPDX-License-Identifier: MIT
"""Reverb: its type, memory and depth, and changes of the depth over time."""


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
