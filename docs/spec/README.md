# Specification of the 989snd driver

What the module does, for writing one that can take its place. [How it is written](../CLEANROOM.md) sets
the rules for these pages.

Thirteen builds are described:

| Name here | Version | Game | Built |
|---|---|---|---|
| **2.6.8** | 2.6.8 | *Jak and Daxter: The Precursor Legacy* | not known |
| **2.8.2** | 2.8.2 | a prototype of *Sly Cooper*, May 19, 2002 | not known |
| **US** | 2.9.3, prerelease 8 | *Sly Cooper and the Thievius Raccoonus* | August 21, 2002 |
| **2.9.5** | 2.9.5, pre-release 3 | *Ratchet & Clank* | September 6, 2002 |
| **PAL** | 2.9.8 | *Sly Raccoon* | October 25, 2002 |
| **2.9.13** | 2.9.13, "Insomniac special version" | *Ratchet & Clank: Going Commando* | September 21, 2003 |
| **3.0.0** | 3.0.0 | *Jak II* | July 3, 2003 |
| **3.0.1** | 3.0.1, pre-release 1 | *Jak II*, a second module on its disc | August 5, 2003 |
| **3.1.3** | 3.1.3a | *Sly 2: Band of Thieves* | March 22, 2004 |
| **3.1.4** | 3.1.4, pre-release 6 | a demo on the European disc of *Sly 2* | June 22, 2004 |
| **3.1.4, pre-release 24** | 3.1.4, pre-release 24 | *Jak 3* | September 9, 2004 |
| **3.1.7** | 3.1.7 | *Sly 3: Honor Among Thieves* | January 26, 2005 |
| **3.1.7 with music** | 3.1.7 | *Ratchet & Clank: Size Matters* | January 26, 2005, 22 seconds earlier |

The text is about US. Each page has a section for every other version, in their order. "2.8.2", "2.9.5" and "PAL"
give the differences from US; what 2.9.5 has of PAL is said in its section. "2.6.8" gives those from 2.8.2, the
section behind it. The others give those from an earlier one: "2.9.13" from PAL, "3.0.0" and "3.1.3" from 2.9.13,
"3.0.1" from 3.0.0, "3.1.4" from 3.1.3, and "3.1.4, pre-release 24" and "3.1.7" from 3.1.4, which is pre-release 6.
What a section does not name is as in the version it starts from. There are exceptions: on the pages 10, 70 and 80
"3.1.3" gives the differences from PAL, and "2.9.13" says which of them it has already; and on page 70 "3.1.4,
pre-release 24" goes by "3.0.1", the other build without streams. The scenarios of the tests name the versions
2.6.8, 2.8.2, 2.9.3, 2.9.5, 2.9.8, 2.9.13, 3.0.0, 3.0.1, 3.1.3, 3.1.4, 3.1.4p24, 3.1.7 and 3.1.7m.

Music was an option of the build. 2.6.8, 2.8.2, US, PAL, 3.0.0, 3.0.1 and "3.1.7 with music" have it, the others,
2.9.5 among them, have not. What the sections "2.9.13", "3.1.3" and "3.1.4" say of music that is gone holds for
builds without it. Streams were an option too: 3.0.1 and "3.1.4, pre-release 24" have none. Reverb is missing in the
last one only.

| Page | Contents |
|---|---|
| [10-module.md](10-module.md) | loading, arguments, threads, timers, memory, remote calls, exported library, errors |
| [20-voices.md](20-voices.md) | hardware voices: choice and theft, volume, pan, pitch, envelopes, reverb |
| [30-sounds.md](30-sounds.md) | sounds and their handles: play, stop, pause, volume channels, markers |
| [40-banks.md](40-banks.md) | the bank file and loading it |
| [50-midi.md](50-midi.md) | music: sequences and instruments; only for builds with music |
| [60-blocks.md](60-blocks.md) | sound effects: the grains of a block sound |
| [70-streams.md](70-streams.md) | streams from the disc |
| [80-ring.md](80-ring.md) | the ring of sound data the main processor feeds, for movies |

In the sections "2.6.8", "2.8.2" and "2.9.5" and those from "2.9.13" on everything was run with the original, by a scenario or by hand,
unless it is marked *(read, not run)*. Where a fault would hang the console, touch memory that is not the
driver's, or lose memory or another resource for good, the page says what a replacement does instead, and no
scenario shows the fault. Every other behaviour is to be kept, odd results included.

Conventions: integers are little-endian; `s16` is a signed 16-bit integer, and so on; divisions of
integers drop the remainder toward zero unless it is said otherwise; a *tick* is 1/240 of a second; core 0
and core 1 are the sound chip's halves, with voices 0 to 23 and 24 to 47.
