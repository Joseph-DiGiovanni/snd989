# snd989

A sound driver for the PlayStation 2's I/O processor that takes the place of `989SND.IRX`, the driver in *Sly
3: Honor Among Thieves*. A game loads it instead of the original and notices no difference: it has the same
remote calls, the same exported library and the same file formats. It plays sound effects from banks, streams
from the disc or from a ring in memory that the game fills, and the ring of samples that movies use.
The original was also built with music, for *Ratchet & Clank: Size Matters*; `make MUSIC=1` gives the driver for that
one.

It is new code. The original was described in prose and tables, and the driver was written from that
description by people and agents that have not seen the original's code. [docs/CLEANROOM.md](docs/CLEANROOM.md)
has the rules, and [docs/spec/](docs/spec/README.md) the description.

## Status

| Takes the place of | Commands | Exports | Memory when loaded | Original |
|---|---|---|---|---|
| version 3.1.7 | 107 | 134 | 136,989 bytes | 158,472 bytes |
| the same with music | 107 | 134 | 156,580 bytes | 179,976 bytes |

It was compared with the original in a simulator: what it writes to the sound chip in each tick, what it
reads from the disc and when, and what it answers.

- All 859 scenarios of the conformance tests agree. They reach 97 % of the code. With music all 971 agree.
- All 13,572 sounds of the disc's 39 banks and 3,734 streams agree. With as much free memory as with the
  original the banks are read in the same pieces, too; without that the driver has more, and reads larger ones.
- The build with music plays the 21 pieces on each of the discs of *Jak and Daxter*, in both editions, and *Jak II* like
  the original with music, once they are brought into the layout of this version.
- All 3,000 plans of some 400 random commands each agree in every tick. 288 of them end early, where the original
  has a fault that this driver has not. With music 2,998 agree, and 2 more at another speed of the processor.
- Every kind of stream was ended in every way at each tick of its start: nothing faults or stays behind.
- No bank of *Size Matters* was played, since they lie in its files in a form that the tests can not read. Its 2,877
  streams agree.

It has also run in PCSX2, on a disc image with the original replaced: the beginning of the game, 10 minutes.
Nothing hung, and no sound was missing. **It has not been run on a console yet.**

The original is not a file on the disc. It lies inside the game's program file, at byte 0x335200 of the American
disc's image, and is 178,984 bytes long. The driver is written over it, with zeros in what is left of the old
one. PCSX2 then sees another CRC of the game, so that patches named after the CRC do not load.

The European disc of *Sly 3* has the same driver, byte for byte, at byte 0x334380 of its image. All 13,572
sounds of its 39 banks and its 38,979 streams agree, too.

*Ratchet: Deadlocked* has a later build of version 3.1.7, of May 10, 2005. No difference from the one of *Sly 3*
was found: the 854 scenarios that need no disc, 1,000 plans and the 174 sounds of its disc's 45 banks agree with
this driver, too. It has run in PCSX2 with that game, for the first 7 minutes, and the build with music with
*Size Matters*, for the first 6. Nothing hung. In the runs whose sound was compared with the original, none was
missing. *Size Matters* has its driver as a file, `IOP/989SND.IRX`, at byte 0x2C7B1000 of the image and 193,800
bytes long.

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

`--version` is for the driver of another tag, with the original of that version; here it is 3.1.7. Without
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

This follows version 3.1.7, the one of *Sly 3: Honor Among Thieves*. There are drivers for twelve versions,
each at its tag:

| Tag | Game |
|---|---|
| `v3.1.7` | *Sly 3: Honor Among Thieves*; built with `MUSIC=1`, *Ratchet & Clank: Size Matters* |
| `v3.1.4-pre24` | *Jak 3* |
| `v3.1.4-pre6` | *Ratchet & Clank: Up Your Arsenal*, and the demo of it on the European disc of *Sly 2* |
| `v3.1.3a` | *Sly 2: Band of Thieves*, and the demo of it on the disc of *Up Your Arsenal* |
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
