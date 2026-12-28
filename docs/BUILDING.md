# Building

    make
    make MUSIC=0            # the driver without music
    make STREAMS=1          # the driver with streams
    make size               # what the driver takes of the I/O processor's memory
    make stack              # what the threads need of their stacks at most
    make clean

The result is `build/989snd.irx`. A game wants the file under the name the
original has on its disc, `989NOSTR.IRX`.

The original of version 3.0.1 has music and no streams, and so has this driver. With `STREAMS=1` it has streams
and reads for the game, too, and the result is `build/streams/989snd.irx`. `MUSIC=0` leaves music out, for
`build/nomusic/989snd.irx`, and with both it is `build/nomusic/streams/989snd.irx`. `make size` and `make stack`
take the same. The options leave out whole files: `src/music.c`, `src/script.c` and `src/tone_sound.c`; and
`src/disc.c`, `src/feed.c`, `src/stream.c` and `src/stream_file.c`. What the others do for them they ask for
with `if (MUSIC)` and `if (STREAMS)`, constants.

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
| tick | 4096 | 3080 | 1016 | a script of music stops a sound; then grains, see below |
| commands | 4096 | 3344 | 752 | five batches in each other, the last with the load of a bank over another; then grains |
| bank loads | 4096 | 3096 | 1000 | the load of a bank over another; then grains |

With `STREAMS=1` the thread for commands takes 3360 bytes, and there are four more threads:

| Thread | Stack | Used | Left | What is deepest |
|---|---|---|---|---|
| transfers | 512 | 104 | 408 | the start of a transfer |
| transfer results | 1536 | 408 | 1128 | a stream's first piece has arrived, and the file starts |
| disc reads | 2048 | 344 | 1704 | the start of a read from a ring in memory |
| disc results | 2048 | 616 | 1432 | the header of a file whose voices are taken from others |

"Then grains" is a sound effect whose release part starts another one of which there can only be so many at a
time, which stops the one that plays, whose release part starts another, and so on. Each of these takes 296
bytes, and `MOST_NESTED_GRAINS` in `src/block_sound.c` lets there be 8. The calls go through `run_grain`,
`grain_run`, `block_start`, `sounds_stop_of_record` and `stop`.

What a game's own functions take is not in this: those that it gives the driver to call (for errors, memory,
loaded banks, volumes and grains), and its threads that call the driver's exported functions.

## Testing a build

    python3 tests/conformance/run.py --reference ORIGINAL.IRX --module build/989snd.irx \
        --iso DISC.iso --strict -j 8

For the driver of an earlier tag it is `--version 2.9.3` and so on, and the original and the disc's image of
that version. A run takes a few seconds. `--only voices` runs one file of scenarios, `--only
'streams.stream_pair*'` those of a pattern, `--all` shows every difference, and `--exact` also compares the
order of writes within a tick. The simulator needs a C compiler for Linux; it builds itself when it is first
used.

Five more programs look where the scenarios do not. Run them after a change to the driver, too:

- `tests/conformance/fuzz.py --seeds 1-1000` sends random commands, banks, music and streams to both drivers.
  `--shrink 60` cuts a plan that differs down to the commands it needs, and `--plan` runs it again. A plan it
  calls *late* or *tick* only has events that fall into another tick by chance; what is left as `FAIL` needs
  somebody to look at it. Of the first 3000 plans 12 stay, all with a VPK from main memory: the original holds
  the commands up for it, and this driver does not.
- `tests/conformance/disc.py --iso DISC.iso` plays every sound, piece of music and stream of a game's disc.
- `tests/conformance/endings.py` ends every kind of stream in every way, at each tick of its start, and checks
  that nothing stays behind. It needs no original.
- `tests/conformance/cost.py --reference ORIGINAL.IRX --module build/989snd.irx` counts the instructions that
  the two drivers run for a command. A game can see whether an answer comes in the same frame, so a driver
  that is much faster than the original is not the same.
- `tests/conformance/coverage.py` shows the lines of `src/` that no scenario reaches.

`--help` tells how to use each of them.
