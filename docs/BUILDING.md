# Building

    make
    make BANKS_ONLY=0       # the driver with all it can, build/full/989snd.irx
    make size               # what the driver takes of the I/O processor's memory
    make stack              # what the threads need of their stacks at most
    make clean

The result is `build/989snd.irx`. A game wants the file under the name the
original has on its disc, `989SND.IRX`.

`make` alone gives a driver that plays banks and has no more, as the original of *Jak 3* does. It has no streams, no
ring and no reverb, and leaves out `src/ring.c` and `src/reverb.c`, too. With `BANKS_ONLY=0` all is there.

`STREAMS=0` with that makes a driver without streams and reads for the game, as some games have it. It works with the other
targets too. It leaves out `src/disc.c`, `src/feed.c`, `src/stream.c` and `src/stream_file.c`; elsewhere the code asks
for the constant `STREAMS`, and the compiler leaves out what it rules out. The commands of what is missing do nothing,
and those that have a result give 0.

## What it needs

| | |
|---|---|
| clang and lld | the compiler and linker; version 23 is what is tested. MIPS has to be among clang's targets, as it is in the usual packages. An older clang may not keep to the rule that a loaded value can not be used in the next instruction; the tests with `--strict` tell |
| `llvm-size` | only for `make size` |
| Python 3 | makes the tables and works on the compiler's output |
| `iopfixup` | makes an IRX of a linked object; from [iop-tools](https://github.com/Joseph-DiGiovanni/iop-tools), where `make` builds it |

`iopfixup` is looked for in the `PATH`, and then in `../openps2sdk/iop-tools`. Another place is given with
`IOP_TOOLS` (a directory) or `IOPFIXUP` (the program):

    make IOPFIXUP=~/iop-tools/iopfixup

ps2sdk is not needed: `include/iop.h` declares what the driver uses of the console, and `src/imports.S` has the
tables by which the kernel finds it.

## The steps

1. `src/tables.py` writes the tables for panning and for the oscillators into `build/tables/`, from their
   formulas.
2. clang compiles each file to assembly, for a MIPS I processor without floating point.
3. `src/hazards.py` puts `nop` where clang leaves too little room between reading the result of a
   multiplication or division and starting the next one. MIPS I wants two instructions there.
4. `ld.lld -r` with `src/module.ld` joins the objects, imports first, and keeps the relocations.
5. `src/addresses.py` works out the addresses in the joined object again. The linker can leave one 0x10000 too
   low, depending on where a file's data comes to lie.
6. `src/relocations.py` gives each high half of an address a low half of its own, as the console's loader
   wants them in pairs and clang shares them.
7. `iopfixup` turns the result into an IRX that begins at `module_start`.

## Stacks

`make stack` adds up the frames that the compiler has made, along every chain of calls, and shows the deepest
one of each thread. It fails when a thread has less than 400 bytes left. What is left is for the kernel, which
saves an interrupted thread on that thread's own stack, and for the kernel's and libraries' functions, such as
`printf`. A call through a pointer counts as one of each function the pointer may be for, so some of the chains
can not really happen. In bytes:

| Thread | Stack | Used | Left | What is deepest |
|---|---|---|---|---|
| tick | 4096 | 3200 | 896 | a sound has ended; then grains, see below |
| commands | 4096 | 3688 | 408 | five batches in each other, the last with the start of a sound; then grains |
| bank loads | 2048 | 456 | 1592 | a bank is read from the disc |
| transfers | 512 | 104 | 408 | the start of a transfer |
| transfer results | 1536 | 400 | 1136 | a stream's first piece has arrived, and the file starts |
| disc reads | 2048 | 336 | 1712 | bytes of a ring have been taken, and its control block is sent back |
| disc results | 2048 | 648 | 1400 | the header of a VPK from a ring, whose first round begins |

"Then grains" is a sound effect whose release part starts another one of which there can only be so many at a
time, so that one of them has to stop, whose release part starts another, and so on. Each of these takes 344
bytes, and `MOST_NESTED_GRAINS` in `src/block_sound.c` lets there be 8. The calls go through `run_grain`,
`grain_run`, `block_start`, `give_way`, `sound_stop_new`, `stop_below` and `stop`.

What a game's own functions take is not in this: those that it gives the driver to call (for errors, memory,
loaded banks, volumes and grains), and its threads that call the driver's exported functions.

## Testing a build

    python3 tests/conformance/run.py --reference ORIGINAL.IRX --module build/989snd.irx \
        --iso DISC.iso --strict -j 8

For the driver of an earlier tag it is `--version 3.1.3` and so on, and the original and the disc's image of
that version. A run takes a few seconds. `--only voices` runs one file of scenarios, `--only
'streams.stream_pair*'` those of a pattern, `--all` shows every difference, and `--exact` also compares the
order of writes within a tick. The simulator needs a C compiler for Linux; it builds itself when it is first
used.

Five more programs look where the scenarios do not. Run them after a change to the driver, too:

- `tests/conformance/fuzz.py --seeds 1-1000` sends random commands, banks, music and streams to both drivers.
  `--shrink 60` cuts a plan that differs down to the commands it needs, and `--plan` runs it again. A plan it
  calls *late* or *tick* only has events that fall into another tick by chance; what is left as `FAIL` needs
  somebody to look at it. With versions 2.9.8 and 2.9.13 one plan in 250 stays, each with a VPK from main
  memory, with 2.8.2, 2.9.3, 2.9.5, 3.1.3 and 3.1.4 none of the first 1000.
- `tests/conformance/disc.py --iso DISC.iso` plays every sound and stream of a game's disc.
- `tests/conformance/endings.py` ends every kind of stream in every way, at each tick of its start, and checks
  that nothing stays behind. It needs no original.
- `tests/conformance/cost.py --reference ORIGINAL.IRX --module build/989snd.irx` counts the instructions that
  the two drivers run for a command. A game can see whether an answer comes in the same frame, so a driver
  that is much faster than the original is not the same.
- `tests/conformance/coverage.py` shows the lines of `src/` that no scenario reaches.

`--help` tells how to use each of them.
