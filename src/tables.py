#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Writes one of the driver's tables of numbers as a C header: tables.py pan|cosine OUTPUT

The formulas are in docs/spec/20-voices.md and docs/spec/60-blocks.md."""
import math
import sys


def table(declaration, values, per_row):
    rows = (" ".join(values[i:i + per_row]) for i in range(0, len(values), per_row))
    return declaration + " = {\n    " + "\n    ".join(rows) + "\n};\n"


def pan_table(declaration, entries):
    return table(declaration, [f"{{{left}, {right}}}," for left, right in entries], 7)


def pan():
    angles = [math.radians(i / 2) for i in range(180)]
    power = [(math.floor(16383 * math.cos(a)), math.floor(16383 * math.sin(a))) for a in angles]
    power[1] = (power[1][0], 182)       # not what the formula gives, but what the original has
    linear = [(182 * (180 - i) if i > 90 else 16383, 182 * i if i < 90 else 16383) for i in range(180)]
    return (pan_table("static const struct pan_entry constant_power_pan[180]", power)
            + pan_table("static const struct pan_entry linear_pan[180]", linear))


def cosine():
    quarter = [math.trunc(32767 * math.cos(math.pi * x / 1024)) for x in range(513)]
    return table("static const s16 quarter_cosine[513]", [f"{v}," for v in quarter], 14)


with open(sys.argv[2], "w") as f:
    f.write("/* Made by src/tables.py. */\n" + {"pan": pan, "cosine": cosine}[sys.argv[1]]())
