#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Sends long random command sequences to a sound driver and to a reference, and compares what they do.

    python3 tests/conformance/fuzz.py --reference ORIGINAL.IRX --module build/989snd.irx \\
        --seeds 1-200 -j 16

A seed makes a plan: random banks and music, a disc with streams, and some hundred commands with random words,
sent one by one, in batches or through the exported functions, while time passes. Both modules get the same
plan. Every reply, error report, write to the sound chip, transfer, disc read and DMA to the main processor
must be the same, in the same order and the same tick (but see align), or, which is told apart, only fall into
another tick because they come less than 2 ms sooner or later. The first difference is shown, and with
--shrink the plan is cut down to the commands it needs and written to a file that --plan runs again.

What a plan keeps away from, because docs/spec asks a replacement to do it differently, is said in plans.py for
the versions before 3.1.3 and in plans3.py for 3.1.3 and 3.1.4. Some of that depends on too much for a rule: a
plan ends before the operation in which the original faults, hangs, or reports one of the errors that a
replacement must not come to. The summary counts these plans.
"""
import argparse
import collections
import concurrent.futures
import json
import multiprocessing
import os
import re
import sys
import tempfile
import time

import harness
import plans
import plans3


def maker(version):
    return plans3 if version >= "3.1.3" else plans


def run(plan, module, strict=False, other=None):
    made = maker(plan["version"])
    options = {"clear_memory": 1, "crc_to_end": 1, "clear_filler": 1, **made.options_of(plan), **(other or {})}
    entry = harness.Scenario("plan", made.Player(plan), True, (plan["version"],), (), options, ())
    return harness.run_scenario(entry, module, plan["version"], made.image_of(plan), strict)


def operation_at(plan, checks):
    """The place in a plan of the operation after which there would be one more check."""
    seen = -1
    for i, o in enumerate(plan["operations"]):
        seen += o[1] != "ticks"
        if seen == checks:
            return i
    return len(plan["operations"]) - 1


def survived(plan, reference):
    """The plan up to the operation that the reference faults or hangs in, or reports an error that the pages rule out,
    if there is one; what happened; and the run of what is left."""
    trouble, a = "", run(plan, reference)
    while plan["operations"]:
        fault = maker(plan["version"]).ruled_out(plan, a)
        since = maker(plan["version"]).hangs_since(plan, a)
        if not a.error and not fault and since is None:
            break
        checks = [c for c in a.checks if c.name.startswith("operation ")]
        i = operation_at(plan, len(checks))
        what = (a.error or "").split("\n")[0]
        if fault and any(c.tick >= fault.tick for c in checks):
            i = operation_at(plan, sum(c.tick < fault.tick for c in checks))
        if since is not None and not fault:
            i, what = operation_at(plan, sum(c.tick < since for c in checks)), "all streams have stopped"
        if fault:
            what = f"error {fault.a0:#x}" if fault.kind == "callback" else "a file is read for a stream that has ended"
        while i and plan["operations"][i - 1][1] == "ticks":     # it may come from the time that passes before
            i -= 1
        trouble = trouble or f"cut at operation {plan['operations'][i][0]}: {what}"
        plan = dict(plan, operations=plan["operations"][:i])
        a = run(plan, reference)
    return plan, trouble, a


def line(r):
    """The records that have to keep their order with this one, whatever thread makes them. Those that move data are
    told apart by the place it goes to or, from the main processor's memory, comes from."""
    where = {"sif_dma": "ee", "other_data": "ee", "voice_trans": "spu"}.get(r.kind)
    return (r.kind, r.args[where]) if where else r.key()


def align(a, b, near):
    """Gives records of the module the places they have in the reference if that is a matter of microseconds:
    the two do not need the same time before a transfer, so threads that run at the same moment can take
    turns differently. A record may change its tick within `near` seconds, and a transfer, a disc read, a DMA or
    a callback its place among the others; writes to registers keep their order, unless two threads make them. How many
    records it moved."""
    x, y, moved = a.trace, b.trace, 0
    for j, r in enumerate(x):
        if j >= len(y):
            break
        i, key, content = j, line(r), r.content()
        while i < len(y) and y[i].time <= r.time + near and (line(y[i]), y[i].content()) != (key, content):
            i += 1
        if i == len(y) or abs(y[i].time - r.time) > near or (line(y[i]), y[i].content()) != (key, content):
            continue
        passed = y[j:i]
        keys = r.register in ("KON", "KOFF")
        if any(line(q) == key or r.register and q.register and (keys or q.register in ("KON", "KOFF")
                                                                or q.context == y[i].context) for q in passed):
            continue
        moved += i > j or y[i].tick != r.tick
        y.insert(j, y.pop(i))
        y[j].tick = r.tick
    return moved


LATE = 2e-3
MOVING = ("cmd 0x41", "call 0x46")      # they return the count of ticks


def late(a, b):
    """The longest time between records of the two that are the same, or None if more than their times differs:
    then some are not the same, or one register, transfer channel and so on got its values in another order."""
    lines, most = [{}, {}], 0
    for run, by_line in zip((a, b), lines):
        for r in run.trace:
            by_line.setdefault(line(r), []).append(r)
    if lines[0].keys() != lines[1].keys() or len(a.checks) != len(b.checks):
        return None
    for key, own in lines[0].items():
        other = lines[1][key]
        if [r.content() for r in own] != [r.content() for r in other]:
            return None
        most = max(most, *(abs(p.time - q.time) for p, q in zip(own, other)))
    for c, d in zip(a.checks, b.checks):
        if c.name != d.name or c.value != d.value and not any(f" {m} " in c.name + " " for m in MOVING):
            return None
    return most if most < LATE else None


COSTS = 1e-7, 5e-6, 7e-6, 8.5e-6, 11.5e-6, 14e-6, 17e-6, 20e-6, 25e-6     # seconds; the simulator's own is 10e-6
RATES = 100000000, 300000000, 1000000000                            # bytes a second
AT_ONCE = 20000000000
SEEKS = 0.0471, 0.0483, 0.0522                                      # seconds; the simulator's own is 0.05


def chance(plan, reference, module):
    """With how many other speeds of the machine the two agree: other costs of the calls that poll, another drive,
    or, for plans in which transfers take no time, a little, and none for the others. The modules do not make the
    same number of such calls, so now and then something comes just before a tick, or another thread's work, in one
    and just after it in the other. With another speed that does not happen at the same place, but a fault of the
    driver stays."""
    return sum(not differences(plan, reference, module, x)[0] for x in others(plan))


def others(plan):
    return ([{"poll_step": x} for x in COSTS] + [{"cd_seek": x} for x in SEEKS]
            + [{"spu_rate": x} for x in (RATES if plan["fast"] else (AT_ONCE,))])


def differences(plan, reference, module, other=None):
    """What is wrong with a plan, as lines, and a short name for it."""
    a = run(plan, reference, other=other)
    if a.error:
        return ["the reference: " + a.error], "reference: " + form(a.error), a
    if not module:
        return [], "", a
    b = run(plan, module, True, other)
    for r in (*a.trace, *b.trace):
        if r.kind == "voice_trans":
            r.args["channel"] = 0       # either will do: the one that was given back first is taken again
    if b.error:
        return ["the module: " + b.error], "module: " + form(b.error), a
    shift = late(a, b)
    align(a, b, maker(plan["version"]).NEAR)
    lines = harness.compare(a, b, exact=True)
    if lines and shift is not None:
        a.notes.append(shift)
        return [], "", a
    return lines, form(next((x for x in lines if x.startswith("  tick")), "".join(lines))), a


def form(text):
    """A difference without its numbers, to tell whether two are of a kind."""
    text = re.sub(r"operation \d+, (\w+ ?\w*).*?: ref", r"\1: ref", text.split("\n")[0])
    text = re.sub(r"^ *tick \d+(, record \d+ of the tick)?: ", "", text)
    return re.sub(r"-?\b\d+\b( \(0x[0-9a-f]+\))?|\b0x[0-9a-f]+", "N", text)


def shorter(items, fails, limit):
    """Leaves out items, by halves and less, as long as the rest fails."""
    size = (len(items) + 1) // 2
    while size and time.time() < limit:
        at, cut = 0, False
        while at < len(items) and time.time() < limit:
            rest = items[:at] + items[at + size:]
            if fails(rest):
                items, cut = rest, True
            else:
                at += size
        size = size // 2 if size > 1 or not cut else 1
    return items


def shrink(plan, reference, module, seconds):
    """Leaves out operations, then grains of the banks, as long as a difference of the same kind stays."""
    wanted, limit = differences(plan, reference, module)[1], time.time() + seconds
    fails = lambda **changes: differences(dict(plan, **changes), reference, module)[1] == wanted
    plan = dict(plan, operations=shorter(plan["operations"], lambda rest: fails(operations=rest), limit))
    grains = maker(plan["version"]).grains_of(plan)
    if grains:
        silent = lambda kept: [x for x in grains if x not in kept]
        kept = shorter(grains, lambda rest: fails(silent=silent(rest)), limit)
        plan = dict(plan, silent=silent(kept))
    return plan


def job(seed, a):
    start = time.time()
    plan = maker(a.version).Planner(seed, a.version, a.length, not a.no_shutdowns).plan()
    whole = len(plan["operations"])
    plan, trouble, first = survived(plan, a.reference)
    lines, kind, first = differences(plan, a.reference, a.module)
    shift = first.notes[-1] if first.notes else None
    lucky = chance(plan, a.reference, a.module) if lines and not first.error else 0
    state = "FAIL" if lines and not lucky else "tick" if lines else "late" if shift else "ok  "
    head = f"{state} seed {seed} [{a.version}] {len(plan['operations'])} operations, "
    head += f"{len(first.checks)} checks, {len(first.trace)} records, {first.seconds:.0f} s in "
    if trouble:
        head += "0 s\n     " + trouble + f" (of {whole})\n     "
    if lucky:
        head += f"the same with {lucky} of {len(others(plan))} other speeds, "
    if state == "FAIL" and a.shrink:
        plan = shrink(plan, a.reference, a.module, a.shrink)
        lines = differences(plan, a.reference, a.module)[0]
        os.makedirs(a.keep, exist_ok=True)
        path = os.path.join(a.keep, f"{a.version}-{seed}.json")
        with open(path, "w") as f:
            json.dump(plan, f)
        lines += [f"{len(plan['operations'])} operations left, in {path}:"]
        lines += ["  " + plans.show(o) for o in plan["operations"]][:40]
        lines += ["  " + x for x in maker(a.version).show_banks(plan)]
    if shift:
        head += f"the same up to {1000 * shift:.2f} ms apart, "
    text = "\n     ".join([head + f"{time.time() - start:.0f} s"] + lines)
    return state, text, len(first.trace), first.seconds, shift or 0, bool(trouble)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reference", required=True, help="the original module")
    p.add_argument("--module", help="the module to compare with it; without one only the reference runs")
    p.add_argument("--version", type=harness.Version, choices=harness.VERSIONS, default="3.1.4p24")
    p.add_argument("--seeds", default="1-20", help="seeds and ranges of them, as in 1-200,317")
    p.add_argument("--length", type=int, default=400, help="operations of a plan")
    p.add_argument("--no-shutdowns", action="store_true", help="leave the driver running for all of a plan")
    p.add_argument("--shrink", type=float, default=0, metavar="SECONDS", help="time to cut a failing plan down")
    p.add_argument("--keep", default="build/fuzz", help="folder for the plans that fail")
    p.add_argument("--plan", help="run this plan instead")
    p.add_argument("-j", type=int, default=1, metavar="N", help="how many to run at the same time")
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="fuzz-") as tempfile.tempdir:       # for the discs of all processes
        return compare_plan(a) if a.plan else compare_seeds(a)


def compare_plan(a):
    with open(a.plan) as f:
        plan = json.load(f)
    plan["version"] = harness.Version(plan["version"])
    lines = differences(plan, a.reference, a.module)[0]
    print("\n".join(lines) or "ok")
    print("\n".join(["  " + plans.show(o) for o in plan["operations"]] + maker(plan["version"]).show_banks(plan)))
    return 1 if lines else 0


def compare_seeds(a):
    seeds = []
    for part in a.seeds.split(","):
        low, _, high = part.partition("-")
        seeds += range(int(low), int(high or low) + 1)
    states, records, seconds, most, cut = collections.Counter(), 0, 0, 0, 0
    with concurrent.futures.ProcessPoolExecutor(a.j, multiprocessing.get_context("fork")) as pool:
        for future in concurrent.futures.as_completed([pool.submit(job, s, a) for s in seeds]):
            state, text, more, time_run, shift, trouble = future.result()
            states[state] += 1
            records, seconds, most, cut = records + more, seconds + time_run, max(most, shift), cut + trouble
            print(text, flush=True)
    print(f"{states['ok  ']} of {len(seeds)} plans agree, {states['late']} but for times of "
          f"up to {1000 * most:.2f} ms, {states['tick']} at other speeds, "
          f"{states['FAIL']} do not; {cut} end before a fault of the original; "
          f"{records} records in {seconds / 60:.0f} minutes of driver time")
    return 1 if states["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
