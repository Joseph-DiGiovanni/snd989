# snd989

A sound driver for the PlayStation 2's I/O processor that takes the place of `989SND.IRX`, version 3.1.4
pre-release 24. That is the driver of *Jak 3*, on whose disc it is `DRIVERS/989NSNM.IRX`. A game loads this
one instead of the original and notices no difference: it has the same remote calls, the same exported library
and the same file formats. It plays sound effects from banks. It has neither music nor streams, nor the ring
of samples that movies use, nor reverb; the commands for them are there and do nothing, as in the original.

It is new code. The original was described in prose and tables, and the driver was written from that
description by people and agents that have not seen the original's code. [docs/CLEANROOM.md](docs/CLEANROOM.md)
has the rules, and [docs/spec/](docs/spec/README.md) the description.

## Status

| Takes the place of | Commands | Exports | Memory when loaded | Original |
|---|---|---|---|---|
| version 3.1.4 pre-release 24 | 107 | 133 | 93,117 bytes | 110,176 bytes |

It was compared with the original in a simulator: what it writes to the sound chip in each tick, what it
reads from the disc and when, and what it answers.

- All 498 scenarios of the conformance tests agree. They reach 94.4 % of the code.
- All 3,479 sounds of 185 banks on the disc of *Jak 3* agree. Six of the banks are empty. When one of those is unloaded,
  the original frees sound memory that it has never taken; this driver does not.
- All 3,000 plans of some 400 random commands each agree in every tick, two of them only with the original at a
  slightly different speed. 375 of them end early, where the original has a fault that this driver has not.

It has also run in PCSX2, on a disc image with the original replaced: the title, the opening scenes, the lava
course of the arena, a quit and a new game, 11 minutes. Nothing hung, and no sound was missing that can be
heard. In one scene two sounds that the game plays at volume 0 are keyed on less often than with the original,
as the calls take less time here. Live fights were not reached. **It has not been run on a console yet.**

The original is a file on the disc, `DRIVERS/989NSNM.IRX`, 109,600 bytes long, at byte 0x250800 of the image.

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

    python3 tests/conformance/run.py --reference 989NSNM.IRX --module build/989snd.irx \
        --iso GAME.iso --strict -j 8

`--version` is for the driver of another tag, with the original of that version; here it is 3.1.4p24. Without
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

This follows version 3.1.4 pre-release 24, tag `v3.1.4-pre24`. Earlier versions are at their tags:

| Tag | Game |
|---|---|
| `v3.1.4-pre6` | *Ratchet & Clank: Up Your Arsenal* |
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
