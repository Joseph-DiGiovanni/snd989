#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Lists the stack that each thread needs at most: stack.py DIRECTORY...

Adds the frames in the assembly of the build along every chain of calls. Functions of the kernel and of other modules
count as nothing: what they take, and an interrupt, has to go into what is left. The exit status is not 0 when a
thread has less than SPARE left, or when a call through a pointer is not known here."""
import glob
import os
import re
import sys

SPARE = 400
CLASS_SLOTS = 11
# Which functions a pointer may lead to: by the file and what the function's address is read with
POINTERS = {
    ("ramp", "$4"): ["ramp_volume", "ramp_note", "ramp_bend"],
    ("disc", "28"): ["header_read", "piece_read", "start_read"],
    ("transfer", "24"): ["piece_arrived"], ("transfer", "28"): ["piece_sent"],
    ("load", "0"): ["source_read_disc", "source_read_file", "source_read_iop", "source_read_main"],
}
# Functions of the game, of which nothing is known
OUTSIDE = {"callbacks", "error", "feed", "memory"}
# What calls itself does so through these, and they have limits: MOST_NESTED_GRAINS; MOST_NESTED_BATCHES and the
# outer batch; and only the first of a family, not one of its followers, passes a volume on
LIMITS = {"block_sound:run_grain": 8, "commands:run_batch": 5, "block_sound:pass_on_volume": 1}
# A thread's functions down to the first that this can not follow, and the size of its stack
THREADS = [("tick", ["tick_thread"], 4096), ("commands", ["command_thread", "serve", "serve_command"], 4096),
           ("bank loads", ["load_thread", "serve", "serve_load"], 2048), ("transfers", ["send_loop"], 512),
           ("transfer results", ["sent_loop"], 1536),
           ("disc reads", ["start_loop"], 2048), ("disc results", ["done_loop"], 2048)]


class Program:
    def __init__(self, directory):
        self.frames, self.calls, self.files, classes, pointers = {}, {}, {}, [], []
        for path in sorted(glob.glob(os.path.join(directory, "*.s"))):
            self.read(path, classes, pointers)
        for name, unit, source in pointers:
            self.calls[name] |= set(self.targets(name, unit, source, classes))
        self.cache = {}

    def read(self, path, classes, pointers):
        unit = os.path.basename(path).split(".")[0]
        lines = [line.split("#")[0].rstrip() for line in open(path)]
        own = {m.group(1) for line in lines if (m := re.match(r"([A-Za-z_]\w*):", line))}
        shared = {line.split()[1] for line in lines if line.strip().startswith(".globl")}

        def full(name):
            return f"{unit}:{name}" if name in own and name not in shared else name
        name = None
        for number, line in enumerate(lines):
            if m := re.match(r"([A-Za-z_]\w*):", line):
                name = full(m.group(1))
                self.frames[name], self.calls[name], self.files[name] = 0, set(), unit
                if name.endswith("_class"):
                    slots = [entry.split()[1] for entry in lines[number + 1:number + 1 + CLASS_SLOTS]]
                    classes.append([full(slot) if slot != "0" else None for slot in slots])
            elif m := re.match(r"\s+addiu\s+\$sp, \$sp, -(\d+)", line):
                self.frames[name] = max(self.frames[name], int(m.group(1)))
            elif m := re.match(r"\s+(?:jal|j|b)\s+([A-Za-z_]\w*)", line):
                self.calls[name].add(full(m.group(1)))
            elif m := re.match(r"\s+jalr\s+(\$\w+)", line):
                pointers.append((name, unit, self.source(lines, number, m.group(1))))

    @staticmethod
    def source(lines, number, register):
        """The offset from which a pointer is loaded, or the argument that it is."""
        while not re.match(r"[A-Za-z_]\w*:", lines[number := number - 1]):
            m = re.match(r"\s+(lw|move)\s+(\$\w+), ([^(\s]+)", lines[number])
            if m and m.group(2) == register:
                if m.group(1) == "lw":
                    return m.group(3)
                register = m.group(3)
        return register

    def targets(self, name, unit, source, classes):
        if unit in OUTSIDE:
            return []
        if (unit, source) in POINTERS:
            return [found for wanted in POINTERS[unit, source] for found in self.named(wanted)]
        if unit in ("sound", "ramp") and source.isdigit():
            return [slots[int(source) // 4] for slots in classes if slots[int(source) // 4]]
        sys.exit(f"stack.py: {name} calls through a pointer from {source}, which is not known here")

    def named(self, name):
        found = [full for full in self.frames if full.split(":")[-1] == name]
        if not found:
            sys.exit(f"stack.py: there is no function {name}")
        return found

    def deepest(self, name, counts=(0,) * len(LIMITS), chain=()):
        """The bytes and the functions of the deepest chain of calls from a function on."""
        if name not in self.frames:
            return 0, ()
        if name in LIMITS:
            counts = tuple(count + (name == limited) for count, limited in zip(counts, LIMITS))
            chain = ()
            if counts[list(LIMITS).index(name)] > LIMITS[name]:
                return 0, ()
        if name in chain:
            sys.exit("stack.py: these call each other without a limit: " + " > ".join(chain + (name,)))
        if (name, counts) not in self.cache:
            deeper = [self.deepest(called, counts, chain + (name,)) for called in sorted(self.calls[name])]
            inner = max(deeper, default=(0, ()))
            self.cache[name, counts] = self.frames[name] + inner[0], (name,) + inner[1]
        return self.cache[name, counts]


def show(directory):
    """Lists the threads of the build in a directory. True when all have enough."""
    program = Program(directory)
    good = True
    for title, entry, size in THREADS:
        if not any(full.endswith(":" + entry[0]) for full in program.frames):
            continue            # a build without streams has no threads for them
        first = tuple(program.named(name)[0] for name in entry)
        used, chain = program.deepest(first[-1])
        used += sum(program.frames[name] for name in first[:-1])
        good &= size - used >= SPARE
        print(f"{directory}, {title}: {size} bytes, {used} used, {size - used} left")
        print("   " + " > ".join(f"{name.split(':')[-1]} {program.frames[name]}" for name in first[:-1] + chain))
    return good


if __name__ == "__main__":
    results = [show(directory) for directory in sys.argv[1:]]
    sys.exit(not all(results))
