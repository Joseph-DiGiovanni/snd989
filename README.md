# snd989

A sound driver for the PlayStation 2's I/O processor that takes the place of `989SND.IRX`, the driver in *Sly
Cooper and the Thievius Raccoonus*. A game loads it instead of the original and notices no difference: it has
the same remote calls, the same exported library and the same file formats. It plays sound banks, sequenced
music, sound effects, streams from the disc and the ring of samples that movies use.

It is new code. The original was described in prose and tables, and the driver was written from that
description by people and agents that have not seen the original's code. [docs/CLEANROOM.md](docs/CLEANROOM.md)
has the rules, and [docs/spec/](docs/spec/README.md) the description.

## Status

| Takes the place of | Commands | Exports | Memory when loaded | Original |
|---|---|---|---|---|
| version 2.9.3 | 92 | 114 | 135,328 bytes | 153,636 bytes |

It was compared with the original in a simulator: what it writes to the sound chip in each tick, what it
reads from the disc and when, and what it answers.

- All 652 scenarios of the conformance tests agree. They reach 96.5 % of the code.
- All sounds, music and streams of the disc agree: 301 minutes.
- All 1,000 plans of some 400 random commands each agree. In 10 of them something comes up to 0.4 ms sooner or
  later, and 27 agree only at another speed of the processor: that depends on chance in time.
- Every kind of stream was ended in every way at each tick of its start: nothing faults or stays behind.

It has also run in PCSX2, on a disc image with the original replaced: from the start into the first level,
2 and a quarter minutes. Nothing hung. In the runs whose sound was compared with the original, none was
missing. Nothing after that was played. **It has not been run on a console yet.**

Some faults of the original are not in this driver: those that hang the console, write outside their memory or
leak something. Others are kept, because a game can depend on them. The specification says at each one which
it is.

One of them is the lock of the voices, which the game or another module can take. When the game has taken
it, its own commands go on here, and it can shut the driver down; the original waits for ever then. The
calls of other modules wait as they do there, and at a shutdown they come back without having done
anything. If the lock is released with interrupts off, the calls that wait go on in the next tick; in the
original they wait until a later command takes and releases it.

## Building

    make

needs clang and lld, Python 3 and [iopfixup](https://github.com/Joseph-DiGiovanni/iop-tools). See
[docs/BUILDING.md](docs/BUILDING.md).

## Testing

The tests compare a driver with the original in a simulator of the I/O processor
([tools/iopsim](tools/iopsim/README.md)). The original is not part of this repository; it has to come from
your own disc, as does the image that some of the scenarios use.

    python3 tests/conformance/run.py --reference 989SND.IRX --module build/989snd.irx \
        --iso GAME.iso --strict -j 8

Without `--iso` the scenarios that play the game's own files are left out. `--strict` also checks the rules of
the processor's pipeline.

## Where things are

| | |
|---|---|
| `include/snd989.h` | the driver's interface: commands, exported functions, errors |
| `include/iop.h` | what it uses of the console's kernel and libraries |
| `src/` | the driver, a file for each subject |
| `docs/spec/` | what the original does |
| `tools/iopsim/` | the simulator |
| `tests/conformance/` | the scenarios |

## Version

This follows version 2.9.3, the one of *Sly Cooper and the Thievius Raccoonus*, tag `v2.9.3`. Earlier versions
are at their tags:

| Tag | Game |
|---|---|
| `v2.8.2` | a prototype of *Sly Cooper*, of May 19, 2002 |
| `v2.6.8` | *Jak and Daxter: The Precursor Legacy* |

The specification and the conformance tests are about all of them.

## License

[MIT](LICENSE).
