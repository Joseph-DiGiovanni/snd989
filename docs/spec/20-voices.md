# Voices: choice, volume, pan, pitch, reverb

This page is confirmed by running the originals in the simulator, except where a statement is
marked *(read, not run)*. What libsd and the chip do with the writes is not part of that.

Other pages say when a voice is wanted and what for. This one says which voice is taken, what is written to
the sound chip for it, and how it ends. It also covers the simplest kind of sound, the plain tone sound,
because it is nothing but voices.

## Terms

- *Voice*: 0 to 47. Voice *v* belongs to core `v / 24` and is bit `v % 24` in that core's 24-bit masks.
- *Volume channel*: what the game calls a channel in command 0x09. 0 to 6 hold sounds, 7 is "no channel", 8 is
  the master.
- *Tone*: the 24-byte record of the bank file ([40-banks.md](40-banks.md)) that describes one sample:
  priority, volume, center note, center fine, pan, key range, bend range down and up, ADSR1, ADSR2, flags,
  address. Flag bit 0 is *send to reverb*.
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
| 0x0D | 20 | split, send | voice ranges for all channels; core 0 into core 1's reverb |
| 0x0E | 21 | cores, type | reverb type |
| 0x0F | 22 | cores, left, right | reverb depth |
| 0x10 | 23 | cores, depth, time, sides | reverb depth reached over time |
| 0x42 | | core | reply: mask of that core's voices that are not free |
| | 69 | voice | returns the voice's state (below) |
| 0x43 | 71 (may wait) | | takes the lock; reply 1, or 0 if it is taken |
| 0x44 | 72 | channel, priority | reserves a voice; reply 0 to 47, or -1 |
| 0x45 | 73 | voice | frees a reserved voice |
| 0x46 | 74 | | releases the lock |
| 0x4E | 96 | channel, first, last | voice range of a channel |
| 0x50 | 101 | cores, type, depth, delay, feedback | reverb type and depth together |
| 0x51 | 102 | cores, type | reserves reverb memory |
| 0x53 | | table | chooses the pan table: 1 linear, anything else constant power |
| | 84 | s8 MIDI pan | returns the pan angle (below) |
| | 90, 91 | core, bit | requests key on, key off for one voice |
| | 92 | pointer | sets a pan table of the caller's |

*cores* is a mask: bit 0 for core 0, bit 1 for core 1. With both, core 0 is served first, completely.

## The voice pool

### States

| State | Meaning |
|---|---|
| 0 | free |
| 1 | playing: keyed on for a tone, or releasing after its key off |
| 2 | allocated. A tone's voice is in this state only until it is started, under the same lock; the ring's voices stay in it |
| 3 | reserved from outside with command 0x44 |
| 4 | held by a stream |

The driver keeps, for each voice in state 1, its order in a list of playing voices (new ones go to the end),
and for every voice its owner (a sound), its priority (0 to 127), its volume channel and its start tick. The
start tick is the number of ticks since start-up ([10-module.md](10-module.md)) at the time it was allocated
or started.

At start-up all are free, no key-on or key-off is pending and no voice is marked for reverb.

### Voice ranges

Each of the 8 channels 0 to 7 has a first and a last voice; both are included. At start-up all have 0 to 47.

Command 0x4E sets one channel's range. A first voice below 0 becomes 0 and a last voice above 47 becomes 47;
nothing else is checked. Voices already playing stay where they are. (A channel outside 0 to 7 writes outside
the table *(read, not run)*; a replacement should ignore it.)

Command 0x0D with a first word of 1 gives channel 1 the voices 0 to 23 and every other channel 24 to 47. With
any other first word all channels get 0 to 47. Either way ranges set earlier with 0x4E are lost.

Command 0x0D's second word reads `MMIX` of core 1 (0x0801) and writes it back with bits 0 and 1 cleared when
the word is 0 and set otherwise: the bits that feed core 0's output into core 1's reverb. This is done before
the ranges are set. The start-up value of that register is 0xF0C, so the bits are off.

### Choosing a voice

Input: a channel and a priority. A channel above 7 counts as 7.

1. The voices of the channel's range are looked at in rising order; the first free one is taken.
2. If none is free, the candidate is the voice of the range with the lowest priority; among equal priorities
   the one with the earliest start tick (unsigned comparison); among equal ticks the lowest number. State is
   not looked at: voices that are already releasing get no preference, and reserved ones (state 3) are
   candidates too.
3. The candidate is stolen if its priority is not above the one asked for and is below 126. Otherwise there is
   no voice and the result is -1.

A voice of equal priority is therefore stolen. Priorities 126 and 127 cannot be stolen by anything. Streams
and the ring ask with 127.

With a range whose first voice is above its last (0x4E allows it), step 1 finds nothing and the first voice
alone is the candidate, even when it is free.

Stealing tells the owning sound at once that it lost the voice (a sound that loses its last one ends), and
frees the voice. No key off and no silence are written: the voice is heard on until the new owner's key on
restarts it. For tones that is the next tick. For a stream or a reserved voice it can be much later, and until
then the old sample goes on, out of anyone's control. The owner of a stolen reserved voice (state 3) is not
told.

The voice taken gets state 2, the current tick as its start tick, the priority (its low byte) and the channel.

### Reserving voices from outside

Command 0x44 chooses a voice as above and puts it in state 3. Nothing is written to the chip. The driver never
checks whether the voice has ended, and gives it to no one else unless it is stolen; a priority of 126 or 127
prevents that. Command 0x45 makes a reserved voice free again, without a key off.

Command 0x45 looks neither at the voice's state nor at its number. A voice that is no longer reserved, because
it was stolen or because command 0x18 has freed it, may play for a sound by then: the original frees it all
the same, the next sound can get it, and both sounds count it as theirs. A replacement should do nothing
unless the voice is in state 3, and ignore a number that is not 0 to 47. (The original's use of such a number
was *read, not run*.) A voice that has been reserved a second time cannot be told from the first time; the
game has to forget a voice that it lost.

Only command 0x18 (stop everything, [30-sounds.md](30-sounds.md)) touches reserved voices: it silences all 48,
as described below, so it writes volume 0 and a key off for them and frees those whose priority is not 127. It
does the same to the ring's voices, which have priority 127 and so stay allocated.

Exports 90 and 91 put a voice (core 0 or 1, bit 0 to 23) into the pending key-on and key-off masks of the next
tick. Export 90 leaves the voice's reverb mark as it was. Export 91 also withdraws a pending key on.

Export 91 must not be used on a voice of a sound. Such a voice is free as soon as its envelope reads 0 after
the key off, but the sound is never told: it does not end, still counts the voice as its own, and its later
volume and pitch changes, pauses and stops hit whatever plays on the voice then. (The original also writes to
the lowest bytes of the IOP's memory at that point.) A replacement should treat the call as a stop of that
voice by its sound: the sound is told at once.

Command 0x42 answers with bits 0 to 23, one for each voice of the core that is not in state 0.

### The lock

One lock protects the pool. While it is held, no tick work is done: ticks are counted and all of them are made
up for, one after another, in the first tick after it is released. The driver takes it for the time of every
operation on this page that goes through the voices (starting tones, volume and pitch changes of a sound, a
channel volume 0 to 6, pause, stop).

Command 0x43 tries the lock and does not wait: 1 when it was free, 0 when not. Export 71 takes a word: 0 is
the same, anything else waits on a semaphore until the lock is free and returns 1. Waiting with interrupts
disabled reports error 0x4F first; a failed wait reports 0x50 with the kernel's result and takes the lock all
the same *(the latter read, not run)*.

Release (0x46, export 74) always frees the lock, whoever holds it, and wakes a waiting thread. It may be
called in an interrupt handler. Called by a thread that has disabled interrupts, it frees the lock but wakes
nobody, and nothing is reported. A thread that waits then goes on waiting until the lock is next taken and
released in the normal way, by a command that uses it or, in PAL, by the ducking of every fourth tick. A replacement
may wake them at the next tick. (Error 0x51 is meant for a result of the kernel that is neither "done" nor "already
disabled"; it was never seen.)

The lock does not count and does not know its owner. Commands 0x44 and 0x45 do not take it. After a successful
0x43, any later command that takes the lock itself (starting a sound, 0x09 for channels 0 to 6, and so on)
waits for ever, because the 0x46 that would release it comes through the same command thread. A replacement
should let commands of the main processor go on while the lock is held by 0x43: the lock then only holds back
the ticks.

**Calls of other modules** that take the lock themselves (a start, a stop, a pause, a volume) wait while it is held,
by 0x43 or by export 71, until it is released. If several wait, the thread of the highest priority goes first, and
among equals the one that has waited longest. Calls that do not take the lock go on at once meanwhile: exports 25 and
35, a ramp with ticks, one with a stale handle, the load of a bank. A replacement does the same; that commands of the
main processor go on after 0x43 changes nothing for the modules: such a command, a 0x1B for instance, goes through at
once in a replacement, in front of the modules' calls that wait, and these go on after the release. This is so up to
3.0.1; for later versions see "The lock" under 3.1.3.

*Defect:* a thread that has the lock from export 71 and then calls a function that takes it (a volume, a stop, unloading
a bank that plays) waits for ever. A replacement lets it go on. No scenario shows this.

**What else the lock holds back, up to 3.0.1.** All the work of the tick stands still, so a stream that plays reads and
transfers nothing new until the release, and its position stays. Loads of banks go on and end. The shutdown:

- With no voice to stop it goes through after 0x43, by command 0x01 and by export 5.
- *Defect:* with a sound or a stream that plays, 0x01 after 0x43 waits for ever. A replacement shuts down as if the
  lock were free. Calls of modules that wait for the lock then come back, too, without changing anything: nobody may
  be left to release it. A start gives 0 then, and so does an export 71 that waits; it does not have the lock. No
  scenario shows this.
- While another module has the lock by export 71, such a shutdown waits for the release and then ends as usual. So does
  export 5, called by a module, after 0x43. Calls that wait beside it come back as well. A replacement does the same.

## Key on, key off, end of a voice

### Starting a tone on a voice

These are written at once, by whoever starts the sound (the command thread, or the tick when music and effects
play a tone):

1. `VOLL`, then `VOLR` (see Volume)
2. `VMIXL` of the core read back and written with the voice's bit added; the same for `VMIXR`. The driver
   never removes these bits before shutdown.
3. `PITCH` (see Pitch)
4. `SSA` = the tone's sample address in sound memory
5. `ADSR1`, `ADSR2` = the tone's two words, unchanged

Then the voice's reverb mark is set or cleared from the tone's flag bit 0, the voice is added to the pending
key-on mask, and it enters state 1 with the current tick as its start tick.

### Order in a tick

In every run of the tick, unless the lock is held:

1. All playing voices are checked for their end (below). This happens once for a run, however many ticks it
   makes up for.
2. For each tick due: the tick count goes up by one, the active sounds are run (music, effects, streams,
   ramps), the pending key offs are written, the pending key ons are written, the reverb is run (below), then
   the low-frequency oscillators of effects.

So a tone started by music or an effect in a tick is keyed on in the same tick, and one started by a command
is keyed on in the next.

*Key offs*, only if at least one is pending on either core: `KOFF` of core 0, `KOFF` of core 1, each with its
mask, which may be 0.

*Key ons*, only if at least one is pending on either core: `VMIXEL` and `VMIXER` of core 0, `VMIXEL` and
`VMIXER` of core 1, each with the core's complete mask of reverb marks, then `KON` of core 0, `KON` of core 1.
A changed reverb mark reaches the chip only this way. The marks of voices that have ended stay until those
voices are started again.

The masks are cleared after they are written. Key offs of voice *v* go out before key ons of the same tick, so
a voice that was stopped and taken again within a tick gets both, in that order.

### Key off

Stopping a voice withdraws its pending key on, if any, and adds it to the pending key-off mask. The voice
stays in state 1, keeps its priority and start tick, and goes through the tone's release. Its sound counts the
voice as gone from the moment of the request, not from the end of the release: a tone sound whose last voice
is stopped has ended, and later volume and pitch changes of a tone sound or an effect do not reach the
releasing voice. Those of music do ([50-midi.md](50-midi.md)), and so do changes of the channel's volume.

A voice started and stopped before the next tick never sounds. When it is free again depends on what was
written for it earlier; see "How the end is found".

*Silencing* (used where a sound has to stop at once; see [30-sounds.md](30-sounds.md)) goes through a set of
voices in rising order, whatever their state, and for each: tells the sound, frees the voice unless its
priority is 127, writes `VOLL` = 0 and `VOLR` = 0, withdraws its pending key on and requests its key off. The
voice can be allocated again at once.

The voices that a stop of a tone sound, an effect or music keys off or silences are those the sound still
counts as its own. Voices it has stopped or lost before are not touched, also not when the sound was paused
and the pause has written 0 to them (below).

### How the end is found

The driver remembers for each of the 48 voices of the chip whether the last key it has *written* for it was a
key on or a key off: writing `KON` marks the voices of the mask as on, writing `KOFF` as off. The marks do not
go away when a voice is freed, stolen, silenced or allocated anew. At start-up a voice has neither.

For each voice in state 1 that has no key on pending, in the order the voices were started, `ENVX` is read:

- not 0: the voice sounds. Its count of silent checks starts over.
- 0 and marked as off: the voice is free, and has neither mark now. (Exception: priority 127, below.)
- 0 and marked as on: the check is counted. At the fourth in a row the voice's key off is requested as above.
  The sound is told, `KOFF` is written in the same run, and the voice is free in the next run.
- 0 and neither: nothing. This is a voice that was started and stopped before its key on went out; its key off
  goes out in this run, and the next run finds it marked as off.

An old mark can free a voice too early. Command 0x18 writes a key off for all 48 voices, and silencing one for
a voice that is free at once; those marks stay until the voice's next key on. If such a voice is taken,
started and stopped before the next tick, the next check finds the old mark and the voice is free before its
own key off is written. That key off still goes out in the same run. Sounds that start voices in that tick can
already get this one, so its key off and new key on go out together.

A sample without a loop that runs out therefore ends its sound 4 checks after the envelope became 0, about 13
to 17 ms, and the voice is free one tick later. An attack so slow that the envelope still reads 0 at 4 checks
in a row after the key on ends the voice too.

A tone with priority 127 is never freed by its end or by silencing: its sound ends, but the voice stays in
state 1 for good, silent, and cannot be stolen. Bank tones must not use 127. A replacement should free such a
voice like any other.

Streams, the ring and reserved voices are not checked this way. A stream takes one voice for each of its files
when it is started; a file of several channels takes the voices for its other channels only when its header
has been read, one after another in the order of the channels, each by the choice above. When a stream ends or
has been stopped, all its voices enter state 1 with priority 0, in the order of its channels, and their key
off is requested. From there on they are freed like any other, also early by an old mark if the stream was
never keyed on, and are stolen first. They keep their start tick, that of the allocation.

### Pause

Pausing a sound writes 0 to `VOLL`, `VOLR` and `PITCH`, in that order, of every voice that is not free and has
that sound as its owner, voices in rising order. The envelope runs on, and the check above goes on too: a
voice whose envelope reaches 0 during the pause ends.

Continuing writes `VOLL`, `VOLR` and `PITCH` again for the same set, computed from what the voice remembers:
its unscaled volume pair, the channel's present volume, its note, bend and pitch modifier.

Consequences to keep:

- Volume, pan, bend and pitch modifier set during the pause are remembered and are in effect afterwards.
- The note is remembered by the voice from its start. A note set later for a tone sound or an effect (command
  0x1E) is written to `PITCH` at once but is not remembered by the voice: after a pause, or after a note set
  during one, the voice comes back with the note it was started with, until the next change of the sound's
  note, bend or modifier.
- A change of a channel's volume writes volumes to paused voices too. Their pitch stays 0, so they hold their
  present sample at that level.
- A releasing voice still names the entry of the sound it belonged to. If a new sound has got that entry,
  pausing the new one also stops the old voice.

## Volume

### From volumes to the pair

Volumes multiply on a scale of 0 to 127 and give an amplitude A of 0 to 32766 (127 * 258):

```
tone sound   A = trunc(trunc(258 * sound * tone / 127) * program / 127)
effect       A = trunc(258 * tone * sound / 127)
music        A = trunc(trunc(trunc(258 * n * tone / 127) * program / 127) * sound / 127),
             n = trunc(velocity * MIDI channel volume / 127)
stream       A = trunc(trunc(258 * sound * channel / 127) * part / 127)
ring         A = 258 * v,   v = trunc(volume * 127 / 1024) (arithmetic shift by 10)
```

*sound* is the sound's present volume, 0 to 127, whose making from the 1024ths of a command is on the sound's
own page; for tone sounds, see below. A stream's *channel* and *part* volume are explained in
[70-streams.md](70-streams.md), the ring in [80-ring.md](80-ring.md).

If A is 0, the pair is (0, 0). In mode 1 (mono), the pair is (A, A).

Otherwise the pan angles are added, in degrees: 0 is in front, 90 right, 180 behind, 270 left.

```
tone sound   pan = sound + program + tone
effect       pan = sound + tone        (the tone's pan may be narrowed: 60-blocks.md)
music        pan = MIDI channel + sound + program + tone
stream       pan = sound + channel
ring         pan = its own
```

The sum is brought into 0 to 359 by adding or subtracting 360, and `i = (pan + 90) mod 360`. With the pan
table P (180 entries of a left and a right value, below):

```
i < 180, left through front to right:    L = trunc(A * P[i].left / 16383)
                                         R = trunc(A * P[i].right / 16383)
i >= 180, right through rear to left:    L = trunc(A * P[i - 180].right / 16383)
                                         R = trunc(A * P[i - 180].left / 16383)
```

### Signs

In the front half both values have the same sign. In the rear half, in mode 0 (and in any mode other than 1
and 2), one of the two is negated, so that a surround decoder puts the sound behind the listener. Which signs
are used depends on the pair the voice had before, to flip as little as possible. Let (L', R') be that pair; a
newly started voice has (0, 0). 0 counts as not negative.

Front half (every mode but 1):

| Before | Now |
|---|---|
| neither negative | both positive |
| both negative | both negated |
| one negative | the sign of the larger in absolute value of L' and R' (of R' if they are equal) for both |

Rear half (mode 2: both positive, whatever was before):

| Before | Negated now |
|---|---|
| neither negative | R if R < L, else L (the quieter one; L if they are equal) |
| both negative | R if R > L, else L (the louder one; L if they are equal) |
| only L' negative | L |
| only R' negative | R |

L and R are compared before the negation. Mode 1 and A = 0 set positive values and so forget the signs.

The pair is what the voice remembers. It does not contain the channel volume. It is not cleared when the voice
is freed or allocated: a stream's voice keeps the pair of the last sound that played on it until the stream is
keyed on. A command 0x09 for the stream's channel in the meantime writes volumes made of that old pair (0, 0
on a voice not used since start-up), which nobody hears because the voice is off. Tones do not show this: they
start from (0, 0) and make their pair at once.

### From the pair to the register

For each side, with *c* the volume (0 to 1024) of the voice's channel, when the channel is 0 to 6:

```
x = trunc(min(value, 32766) * c / 1024)
r = sign(x) * trunc(x * x / 32766)
register = (r & 0xFFFF) >> 1
```

A sound on channel 7 or above is not scaled and not squared: r = value.

The register value is a 15-bit two's complement number, floor(r / 2). Bit 15 stays 0, which is the chip's
fixed volume mode. The square is what makes 1024ths and 127ths sound even; note that it applies to the product
of all volumes and the pan. The ring in its block mode writes r whole, not halved, because its registers have
16 bits ([80-ring.md](80-ring.md)).

The channel is the one in the sound's record in the bank for tone sounds, music and effects, and the one in
the start command for streams.

Examples, mode 0, the voice newly started, *c* = 1024 unless given:

| Volumes | pan | table | A | pair | `VOLL`, `VOLR` |
|---|---|---|---|---|---|
| 127, 127, 127 | 0 | constant power | 32766 | 23168, 23168 | 0x1FFE, 0x1FFE |
| 127, 127, 127 | 90 | constant power | 32766 | 0, 32766 | 0, 0x3FFF |
| 127, 127, 127 | 45 | constant power | 32766 | 12538, 30270 | 0x095E, 0x369E |
| 127, 127, 127 | 180 | constant power | 32766 | -23168, 23168 | 0x6001, 0x1FFE |
| 127, 127, 127 | 225 | constant power | 32766 | 30270, -12538 | 0x369E, 0x76A1 |
| 100, 110, 127; c = 512 | 320 | constant power | 22346 | 20252, 9442 | 0x061C, 0x0154 |
| 100, 110, 127; c = 512 | 320 | linear | 22346 | 22346, 12412 | 0x0770, 0x024B |

### Pan tables

Entry *i*, 0 to 179, stands for i / 2 degrees of a quarter circle; 0 is left, 90 the middle.

*Constant power*, used from start-up:

```
left(i) = floor(16383 * cos(i / 2 degrees)),  right(i) = floor(16383 * sin(i / 2 degrees))
```

except entry 1, whose right value is 182 where the formula gives 142.

*Linear*:

```
left(i)  = 16383 for i <= 90, 182 * (180 - i) for i > 90
right(i) = 182 * i for i < 90, 16383 for i >= 90
```

Command 0x53 chooses between them. Export 92 takes the address of a table of the caller's: 180 pairs of s16,
left first, on the same scale; it is used in place, not copied. The ring always uses the linear table. A
change of table or of mode writes nothing: it is used the next time a pair is computed, that is at a new tone
or at the next volume or pan command of a sound. (For an effect only if that command changes its volume or its
angle: [30-sounds.md](30-sounds.md).)

Export 84 turns a MIDI pan *p* (0 to 127) into an angle, as music does: for p < 64, `trunc(p * 90 / 64) + 270`
(270 to 358); otherwise `trunc((p - 64) * 90 / 63)` (0 to 90).

### Channel volumes and the master

Command 0x09 brings the volume into 0 to 1024. Channel 7 is refused with error 0x53 and nothing changes. For
any other channel the volume is stored, then the game's volume hook, if one is registered
([10-module.md](10-module.md)), is called with the channel and the value brought into range, and then:

- channel 8: `MVOLL` and `MVOLR` of **core 1** (0x0981, 0x0A81) = `trunc(volume * 16383 / 1024)`. This one is
  linear. Core 0 runs through core 1, so this is the volume of everything.
- others: for channels 0 to 6, `VOLL` and `VOLR` are computed again from the remembered pair and written,
  voices in rising order, for every voice of that channel in state 1 or 4. Then the ring's volume is written
  again if it plays on this channel.

Channels 9 to 15 keep a volume that nothing uses. There is no check of other channels, neither here nor in
command 0x0A, which returns the stored value *(read, not run)*; a replacement should ignore them and answer 0.
At start-up all are 1024 and the mode is 0. The mode is kept as an s16.

All these writes happen when the command runs, not at a tick.

## Pitch

A tone's pitch is counted in 128ths of a semitone, 1536 to the octave. With the sound's note and fine, its
pitch modifier *m* (s16), its bend *b* (s16) and the tone's bend range up and down (semitones, s8):

```
bend  = trunc(b * up * 128 / 32767)     for b >= 0
        trunc(b * down * 128 / 32768)   for b < 0
total = note * 128 + fine + m + bend
n = trunc(total / 128),  f = total - n * 128      (f has the sign of total)
p = sceSdNote2Pitch(|center note|, center fine, n, f)
```

`sceSdNote2Pitch` is libsd's (ps2sdk's order of arguments; the first three are passed as 16-bit unsigned
values, so a negative center fine is passed as its two's complement, the last as s16). It returns the chip's
pitch, 4096 at the center note and doubling with each octave. The driver has no pitch table of its own.

The sign of the tone's center note says at what rate the sample was made: negative means 48000 Hz and `PITCH`
= p; 0 or positive means 44100 Hz and `PITCH = trunc(p * 44100 / 48000)` (unsigned). The driver does not limit
the result; its low 16 bits are written.

Example: center note 60, fine 0, played at note 60 with nothing else: 4096 * 44100 / 48000 = 3763.

The pitch modifier of 1524 that the game takes for one octave is 12/128 of a semitone short of it (a factor of
1.989).

Streams do not use this. Their `PITCH` is `trunc(rate * 4096 / 48000)`.

## Tone sounds

A bank's sound of type 1, 2 or 3 is a plain tone sound: all tones of one program that cover one note, started
together. It is made by command 0x11 (0x12) with a volume, a pan, a pitch modifier and a bend, and by the
record in the bank: program, note, fine, volume (s16), pan, volume channel.

Start:

1. For type 2, every sound that is playing from the same record is stopped first (key off; silenced if
   paused).
2. A volume of 0x7FFFFFFF counts as 1024. The sound's volume is `volume * record volume / 1024` as an
   arithmetic shift by 10, and at most 127. A pan of -1 or -2 is the record's pan.
3. The program's tones whose key range contains the record's note (both ends included) are taken in the file's
   order; only the first 32 tones of a program are looked at.
4. For each: a voice is chosen with the record's channel and the tone's priority. If there is none, this tone
   is left out. Otherwise it is started as above. With few voices, later tones of the same sound can steal
   those of earlier ones.
5. If at least one tone got a voice, the reply is the sound's handle, otherwise 0.

Volume and pan (command 0x1B):

- volume below 0: the sound's volume becomes -volume, on the scale of 127
- 0x7FFFFFFF: unchanged
- otherwise: `volume * record volume / 1024` (shift), as at the start
- more than 127 becomes 127
- pan -1: the record's pan; -2: unchanged; otherwise the value itself, kept as s16

The pairs of all its voices are computed again. `VOLL` and `VOLR` are written, voices in rising order, unless
the sound is paused.

Note (0x1E): the value is note * 128 + fine, split with truncation. Bend (0x1F) and pitch modifier (0x20) are
s16. Each writes `PITCH` for all voices of the sound, unless it is paused.

The sound ends when it has no voice left. There is no message.

## Reverb

Each core has one reverb unit. The driver keeps for each: the type, the depth left and right, and the reserved
memory.

### Types and memory

| Type | Bytes | | Type | Bytes |
|---|---|---|---|---|
| 0 off | none (128 in the table) | | 5 hall | 44512 |
| 1 room | 9920 | | 6 space | 63168 |
| 2 studio A | 8000 | | 7 echo | 98368 |
| 3 studio B | 18496 | | 8 delay | 98368 |
| 4 studio C | 28640 | | 9 pipe | 15360 |

The sizes are those of the chip's well-known reverb presets; the numbers and names are libsd's modes. The type
is not checked: other numbers read outside the table *(read, not run)*. A replacement should ignore them.

The memory comes from the driver's own allocator, which for reverb puts the block at the end of a 128 KB unit
of sound memory, because the chip can end a reverb area only there ([10-module.md](10-module.md)).

### Setting the type

Command 0x0E, for each core in the mask, with delay and feedback 0 (0x50 passes its own, which libsd uses for
echo and delay):

1. If the core has this type already (*none*, as at start-up and after error 0x56 or 0x55, is not type 0),
   only `sceSdSetEffectAttr` is called, as in step 7. Its depths are 0, and the driver does not write `EVOLL`
   and `EVOLR` again. The simulator's libsd takes the depths of that call as the core's, so the reverb is
   silent until the next 0x0F, 0x50 or 0x10, while the driver still counts with the old depth; the console's
   libsd was not looked at. A replacement makes the same call and leaves the rest to libsd.
2. If memory is reserved (0x51) for a type that needs less than this one: error 0x57, nothing changes.
3. If a type other than 0 is on: `sceSdSetCoreAttr(core | 2, 0)` (effect off), `EVOLL` = 0, `EVOLR` = 0, and
   its memory is freed unless it is reserved.
4. If the type is not 0 and no memory is reserved, memory is allocated. If there is none: error 0x56, and the
   core is left without a type.
5. A running depth change (0x10) of the core is stopped where it is.
6. If the type is not 0: `EEA` of the core = start of the memory + the type's bytes - 1.
7. `sceSdSetEffectAttr(core, {core, type, 0, 0, delay, feedback})`.
8. If the type is not 0: the next free of the two DMA channels to sound memory is taken, 0 first, waiting
   without a limit while both are busy, and `sceSdClearEffectWorkArea(core, channel, type)` clears the memory.

Ten ticks later (the tenth tick run after the command), without a look at whether the transfer is done, the
driver writes `EVOLL` and `EVOLR` with the depths it has by then, switches the effect on with
`sceSdSetCoreAttr(core | 2, 1)`, and gives the DMA channel back. If both cores are due, core 0 is first.

The errors are only reported; no command and no export passes on a result.

Faults:

- A second change of type on a core within those ten ticks takes the other DMA channel and forgets the first,
  which is then never given back. From then on one channel has to do for everything, and while the ring holds
  that one, loading a bank or a new reverb type waits for ever. The second channel cannot be lost this way:
  with no channel free the change waits in step 8 until the end of the ten ticks gives the first one back (and
  switches the effect on for a moment, before the memory is cleared), and goes on then. A replacement should
  give the first channel back, or keep it for the second change.
- Type 0 within the ten ticks does not cancel the rest: the effect is still switched on at the end, with type
  0 and with its memory already freed. A replacement should only give the channel back at that time and leave
  the effect off.

At start-up the type is *none*, both depths of both cores are 0 and the effect of core 0 is switched off.

### Depth

Command 0x0F stops a running change of the core, keeps left and right (16 bits each, not checked; the chip
takes them as signed, full at 0x7FFF) and writes `EVOLL` then `EVOLR` at once, unless the core is within the
ten ticks above, when they are written at the end of those. It does so whether or not a type is set.

Command 0x50 is 0x0E with delay and feedback, followed by 0x0F with the one depth for both sides, core by
core. The depth is kept even if the type failed. This depth does not itself stop a running change (step 5
does, when it is reached).

### Depth over time

Command 0x10: cores, target depth, time in ticks, sides (1 left, 3 both, anything else right). For each side:

1. A running change of this side is dropped.
2. Time 0: the side gets the target at once, as with 0x0F; the other side is written again with its own value.
3. d = target - present depth. If 0, nothing happens.
4. If |d| >= time, the step is `trunc(d / time)`; otherwise it is 1 or -1.

Then in every tick the step is added to the depth, stopping exactly at the target, and `EVOLL` and `EVOLR` are
both written (during the ten ticks the depth is only kept). Core 0 comes before core 1 and left before right;
when both sides change, both registers are written twice.

The ends of the ten ticks come before all changes of depth, whatever the core. The order in a tick is: the end
of the ten ticks of core 0, that of core 1, then the depth of core 0, then that of core 1. If a depth is
changing on the core whose ten ticks end, the writes at the end have the depth of the tick before, and the new
one follows.

The time is only rough: a change takes `ceil(|d| / |step|)` ticks. For |d| >= time that is the time or up to
nearly twice as much; for |d| < time it takes only |d| ticks, one unit each, not the time asked for (the
original computes how many ticks a unit should last and never uses it).

### Reserving memory

Command 0x51, for each core: if a type other than 0 is on, it is switched off as by type 0; if memory was
reserved, it is freed; then memory for the given type is reserved, unless the type is 0. If there is none:
error 0x55, and the core has neither a type nor a reservation. From then on any type that needs no more bytes
can be set without another allocation, and type 0 keeps the memory.

The memory of a smaller type starts at the start of the reserved block, so `EEA` is written with a value below
the block's end. The chip uses only the upper bits, so the area still ends at the end of the 128 KB unit.

### What goes into it

A core's reverb gets the voices of that core whose reverb mark is set (`VMIXEL`, `VMIXER`), and for core 1
also core 0's whole output if command 0x0D's second word was not 0. Tones have the mark from their flag bit 0;
streams have it from the stream's own flag.

## 2.6.8

The differences from 2.8.2, the section behind this one. The volumes, their constants, the choice of voices, the
ring's pan table, the kept depths of the reverb and `0x10` for both sides are as said there.

**What is set in a pause is written at once.** Later versions keep changes of a paused sound back until it goes
on. 2.6.8 does not look whether the sound is paused: `0x1B`, `0x1E`, `0x1F`, `0x20`, `0x21`, ramps, oscillators
and bends of a sequence write `VOLL` and `VOLR`, or `PITCH`, of its voices as if it played. The pause had set
them to 0, so a volume alone is not heard, but volume and pitch together bring the sound back while it counts as
paused. Continuing it then writes all three, as always. What a change of a channel's volume writes is as in
2.8.2.

**`0x0D`** sets the ranges of the voices only. Its second word does nothing: `MMIX` of core 1 is neither read
nor written, and stays as it was after the start.

**Reserving.** When `0x44` gives voice 0, its state (export 69) is 2 and not 3, which is that of a voice that is
just being started. It is as good as the other one: the voice is not given to others but by theft, and `0x45`
frees it. *Defect:* when `0x44` finds no voice, the state is written in front of the table, and the result is -1
all the same. A replacement leaves that out.

**Pan below 0.** Music and streams do not bring a negative pan sum into the range either. So what 2.8.2 says of
tone sounds, effects and the ring holds for all sounds: down to -90 it makes no difference, below that the
original reads outside its table, and a replacement brings the sum into 0 to 359.

**Pan tables.** There is no `0x53`. Export 92 is there.

## 2.8.2

The differences from US. Voices, their choice, theft, ranges, the lock and the pan tables are the same.

**Volume.** The numbers are a little smaller. The amplitude is made with 256 in place of 258, in every formula
under "From volumes to the pair", so that a full sound has A = 32512. On the way to the register

```
x = trunc(value * c / 1024)
r = sign(x) * trunc(x * x / 32512)
register = (r & 0xFFFF) >> 1
```

there is no limit to 32766, and the square is divided by 32512 (0x7F00). A full sound in front has the pair
22988, 22988 and the registers 0x1FBE; one at 90 degrees has 0, 0x3F80. The ring's block mode goes by the same
numbers.

**The ring** takes the pan table that is in use, as voices do, and not always the linear one: 0x53 and export 92
change it for the ring, too ([80-ring.md](80-ring.md)).

**Pan below 0.** A pan sum that is negative is not brought into the range by adding 360, but for music and
streams. Down to -90 this makes no difference. Below, the original reads outside its table, and any loudness can
come out. A replacement brings the sum into 0 to 359, as in US. It comes from a tone sound whose pan is below 0,
from an effect whose tone takes its pan from a register below 0 ([60-blocks.md](60-blocks.md)), and from a ring
opened with such a pan.

**Pause.** A voice goes on naming its last sound when it is freed, and also when a stream takes it (`0x2C`) or
`0x44` reserves it. So while that sound still plays, for instance an effect that waits in its grains, pausing it
(`0x13`, `0x16`) writes 0 to `VOLL`, `VOLR` and `PITCH` of such a voice, and continuing it (`0x14`, `0x17`)
writes all three from what the voice remembers. The stream falls silent, or goes on louder or at another pitch.

- After a stream has taken the voice, the volumes are the stream's own present ones. The pitch is not: it is
  that of the note, the tone, the bend and the pitch modifier the voice had in the sound.
- *Defect:* the original looks the tone up in the bank's memory once more. If the bank has been unloaded since,
  any pitch can come out, and a stream then plays at that speed. A replacement writes the pitch the voice had.
  This can happen although the old sound has ended, for a voice names the place of its sound, and a new sound
  that gets this place is then the one that it names.
- A reserved voice gets the volumes and the pitch it had in the sound.
- A free voice is not written. Neither is one that another sound has taken, which it names then, nor that of a
  stream after its key-off.

**Channel volumes.** The volume hook does not exist ([10-module.md](10-module.md)).

**Fading the reverb's depth.** Command 0x10 with sides 3 (both) goes to the wrong core: the number of the core,
0 or 1, is then taken for the mask of cores. So a mask of 1 does nothing, and a mask of 2 or 3 fades both sides
of core 0 and none of core 1. With one side, 1 or any other number but 3, it works. A replacement has to do the
same.

**Shutdown** leaves the reverb as it is; see [10-module.md](10-module.md) for the fault that follows from it.
The depths and the slides that are under way are kept, too. After the next startup a slide goes on from where it
was, a `0x10` starts from the old depth, and a type that is set is switched on with it. In US the depths are 0
then. A core that has type 0, or never had a type, stays so: `0x0E` with 0 leaves a slide going for the first
and ends it for the second. A core whose type a replacement forgets counts as one that never had a type.

## 2.9.5

As US in everything: volume channels 0 to 6, 7 for no channel, and the master 8, the ranges, reserved voices, which
are stolen like others, the lock, pan tables, reverb. Commands 0x60 (ducking) and 0x64 and the third argument of
export 90 are not there. Only plain tone sounds (types 1 to 3) are gone, as in PAL: starting one returns 0.

## PAL

- There are 16 volume channels for sounds, 0 to 15, in place of 8: 0 to 14 are scaled and squared, 15 is "no
  channel" (refused by 0x09 with error 0x53), 16 is the master. Ranges exist for 0 to 15; a channel above 15
  counts as 15 for the choice of a voice. Command 0x0D sets the ranges of all 16, with channel 1 again the
  exception.
- Reserved voices (state 3) are not stolen: they are passed over in step 2 of the choice. If the first voice
  of the range is reserved it stays the candidate until one with a lower priority or, at equal priority, an
  earlier start is found; if it is still the candidate at the end the result is -1, although other voices of
  the range could have been stolen.
- Command 0x64 (one word; export 123) sets only whether core 0 goes into core 1's reverb, as the second word
  of 0x0D does.
- Export 90 has a third argument, which sets (not 0) or clears the voice's reverb mark.
- Plain tone sounds (types 1 to 3) are gone: starting one returns 0.
- In every tick whose count is a multiple of 4, after everything else in it, the ducking below is run.

Everything else on this page, the pan tables and reverb sizes included, is the same.

### Ducking

Up to four *duckers* turn channels down while another channel has voices. Command 0x60 (export 119, which
takes the number and a pointer to the rest) sets one:

| Word | Meaning |
|---|---|
| 0 | ducker, 0 to 3; others are ignored |
| 1 | the channel that triggers it, or -1 to switch it off (export: a null pointer does the same) |
| 2 | mask of the channels it turns down, bit 0 for channel 0, up to bit 14 |
| 3 | level it turns them down to, 0x10000 for full |
| 4 | time to go down |
| 5 | time to come back |
| 6 | not used |

The times are in units of 1/65536 of half a second: each becomes `s = (time * 30) >> 16` steps of four ticks,
at least 1, and the change for each step is `trunc((0x10000 - level) / s)`, at least 1. The ducker's present
level starts at 0x10000.

Each channel 0 to 14 has a factor, 0x10000 at start-up. It enters the volume before the scaling given above:
`c = trunc(channel volume * factor / 65536)`.

In each run, a channel counts as triggered when a voice of it is in state 1 or 4, which includes releasing and
paused voices. The duckers that are on are taken from 0 to 3:

1. Triggered: the present level goes down by its step to no less than the target level. Not triggered: it goes
   up by its step to no more than 0x10000.
2. If the level was not already where it was going, the ducker's mask is added to the set of changed channels,
   which is empty at the start of the run.
3. If the set is not empty: the first time in the run, all 15 factors are put back to 0x10000; then, for every
   channel in the set, the factor becomes the smaller of itself and this ducker's present level.

At the end the volumes of all voices of the channels in the set are written again, as command 0x09 does.

Faults:

- The level of a ducker is applied to the whole set, so also to channels that only an earlier ducker of the
  same run covers.
- A ducker that has come to rest before a later one moves loses its effect, because the factors were put back
  and it is not applied again until it moves. Its channels are not in the set, so voices that sound stay low
  until their volume is written for another reason; new ones start at full volume.
- Switching a ducker off leaves its channels' factors as they are, until another ducker moves.

## 2.9.13

Differences from PAL. The scenarios are in `sc_voices.py`, `sc_voices3.py`, `sc_reverb.py` and `sc_library.py`; what
only this version does is in `sc_sounds13.py`.

- **Pan table.** Entry 1 of the table of constant power follows the formula now: 16382 and 142. This is so in all
  later versions.
- **Command 0x09 with the volume that the channel has** already, after it has been brought into 0 to 1024, does
  nothing: the hook is not called, and neither the voices nor the master are written. This is so in 2.9.13 alone;
  the versions before and after it write every time.
- **Channel 15**, "no channel", has the volume 0 for command 0x0A, not 1024. Nothing uses it: a voice of this
  channel is as loud as before, and 0x09 refuses the channel. This, too, is so in 2.9.13 alone.
- **The lock** is one semaphore now. It still belongs to nobody and does not count: a second 0x43 gives 0, any
  release frees it, and after 0x43 commands that use it wait for ever, for which PAL says what a replacement does.
  What is different:
  - Export 71 with a wait and interrupts off reports nothing. Error 0x4F does not exist any more, nor does 0x51.
  - If the wait fails, error 0x50 is reported and the result is 0, without the lock *(read, not run)*. So it is in
    the later versions.
  - *Defect:* a release in an interrupt handler lets the ticks go on, but the lock stays taken until a thread
    releases it. Until then 0x43 gives 0, a thread that waits goes on waiting, and so do commands that need the
    lock. A replacement frees it properly, as PAL does.

All else on this page is as in PAL: the choice of a voice, the volumes with the product that is squared, and
the reverb. Setting a type with both DMA channels taken looks for one in a loop, as in PAL; only
bank loads sleep between two tries ([40-banks.md](40-banks.md)).

### Ducking

Command 0x60, the steps of the levels and the way in which a factor enters the volume are as in PAL. Of the
faults named there only the last one is left, in part. In every fourth tick, if at least one ducker is on:

1. A channel counts as triggered when a voice of it in state 1 or 4 belongs to a sound or stream that is not paused. A
   cued stream that has not been let go is paused. Voices that are releasing count until they are free. Those that a
   stream has let go always count, as in PAL.
2. Each ducker that is on makes its step as in PAL.
3. If none of the duckers was triggered or had a level below 0x10000 before its step, nothing else happens. One whose
   mask is 0 does not count for this.
4. Otherwise each channel's factor is the lowest present level of the duckers that are on and have the channel in their
   mask, 0x10000 if there is none. Duckers that rest count like those that move.
5. The voices of the channels whose factor has changed are written, also those of paused sounds, and nothing else. A
   voice of volume 0 is written too: the factor decides, not the volume.

Because of 3, and because nothing happens when no ducker is on, the channels of a ducker that is switched off or set
anew stay low until a ducker that is on, the one set anew included, is triggered or comes back. A replacement has to
do the same. From 3.1.3 on they come back in the next fourth tick.

## 3.0.0

Differences from 2.9.13. The scenarios are those of `sc_voices.py`, `sc_voices3.py` and `sc_reverb.py` that name the
version, and `sc_v300.py`.

- **A voice is silent as soon as it is taken**, as "Taking a voice" says for 3.1.3. The writes of a start are those
  of 3.1.3, with one more: **`LSAX` = 0x5000** between `PITCH` and `SSA`. The tone's own data set it anew when they
  are played, so it can not be heard. A tone of noise has neither of the three. Only 3.0.0 does this.
- **Noise.** A tone with flag 8 takes its voice from the noise generator, as in 3.1.3 ("Noise" in
  [60-blocks.md](60-blocks.md)). The flags 0x10 and 0x20 of that version are not read.
- **Command 0x09** writes every time again, also with the volume that the channel has, and calls the hook. It does
  not write to the voices of a **paused** sound; the volume counts when the sound goes on. For the voices of
  **streams** see below. 0x0A gives 1024 for channel 15.
- **Which stream's pause counts.** Each voice names the sound it belongs to, and 0x09 and the ducking pass over it if
  that one is paused. The voices of a VPK, and the second voice of a mono file (flag 0x20), name their own stream; so
  they are passed over while it is cued or paused. But the voice of a mono file and the two of a pair name the
  stream's *place* (bits 16 to 23 of the handle) that used the same stream buffer before, whichever that is. So:
  - If the buffer has not been used since 0x2A, the voice is always written, also while its stream is cued or paused.
    A 0x2C that fails for want of voices has not used its buffers: they keep the name they had, or none.
  - Else it is passed over while that place counts as paused, and only then. Mostly the place is the stream's own,
    since a new stream gets the lowest that is free. If it is another one, the voice of a stream that plays is
    passed over because the other one is paused, and that of a paused stream is written.
  - A place counts as paused from the pause, or a start with flag 1, until its stream goes on. If the stream ends in the
    pause, that remains until a new stream gets the place.
  - A queued file uses its buffer like any other, for those that come later. The voice of a stream that goes on to a
    queued file keeps the name it has; only a VPK's voices get new ones.
  - A voice that its stream has let go keeps its name while it dies away, and is written or passed over by the same rule. It
    triggers a ducker in any case.
  - A voice of a playing stream that was passed over keeps its old volume when the other stream goes on. It gets the new one
    with the next thing that writes it: a 0x1B, a step of a ramp (0x22) or its own pause and going on, also while the other
    stream is still paused, or a 0x09 or a change of its channel's factor by the ducking after that one has gone on. A ducker
    that has come to rest in the meantime writes nothing.
  - *Defect:* after 0x35 a voice that still dies away names a place whose memory has been given back, as under "Voices that
    a stream has let go" for 3.1.3. What the original finds there is free, and no check expects anything. A replacement does
    what is said there: it keeps the voices as they were until the next 0x2A, and from then on counts them as not paused.

  A replacement has to do the same.
- The volumes are multiplied and the product is squared, as in 2.9.13. So the volumes at the registers are those of
  2.9.13: 0x1FFE for 127, 127 and 1024 in the middle.
- Voices that a stream has let go can be stolen first, as in 2.9.13.
- The lock is that of 2.9.13, with its defects.

### Ducking

As in 2.9.13, except:

1. A channel counts as triggered when a voice of it is in state 1 or 4, **also one of a paused sound** and of a cued
   stream.
2. **If no voice at all is in these states, nothing happens**, and the duckers do not make their step. So one that
   is down stays down as long as nothing plays, and the next sound of its channels begins quietly and comes back
   from there.
3. The voices of paused sounds are not written. They get their volume when they go on. Which voices of streams that
   holds for is the same as for 0x09. A voice that was passed over is not made up for: a ducker at rest writes nothing, here
   as in 2.9.13.

A replacement has to do the same. *Defect* (read; the runs show the reads of low memory): for a voice that belongs
to nobody any more the driver looks into low memory to see whether it is paused. A replacement counts it as not
paused.

## 3.0.1

As 3.0.0, but `LSAX` is not written. **Tone sounds** are back: "Tone sounds" above holds, with the volumes, channels
and ranges of the later versions, that is with 15 channels that are all scaled. The choice of the voices, and that a
voice is silent when it is taken, are as for block sounds here.

## 3.1.3

Differences from 2.9.13. The scenarios are in `sc_voices3.py`; those of `sc_voices.py` and `sc_reverb.py` that name
the version hold too.

### Taking a voice

- **A voice is silent as soon as it is taken**, whoever takes it: a tone, a stream, the ring or command 0x44. The
  driver writes `VOLL` = 0, `VOLR` = 0, then reads `NON` (switch 0x1400) of the core and writes it back without
  the voice's bit. So what a stolen voice played is not heard on until the new key on.
- The choice is as in PAL, reserved voices included. A tone can protect its voice from theft, and one kind of
  tone takes its voice from the noise generator: see "Tone flags" and "Noise" in [60-blocks.md](60-blocks.md).
- **A voice that a stream has let go** cannot be stolen until it is silent and free. In PAL such voices were
  stolen first. It still has priority 0, but it is treated like a voice whose tone has flag 0x20: it is passed
  over, and if it is the first of the channel's range, nothing is stolen. This begins with the tick after the
  stop; until then it has the stream's 127. When a VPK ends by itself it begins at once, before the next file of
  its queue asks for a voice ([70-streams.md](70-streams.md), "Queues"). A replacement has to do the same.
- **Priorities below 0.** The priority that falls with the volume ([60-blocks.md](60-blocks.md), "Priority rule")
  is cut to a signed byte. Only a game volume *g* below 0 makes that matter: a tone of 125 with flags 6 gets 122
  at *g* = -1024, 112 at -1100, 90 at -1267 and -1 at -10. If the result is below 0, the tone steals no voice, and
  its own voice is not stolen and not counted as the lowest. This is so in PAL as well. A replacement has to do
  the same.
- **A priority of 127 by the volume.** The same cut makes -129 into 127, and then the voice is lost as with a tone
  of priority 127 ("How the end is found"): when its sound has ended the voice stays taken, silent. A tone with
  flags 6 and priority *p* gets there at a *g* for which *p* * *g* / 950, rounded towards 0, is -129: for 126 from
  -973 to -980, for 125 from -981 to -987, for 120 from -1022 on. What counts is the priority when the sound ends.
  No stop gives the voice back, neither 0x18 nor 0x34, 0x35 or unloading the bank. Only 0x45 with its number does,
  which the game was never told, and a shutdown with a new start. *Here a replacement must not do the same*,
  because voices would be lost for good: while the tone sounds its priority is 127 and it cannot be stolen, but
  its voice is freed like any other. This is so in PAL as well. No check expects it. With *p* up to 119 it cannot
  happen down to -1024, with *p* up to 81 not down to -1500. *g* gets below 0 only at a start, or with a base
  volume below 0; 0x1B and the like turn a negative volume round.
- Starting a tone writes, after the three writes above: `VOLL`, `VOLR`, `VMIXL`, `VMIXR`, `NON` without the
  voice's bit once more, `PITCH`, `SSA`, `ADSR1`, `ADSR2`. A tone flag can take the voice out of `VMIXL` and
  `VMIXR` instead of putting it in.

### The lock

The lock belongs to the thread that has taken it.

- Taking it again in the same thread gives 1 at once. All commands come through one thread, so a second 0x43
  gives 1, not 0, and after 0x43 other commands go on as usual: nothing waits for ever any more.
- It does not count. The first release frees it, whoever sends it, and **a command that uses the lock itself
  releases it at its end**. A replacement has to do the same. So after 0x43 the ticks stand still only until the
  next of these commands; then they are all made up for:

  | Releases the lock | |
  |---|---|
  | 0x11, 0x5C, 0x2C, 0x13 to 0x18, 0x61, 0x34, 0x35 | start, stop, pause and continue |
  | 0x1B, 0x1E to 0x21 | new values of a sound |
  | 0x22 to 0x25 with ticks 0 | the same at once; with ticks they only begin a ramp and do not release |
  | 0x09 | a channel's volume |
  | 0x06 | unloading a bank |

  It must have something to change: 0x06 for a bank of which nothing plays, a start that gives 0 because the bank
  has no such index, a stale handle, 0x16 or 0x61 for channels without sounds, and 0x17 when none is paused do not
  release it. 0x09 always does, and 0x13 for a sound that is paused already does too. For a stream only these
  count: its start, 0x15, 0x18, 0x61, 0x1B, 0x21, 0x22 and 0x23 with ticks 0, and 0x34 and 0x35 while one plays.
  0x13, 0x14, 0x16, 0x17, 0x1E, 0x1F and 0x20 for a stream do not. 0x44, 0x45, the commands of the reverb and the
  ducking, loads and all that only ask do not release it.
- Another thread on the IOP gets 0 from export 71 without waiting, or sleeps until the release. Any thread may
  release.
- While a thread of another module has the lock, exactly these same commands, in the same cases, wait for it, and
  shutdown. 0x43 does not wait and gives 0, and all others go on as long as none of them waits (next point).
- **Several calls that wait.** A function that holds the tick ([10-module.md](10-module.md)) keeps it while it waits
  for the lock. So the first call keeps its place: it goes first when the lock is released, whatever its priority. Of
  those that came after it the thread of the highest priority goes next, among equals the one that came first. In this
  line stand also the calls that do not take the lock but hold the tick: export 35, a ramp with ticks, any with a
  stale handle, and from 3.1.4 pre-release 6 on the search for a bank or a sound by its name (105, 106, 114). Exports
  25 and 26, 71 without a wait, 0x41, 0x4A and the load of a bank go on at once. A replacement keeps the order of the
  calls that take the lock. It may let the others pass, for the thread that has the lock may be waiting for one of
  them.
- *Defect:* if the thread that has the lock calls a function that holds the tick while another thread waits for the
  lock in this way, the two wait for each other for ever. The game does that with 0x43 and then 0x1B while a module's
  call waits, or with 0x01. A replacement does not hang: the call of the thread that has the lock goes through, and
  the other goes on when the lock is released, or comes back without changing anything after a shutdown, with 0 for a
  start or an export 71, as up to 3.0.1. No scenario shows this.
- Export 71 with a wait and interrupts off reports error 0x7C with its second argument, and takes the lock all the
  same if it is free. If another thread has it, it never returns; a replacement returns 0.
- The defect of a release in an interrupt handler is still there: the lock stays taken for all other threads until a
  thread releases it once more, and the driver's own commands hang. A replacement frees it properly.

### Volume

**Each volume is squared by itself** before the volumes are multiplied, and the pair is not squared any more. With
q(x) = trunc(x * x / 127), where x is from 0 to 127, but for the factor made from the game's volume, which can lie
outside:

```
A = trunc(258 * q(v1) * q(v2) / 127), and for each further volume v:  A = trunc(A * q(v) / 127)
```

The volumes and their order are on the pages of [block sounds](60-blocks.md) (four) and
[streams](70-streams.md) (three). The [ring](80-ring.md) squares nothing: A = 258 * v as before. The pan angles
are summed, and the pair made from A, as in PAL, signs included. A is not limited: above 32767 the numbers of the
pair are cut to 16 bits, and the sound turns over.

**From the pair to the register**, for the volume channels 0 to 14, with *c* the channel's volume (0 to 1024) and
*d* its factor from the ducking (0 to 0x10000):

```
e = floor(d * d / 65536), but d itself if d is 0x10000
g = floor(floor(c * c / 1024) * e / 65536)
r = trunc(min(value, 32766) * g / 1024), the low 16 bits of it
register = r >> 1
```

Channel 15 leaves the value as it is. For a voice at full volume nothing but this has changed: 127, 127 and 1024
in the middle now give 0x2D40 where 2.9.13 gave 0x1FFE, because the pan's part is not squared any more.

| Tone, record, game volume | *c* | pan | `VOLL`, `VOLR` |
|---|---|---|---|
| 127, 127, 1024 | 1024 | 0 | 0x2D40, 0x2D40 |
| 127, 127, 1024 | 1024 | 180 | 0x52C0, 0x2D40 |
| 127, 127, 1024 | 512 | 0 | 0x0B50, 0x0B50 |
| 127, 127, 512 | 1024 | 0 | 0x0B0B, 0x0B0B |

**Paused sounds.** A change of a channel's volume does not write to the voices of a paused sound any more. It
counts when the sound goes on.

**Voices that a stream has let go** and that still die away belong to the stream's *place* in the driver's
table, bits 16 to 23 of its handle. While no other stream has the place, they go by how the stream was at its
end: if it was paused, or cued and not let go, 0x09 and the ducking do not write to them, and they trigger no
ducker; else they do both. When a new stream gets the place, they go by whether that one is paused. Before 3.0.0
they are always written, and trigger; in 3.0.0 they always trigger, and "Which stream's pause counts" there says when they
are written. A replacement has to do the same.

After 0x35 the original goes on looking at the table, whose memory it has given back. What comes of it depends
on who has used that memory, so it is free, and no check expects anything. A replacement looks at nothing it has
given back. It keeps the voices as they were, and from the next 0x2A on counts all of them as not paused: that
is what the original does while nobody else has used the memory.

The master and the limits of 0x09 are as in PAL. So is that 0x09 with the volume the channel has writes again, and
that 0x0A gives 1024 for channel 15.

### Ducking

Command 0x60 and the arithmetic of the levels are as in PAL. All three faults named there are gone. In every
fourth tick:

1. A channel counts as triggered when a voice of it in state 1 or 4 belongs to a sound or stream that is not
   paused. Voices that are releasing count until they are free, also when their sound has been stopped; for those
   of a stream see "Voices that a stream has let go".
2. The present level of each ducker that is on moves towards its target if it is triggered, and back to 0x10000
   if not, by its step.
3. Each channel's factor is the lowest present level of the duckers whose mask has it, 0x10000 if there is none.
   Duckers that rest count like those that move.
4. The voices of the channels whose factor has changed are written again, all at the end.

So switching a ducker off gives its channels back at once, in the next fourth tick.

### Reverb

Types, sizes, memory, depth, its changes over time and the ten ticks are as in PAL, with their faults. While both
DMA channels are busy, step 8 of setting the type sleeps for 33,333 µs and looks again; bank loads, streams and the
other service go on in that time.

A fresh driver has type -1 for both cores, so 0x0E with -1 is then a type the core has already:
`sceSdSetEffectAttr` is called with it, and nothing else happens. PAL does this too.

## 3.1.4

Differences from 3.1.3:

**The lock** is as in 3.1.3, but the first stop of a block sound that has a voice does not use it: 0x15, 0x61,
0x18 and unloading such a bank do not release the lock then, and do not wait while a thread of another module
has it. A second stop does both, and so does the stop of a sound that has no voice.

**A voice taken away by 0x45.** If command 0x45 or export 73 frees a voice that a block sound plays with,
which it must not be used for, the sound no longer hears of the end of that voice. A stopped sound then stays
until it is stopped once more, in 3.1.7 as well. *Fault:* 0x18 waits for it without end, in 3.1.7 only if it
is stopping already. A replacement does not free such a voice (see "Reserving voices from outside"), so none
of this happens.

**Loudness.** A above 32766 becomes 32766 before the pan, for block sounds and streams.

**End of a voice.** A sound keeps its voices during their release: see [60-blocks.md](60-blocks.md).

**Pan tables.** Command 0x53 with a number other than 0 and 1 reports error 0x83, and constant power is used.
Export 130 returns the address of the table in use, 180 pairs as for export 92.

**Volumes for others.** Two exports give another module the arithmetic of this page:

- 131: (v1, angle 1, v2, angle 2, v3, angle 3, s16 *pair, flags). Volumes are 0 to 127. A = trunc(258 * q(v1) *
  q(v3) / 127), then trunc(A * q(v2) / 127), at most 32766. The pair, left first, is made from it with the sum of
  the angles, the mode and the table in use, and replaces the one at *pair*, whose signs count as those the voice
  had. The flags have no effect.
- 132: (value, channel): *r* of the formula above, sign-extended; from channel 15 on the value itself.

## 3.1.4, pre-release 24

As in 3.1.4, with these differences:

- **There is no reverb** ([10-module.md](10-module.md)). The driver writes the reverb depths only at the start, with
  0, and never sets a type. The reverb flag of a tone still switches its voice into the wet mix.
- **`0x0D`** changes the ranges of the voices as before, but MMIX of core 1 is not written.
- **`0x09`** has no ring to reach.
- **The lock.** `0x18` and `0x06` of a bank whose sounds play use it again, as in 3.1.3 and 3.1.7. `0x15` and
  `0x61` for a sound that has a voice do not, as in 3.1.4. Everything else about the lock is as in 3.1.4: one
  release is enough, however often it was taken.

## 3.1.7

Differences from 3.1.4:

**The lock counts.** A thread that has taken it several times has to release it as often. So a command between
0x43 and 0x46 does not end the hold any more: the ticks stand still until 0x46. The game must send one 0x46 for
each 0x43 that gave 1. A release by a thread that does not have the lock, in an interrupt handler as a rule, or
when it is free, reports error 0x84 and does nothing.

While a thread of another module has the lock, the commands of the table under 3.1.3 wait for it, in the same cases,
except 0x15 and 0x61 for block sounds: these go on, as in 3.1.4. 0x18 and 0x06 wait again.

### Reverb

**The commands 0x0E and 0x50 do not wait**, and the memory is cleared by the tick:

1. Setting the type does steps 1 to 7 as before, and in place of step 8 only notes that the memory has to be
   cleared. A type that the core has already is passed to `sceSdSetEffectAttr` and clears nothing, as before.
2. In each tick, where the end of the ten ticks was, first for core 0 and then for core 1:
   - If the memory has to be cleared, a DMA channel is asked for as before. If there is none, it is tried again
     in the next tick. Otherwise `sceSdCleanEffectWorkArea(core, channel, type)` begins the clearing, with the
     type that the core has now.
   - If the clearing goes on, `sceSdVoiceTransStatus(channel, 0)` is asked. When it is 1, `EVOLL` and `EVOLR` are
     written with the depths of the core, the effect is switched on, and the DMA channel is given back.

From the command until the effect is switched on the depth is only kept, not written, as it was in the ten ticks.
How long that is depends on the transfer; it is two ticks at least.

*Faults:*

- A change of type while the memory is being cleared forgets the DMA channel, as before. A replacement finishes or
  drops the first clearing and gives its channel back. A change in the same tick as the first one is no danger:
  only the last type is cleared.
- Type 0 while it has to be cleared or is being cleared does not stop it: the effect is switched on afterwards
  with type 0, and the sound chip works on memory that has been freed. A replacement leaves the effect off.
- A shutdown in that time: [10-module.md](10-module.md).

These three were run, but no scenario shows them.
