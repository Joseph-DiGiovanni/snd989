# snd989

A sound driver for the PlayStation 2's I/O processor that takes the place of `989NOSTR.IRX`, version 3.0.1
pre-release 1. That is the second sound driver on the disc of *Jak II*, the one without streams. It has the same remote
calls, the same exported library and the same file formats as the original. It plays sound banks, sequenced music, sound
effects and the ring of samples that movies use. The commands for streams from the disc are there and do nothing, as in
the original; `make STREAMS=1` adds streams.

*Jak II* has two such modules on its disc: `DRIVERS/989NOSTR.IRX`, version 3.0.1 pre-release 1, and
`DRIVERS/989SND.IRX`, version 3.0.0. In PCSX2 the game loads `989NOSTR.IRX`; `989SND.IRX` was not seen to
be loaded.

It is new code. The original was described in prose and tables, and the driver was written from that
description by people and agents that have not seen the original's code. [docs/CLEANROOM.md](docs/CLEANROOM.md)
has the rules, and [docs/spec/](docs/spec/README.md) the description.

## Status

| Takes the place of | Commands | Exports | Memory when loaded | Original |
|---|---|---|---|---|
| version 3.0.1 pre-release 1 | 104 | 126 | 114,368 bytes | 137,320 bytes |

It was compared with the original in a simulator: what it writes to the sound chip in each tick, what it
reads from the disc and when, and what it answers.

- All 631 scenarios of the conformance tests agree. They reach 97.1 % of the code.
- All sounds and all music of the disc agree, but for two sounds that never end in the original and do
  here.
- All 3,000 plans of some 400 random commands each agree in every tick.

It has also run in PCSX2, on a disc image with the original replaced, with the editions v1.00 and v2.01:
the opening scenes, the prison, the title and a new game, 8 and a half minutes. Nothing hung, and no sound
was missing. Guards and fights were not reached. **It has not been run on a console yet.**

The original is a file on the disc, `DRIVERS/989NOSTR.IRX`, 129,448 bytes long, at byte 0x247000 of the image.

Some faults of the original are not in this driver: those that hang the console, write outside their memory or
leak something. Others are kept, because a game can depend on them. The specification says at each one which
it is.

One of them is the lock of the voices, which the game or another module can take. When the game has taken
it, its own commands go on here, and it can shut the driver down; the original waits for ever then. The
calls of other modules wait as they do there, and at a shutdown they come back without having done
anything.

## Building

    make

needs clang and lld, Python 3 and [iopfixup](https://github.com/Joseph-DiGiovanni/iop-tools). See
[docs/BUILDING.md](docs/BUILDING.md).

## Testing

The tests compare a driver with the original in a simulator of the I/O processor
([tools/iopsim](tools/iopsim/README.md)). The original is not part of this repository; it has to come from
your own disc, as does the image that some of the scenarios use.

    python3 tests/conformance/run.py --reference 989NOSTR.IRX --module build/989snd.irx \
        --iso GAME.iso --strict -j 8

`--version` is for the driver of another tag, with the original of that version; here it is 3.0.1. Without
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

This follows version 3.0.1 pre-release 1, the one of *Jak II* without streams, tag `v3.0.1-pre1`. Earlier
versions are at their tags:

| Tag | Game |
|---|---|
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
