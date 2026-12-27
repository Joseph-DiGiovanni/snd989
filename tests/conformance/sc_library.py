# SPDX-License-Identifier: MIT
"""What only another module on the IOP can do with the library: wait for the voice lock, release it from an
interrupt handler or with interrupts off, press keys, do the next event of a piece of music by hand, and load the
driver a second time (docs/spec/10-module.md, 20-voices.md, 50-midi.md)."""
import re

import harness

ERROR = 100                             # the number of the callback that stands for the error handler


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
    d.check("result", second_copy(d, 0x1100), (1, [6]))


@scenario()
def loaded_twice(d):
    """The second copy can not register the library, which stays the first's, and loads all the same."""
    d.start()
    first = d.sim.function("snd989", 6)
    copy = d.sim.load(d._module, ("do_rpc=0",), name="989SND.IRX")
    d.check("result", copy.result, 0)
    d.check("library", (d.sim.function("snd989", 6) == first, export(d, 6)), (True, 1))
    d.ticks(5)
