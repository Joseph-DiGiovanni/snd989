#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compares a sound driver with a reference in the simulator, one scenario of sc_*.py after another.

    python3 tests/conformance/run.py --reference ORIGINAL.IRX --module OTHER.irx --iso DISC.iso

Without --module only the reference runs, which shows whether the scenarios themselves hold. The exit status
is 0 when nothing differs and nothing fails."""
import argparse
import concurrent.futures
import os
import sys
import time

import harness


def job(name, reference, module, version, iso, exact, everything, strict):
    entry = harness.find_scenarios()[name]
    image = entry.iso() if callable(entry.iso) else entry.iso
    if isinstance(image, bool):
        image = iso if image else None
    start = time.time()
    first = harness.run_scenario(entry, reference, version, image)
    lines, notes = [], first.notes
    status = "ok"
    if first.error:
        status, lines = "FAIL", ["the reference: " + first.error]
    second = None
    if module:
        second = harness.run_scenario(entry, module, version, image, strict)
        if second.notes != notes:
            notes = [f"reference: {n}" for n in notes] + [f"module: {n}" for n in second.notes]
        if second.error:
            lines.append("the module: " + second.error)
        lines += harness.compare(first, second, exact, everything)
        if lines:
            status = "FAIL"
    head = f"{status:4} {name} [{version}] {len(first.checks)} checks, {len(first.trace)} records, "
    head += f"{first.seconds:.2f} s in {time.time() - start:.2f} s"
    return status == "ok", "\n".join([head] + ["     " + x.replace("\n", "\n     ") for x in notes + lines])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reference", help="the original module")
    p.add_argument("--module", help="the module to compare with it")
    p.add_argument("--iso", help="the game's disc, for the scenarios that need it")
    p.add_argument("--version", type=harness.Version, choices=harness.VERSIONS, default="3.1.4p24", help="which build the reference is")
    p.add_argument("--only", action="append", default=[], metavar="FILE.SCENARIO",
                   help="a scenario, a pattern or a file's name; may be repeated")
    p.add_argument("--exact", action="store_true", help="the order of all records within a tick counts")
    p.add_argument("--all", action="store_true", help="show every difference, not the first of each kind")
    p.add_argument("--strict", action="store_true",
                   help="run the module with the simulator's checks of MIPS I hazards")
    p.add_argument("--list", action="store_true", help="list the scenarios")
    p.add_argument("-j", type=int, default=1, metavar="N", help="how many to run at the same time")
    a = p.parse_args()
    chosen = harness.select(a.only)
    if a.list:
        for s in chosen:
            text = (s.function.__doc__ or "").strip().partition("\n")[0]
            print(f"{s.id:40} {'/'.join(s.versions):6} {'disc ' if s.iso else ''}{text}")
        return 0
    if not a.reference:
        p.error("--reference is needed")
    todo = [s for s in chosen if a.version in s.versions and not (s.iso is True and not a.iso)]
    left = sum(a.version in s.versions for s in chosen) - len(todo)
    settings = (a.reference, a.module, a.version, a.iso, a.exact, a.all, a.strict)
    if a.j > 1:
        with concurrent.futures.ProcessPoolExecutor(a.j) as pool:
            results = []
            for future in [pool.submit(job, s.id, *settings) for s in todo]:
                results.append(future.result())
                print(results[-1][1], flush=True)
    else:
        results = []
        for s in todo:
            results.append(job(s.id, *settings))
            print(results[-1][1], flush=True)
    good = sum(ok for ok, _ in results)
    print(f"{good} of {len(results)} scenarios {'agree' if a.module else 'run'}"
          + (f", {left} left out without --iso" if left else ""))
    return 0 if good == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
