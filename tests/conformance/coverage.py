#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Shows which code in src/ the scenarios of sc_*.py never run.

    python3 tests/conformance/coverage.py --iso DISC.iso -j 16 [--lines]

It builds the driver once more, with line numbers, in a folder of its own, runs every scenario with it and
notes each instruction that is reached. For each file: how many of its instructions ran; with --lines, the
lines without one that ran, and their functions. --plans 1-200 adds plans of fuzz.py. Needs llvm-objdump and
llvm-objcopy."""
import argparse
import collections
import concurrent.futures
import os
import re
import shutil
import subprocess
import tempfile

import fuzz
import harness

ROOT = os.path.abspath(os.path.join(harness.HERE, "..", ".."))


class Watched(harness.Driver):
    """A driver whose instructions are noted, from its load on, into Watched.seen."""
    seen = None

    def _load(self):
        self.sim.reached()
        super()._load()

    def finish(self):
        loaded = self.sim.modules[0] if self.sim.modules else None
        if not loaded:
            return
        bits = int.from_bytes(self.sim.reached(), "little") >> loaded.base // 4
        Watched.seen = (Watched.seen or 0) | bits & (1 << loaded.text_size // 4) - 1


def run(entry, module, version, iso):
    d = Watched(module, version, iso, entry.args, entry.options)
    try:
        d._load()
        entry.function(d)
    except Exception as e:
        print(f"{entry.id}: {str(e).splitlines()[0]}", flush=True)
    d.finish()
    d.sim.close()


def job(work, module, version, iso):
    kind, name = work
    if kind == "plan":
        made = fuzz.maker(version)
        plan = made.Planner(name, version, 400, True).plan()
        entry = harness.Scenario(f"plan {name}", made.Player(plan), True, (), (), made.options_of(plan), ())
        run(entry, module, version, made.image_of(plan))
    else:
        entry = harness.find_scenarios()[name]
        image = entry.iso() if callable(entry.iso) else iso if entry.iso is True else entry.iso or None
        run(entry, module, version, image)
    seen, Watched.seen = Watched.seen, None
    return seen or 0


def build(source, folder, music):
    for name in ("src", "include"):
        shutil.copytree(os.path.join(source, name), os.path.join(folder, name))
    shutil.copy(os.path.join(source, "Makefile"), folder)
    tools = os.environ.get("IOP_TOOLS") or os.path.join(ROOT, "..", "openps2sdk", "iop-tools")
    # The object that becomes the module must not have the line numbers; a copy keeps them.
    link = os.path.join(folder, "link.sh")
    with open(link, "w") as f:
        f.write('''ld.lld "$@" || exit
while [ "$1" != -o ]; do shift; done
cp "$2" "$2.lines" && llvm-objcopy --strip-debug "$2"
''')
    subprocess.run(["make", "-s", "-C", folder, "CC=clang -gline-tables-only", "-j8",
                    f"LD=sh {link}", f"IOP_TOOLS={os.path.abspath(tools)}", f"MUSIC={int(music)}"],
                   check=True, stdout=subprocess.DEVNULL)
    return os.path.join(folder, "build", *["music"] * music, "989snd.")


def places(path, folder):
    """For each instruction of the text: file, line and function, or None."""
    text = subprocess.run(["llvm-objdump", "-d", "-l", "--no-show-raw-insn", "--section=.text", path],
                          check=True, capture_output=True, text=True).stdout
    out, function, place = {}, "", None
    for line in text.splitlines():
        if m := re.match(r"[0-9a-f]+ <(.+)>:$", line):
            function, place = m[1], None
        elif m := re.match(r"; (/.*):(\d+)$", line):
            place = os.path.relpath(m[1], folder), int(m[2])
        elif m := re.match(r"\s*([0-9a-f]+):\s+(\S+)", line):
            out[int(m[1], 16) // 4] = place and (*place, function, m[2])
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", type=harness.Version, choices=harness.VERSIONS, default="3.1.7")
    p.add_argument("--iso", help="the game's disc, for the scenarios that need it")
    p.add_argument("--only", action="append", default=[], help="as in run.py")
    p.add_argument("--plans", help="a range of seeds for plans of fuzz.py to run as well")
    p.add_argument("--lines", action="store_true", help="show the lines that never run")
    p.add_argument("--source", default=ROOT, help="a copy of the repository whose src/ to measure")
    p.add_argument("-j", type=int, default=1, metavar="N", help="how many to run at the same time")
    a = p.parse_args()
    work = [("scenario", s.id) for s in harness.select(a.only)
            if a.version in s.versions and not (s.iso is True and not a.iso)]
    if a.plans:
        low, _, high = a.plans.partition("-")
        work += [("plan", n) for n in range(int(low), int(high or low) + 1)]
    with tempfile.TemporaryDirectory(prefix="coverage-") as folder:
        module = build(a.source, folder, a.version.endswith("m"))       # 2.9.3 and 2.9.8 always have music
        where, seen = places(module + "rel.lines", folder), 0
        with concurrent.futures.ProcessPoolExecutor(a.j) as pool:
            for future in [pool.submit(job, w, module + "irx", a.version, a.iso) for w in work]:
                seen |= future.result()
    total, reached = collections.Counter(), collections.Counter()
    lines = collections.defaultdict(lambda: [0, 0, ""])
    for at, place in where.items():
        if not place or not place[0].endswith(".c") or place[3] == "nop":
            continue
        ran = seen >> at & 1
        total[place[0]] += 1
        reached[place[0]] += ran
        entry = lines[place[:2]]
        entry[ran] += 1
        entry[2] = place[2]
    for file in sorted(total):
        print(f"{file:22} {reached[file]:5} of {total[file]:5} instructions, "
              f"{100 * reached[file] / total[file]:5.1f} %")
        if a.lines:
            source = open(os.path.join(a.source, file)).read().splitlines()
            for (name, line), (never, ran, function) in sorted(lines.items()):
                if name == file and never and not ran and line:
                    print(f"    {line:4} {function:28} {source[line - 1].strip()[:70]}")
    print(f"{sum(reached.values())} of {sum(total.values())} instructions, "
          f"{100 * sum(reached.values()) / sum(total.values()):.1f} %, with {len(work)} runs")


if __name__ == "__main__":
    main()
