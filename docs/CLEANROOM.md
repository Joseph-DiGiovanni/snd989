# How this driver is written

The original module is Sony Computer Entertainment America's, and none of it is here: no code, no
disassembly, no data copied from it. This repository holds a description of what it does and a driver
written from that description by people and agents that have not seen the original.

## Two sides

| Side | May read | Writes |
|---|---|---|
| Analysis | the original module of a retail disc, disassembled and run in a simulator; public hardware and kernel documentation | `docs/spec/`, the simulator in `tools/iopsim/`, test scripts |
| Implementation | this repository; public hardware and kernel documentation; ps2sdk's headers for the interfaces of the console's own modules | `src/`, `include/`, the build |

Someone who has read the original's code, or a specification draft before its audit, does not write in
`src/`. Someone who writes in `src/` does not open the original in a disassembler. They may run it in the
simulator and see what it sends to the sound chip, the disc and the main processor, because that is
behavior.

Questions go from the implementation to the analysis side, and the answer is a change to the
specification, so that everything the implementation knows is written here.

## What neither side uses

- other reimplementations, decompilations or notes on this driver;
- Sony's SDK, its documentation, headers or samples, and leaked source of any kind.

An agent that recognizes the driver from somewhere else writes nothing from memory: what is not in the
specification is asked for.

## What the specification may say

It says what goes in and what comes out: file formats, commands, arguments, results, the arithmetic a
listener or another program can observe, timing, limits, and the original's faults where a game can
depend on them. It says it in prose, formulas and tables, in its own words and names.

It does not hold:

- disassembly, decompiler output, or pseudocode that follows the original's statements;
- addresses in the original, or its internal structure layouts, unless another program sees them;
- text of the original, except names and strings another program depends on.

Tables of numbers are given by the formula that makes them. Where no formula is known, the values are
given as facts about the output, with a note.

What was observed only by reading code and what was confirmed by running the original are told apart:
statements are confirmed unless marked *(read, not run)*.
