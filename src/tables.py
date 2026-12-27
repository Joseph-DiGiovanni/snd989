#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Writes one of the driver's tables of numbers as a C header: tables.py pan OUTPUT

The formulas are in docs/spec/20-voices.md."""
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
    return pan_table("static const struct pan_entry constant_power_pan[180]", power)


with open(sys.argv[2], "w") as f:
    f.write("/* Made by src/tables.py. */\n" + {"pan": pan}[sys.argv[1]]())
