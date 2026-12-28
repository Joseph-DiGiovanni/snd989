# Specification of the 989snd driver

What the module does, for writing one that can take its place. [How it is written](../CLEANROOM.md) sets
the rules for these pages.

Two builds are described: version 2.8.2, the one of a prototype of *Sly Cooper and the Thievius Raccoonus* of
May 19, 2002, and version 2.6.8, the one of *Jak and Daxter: The Precursor Legacy*. The pages describe 2.8.2,
and the last section says what is different in 2.6.8. A page that has no such section is still about 2.6.8
alone.

| Page | Contents |
|---|---|
| [10-module.md](10-module.md) | loading, arguments, threads, timers, memory, remote calls, exported library, errors |
| [20-voices.md](20-voices.md) | hardware voices: choice and theft, volume, pan, pitch, envelopes, reverb |
| [30-sounds.md](30-sounds.md) | sounds and their handles: play, stop, pause, volume channels, markers |
| [40-banks.md](40-banks.md) | the bank file and loading it |
| [50-midi.md](50-midi.md) | music: sequences and instruments |
| [60-blocks.md](60-blocks.md) | sound effects: the grains of a block sound |
| [70-streams.md](70-streams.md) | streams from the disc |
| [80-ring.md](80-ring.md) | the ring of sound data the main processor feeds, for movies |

Conventions: integers are little-endian; `s16` is a signed 16-bit integer, and so on; divisions of
integers drop the remainder toward zero unless it is said otherwise; a *tick* is 1/240 of a second; core 0
and core 1 are the sound chip's halves, with voices 0 to 23 and 24 to 47.
