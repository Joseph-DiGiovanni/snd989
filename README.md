# snd989

A sound driver for the PlayStation 2's I/O processor that takes the place of `989SND.IRX`, version 3.1.4
pre-release 6. That is the driver in *Ratchet & Clank: Up Your Arsenal*, and in the demo of that game on the
European disc of *Sly 2: Band of Thieves*. A game loads this one instead of the original and notices no
difference: it has the same remote calls, the same exported library and the same file formats. It plays sound
effects from banks, streams from the disc or from a ring in memory that the game fills, and the ring of
samples that movies use.

It is new code. The original was described in prose and tables, and the driver was written from that
description by people and agents that have not seen the original's code. [docs/CLEANROOM.md](docs/CLEANROOM.md)
has the rules, and [docs/spec/](docs/spec/README.md) the description.

## Status

| Takes the place of | Commands | Exports | Memory when loaded | Original |
|---|---|---|---|---|
| version 3.1.4 pre-release 6 | 107 | 133 | 138,653 bytes | 154,760 bytes |

It was compared with the original in a simulator: what it writes to the sound chip in each tick, what it
reads from the disc and when, and what it answers.

- All 850 scenarios of the conformance tests agree. They reach 97.1 % of the code.
- All 13,868 sounds of 73 banks on the disc of *Sly 2*, the demo's and those of *Sly 2*, agree, and so do its
  18,682 streams. Six more banks are of an old format, which both refuse. Five of the demo's sounds are not
  compared: their sine leaves its table, and what the original does then depends on where in memory it lies. Of
  26 banks from the packed files of *Up Your Arsenal* 22 agree, with 53 sounds. With the other four the original
  itself leaves its memory in the simulator, so they are not compared.
- All 1,000 plans of some 400 random commands each agree in every tick. 150 of them end early, where the
  original has a fault that this driver has not.
- Every kind of stream was ended in every way at each tick of its start: nothing faults or stays behind.

It has also run in PCSX2, on an image of the American disc of *Up Your Arsenal* with the original replaced: the
movies of the beginning and the start of the first level, 4 and a half minutes. Nothing hung. In the runs whose
sound was compared with the original, none was missing. **It has not been run on a console yet.**

The original is no file on these discs. It lies compressed among the data of the game and of the demo, so
another driver has to be packed in the same way to take its place there.

Some faults of the original are not in this driver: those that hang the console, write outside their memory or
leak something. Others are kept, because a game can depend on them. The specification says at each one which
it is.

One of them is the lock of the voices. While a thread has it and another call waits for it, calls that do not
need the lock go on here; in the original they stand in line, and it hangs if the thread with the lock makes
one. When the game shuts the driver down, the calls that wait come back without having done anything.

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

`--version` is for the driver of another tag, with the original of that version; here it is 3.1.4. Without
`--iso` the scenarios that play the game's own files are left out. `--strict` also checks the rules of the
processor's pipeline.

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

This follows version 3.1.4 pre-release 6, tag `v3.1.4-pre6`; the driver prints its number without the
pre-release. Earlier versions are at their tags:

| Tag | Game |
|---|---|
| `v3.1.3a` | *Sly 2: Band of Thieves* |
| `v3.0.1-pre1` | *Jak II*, the module `989NOSTR.IRX` |
| `v3.0.0` | *Jak II*, the module `989SND.IRX` |
| `v2.9.13` | *Ratchet & Clank: Going Commando* |
| `v2.9.8` | *Sly Raccoon* |
| `v2.9.5-pre3` | *Ratchet & Clank* |
| `v2.9.3` | *Sly Cooper and the Thievius Raccoonus* |
| `v2.8.2` | a prototype of *Sly Cooper*, of May 19, 2002 |
| `v2.6.8` | *Jak and Daxter: The Precursor Legacy* |

The European discs of *Sly 2* (v1.00 and v2.01) have the driver of version 3.1.3a, too, byte for byte the same,
at byte 0x2B2180 of their images. With the driver of that tag all 13,868 sounds of 73 banks and all 18,682
streams on the first of them agree; five more sounds are not compared, as their sine leaves its table. The demo
of *Sly 2* on the disc of *Up Your Arsenal* has it as well, not compressed, at byte 0xFA39DDC0 of the image.

The specification and the conformance tests are about all of them.

## License

[MIT](LICENSE).
