# snd989

A sound driver for the PlayStation 2's I/O processor that takes the place of `989SND.IRX`, version 3.0.0,
which is on the disc of *Jak II*. It has the same remote calls, the same exported library and the same file
formats as the original. It plays sound banks, sequenced music, sound effects, streams from the disc or from a
ring in memory, and the ring of samples that movies use.

*Jak II* has two such modules on its disc. In PCSX2 the game loads the other one, `DRIVERS/989NOSTR.IRX`,
which has no streams; this one was not seen to be loaded.

It is new code. The original was described in prose and tables, and the driver was written from that
description by people and agents that have not seen the original's code. [docs/CLEANROOM.md](docs/CLEANROOM.md)
has the rules, and [docs/spec/](docs/spec/README.md) the description.

## Status

| Takes the place of | Commands | Exports | Memory when loaded | Original |
|---|---|---|---|---|
| version 3.0.0 | 104 | 126 | 144,352 bytes | 166,344 bytes |

It was compared with the original in a simulator: what it writes to the sound chip in each tick, what it
reads from the disc and when, and what it answers.

- All 888 scenarios of the conformance tests agree. They reach 97.4 % of the code. - All sounds, all music
  and all 18,530 streams of the disc agree, on both editions, but for two sounds that never end in the
  original and do here.
- Of 3,000 plans of some 400 random commands each, 2,970 agree, and 17 more but for small times or at
  other speeds of the processor. The other 13 play a VPK from main memory, for which the original holds
  the commands up and this driver does not. With those files on the disc they agree, too.
- Every kind of stream was ended in every way at each tick of its start: nothing faults or stays behind.

**It has not been run in a game**, neither in an emulator nor on a console.

The original is a file on the disc, `DRIVERS/989SND.IRX`, 173,128 bytes long, at byte 0x267000 of the image.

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

    python3 tests/conformance/run.py --reference 989SND.IRX --module build/989snd.irx \
        --iso GAME.iso --strict -j 8

`--version` is for the driver of another tag, with the original of that version; here it is 3.0.0. Without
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

This follows version 3.0.0, one of two modules on the disc of *Jak II*, tag `v3.0.0`. Earlier versions are at
their tags:

| Tag | Game |
|---|---|
| `v2.9.13` | *Ratchet & Clank: Going Commando* |
| `v2.9.8` | *Sly Raccoon* |
| `v2.9.5-pre3` | *Ratchet & Clank* |
| `v2.9.3` | *Sly Cooper and the Thievius Raccoonus* |
| `v2.8.2` | a prototype of *Sly Cooper*, of May 19, 2002 |
| `v2.6.8` | *Jak and Daxter: The Precursor Legacy* |

The specification and the conformance tests are about all of them.

## License

[MIT](LICENSE).
