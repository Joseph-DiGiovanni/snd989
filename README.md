# snd989

A sound driver for the PlayStation 2's I/O processor that takes the place of `989SND.IRX`, the driver in *Sly
2: Band of Thieves*. A game loads it instead of the original and notices no difference: it has the same remote
calls, the same exported library and the same file formats. It plays sound effects from banks, streams from
the disc or from a ring in memory that the game fills, and the ring of samples that movies use.

It is new code. The original was described in prose and tables, and the driver was written from that
description by people and agents that have not seen the original's code. [docs/CLEANROOM.md](docs/CLEANROOM.md)
has the rules, and [docs/spec/](docs/spec/README.md) the description.

## Status

| Takes the place of | Commands | Exports | Memory when loaded | Original |
|---|---|---|---|---|
| version 3.1.3a | 107 | 130 | 137,277 bytes | 159,368 bytes |

It was compared with the original in a simulator: what it writes to the sound chip in each tick, what it
reads from the disc and when, and what it answers.

- All 842 scenarios of the conformance tests agree. They reach 96.9 % of the code.
- All 12,995 sounds of the disc's 43 banks and 1,758 streams agree. With as much free memory as with the original
  the banks are read in the same pieces, too; without that the driver has more, and reads larger ones.
- All 1,000 plans of some 400 random commands each agree in every tick. 25 of them end early, where the original has
  a fault that this driver has not.
- Every kind of stream was ended in every way at each tick of its start: nothing faults or stays behind.

It has also run in PCSX2, on a disc image with the original replaced: the beginning of the game, 10 minutes.
Nothing hung, and no sound was missing. **It has not been run on a console yet.**

The original is not a file on the disc. It lies inside the game's program file, at byte 0x2A6580 of the American
disc's image, and is 178,136 bytes long. The driver is written over it, with zeros in what is left of the old
one. PCSX2 then sees another CRC of the game, so that patches named after the CRC do not load.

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

`--version` is for the driver of another tag, with the original of that version; here it is 3.1.3. Without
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

This follows version 3.1.3a, the one of *Sly 2: Band of Thieves*, tag `v3.1.3a`; the driver prints its number
without the letter. Earlier versions are at their tags:

| Tag | Game |
|---|---|
| `v3.0.1-pre1` | *Jak II*, the module `989NOSTR.IRX` |
| `v3.0.0` | *Jak II*, the module `989SND.IRX` |
| `v2.9.13` | *Ratchet & Clank: Going Commando* |
| `v2.9.8` | *Sly Raccoon* |
| `v2.9.5-pre3` | *Ratchet & Clank* |
| `v2.9.3` | *Sly Cooper and the Thievius Raccoonus* |
| `v2.8.2` | a prototype of *Sly Cooper*, of May 19, 2002 |
| `v2.6.8` | *Jak and Daxter: The Precursor Legacy* |

The specification and the conformance tests are about all of them.

## License

[MIT](LICENSE).
