# SPDX-License-Identifier: MIT
"""The module in version 2.9.13 where it differs from 2.9.8 (docs/spec/10-module.md): start-up, commands and
exports that are new, changed or gone."""
import harness
import sc_library as library
from harness import scenario
from sc_banks3 import catch_errors, errors
from sc_banks import effects, play
SINCE_2913 = ("2.9.13",)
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
        output = [("SPDIF_MODE[0]", digital), ("EFFECT_ENABLE[0]", 0)] + [("EFFECT_ENABLE[1]", 0)] * False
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


@scenario(versions=("2.9.13",))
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
    gone = [0x28, 0x29, 0x54, 0x55]
    for number in gone:
        d.cmd(0x0A, 3)
        answers[number] = d.cmd(number, 0, 0, 0)
    d.check("answers", answers, {n: 0x155 if n in (0x29, 0x55, 0x07) else 0 for n in gone})
    errors(d, "errors")
    d.cmd(0x0A, 3)
    d.check("2B", d.cmd(0x2B), 0)
    errors(d, "2B's error", 0x6C)
