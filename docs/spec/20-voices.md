# Voices: choice, volume, pan, pitch, reverb

This page is confirmed by running the original in the simulator, except where a statement is
marked *(read, not run)*. What libsd and the chip do with the writes is not part of that.

Other pages say when a voice is wanted and what for. This one says which voice is taken, what is written to
the sound chip for it, and how it ends. It also covers the simplest kind of sound, the plain tone sound,
because it is nothing but voices.

## Terms

- *Voice*: 0 to 47. Voice *v* belongs to core `v / 24` and is bit `v % 24` in that core's 24-bit masks.
- *Volume channel*: what the game calls a channel in command 0x09. 0 to 6 hold sounds, 7 is "no channel", 8 is
  the master.
- *Program*: the group of tones a sound names, with its own volume (0 to 127) and pan (degrees).
- *trunc(x)*: drop the fraction toward zero. All arithmetic is on 32-bit signed integers, and every division
  below truncates on its own, in the order written.

Chip writes are named by libsd's constants as ps2sdk has them. For a voice, the parameter number is `core |
(bit << 1) | id`; for a core's parameters, switches and addresses it is `core | id`:

| Name | id | Name | id |
|---|---|---|---|
| `VOLL` | 0x0000 | `KON` (switch) | 0x1500 |
| `VOLR` | 0x0100 | `KOFF` (switch) | 0x1600 |
| `PITCH` | 0x0200 | `VMIXL` / `VMIXR` (switch) | 0x1800 / 0x1A00 |
| `ADSR1` / `ADSR2` | 0x0300 / 0x0400 | `VMIXEL` / `VMIXER` (switch) | 0x1900 / 0x1B00 |
| `ENVX` | 0x0500 | `SSA` (address) | 0x2040 |
| `MMIX` (core) | 0x0800 | `EEA` (core address) | 0x1D00 |
| `MVOLL` / `MVOLR` (core) | 0x0980 / 0x0A80 | `EVOLL` / `EVOLR` (core) | 0x0B80 / 0x0C80 |

## Commands and exports

Command arguments are 32-bit words. "Reply" is the word the command returns; the others return nothing.

| Command | Export | Words | Does |
|---|---|---|---|
| 0x09 | 16 | channel, volume | sets a channel's volume |
| 0x0A | 17 | channel | reply: a channel's volume |
| 0x0B | 18 | mode | sets the output mode: 0 stereo with inverted rear, 1 mono, 2 plain stereo |
| 0x0C | 19 | | reply: the output mode |

*cores* is a mask: bit 0 for core 0, bit 1 for core 1. With both, core 0 is served first, completely.

## Volume

### Channel volumes and the master

Command 0x09 brings the volume into 0 to 1024. Channel 7 is refused with error 0x53 and nothing changes. For
any other channel the volume is stored, and then:

- channel 8: `MVOLL` and `MVOLR` of **core 1** (0x0981, 0x0A81) = `trunc(volume * 16383 / 1024)`. This one is
  linear. Core 0 runs through core 1, so this is the volume of everything.
- others: for channels 0 to 6, `VOLL` and `VOLR` are computed again from the remembered pair and written,
  voices in rising order, for every voice of that channel in state 1 or 4. The ring's volume is not changed.

Channels 9 to 15 keep a volume that nothing uses. There is no check of other channels, neither here nor in
command 0x0A, which returns the stored value *(read, not run)*; a replacement should ignore them and answer 0.
At start-up all are 1024 and the mode is 0. The mode is kept as an s16.

All these writes happen when the command runs, not at a tick.
