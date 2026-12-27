#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Keeps multiplications away from reads of HI and LO in clang's assembly: hazards.py FILE.s

On a MIPS I processor such as the IOP the two instructions after mfhi or mflo must not write HI or LO, or the value
read may be the new one. clang puts such instructions there, so this puts nops between them."""
import re
import sys

WRITERS = re.compile(r"(mult|multu|div|divu|mthi|mtlo)\b")
READERS = re.compile(r"(mfhi|mflo)\b")
JUMPS = re.compile(r"(b|j)[a-z0-9]*\b(?<!break)")
DISTANCE = 2


def instruction(line):
    """The instruction of a line, or an empty text for labels, directives and comments."""
    text = line.split("#")[0].strip()
    return "" if text.startswith((".", "$")) or text.endswith(":") else text


def gap(lines, at):
    """How many instructions come before the first that writes HI or LO, from a line on, up to the distance."""
    count = 0
    for line in lines[at:]:
        text = instruction(line)
        if not text:
            continue
        if WRITERS.match(text) or count == DISTANCE:
            break
        count += 1
    return count


def after_jump(lines, at):
    """The same behind a jump, whose place is given: at its label, if it is one of the file, and at the next line."""
    label = instruction(lines[at]).split()[-1] + ":"
    ways = [i for i, line in enumerate(lines) if line.split("#")[0].strip() == label]
    slot = next(i for i in range(at + 1, len(lines)) if instruction(lines[i]))
    return min(gap(lines, i + 1) for i in [slot, *ways])


def separate(lines):
    out, jump = [], None            # the jump whose delay slot comes next, and its place in `out`
    for i, line in enumerate(lines):
        text = instruction(line)
        if jump and text:
            at, place = jump
            jump = None
            if READERS.match(text) and after_jump(lines, at) < DISTANCE:
                register = text.split()[-1]
                if re.search(re.escape(register) + r"\b", instruction(lines[at])):
                    raise SystemExit(f"{text} can not leave the delay slot of {instruction(lines[at])}")
                out.insert(place, line)
                line = "\tnop\n"
            out.append(line)
            continue
        if text and JUMPS.match(text):
            jump = i, len(out)
        out.append(line)
        if READERS.match(text):
            out += ["\tnop\n"] * (DISTANCE - gap(lines, i + 1))
    return out


with open(sys.argv[1]) as f:
    result = separate(f.readlines())
with open(sys.argv[1], "w") as f:
    f.writelines(result)
