# SPDX-License-Identifier: MIT
"""Every way a stream can end, at every tick of its start: nothing may fault, hang or stay behind.

    python3 tests/conformance/endings.py --module build/989snd.irx -j 16

Needs no original. A case plays one kind of stream with one, two or three voices for its volume channel, ends it
0 to 40 ticks after its start, and shuts streaming down. Then the sound memory, the voices and the IOP's free
memory must be as before, a new pair of streams must play, and after that all must be as before again. Free
memory is overwritten in between, so a pointer into it that is still in use shows. The simulator runs code
without time, so an interrupt between two instructions is not among the cases.
"""

import argparse
import collections
import concurrent.futures
import multiprocessing
import random
import sys

import harness
import sc_streams as streams

IOP, EE = 0x800, 0x2000
EE_FILES = 0x1C00000
SECTOR = {name: entry[0] for name, entry in streams.FILES.items()}
# name: the files, the flags, where the files are, the files queued behind; the last ones are PAL's
KINDS = {
    "pair": (("long", "long2"), 0, 0, ()),
    "pair, cued, looping": (("long", "long2"), 5, 0, ()),
    "short pair": (("two", "2H"), 0, 0, ()),
    "pair, then a pair": (("two", "2H"), 0, 0, ("long", "long2")),
    "one, then a VPK": (("two",), 0, 0, ("vpk two",)),
    "one, then one": (("two",), 0, 0, ("tiny",)),
    "VPK, two channels": (("vpk two",), 0, 0, ()),
    "VPK, looping": (("vpk",), 4, 0, ()),
    "VPK in parts": (("vpk parts",), 0, 0, ()),
    "no VAG, then one": (("junk",), 0, 0, ("long",)),
    "one, then no VAG": (("two",), 0, 0, ("junk",)),
    "tiny": (("tiny",), 0, 0, ()),
}
PAL_KINDS = {
    "two voices": (("long",), 0x20, 0, ()),
    "VPK, two voices": (("vpk two",), 0x20, 0, ()),
    "two voices, then a VPK": (("two",), 0x20, 0, ("vpk two",)),
    "pair from IOP memory": (("long", "long2"), 0, IOP, ()),
    "pair from main memory": (("long", "long2"), 4, EE, ()),
    "VPK from IOP memory": (("vpk two",), 0, IOP, ()),
    "two voices from main memory": (("long",), 0x24, EE, ()),
}
ENDINGS = ("0x2F", "0x15", "0x18", "0x34", "0x35", "0x35 at once", "0x30, 0x35", "0x43, 0x34", "disc error",
           "none")


def words(files):
    return [SECTOR[files[0]], SECTOR[files[1]] if len(files) > 1 else 0]


def start(d, kind):
    files, flags, source, queue = kind
    first = words(files)
    for i, name in enumerate(files if source else ()):
        data = streams.FILES[name][1]
        if source == EE:
            first[i] = EE_FILES + 0x40000 * i
            d.sim.ee[first[i]:first[i] + len(data)] = data
        else:
            first[i] = d.sim.alloc(len(data) + 0x5000)
            d.sim.write(first[i], data)
            d.mine.append(first[i])

    def play(pair, behind, flags):
        tag = [0] if d.version >= "2.9.8" else []
        return d.cmd(0x2C, *pair, 1024 << 16, 0, 2, behind, *tag, flags)

    handle = play(first, 0, flags | source)
    if handle and queue:
        play(words(queue), handle, 0)
    return handle


def state(d):
    """Free sound memory, its largest piece, the voices in use, the IOP's free memory, its largest piece."""
    return d.cmd(0x4A), d.cmd(0x4B), d.cmd(0x42), d.sim.call("sysmem", 8), d.sim.call("sysmem", 7)


def scribble(d):
    pieces = []
    while (size := d.sim.call("sysmem", 7) & ~0xFF) >= 0x400 and len(pieces) < 20:
        pieces.append(d.sim.alloc(size))
        d.sim.write(pieces[-1], b"\xAB\xCD\xEF\x01" * (size // 4))
    for at in pieces:
        d.sim.free(at)


def end(d, ending, handle, wait):
    if ending == "0x30, 0x35":
        d.cmd(0x30, handle)
    elif ending == "0x43, 0x34":
        d.cmd(0x34)
        d.cmd(0x35)
        d.cmd(0x46)
    elif ending in ("0x2F", "0x15"):
        d.cmd(int(ending, 16), handle)
    elif ending in ("0x18", "0x34"):
        d.cmd(int(ending, 16))
    if "0x35" not in ending and ending != "0x43, 0x34":
        d.ticks(wait)
    d.cmd(0x35)
    if ending != "0x35 at once":
        d.ticks(3)


def trial(d, kind, ending, tick, voices, buffers, seed):
    d.start()
    d.mine = []
    d.cmd(0x4E, 2, 10, 9 + voices)
    d.cmd(0x2A, buffers, 0x2000, 0, 1)
    d.ticks(1)
    d.cmd(0x35)
    d.ticks(3)
    before = state(d)
    d.cmd(0x2A, buffers, 0x2000, 0, 1)
    d.ticks(1)
    if ending == "disc error":
        d.sim.cd_fault(100 if tick % 2 else 0, 700 if tick % 2 else 1100, 0x30, 1)
    handle = start(d, kind)
    if seed % 3 == 0:           # in company
        start(d, PAL_KINDS["two voices"] if d.version >= "2.9.8" else KINDS["pair"])
    if ending == "0x43, 0x34":
        d.cmd(0x43)
    if tick:
        d.ticks(tick)
    if seed % 5:                # and not only at the start of a tick
        d.run(seed % 97 / 97 / 240)
    end(d, ending, handle, seed % 40)
    scribble(d)
    d.cmd(0x18)
    d.ticks(40)
    for at in d.mine:
        d.sim.free(at)
    if (now := state(d)) != before:
        return f"was {before}, is {now}"
    d.cmd(0x4E, 2, 0, 23)
    d.cmd(0x2A, 2, 0x2000, 0, 1)
    handle = start(d, KINDS["pair"])
    d.ticks(130)
    if ending != "disc error" and (not handle or d.cmd(0x4F, handle) != 1):
        return "no stream plays afterwards"
    d.cmd(0x35)
    scribble(d)
    d.cmd(0x18)
    d.ticks(40)
    if (now := state(d)) != before:
        return f"was {before}, is {now} after another stream"
    return None


def job(case):
    module, version, name, *rest, seed = case
    options = {"spu_rate": 20000000000} if seed % 2 else {}
    kind = {**KINDS, **PAL_KINDS}[name]
    entry = harness.Scenario("ending", None, True, (version,), (), options, ())
    found = []
    entry = entry._replace(function=lambda d: found.append(trial(d, kind, *rest, seed)))
    result = harness.run_scenario(entry, module, version, streams.disc(), True)
    return case, result.error.split("\n")[0] if result.error else found[0]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--module", required=True)
    p.add_argument("--version", type=harness.Version, choices=harness.VERSIONS, default="3.1.4p24")
    p.add_argument("--step", type=int, default=1, help="ticks between the endings")
    p.add_argument("-j", type=int, default=1, metavar="N", help="how many to run at the same time")
    a = p.parse_args()
    r = random.Random(1)
    kinds = {**KINDS, **(PAL_KINDS if a.version >= "2.9.8" else {})}
    cases = [(a.module, a.version, name, ending, tick, voices, r.randint(2, 4), r.randrange(10 ** 6))
             for name in kinds for ending in ENDINGS for tick in range(0, 41, a.step) for voices in (1, 2, 3)]
    streams.disc()
    bad = collections.defaultdict(list)
    with concurrent.futures.ProcessPoolExecutor(a.j, multiprocessing.get_context("fork")) as pool:
        for case, wrong in pool.map(job, cases, chunksize=8):
            if wrong:
                bad[case[2], case[3], wrong[:60]].append(case[4:])
    for (name, ending, wrong), those in bad.items():
        print(f"{name}; {ending}: {wrong} ({len(those)} cases; tick, voices, buffers, seed {those[0]})")
    print(f"{len(cases)} endings, {sum(map(len, bad.values()))} of them wrong")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
