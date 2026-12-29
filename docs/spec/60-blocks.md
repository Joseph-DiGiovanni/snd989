# Block sounds

The page is confirmed by running both original modules in the simulator, on grains written for the purpose,
and by parsing the banks of both discs. What was only read is marked.

A *block sound* is a sound of an `SBlk` bank. It is a small program: a list of up to 127 *grains* that play
samples, wait, draw random numbers, jump, start other sounds and set up oscillators. This page says how the
program runs. The file format is in [40-banks.md](40-banks.md), hardware voices in
[20-voices.md](20-voices.md), handles and the calls that all kinds of sound share in
[30-sounds.md](30-sounds.md), the tick itself in [10-module.md](10-module.md).

Conventions here: "divide" drops the remainder toward zero; "shift right" is arithmetic (rounds down) unless
called logical; products are 32-bit; `rand()` is the generator below and gives 0 to 65535.

## 1. What the bank gives

The sound record, 12 bytes:

| Offset | Type | Meaning |
|---|---|---|
| +0 | s8 | volume, 0 to 127 |
| +1 | s8 | volume channel (also the group for pausing, and what decides the voices it may use) |
| +2 | s16 | pan, degrees |
| +4 | s8 | count of grains; 0 = no sound here |
| +5 | u8 | not read |
| +6 | u16 | flags |
| +8 | u32 | place of the first grain (a pointer after loading) |

| Flag | Meaning |
|---|---|
| 1 | "loops". Only reported by command `0x1A`; it changes nothing in playback |
| 2 | one at a time: a start first stops every sound made from this same record |
| 4 | the pan of each tone narrows with the volume (section 6) |
| others | not read |

A grain is 40 bytes: s32 type at +0, delay at +4 (only the low 16 bits are used, as s16), and 32 bytes of
arguments from +8. **All argument offsets below count from the start of the grain.** The grains of a sound
follow each other in the file; "index" is the position in the sound, from 0.

The driver keeps some state inside the bank's memory (grain types `0x19` and `0x27`). It is shared by all
sounds of that record and lives as long as the bank.

## 2. State of a playing block sound

| Name here | Type | At the start | Meaning |
|---|---|---|---|
| base volume | s16 | record's volume, or the one a parent gives | |
| game volume | s16 | argument | 1024 = 1.0 |
| game pan | s16 | argument | degrees |
| game bend | s16 | argument | -32768 to 32767, scaled by each tone's bend range |
| game pitch offset | s16 | argument | 1/128 semitones |
| LFO volume, LFO pan, LFO bend, LFO pitch offset | s16 | 0 | written by the oscillators, added to the four above |
| volume, pan | s16 | section 3 | the last computed result; 0 to 127 and 0 to 359 from the first tone or change on, as given before |
| note, fine | s8 | 60, 0 | |
| four registers | s8 | 0 | numbered 0 to 3; each sound has its own. There are no global registers |
| position | s16 | 0 | index of the next grain, or *none* |
| countdown | s16 | delay of grain 0 | ticks |
| choice | | off | grains left in the running choice, and how many to skip after it |
| four oscillators | | off | section 8 |
| voices | | none | the hardware voices it owns |
| chain | | alone | the sound before it and the sound after it (section 7) |

Effective bend = game bend + LFO bend, clamped to s16. Effective pitch offset = game pitch offset + LFO pitch
offset, wrapped to s16. Both are recomputed only when the game, a grain or an oscillator *changes* one of the
parts, not when a tone starts.

## 3. Starting

Arguments: bank, index, volume, pan, pitch offset (s16), bend (s16); this is the order of the command words of
`0x11` and `0x12` too. A sound started by another sound also gets a base volume and a base pan.

1. The result is 0, and nothing happens, when the index is negative or not below the bank's count of sounds,
   or the record has no grains. Nothing is printed.
2. Base volume and base pan are the record's, unless a parent gives them (the value -1 means "the record's").
3. Volume `0x7FFFFFFF` means 1024. Volume = (game volume x base volume) shifted right by 10, at most 127.
   Negative volumes have **no** special meaning here (they do in section 6).
4. Pan -1 and -2 both mean the base pan. The game pan is then that number. The sound's pan is the game pan as
   it is: until the first tone, or a command or oscillator that sets volume or pan, neither is brought into
   range, so 747 stays 747 and the volume can be below 0. Only a ramp ([30-sounds.md](30-sounds.md)) set in
   that time can tell, because it starts from these numbers.
5. With flag 2, all sounds of the same record are stopped first, as by the stop command (with their release
   part, section 5, and with the sounds after them in the chain).
6. One of the 64 block sounds is taken. When none is free the result is 0, without a message. No block sound
   is ever stolen, and there is no other limit on instances.
7. Grains run at once, in the caller's context, as long as the countdown is 0: a sound whose first grains have
   no delay has set up its voices when the start returns. Their key-on is sent at the next tick.
8. If the program already ended (section 4), or the countdown is 0 with no voice and no sound after it in the
   chain, the sound is stopped (release part included) and the result is 0, also if the release part has a
   voice (section 5, "Voices without a sound"). A one-shot sound whose voice was refused therefore gives 0.
9. Otherwise the sound joins the end of the list of active sounds and the result is its handle.

The sound is not in the active list while its first grains run, so a tick that comes in between does not touch
it (its oscillators are ticked, though). A child started by those grains joins the list before its parent.

## 4. Running

### Each tick

Sounds are served in the order they became active. A sound that is paused is left out. For the others with a
position, the countdown goes down by 1; then grains run for as long as the countdown is 0 or less and there is
a position. So a grain with delay *d* > 0 runs in the *d*-th tick after the grain before it, and a delay of 0
or less means the same tick. (At the start only exactly 0 runs at once: a negative delay on the first grains
waits for the first tick.)

A sound that becomes active *during* the pass, a child, is reached later in the same pass: it loses its first
tick right away, and a child whose next grain has delay 1 runs it in the tick it was started in.

There is one exception: **a grain `0x05` that stops its own sound**. This happens when the child has flag 2
and an older sound of the same record stands before the starting sound in its chain: the start stops the
older one and all after it, the starting sound included (section 3, 5). The pass then goes on with the
sounds that became active after the starting sound. If there are such sounds, the child, now the last, is
reached as usual. If there are none, the pass is over, and the child has its first turn in the *next* tick,
so all its later grains come one tick later than those of other children. The stopped sound should run no
more grains. The child is in no chain with the sounds that are left: a stop, pause or volume for the first
one does not reach it (section 13).

After all sounds: key-offs are sent, then key-ons, then the reverb work (section 11), then, on every tick for
which the driver's tick counter (the value command `0x41` returns, already counted up for this tick) is even,
the oscillators. A voice started by a grain is keyed on in the same tick, and an oscillator set up by a grain
in an even tick steps once more in that tick.

### One grain

1. The grain does its work (table below). It either fails, or gives a number of extra ticks (0 for nearly
   all).
2. If it fails, the sound ends now (section 5, "End"). Position and countdown stay as they are.
3. If a choice is running, its count of grains goes down by 1, whatever grain it was. When it reaches 0 the
   choice is over and the position moves on by the choice's skip.
4. The position moves on by 1.
5. If the position is now past the last grain: with no voice and no later sound in the chain, the sound ends;
   otherwise the position becomes *none* and the sound only waits (section 5, "Fading away").
6. Otherwise the countdown becomes the delay of the grain at the new position plus the extra ticks, as s16.

Jumps set the position so that step 4 lands on the grain named below, and step 6 then applies that grain's own
delay. A jump out of a running choice does not end the choice: its count goes on with the grains at the
target.

An endless loop with no delay in it hangs the original (section 13).

### Grain types

`s16 @8` is a signed 16-bit argument at offset 8 of the grain. "Fails" always prints the error (or calls the
error handler) named, see [10-module.md](10-module.md), and then ends the sound. "Disc" is the number of
grains of that type in the banks of *Sly Cooper*; the US and PAL discs have the same ones.

| Type | Disc | Arguments | What it does |
|---|---:|---|---|
| `0x00` | 0 | | nothing |
| `0x01` | 1429 | tone, 24 bytes @8 | plays a sample, section 6 |
| `0x02`, `0x03` | 0 | not read | nothing. They are not streams or music here: no grain starts either |
| `0x04` | 74 | oscillator, @8 to @23 | sets up or stops an oscillator, section 8 |
| `0x05` | 15 | s32 volume @8, s32 pan @12, s32 index @20 | starts a child sound of the same bank, section 7 |
| `0x06` | 0 | s32 index @20 | stops every sound **after this one in the chain** that was made from that record of the same bank, section 7 |
| `0x07`-`0x13` | 0 | | fails: error 0x5F, all arguments 0 |
| `0x14` | 28 | not read | nothing; used for its delay |
| `0x15` | 19 | not read | start of a loop; does nothing itself |
| `0x16` | 19 | not read | goes to the nearest `0x15` before it; its delay counts each time round. None: fails, error 0x08. Loops do not nest properly: an outer `0x16` finds the inner `0x15` if that is nearer |
| `0x17` | 0 | not read | leaves the loop: goes to the grain after the next `0x16`. None: fails, error 0x09 |
| `0x18` | 1 | | ends the sound. Fails without a message |
| `0x19` | 218 | s16 choices @8, s16 size @10, s16 last @12 | random choice, below |
| `0x1A` | 122 | s16 most @8 | gives `rand() mod (most + 1)` extra ticks, so 0 to `most` before the next grain |
| `0x1B` | 308 | s16 percent @8 | random bend, below |
| `0x1C` | 0 | s16 amount @8 | sets the bend, below |
| `0x1D` | 2 | s16 amount @8 | adds to the bend, below |
| `0x1E` | 0 | s16 register @8, s8 value @10 | register = value |
| `0x1F` | 23 | s16 register @8, s16 low @10, s16 high @12 | register = `low + rand() mod (high - low + 1)`, kept as s8; *high* may be below *low*, below |
| `0x20` | 0 | s16 register @8 | register + 1, at most 127 |
| `0x21` | 0 | s16 register @8 | register - 1, at least -128 |
| `0x22` | 0 | s16 register @8, s16 test @10, s16 value @12 | skips the next grain when the test is false. Tests: 0 register < value, 1 register = value, 2 register > value; any other number never skips. Comparison is signed |
| `0x23` | 0 | s16 mark @8 | a marker; does nothing itself |
| `0x24` | 0 | s16 mark @8 | goes to the first marker of the sound (from grain 0) with that number. None: fails, error 0x0B |
| `0x25` | 0 | s16 low @8, s16 high @10 | the same with the number `low + rand() mod (high - low + 1)`. None: fails, error 0x0C, first argument the number |
| `0x26` | 3 | not read | waits until the sound has no voice: while it has one, this grain stays the next one, with 1 extra tick (so it tests again every delay + 1 ticks, or every tick with delay 0). Later sounds in the chain do not count |
| `0x27` | 0 | s16 choices @8, s16 size @10, s16 next @12 | choice in turn, below |
| `0x28` | 0 | s16 amount @8, s16 register @10 | register + amount, clamped to -128 to 127. The register is the *second* argument |
| `0x29` | 0 | not read | keys off all voices of the sound and lets go of them, below |
| `0x2A` | 0 | not read | the same, but silences them at once |
| `0x2B` | 0 | not read | start of the release part. Reached in the normal run, it goes to the end of the grains, as if it were the last one |

Types from `0x2C` on and negative types are not checked, nor are register numbers: section 13. The banks use
registers 0 and 1 only.

**Choices.** After a `0x19` or `0x27` grain at index *i* come `choices` runs of `size` grains each. Run *c*
is played: the position goes to *i* + 1 + *c* x `size`, and after `size` more grains it goes to the grain
after all the runs, *i* + 1 + `choices` x `size`.

- `0x19`: *c* = `rand() mod choices`. If that equals `last`, *c* is one more, and 0 when that equals
  `choices`. Then `last` = *c*, in the bank. So the same run never comes twice in a row (except with one
  choice), also over different sounds of that record, and the run after the last one is twice as likely as the
  others. All files have `last` = 0, so the very first pick is never run 0 if there are more.
- `0x27`: *c* = `next`; then `next` + 1, and 0 when that equals `choices`.
- A choice inside a running choice fails: `0x19` with error 0x0A (arguments: the word at +12 of the bank header,
  the index of the sound, the index of the grain + 1, 0), `0x27` with error 0x0D (arguments 0).

**Random numbers with *high* below *low*.** The count `high - low + 1` in `0x1F` and `0x25` is then below 0. Its
sign has no effect: the remainder is that of a division by the count without it, never below 0, and is added to
*low*. So 12 to 10 always gives 12, 12 to 9 gives 12 or 13, 3 to -3 gives 3 to 7, and 100 to 0 gives 100 to 198, of
which the register keeps the low 8 bits as s8. A bank of *Ratchet & Clank* has such a grain. `0x1A` with *most*
below -1 is the same: -5 gives 0 to 3 ticks. This holds in all versions, for `0x1A` up to 2.9.13: from 3.0.0 on its
number has no sign. For a count of 0 see section 13.

**Bend.** These set the *game bend*, as command `0x1F` does, so they replace what the game set and the game
replaces what they set. When the sound is first in its chain, all later sounds of the chain get the same
value. Voices already playing change at once.

- `0x1B`: r = `rand() mod 32767`; v = r x 65535 / 32767 - 32768 (from -32768 to 32764); bend = v x percent /
  100, kept as s16. Each division drops its remainder. The bank has percentages up to 125, which can wrap.
- `0x1C`: amount >= 0: amount x 32767 / 127. Amount < 0: -(-amount x 32768 / 127). Kept as s16.
- `0x1D`: **effective** bend, so with the oscillator's part, + amount x 32767 / 127, clamped to s16.

**Key-off by grain.** After `0x29` or `0x2A` the voices no longer belong to the sound: volume, pan and pitch
changes do not reach them, and the sound can end before they do. Voices of other sounds in the chain are not
touched.

## 5. Ending

There are two ways out, and only the first one plays the release part.

### End

The sound is stopped as by the stop command, but without the sounds after it, when a grain fails (`0x18`
included), when the grains run out with no voice and no later sound in the chain, or when the start finds
nothing left (section 3, 8).

### Stopping, and the release part

Stopping one block sound:

1. The sound is marked *stopping*.
2. If it has a `0x2B` grain (the first one counts) that is not its last grain: all its voices are keyed off
   and let go; the position goes to the grain after the `0x2B`; and grains run, **ignoring all delays**, until
   they run out or one fails. If the sound has a voice after that, it is not freed: it stays active, with the
   same handle, and fades away as below. Its oscillators go on.
3. In every other case the oscillators are unlinked, the voices are keyed off (silenced at once if the sound
   is paused, or the caller asked for silence, as "stop all" does), and the sound is freed.
4. The sound leaves its chain: the one before it and the one after it are joined. The stop commands then stop
   the one after it in the same way, and so on to the end of the chain; "End" above does not.

Notes:

- A stop command on a sound that is already playing its release part does step 2 again: it keys off the
  release voices and starts new ones. "Stop all" silences all voices afterwards, which ends such sounds.
- `0x26` hangs the original when it runs in the release part while a voice sounds, because its delay is
  ignored (section 13).
- A failing grain leaves the position on itself. If a release part ends by failing while it has voices, the
  sound is active with a position, the grain fails again when its countdown runs out, and the release part
  starts over, for as long as it starts voices. "Stop all" then never returns (section 13).
- A choice that was running when the stop came is not cancelled.
- No bank on either disc has a `0x2B` grain, so in *Sly Cooper* a stop is always step 3.

### The order of stops

One sound is stopped by steps 1 to 4 above, completely, before the next: its release part runs, then its
voices are let go or, for silence, get volume left 0 and volume right 0, in rising order of the voices. "The
chain from X" means X, then the sounds after it, in the order of the chain. Children that a release part
starts go to the end of that chain, so they are stopped in the same go.

**"Stop all" (`0x18`)**, with silence:

1. It goes through the active sounds in the order they became active (children from the first grains of a
   start come before their parent). A sound that has another before it in its chain is passed over; from any
   other, the chain is stopped.
2. After that, all 48 voices are silenced, 0 to 47, also those that are free: `VOLL` and `VOLR` are written
   for each. Release voices end with this, and so do the sounds that only waited for them.
3. If a sound is still active, it waits ([30-sounds.md](30-sounds.md)).

**Unloading a bank, and export 30** (with silence, or with release if its second argument is 0), go through
the sounds of the bank by index, from 0. For each, all active sounds are looked at, in the order they became
active, and from each one made from that record the chain is stopped, wherever in its chain it is. There is no
step 2: sounds with a release voice go on. **A start with flag 2** does the same, with release, for its one
record.

**Stopped twice.** A sound whose release part has a voice stays active, and is then first in its chain. If the
walk comes to it later, it is stopped again: the release voice is let go, not silenced, and the release part
runs a second time, with new random numbers. In "stop all" this happens to a child that became active after
the first sound of its chain (one started in a later tick), not to one that became active before it. In the
others it happens to one with a higher index, or with the same index and later in the list. A sound is never
stopped twice when it has no release part, because it is gone by then.

### When its place is free again

The place among the 64 is what a handle's bits 16 to 23 name; a start takes the free one with the lowest
number.

- A stopped sound without a release voice: after its own release part has run and its voices were let go or
  silenced, and before the sounds after it in the chain are stopped. A child started by its own release part
  can not have the place; one started by the release part of a later sound of the chain can.
- A stopped sound with a release voice, and one that fades away: at the loss of its last voice. For an
  envelope that ran out this is found at the start of a tick, before any grain runs; for a stolen voice it
  is the moment of the theft, before the new tone is started.
- A sound that ends in its own start (result 0): when the start returns, always, even if its release part has
  a voice. That is a fault, "voices without a sound" below.
- During a start the place is taken, so its children get others.

### Voices without a sound

A sound can end in its first grains, with result 0, and its release part can start voices all the same: a
grain fails there, or the grains run out (or into the `0x2B`) with no voice and no later sound in the chain.
The original then forgets the sound and leaves the voices. They go on to the end of their sample, a looping
one without end. Then:

- Only "stop all" or a theft ends them. Unloading the bank does not: they play on from memory that is free.
  Pausing by volume channel (`0x16`) passes them by. A new volume of their channel (`0x09`) is heard.
- The next start gets the place. Volume, pan, pitch and stop of that sound leave the old voices alone, but
  pausing and continuing it reaches them too.
- The end of the last old voice counts as one of the newer sound's in rule 2 below. An ordinary newer sound is
  not harmed, since it still has a position or a voice; one that waits for ever is freed by it.

**A replacement need not copy this, and should not:** the start gives 0, and the sound stays active, stopping,
until its release voices have ended, so that an unload, a pause by channel and "stop all" find it. Its place
is taken as long, so later handles can have other place numbers than in the original, and "stop all" and a
pause or an unload can then write to voices that the original leaves out. A comparison has to avoid the case:
a sound with a release part whose first grain has a delay of 1 or more never ends in its start.

### Fading away

A sound whose position is *none* does nothing more by itself. Whenever a voice leaves a block sound - its
envelope ran out, another sound took it, or it was keyed off through its owner - the voice is taken off the
sound's books. If that was the last one, and the position is *none*, and the sound either has one before it in
the chain or none after it:

1. its oscillators are unlinked, it is freed, and it leaves its chain;
2. if the sound before it is the first of the chain, and now has nothing after it, no voice, no position, and
   is not marked stopping, that one is freed too.

The release part is **not** played on this way.

In rule 2 the US original looks for voices of the first sound on core 0 only. If all voices the first sound
still has are on core 1 (voices 24 to 47), it is freed under them: its handle is stale, its voices go on with
nobody to stop them (a looping one until "stop all" or a theft), and when they end later they can touch a
newer sound that took the same place. This was run. **A replacement must not copy it**: rule 2 as written,
with voices of both cores, is what PAL does.

**A chain that is cut.** A sound that is stopped alone or with those after it, by grain `0x06`, by failing, by
a fade to -4, by flag 2, or by export 30, leaves its chain in step 4, but if a release voice keeps it active,
the original does not make it forget the sound that was before it. At its end that sound is told that it has
nothing after it, whatever has come after it by then. What did come after is cut off: it plays on, but no
command to the first sound reaches it, volume and stop included, and the first sound may be freed by rule 2
although others still follow. If the sound before has gone meanwhile, this hits a newer sound in its place.
"Stop all" passes over the sounds that were cut off, because they still count as having one before them, and
waits for them (section 13). **A replacement must not cut the chain**: at the end of such a sound it leaves
what now follows the earlier one as it is, and then applies rule 2 to the earlier one, if it is still the same
sound. That is all a game can see otherwise.

Faults that follow from the rules, which a game can meet:

- A first sound that only waits for its children is freed only when a child goes *by losing its last voice*.
  If the last child ends by running out of grains without a voice (a trailing delay after its last sample), by
  `0x18`, or by a stop while it still has a position or has no voice, nobody looks at the first sound again.
  It stays active, silent, until the game stops it, and its handle stays valid.
- A child whose position is *none* and that is stopped while it has a voice, by a grain, by flag 2, by export
  30 or by a fade, does count as losing it: the voice is keyed off or silenced through its owner. So rule 2
  applies, and a first sound that only waited for it is freed with it, in the same call.
- A sound in the middle of a chain with no voices left and grains run out while there was a sound after it is
  stuck in the same way, and holds the sounds before it.

## 6. Tones, volume and pan

Grain `0x01` holds a tone, the same 24 bytes as in the programs of `SBv2` banks:

| Offset | Type | Meaning |
|---|---|---|
| +8 | s8 | priority |
| +9 | s8 | volume 0 to 127; -1 to -4: register 0 to 3; -5 and below: random |
| +10, +11 | s8 | center note (negative: a sample made for 48000 Hz) and fine tuning, [20-voices.md](20-voices.md) |
| +12 | s16 | pan 0 to 359; -1 to -4: register 0 to 3; -5 and below: random |
| +14, +15 | s8 | key range; not looked at for block sounds |
| +16, +17 | s8 | bend range down and up, semitones |
| +18, +20 | u16 | envelope registers |
| +22 | u16 | flags: 1 reverb; bits 1 and 2 priority rule |
| +24 | u32 | sample address |

What happens, in order:

1. The sound's volume and pan are computed (below).
2. The priority is worked out, and a voice is asked for in the sound's volume channel with it. **With no
   voice, the grain does nothing more**, draws no random number and does not fail.
3. Volume: a register's value as it is (a negative one gives a negative, phase-reversed volume); random is
   `rand() & 127`.
4. Pan: register x 360 / 127; random is `rand() mod 360`. Volume draws before pan.
5. The voice gets the sound's note, fine, effective bend and pitch offset, and is started
   ([20-voices.md](20-voices.md)): a left/right pair from note volume 127, the sound's volume and pan, and the
   tone's volume and (narrowed) pan.

The disc's banks use volume -1, -2 and -5, pan -5, and only flag 1; every center note is negative.

**The sound's volume and pan.** Volume = ((game volume x base volume) shifted right by 10) + LFO volume,
clamped to 0 to 127. Pan = game pan + LFO pan, brought into 0 to 359 by adding or subtracting 360. The volume
of the channel is applied later, per voice.

**Priority rule.** With bits 1 and 2 of the tone's flags both 0, the priority is the tone's. Otherwise a part
of it depends on the game volume *g*: part = priority / 5 for value 1 (flag 2), priority / 2 for value 2 (flag
4), the whole priority for value 3. For *g* > 950 or part = 0 the priority is the tone's; else it is
priority - (part - part x *g* / 950).

**Narrow pan (record flag 4).** With the game volume *g* and the tone's own pan *p* (after registers and
random): *g* >= 854 leaves *p*; *g* <= 170 gives 0; between, *p* <= 180 gives *p* x (*g* - 170) / 684, and a
larger *p* gives 360 - (360 - *p*) x (*g* - 170) / 684.

### Setting volume and pan (commands `0x1B`, `0x20`; fades)

- Volume `0x7FFFFFFF` keeps the game volume. A negative volume -*v* means *v* of 127: game volume = *v* x 1024
  / 127. Other values are the game volume itself.
- Pan -2 keeps the game pan; -1 sets it to the **record's** pan, even for a child that was given another one.
- The sound's volume and pan are computed again. If both are what they were, nothing else happens, and the
  children hear nothing of it.
- Otherwise, if the sound is first in its chain, every later sound of the chain is set in the same way, with
  volume = game volume x base volume / 127 of this first sound, and the same pan argument (so -1 and -2 keep
  their meaning for each). For a chain of three generations this drops the middle one's base volume, which its
  start had counted (section 7).
- Then each voice of the sound, from voice 0 up, gets a new left/right pair and a new priority by the rule
  above. The narrow pan is computed again from the pan the voice started with. The pair keeps its signs, see
  [20-voices.md](20-voices.md). If the sound is not paused, volume left, then volume right are written; if it
  is paused they are only remembered.

### Setting pitch (commands `0x1E`, `0x1F`, `0x20`)

- Note (`0x1E`): value / 128 is the note, the remainder is fine. The children are **not** changed.
- Bend and pitch offset: set the game bend or game pitch offset; when the sound is first in its chain, all
  later sounds of the chain get the same value, before it.
- After each of these the effective values are computed, and every voice of the sound, from voice 0 up, gets
  its new pitch: written to the pitch register, or only remembered while paused.

### Pause and continue

Pausing writes 0 to volume and pitch of all voices of the sound and stops its grains and its fades; the
countdown stands still. It goes down the chain. The oscillators do **not** stop: their position moves on.
Voices started while it is paused (by a release part) do sound. Continuing writes the remembered values back.
Details in [30-sounds.md](30-sounds.md) and [20-voices.md](20-voices.md).

## 7. Children and the chain

A sound and all sounds it started form one chain, in the order they were added. A new child goes to the
**end** of the chain, even if it was started by a sound in the middle, and brings its own children behind it.
"First" is the sound the game started. Only calls on the first one are passed on to the others (volume, pan,
bend, pitch offset), except stop, pause and continue, which go from any sound to the end of the chain.

Grain `0x05`:

1. Does nothing if the sound's base volume is 0 (no random number is drawn).
2. Volume argument: 0 and up is the child's base volume, as s16. -1 to -4: register 0 to 3, made positive, at
   most 127. -5 and below: `rand() & 127`.
3. Pan argument: 0 and up as it is. Negative: **if the volume argument is -5 or below**, `rand() mod 360`;
   else the register -1 - *pan*, made positive, at most 127, x 360 / 127. (The test looks at the wrong
   argument: a pan of -5 with a volume of -1 reads past the registers.)
4. The child starts as in section 3 with game volume = game volume x base volume / 127 of this sound, game pan
   = the game pan of this sound, and the game pitch offset and game bend of this sound. The oscillators' parts
   are not passed on.
5. If it started, it joins the chain. The grain never fails, whatever the start did.

Because the child gets a real pan from its parent, its own pan argument is never heard; only the random number
it draws matters.

The child is started completely, with its first grains, before the next grain of the parent runs. Its handle
is an ordinary one, but the game never learns it.

Grain `0x06` walks the chain from the next sound on and stops each match alone (with its release part),
leaving the ones behind it in the chain.

## 8. Oscillators

Each sound has four, numbered 0 to 3. Grain `0x04`:

| Offset | Type | Meaning |
|---|---|---|
| +8 | u8 | oscillator, 0 to 3 (not checked, section 13) |
| +9 | u8 | target |
| +10 | u8 | for targets 5 and 6: which oscillator of the sound is changed |
| +11 | u8 | shape |
| +12 | u16 | width of the square wave, 0 to 2048 |
| +14 | u16 | depth, 1024 = 1.0 |
| +16 | u8 | flags: 1 upside down, 2 random starting point |
| +18 | u16 | starting point, 0 to 2047 |
| +20 | u32 | step |

| Target | Changes | Range *R* (depth *d*) |
|---:|---|---|
| 0 | nothing: stops the oscillator | |
| 1 | LFO volume | (record's volume x *d*) shifted right by 10; the record's, not the base volume |
| 2 | LFO pan | (45 x *d*) shifted right by 8: 180 degrees at 1024 |
| 3 | LFO pitch offset | (381 x *d*) shifted right by 6: 6096 at 1024, 47.6 semitones |
| 4 | LFO bend | (32767 x *d*) shifted right by 10 |
| 5 | step of another oscillator | |
| 6 | depth of another oscillator | |

The disc has targets 1, 3, 4, 5 and 6 with shapes 1, 2 and 3.

Target 0 stops the oscillator and leaves what it last added in place. Other targets replace all the settings.
Setting an oscillator up again with another target also leaves the old contribution.

**Limit.** At most 10 oscillators run in the whole driver. An eleventh is set up but never runs, silently, not
even when one becomes free; its first value is not computed either. Setting up again one that is running keeps
its place in the order.

### Position and step

The position is a point *x* from 0 to 2047 with a 16-bit fraction, one period being 2048 points. One
evaluation takes *x* (whole points) for the value and then moves the position on by 2 x step, in units of
1/65536 point, subtracting one period (`0x8000000`) once if the position reached it. Evaluations come on even
ticks, so the period is 2^27 / step ticks, and step = 559240.5 x Hz.

**Great steps.** The step is not checked, and a step above 2^26 takes more than a period in one evaluation.
This holds in all versions. The position is a signed 32-bit number: twice the step is added and the low 32
bits are kept, so a step from 2^30 to below 2^31 counts as one below 0, and one from 2^31 on like the step
less 2^31. If the sum is `0x8000000` or more, one period is taken off, once. So the position can stay above
the period or below 0, and the point *x*, its upper 16 bits with their sign, can be anything from -32768 to
32767. The square wave, triangle and saw go on outside 0 to 2047 by the formulas below, each branch as it
stands: below its first bound the first, from its last bound on the last. For the random shape every *x* below
1024 is in the first half, every other in the second. For the **sine** a replacement takes *x* modulo 2048,
from 0 to 2047. The original keeps its sine in a table and reads other memory there, which has no meaning as a
wave and is not fixed either: with the module at another address the pitch comes out differently at some of
these points, in every version. So nobody can depend on it, and a replacement can not follow it. At a point
from 0 to 2047 the values are the same again, as the position is not touched by this.

At setup the position is the starting point, or `rand() & 2047` with flag 2, with fraction 0. The first
evaluation is done **at setup** (if the oscillator got one of the 10 places); it stores the first value, but
does not refresh the sound. So:

- a tone started after it in the same pass has the first LFO volume and pan, as those are computed at each
  tone;
- it does not have the first LFO bend or pitch offset, which come in only with the next change of value or the
  next pitch call. A square wave on the bend is not heard until its first flip (but see "Values wider than
  16 bits" below);
- voices already playing are not touched until the value next changes.

### Value

*v*, from -32767 to 32767, by shape, with *x* from 0 to 2047 and divisions toward zero:

| Shape | *v* |
|---:|---|
| 0 | 0 |
| 1 sine | 32767 x cos(2 pi *x* / 2048), remainder dropped toward zero (compared with the module's table: all 2048 equal). It starts at its **top** |
| 2 square | 32767 for *x* < width, else -32767 |
| 3 triangle | *x* < 512: 32767 *x* / 512; *x* < 1536: 32767 - 65534 (*x* - 512) / 1024; else 32767 (*x* - 1536) / 512 - 32767 |
| 4 saw | *x* < 1024: 32767 *x* / 1023; else 32767 (*x* - 1024) / 1024 - 32767 |
| 5 random | one held value per half period, below |

Shapes from 6 on are not checked (section 13). Flag 1 makes *v* negative.

Random: when *x* is first found below 1024 in a period, *a* = `rand()`, *b* = `rand()`, and the value is -(*a*
& 32767) if *b* is odd, else 0. When *x* is first found at 1024 or above, *a* = `rand()` and the value is
((*a* & 32767) - 16383) x 2. So the first half is never positive. Setting up a random oscillator draws, after
the starting point if that is random, *a* and *b* for a first half; if the starting point is 1024 or above,
the evaluation at setup draws the second half's number at once.

### Effect

| Target | New value |
|---:|---|
| 1 | LFO volume = (*R* x (*v* - 32767)) shifted right by 16: from 0 down to about -*R*. The volume is only ever lowered |
| 2, 3, 4 | LFO pan, pitch offset, bend = (*R* x *v*) shifted right by 15, as s16 |
| 5 | current step of the other = *S* + 256 x (((((*S* / 256) x *d*) logically shifted right by 10) x *v*) shifted right by 15), *S* being the step its grain set |
| 6 | current depth of the other = *D* + (((*D* x *d*) logically shifted right by 10) x *v*) shifted right by 15, *D* being the depth its grain set, as u16; its *R* is computed again |

*d* is the changing oscillator's current depth, *S* / 256 drops the remainder, and products keep their low 32
bits. (*R* x *v* overflows for targets 3 and 4 only with depths above 1024 x 10 and 1024 x 2.) Targets 5 and 6
work on the other oscillator's memory whether it runs or not; its own grain sets step and depth back.

On an even tick all running oscillators of the driver are evaluated, in the order they were set up. After each
one of target 1 or 2 whose number changed, its sound's volume and pan are computed and, if changed, written as
in section 6 but without passing it on to the chain. After each one of target 3 or 4 whose number changed, its
sound's pitch is written. The refresh comes per oscillator, not per sound, so two bend oscillators cause two
writes of the pitch register in one tick.

**Values wider than 16 bits.** This holds in all versions. A new pitch offset or bend (targets 3 and 4) is
compared, before it is cut to s16, with the one that is kept. One that does not fit counts as changed at every
evaluation, so the pitch registers are written each time, on every even tick, even if the oscillator stands
still. That needs *R* above 32767: a depth above 1024 for the bend, above about 5504 for the pitch offset. The
first evaluation after the setup thus brings in a value that would otherwise not be heard until its first
change, and tones started after it have it from the start. Volume and pan are not written without a change. A
replacement has to do the same.

## 9. Random numbers

One generator serves the whole driver, and only what this page describes draws from it, so the sequence of
numbers depends on the sequence of grains and random oscillators alone. It is never seeded by the driver or
the game: it always starts from the same state.

The state is 250 values *x*[0..249] of 16 bits and an index *i*, 0 at first. A call replaces *x*[*i*] by
*x*[*i*] xor *x*[(*i* + 103) mod 250], returns it, and moves *i* on by 1, from 249 to 0.

The initial values come from a linear generator with 32-bit state *s*, *s* = 12345 at first. One draw is:
*s* = *s* x 22695477 + 1 mod 2^32; the draw is bits 16 to 30 of *s* (0 to 32767).

1. *x*[0] to *x*[249] = 250 draws.
2. 250 more draws, one for each *x* in order: if the draw is above 16384, bit 15 of that *x* is set.
3. For *k* = 0 to 15: *x*[11*k* + 3] is masked with `0xFFFF >> k`, then gets bit `0x8000 >> k` set.

(Compared with the module's data: all 250 equal.) *x*[0..3] = 15301, 57764, 10921, 56345. The first results of
`rand()` are 1173, 53403, 52352, 35341, 27497, 54011, 64279, 36646, 5638, 36302, 26172, 6189.

Order of draws inside one grain: tone: volume, pan, and only with a voice. Child: volume, pan, then all that
the child's first grains draw. Oscillator: starting point, then the random shape's. All others draw once, or
not at all; a choice that fails and a jump in turn draw nothing. Remainders are of the 16-bit number,
unsigned.

## 10. Exported functions without a command

These are for a sound editor; the game does not call them. Indexes of the export table are in
[10-module.md](10-module.md).

**Play one grain** (export 87: bank, index, grain). Neither index is checked. The result is 0 if the record
has no grains or no block sound is free. Otherwise a sound is made with the record's volume, game volume 1024,
game pan 0, no bend or pitch offset, note 60; that one grain runs; the position becomes *none*. If the
countdown is 0 (it becomes the *next* grain's delay plus the extra ticks) and there is no voice, the sound is
freed and the result is 0; else the result is a handle. Registers, choice and oscillators are **not** cleared:
they hold what the last user of that place in memory left. The bank is not set either, so grain `0x05` does
not work.

**Record changed** (export 109: address of a record in memory). For each active sound made from the record
that is first in its chain: base volume and pan are read again from the record; if any of its oscillators has
a shape and target 1, the range of oscillator **0** is computed again (a fault: it should be that
oscillator's); then volume, pan and pitch of the sound and its voices are written as in section 6, also when
they did not change, and the volume is passed on to the chain.

## 11. Fading the reverb depth (command `0x10`)

Arguments: cores (bit 0 core 0, bit 1 core 1), target depth, ticks, side (1 left, 3 both, anything else
right). Depths are s16. For each core, and each side:

- A fade that runs on that side is dropped.
- Ticks 0: the depth is set at once.
- The depth is already the target: nothing more.
- Difference at least as large as ticks: step = difference / ticks, remainder dropped. Every tick, from the
  next one on, the depth moves by the step and stops exactly at the target. Dropping the remainder makes it
  arrive early: after the difference divided by the step, rounded up.
- Difference smaller than ticks: the step is 1 up or down **every** tick. The driver works out how many ticks
  to wait between steps, but never waits, so such a fade ends after "difference" ticks instead of the ticks
  asked.
- Negative ticks: the target is reached in the next tick.

In a tick core 0 comes before core 1 and left before right. Each step writes both depth registers of the core
(left, then right: `0xB80` and `0xC80` with the core number), unless the reverb memory of that core is still
being cleared, when the values are only kept for later *(read, not run)*. Setting the depth (`0x0F`),
and changing the reverb type, drop the fades of the core.

## 12. Other routines

The callbacks that wake the tick thread, and that end the transfers of banks and streams, are described with
their users: [10-module.md](10-module.md), [40-banks.md](40-banks.md), [70-streams.md](70-streams.md).

## 13. What the original does not survive

Banks made with the original's own tools do not contain these, and the discs' do not. The original was seen to
stop or go wild on them, except where marked. A replacement has to stay alive; how is its own choice, and this
is what is asked of it:

| In the grains | Original | Replacement |
|---|---|---|
| type below 0 or above `0x2B` | jumps to a wild address | fail as `0x07` does, with error 0x5F |
| register outside 0 to 3, in any grain | reads or writes other state of the sound | read 0, write nothing |
| oscillator above 3 (@8, or @10 for targets 5 and 6) | writes into the next sound's memory | do nothing |
| shape above 5 | jumps to a wild address | as shape 0 |
| target above 6 | takes one of the 10 places, does nothing | the same |
| `0x19` with 0 choices, `0x1A` with -1, `0x1F` or `0x25` with high = low - 1 | divides by 0, which is a crash | take 0 for the remainder |
| a loop or jumps without any delay | never ends | end the sound after some thousands of grains in one go |
| `0x26` in a release part with a voice sounding | never ends | end the release part there; the sound fades away |
| a failing grain in a release part that starts a voice every time | the sound cannot be stopped, and "stop all" never returns | after a failure in a release part, set the position to *none* |
| a sound that ends in its start and has a voice in its release part | the voice has no sound any more (section 5) | keep the sound active until the voice ends; the start still gives 0 |
| "stop all" when a chain was cut (section 5) | waits for the sounds that were cut off, which nothing can stop: for ever, if they loop or play on; the command thread hangs with it | cut no chain; stop every sound |
| a release part that starts a child, in a sound that is not the first of its chain | the child can take the place just freed by the first sound; the walk of "stop all" or of flag 2 then ends there, and sounds that became active later are not stopped. "Stop all" waits for them, perhaps for ever. For export 30 and an unload this can skip later sounds of the same index | go through all sounds that were active at the beginning |
| a grain `0x05` that stops its own sound (section 4) | the stopped sound goes on: if its next grain has delay 0, that grain is read from low memory. The child hangs on the stopped sound, so of the commands only an unload or a new start of its record can stop it. "Stop all" does not: it stops only sounds that are the first of a chain. It silences the child's voices and then waits until its grains run out, for ever if they loop, and the command thread hangs with it. If the child takes the place in memory of the stopped sound, its own later grains are lost | end the stopped sound at once and run nothing more of it; give the child its first turn as section 4 says; put it into the chain that is left, so that it can be stopped |
| children that start children more than about a dozen deep, or a sound that starts itself | runs over the thread's stack of 2 KB *(the depth is read, not run)*; it ends only when the 64 sounds are used up | do not recurse on the stack, or limit the depth |

The shutdown (`0x01`) unloads the banks and does not wait for sounds: it came back in every one of these
cases. "Stop all" before it does not. Whatever the sounds do, a replacement returns from `0x18` with none of
them left; only streams may have to be waited for ([70-streams.md](70-streams.md)).

## 2.6.8

The differences from 2.8.2, the section behind this one. `sc_sounds26.py` and the older scenarios that name the
version check it. Oscillators, random numbers, choices, loops, registers, the release part and the own volume are as
there.

**No children.** There are no grains that start or stop another sound. The types 0x05 to 0x13 are not known: the
original jumps to address 0 for each of them. A replacement fails as 0x07 does in 2.8.2; error 0x5F, which this
version does not know otherwise, may be reported or not, and no scenario asks for it. No sound has another before or
after it, so sections 5 and 7 come to this: a sound is stopped alone; it ends when its grains run out and it has no
voice, or when its last voice leaves it after that; and nothing waits for anything else.

**Tones** take volume and pan from the grain as they are:

- Registers and random numbers are not used, and nothing is drawn. A volume below 0 is a volume below 0: the phase
  is reversed, and -60 is as loud as 60.
- A pan below 0 is added as it is; below -90 for the whole sum see [20-voices.md](20-voices.md).
- **There is no narrow pan.** Flag 4 of the record is not read.

**The pitch offset of the start** goes into the tones until the effective bend and pitch offset are computed again
(section 2). The game pitch offset that is counted from then on is 0, until 0x20 sets one.

**In a pause** new volumes and pitches, from commands and oscillators, are written to the voices at once
([20-voices.md](20-voices.md)).

**Exported functions.** 87 is as in 2.8.2.

## 2.8.2

The differences from US, which is 2.9.3. The record of a sound, the grains and their types, running, ending, the
release part, the oscillators, the random numbers and the faults of section 13 are the same. `sc_sounds28.py` and
the older scenarios that name the version check it.

**The own volume (sections 2, 3 and 6).** In place of the game volume a sound keeps its *own volume* V.
[30-sounds.md](30-sounds.md), "2.8.2", says how it is set: a start always takes the base volume; the commands take
it for volumes from 0 up, and V = -volume for those below 0. V is at most 127, and below 0 after a start with a
negative volume, which is silent as in US. Volume = V + LFO volume, limited to 0 to 127. A sound whose record has
volume 0 can so be made audible by a command with a negative volume.

**Setting volume and pan (section 6).** If the sound is first in its chain, every later sound is set first, with
the same volume and pan arguments as the sound itself, not with a product. This is done also if nothing changes
for the first one.

**Children (section 7).** Grain `0x05`:

- The base volume of the child is the volume that step 2 gives x the base volume of this sound / 127. So bases
  multiply down the generations, and a command that hands its volume on keeps the proportions.
- The child is started with game volume = V x 1024 / base volume of this sound, where V does not have the
  oscillators' part. So with the parent at its record's volume it plays at its base volume, and a parent that was
  made louder than its record starts louder children. Each division drops its remainder, so a child can be a step
  lower than a later command with the same volume makes it. The game volume is not cut to 16 bits: with a base
  volume of 3 and V = 127 it is 43349, and the child is loud.
- Step 1, which does nothing for a base volume of 0, the pan and the pitch are as in US.

**Priority (section 6).** The priority of a voice is that of the tone, always. Bits 1 and 2 of the tone's flags
have no meaning, and a change of volume changes no priority.

**Narrow pan (record flag 4).** The bounds come from the **record's** volume *r* and V: *low* = *r* / 6 without
the remainder, *high* = *r* - *low*. V >= *high* leaves *p*; else V <= *low* gives 0; between, *p* <= 180 gives
*p* x (V - *low*) / (*high* - *low*), and a larger *p* gives 360 - (360 - *p*) x (V - *low*) / (*high* - *low*).
For a child, too, *r* is its record's volume.

**Exported functions (section 10).** *Play one grain* (87) starts with V = 127, so a tone is heard at full volume
and not at the record's, until a command sets the volume. *Record changed* (109) does not exist.

## 2.9.5

The version of *Ratchet & Clank*. The differences from US; the scenarios are in `sc_v295.py`, and all those of this
page's files that name the version. The format is that of US. The 21 banks of the game have 5397 sounds with 10595
grains of the types 0x01, 0x04, 0x14 to 0x16, 0x18 to 0x26, 0x28 to 0x2B, so unlike in *Sly Cooper* release parts
are used. The records' flags are 0 and 1, once 5, and ten times 0x8000, the volume channels 0 and 4.

- **Children by name**, grain **`0x07`**, command **`0x5C`** for block sounds and the **registers from outside**,
  commands `0x5D` to `0x5F`, are here already, exactly as "PAL" below describes them. The one line that is printed
  for a name that no bank has cannot be turned off.
- When a sound is taken out of a chain and the one before it does not point to it, a line is printed and that one is
  left as it is, as in PAL *(read, not run)*. The one after it is not checked.
- All else is as in US and not as in PAL: a sound waits for those after it in the chain wherever it stands, and
  "Last voice gone" has the condition that the sound before the freed one is the first of the chain, with the fault
  that only the voices of core 0 are looked for. **A replacement must not copy that fault**, as is said there. A
  start does not set bit `0x4000` in the record.

## PAL

The grain interpreter, tone rules, oscillators, sine table, random numbers with their initial state, and the
reverb fade are the same, except:

- **Grains run out while there is a later sound in the chain**: a sound that has one *before* it in the chain
  and no voice now ends at once instead of waiting. Only the first sound of a chain waits for later ones.
- **Last voice gone** (section 5): the sound before the freed one is freed under the same conditions (nothing
  after it, no voice, no position, not stopping), but it no longer has to be the first of the chain. The other
  fault stays: a last child that ends without losing a voice leaves the first sound active for ever.
- *Defect:* **families of more than two.** If the sound that is freed along with its child has one before it in
  turn, the original does not take it out of the chain. It is a child that starts others and runs out of grains in
  its own start without a voice; one that has a voice, or whose grains run out later, leaves the chain as it
  should. The one before it goes on naming a place that is free. A first sound that only waits then waits until it
  is stopped, silent, and its handle stays valid. Worse, as soon as a new sound has that place, a volume, bend,
  pause or stop of the first one reaches the new sound, which has nothing to do with it. This was run in 2.9.8,
  2.9.13, 3.0.0 and 3.0.1; in 2.9.5 and before, and from 3.1.3 on, no other sound is reached. **A replacement must
  not copy it**: it takes the sound out of the chain. In this version the first sound may wait on until it is
  stopped, as with the other fault, but it reaches no other sound.
- Rule 2 there counts the voices of both cores.
- When a sound is taken out of a chain, the driver checks that its neighbors really point to it, and prints a
  line if the one before does not, leaving that one as it is *(read, not run)*.
- **Grain `0x05`** with a negative index @20 looks for a sound by its name, 16 bytes @24, in all loaded banks
  with names, from the first in the list. If there is none it does nothing, and prints one line with the name
  unless flag 2 of command `0x00` has turned all printing off ([10-module.md](10-module.md)) *(the flag is
  read, not run)*. The random numbers for volume and pan are drawn before that.
- **Grain `0x06`** with a negative index does the same; without such a sound it stops nothing.
- **Grain `0x07`** calls a function of a plug-in driver, as command `0x4C` does: s32 driver id @8, s32
  function number @12. The function gets the handle of the sound, the address of the 24 bytes @16, the address
  of the driver's record of the sound, 0 and 0. Its result is the grain's: negative ends the sound, else it is
  the number of extra ticks. An unknown driver or function prints error 0x03 or 0x04 and counts as 0. Types `0x08`
  to `0x13` fail as before.
- **Every start** with a valid index sets bit `0x4000` in the flags of the record in memory, also when it then
  fails because there are no grains or no free sound. Playback does not use the bit.
- **Command `0x5C`** starts a sound from a structure, [30-sounds.md](30-sounds.md). For a block sound, by the
  mask at +0x28: bit 2 volume (s32 +8), else 1024; bit 3 pan (s32 +12), else -1; bit 4 pitch offset (s16
  +0x20), else 0; bit 5 bend (s16 +0x22), else 0; bit 6 the four registers (s8 +0x24 to +0x27), else 0. The
  registers are set before the first grain runs.
- **Registers from outside**, for a block sound: command `0x5D` (handle, register) returns a register, sign
  extended; `0x5E` (handle, register, value) sets one, as s8; `0x5F` (handle, 4 bytes) sets all four. An
  unknown handle, or a register number above 3 for the first two, does nothing and gives 0. They act on that
  sound alone, not on its children.
- The banks of the PAL disc have the same block sounds, grain for grain in count and type, and use none of the
  new features.

## 2.9.13

The version of *Ratchet & Clank: Going Commando*. The grains have the 40 bytes of section 1, and the arithmetic,
the chains, the order of stops, the oscillators, the random numbers and the reverb fades are those of PAL. The
scenarios are in the files of the older versions, in `sc_grains3.py` and `sc_sounds3.py`, and in `sc_sounds13.py`
for what only this version does. This section gives the differences from PAL.

### Grains

| Type | What is new |
|---|---|
| `0x05` | volume and pan arguments, and the registers of the child; below |
| `0x08` | goes on as another sound: s32 index @20, char[16] name @24; below |
| `0x09` to `0x13` | fail with error 0x5F, all values 0, as in PAL |
| `0x1C` | amount from 0 up: x 32767 / 127 as before. **Below 0: amount x 256** |
| `0x1E` to `0x22`, `0x28` | the register may also be a global one: below 0 |
| `0x2C` | new: copies the register @8 to the register @10, both s16; each may be a global one |

A type above 0x2C is not caught *(read, not run)*.

**Global registers.** There are 32 signed bytes for the whole driver, numbered 1 to 32 and 0 after loading. No
start, stop or shutdown changes them. Grains name global register *n* by the register number -*n*. As a volume
or pan of a tone or child, -1 to -4 are the sound's own registers and -5 is random as before, and **-6 to -37
are global registers 1 to 32**; the values below -5 used to be random too. Numbers beyond are not checked
*(read, not run)*; a replacement reads 0 and writes nothing, as in section 13. The game reads one with command
`0x66` (number) and sets one with `0x67` (number, value, of which the low 8 bits count); exports 124 and 125
are the same. For a number outside 1 to 32 the result is 0 and nothing is set. *Defect:* command `0x66` writes
only the lowest byte of its result word; the other three keep what an earlier command has left there. The game
has to take the low byte, signed. A replacement has to do the same.

**A tone's volume from a register**, below 0, is now 0. In PAL it was used as it was, and the phase of the tone
reversed. **Its pan** is brought into 0 to 359 before anything else, so also before the narrow pan.

**`0x05`:**

- A volume argument from a register is made positive, and any volume is at most 127, also one that is given as a
  number.
- The pan argument has its own test: -5 draws `rand() mod 360`, -1 to -4 and -6 to -37 are registers. The volume
  draws before the pan. (The child still gets the parent's game pan, so only the draw matters.)
- The child begins with its parent's four **registers** as they are at that moment, not with 0.
- A child above the limit of its record is not started ([30-sounds.md](30-sounds.md), "Limits for a sound").

**`0x08`: going on as another sound.** The sound keeps its handle, its place in the order of sounds, its game
volume, pan, bend and pitch offset, note, registers, oscillators and children, but plays the grains of another
record:

1. The record is found by its index in the same bank, which is not checked *(read, not run)*; an index below 0
   means a name, 16 bytes, which is looked for in all banks with names, first to last. If there is none, a
   line with the name is printed (unless all printing is off) and the sound **ends**.
2. All voices of the sound are silenced at once, and let go.
3. The limit of the other record is applied ([30-sounds.md](30-sounds.md)); a refusal ends the sound.
4. A record without grains ends the sound.
5. Base volume, base pan and volume channel are the new record's; so are from now on the pan that -1 means,
   the record's flags, and what "sounds of this record" are stopped or counted. A running choice is dropped.
   Flag 2 of the new record is not looked at now: nobody is stopped. The sound's volume becomes (game volume x new
   base volume) >> 10 just as it comes out: it is not limited to 127, and the oscillators have no part in it. Its pan
   stays what it was. The next tone, change of volume or pan, or step of an oscillator brings both into range. Until
   then a ramp (`0x22`) starts from this volume, so it falls faster if it is above 127; and `0x1B` with the same volume
   and pan is a change if it is above 127, else none, and the children keep their volumes. A replacement has to do the
   same.
6. Its grain 0 comes next. *Fault:* it is given the delay of grain 0 **of the record left behind**, not its
   own. Later grains have their own delays. A replacement has to do the same.

Sounds that go over to themselves or to each other without a delay never end. For section 13 this is a jump without a
delay.

### Ending

- **A sound that only waits ends in its next turn** if it has no voice and no later sound in its chain, whichever
  way it lost them. It ends as under "End", so its release part is played. So no first sound waits for ever, and
  the first fault under "Fading away" is gone. In the original this fails for families of more than two, by the
  defect that "PAL" names, and the first sound keeps its place until it is stopped. **A replacement must not copy
  that**: there, too, the first sound ends in its next turn. A sound that is stopping is left out: it goes with
  its last voice.
- A child that is stopped, or fails, is out of the chain at once, also if its release part has a voice. In PAL the
  first sound waits all the same, until it is told of the end of that voice. Here it does not: it ends in its next
  turn while the release voice of the child sounds on. This is so in 2.9.13, 3.0.0 and 3.0.1 only.
- **With silence no release part runs**: "stop all", unloading, and export 30 with silence. Step 2 of "Stopping" is
  passed over; the voices are silenced and the sound is freed.
- A stop without silence of a sound whose release part plays runs the part again, as before.
- **A sound that gives way** because of flag 2 or a limit is stopped like any other. Its release part has its tones
  and children.
- The other faults of section 5 are those of PAL: voices without a sound, a chain that is cut, and a release part
  that fails and starts over in each turn. So is what section 13 asks of a replacement.

### What the discs use

124 different block banks on two editions of the disc, with 11,568 sounds and 25,324 grains:

| Types | Grains |
|---|---|
| `0x01`; `0x04` | 15,871; 233 |
| `0x15` and `0x16`; `0x17`; `0x18` | 472 each; 64; 605 |
| `0x19`; `0x27` | 991; 14 |
| `0x1A`; `0x1B`; `0x1C`; `0x1D` | 64; 2,671; 308; 342 |
| `0x1E`; `0x1F`; `0x20`; `0x21`; `0x22`; `0x28` | 375; 895; 152; 234; 646; 12 |
| `0x23`; `0x24`; `0x25` | 156; 152; 4 |
| `0x29`; `0x2B` | 412; 179 |

So release parts are used. Tone flag 1 or none; tone volumes -1, -2 and -4; pans -2 to -5; registers 0, 1, 2 and 3;
volume channels 0 and 4; record flags 1, 2, 8, 0x10 and 0x20 with limits from 1 to 8. No bank has children, names or
global registers.

## 3.0.0

Differences from 2.9.13. The scenarios are those of `sc_blocks_grains.py`, `sc_blocks_sounds.py`, `sc_grains3.py`
and `sc_sounds13.py` that name the version.

**Grains are 8 bytes**, in the format of 3.1.3: its section "Grains are 8 bytes" holds with its table, but for
these:

- `0x08` works as in 2.9.13.
- `0x16` has no pace: a loop without a delay never ends, as in section 13. So for the original; a replacement ends
  the sound there.
- `0x0A` to `0x13` fail with error 0x5F, and a type above 0x2C is not caught, as in 3.1.3 and 2.9.13. A replacement
  treats it as 0x5F.

What "3.1.3" says after that table of volume, tone flags, turns, children and ending does not hold here, with one
exception:

**Play one grain** (export 87) needs the bank now, for a tone's data too, but still does not set it. *Defect:* the
grain is looked for in the bank of the sound that had the place in memory last, or in low memory if there was none.
A replacement takes the bank that the function is given.

**Families of more than two** have the defect that "PAL" and "2.9.13" name, and the game has some: the sounds 29 and
30 of the bank at sector 682858 of *Jak II*, of 31 sounds. Each start of them keeps one of the 64 places in the
original. In a replacement they end, and `disc.py` leaves them out.

**Noise** is as there, with tone flag 8. As the flags 0x10 and 0x20 are not read, a core takes a new noise whenever
the tone's priority is higher than that of the noise it has.

All else is as in 2.9.13: the volume with its product and square, the priority rule, "keep" and the negative
volumes, the chain of a family, limits, `0x08` and its volume, endings and release parts, and oscillators.

## 3.0.1

As 3.0.0.

## 3.1.3

The version of *Sly 2: Band of Thieves*. Only the differences from 2.9.13 are given here; the scenarios are in
`sc_grains3.py`, those about limits, ramps and stops in `sc_sounds3.py`. Sections 8 (oscillators, but for the
volume), 9 (random numbers, with the same first state) and 11 (reverb fades) hold as they are.

### Grains are 8 bytes

The bank format is new ([40-banks.md](40-banks.md)). A grain has a type, a delay (its low 16 bits, signed) and
24 bits of arguments. For the types 0x01 and 0x04 to 0x09 these are an offset without a sign into the bank's
*grain data*, where the same bytes lie that used to follow at +8 of a grain; "@8" in the tables above is @0
there, "@20" is @12, and so on. For type 0x1A they are one number. For all others they are three signed bytes,
*a*, *b* and *c*, in place of the three 16-bit arguments: so registers, marks, sizes and amounts are now from
-128 to 127.

| Type | What is new |
|---|---|
| `0x01`, `0x09` | the same handler: a tone. 0x09 stands for noise on the disc, but the tone's flag 8 decides, not the type. The sample offset of 0x09 is not turned into an address at loading, which does not matter with that flag. The tone's new flags are below |
| `0x05`, `0x06` | s32 volume @0, s32 pan @4, s32 index @12, name @16; the meaning is under "Children" |
| `0x07` | s32 extension @0, s32 function @4, 24 bytes for it @8; as in PAL |
| `0x08` | s32 index @12, name @16; the meaning is under "A turn" |
| `0x0A` to `0x13` | fail with error 0x5F, all values 0 |
| `0x16` | the pace of loops, below |
| `0x19`, `0x27` | choices *a*, size *b*, last or next *c*, which is kept in the bank |
| `0x1A` | the most is a number of 24 bits without a sign. What it draws is still at most 65535, and the sum with the next delay is cut to s16, so that from 32768 on the grain comes at once |
| `0x1B` | percent *a* |
| `0x1C` | amount *a*, as in 2.9.13 |
| `0x1D` | amount *a*, as before |
| `0x1E` to `0x21` | register *a*, value *b*, or *b* and *c* for low and high. Below 0 the register is a global one |
| `0x22` | register *a* (also a global one), test *b*, value *c* |
| `0x23` to `0x25` | marks are signed bytes |
| `0x28` | amount *a*, register *b* (also a global one) |
| `0x2C` | copies register *a* to register *b*; each may be a global one |

A type above 0x2C is not caught *(read, not run)*.

**Global registers** are those of 2.9.13, but the numbers in the grains are bytes: *n* is named by -*n* as before,
and the values -6 to -37 of a volume or pan stand for the same registers.

### Volume

The level of a tone is now a product of four factors from 0 to 127, **each of them squared**. With *q*(*x*) =
*x* x *x* / 127 and

- *b* the base volume (the record's, or what the parent gave), *t* the tone's volume,
- *l* = 127 + LFO volume, clamped to 0 to 127,
- *g* = (game volume x 127) shifted right by 10,

every division dropping its remainder, in this order:

    level = 258 x q(b) x q(t) / 127
    level = level x q(l) / 127
    level = level x q(g) / 127

The pair is then made from the level and the pan by the pan table and the output mode
([20-voices.md](20-voices.md)). A level of 0 gives the pair 0, 0, and the signs of the old pair are forgotten
with it.

- The game volume has no upper limit: above 1024 a sound plays **louder than the bank**. Nothing in this
  version stops the numbers of the pair from passing 32767. They are cut to 16 bits with a sign, so a tone
  that passes this turns over: its phase is reversed and it is quieter than wanted. A tone at 127 in a record
  at 127 does so in mono from game volume 1033 on, at a pan that shares the level between the sides later.
  From about 23000 on the last product also passes 32 bits; its low 32 bits, with a sign, are then divided by
  127. A replacement has to do the same.
- A game volume below 0 at the start is as loud as the positive one, or a hair louder, because *g* is rounded
  down; it is not silent any more.
- The oscillators' volume is a factor of its own and not a sum, so its range is the same at any game volume.
  It is *R* as in section 8, from the record's volume.
- The *base volume* never goes into anything but the level, and the volume a sound gives its children.

A tone's volume from a register, below 0, is 0 as in 2.9.13, and its pan is brought into 0 to 359 first. The narrow
pan goes by the game volume as before.

**Setting the volume** (command `0x1B`): a negative volume -*v* now means game volume *v*, on the scale of
1024, not of 127. Any volume but "keep" is written to all voices even if nothing has changed, and one from 0
up ends the sound's volume ramp ([30-sounds.md](30-sounds.md)). With "keep", nothing is written, and nothing
is passed on, if the pan and the factor *l* are what they were. It is the clamped *l* that is compared, also
after a step of an oscillator, so a deep one writes nothing while its LFO volume is below -127. If the pan is
new, the children get their volume as well as the pan. Each sound passes game volume x base volume / 127 *of
its own* on to its own children, and these to theirs, so every volume on the way counts.

### Tone flags

| Flag | Meaning |
|---|---|
| 1, 2, 4 | as before |
| 8 | noise, below |
| 0x10 | the voice is not in the dry mix: its bits in `VMIXL` and `VMIXR` are cleared instead of set. With flag 1 it is heard through the reverb alone |
| 0x20 | the voice can not be stolen as long as it is taken |
| others | not read |

**Center note -128.** The number that `sceSdNote2Pitch` gets for the center note
([20-voices.md](20-voices.md)) is made positive within 8 bits, so -128 stays what it is and is passed as
0xFF80, not as 128. PAL does the same. A replacement has to do the same.

*Flag 0x20:* the search for a voice to steal begins with the first voice of the channel's range as its choice,
and passes over marked voices after it. An unmarked one replaces the choice only by a lower priority, or the
same priority and an earlier start. If the choice is a marked voice in the end, no voice is stolen. So a
marked voice at the beginning of the range protects all others whose priority is not lower than its own. A
replacement has to do the same.

**Noise.** A tone with flag 8 takes its voice from the core's noise generator. The sample address and the
pitch registers are not written.

1. Each core has a place for one noise. Core 0 is tried first, if the channel's voices begin on it; then core 1,
   if they end on it. A core takes the new tone if its place is empty, or has a lower priority and not flag
   0x20. An equal priority is not enough. What counts for the noise that has the place is the priority it
   **started** with: a new volume changes the priority of its voice, by the priority rule, but not this one. A
   tone whose priority is below 0 is not even taken by an empty place, so it gets no voice, unlike a tone
   without flag 8. Such a priority comes from the bank, where it is an s8, or from the priority rule for a sound
   started with a volume below 0, which counts there as it is: with -60, flags 14 and priority 50 give -3.
2. A voice is then asked for as for any tone, but on that core only. The noise that was there is not stopped:
   it sounds on, unless it was the one stolen, but at the new clock, since the chip has one clock for each
   core.
3. If no core gives a voice, the grain does nothing, as when a tone gets none.
4. The voice is set up in three steps, all at once: as for any tone, `VOLL` and `VOLR` become 0 and `NON` is
   written without its bit; then `VOLL` and `VOLR` are written as 0 again and `NON` with the bit; then the
   tone starts as usual, and writes its volumes and `NON` with the bit once more. The core's noise clock
   (attribute `NOISE_CLOCK`) becomes *center note* + (effective bend x 32) / 32767, clamped to 0 to 63. The
   divisions drop the remainder; the bend ranges are not used.

A new bend sets the clock again, and a new note or pitch offset writes the same clock again; the pitch is
never written, except by continuing after a pause, where it can not be heard. The place is empty again when
the voice of its last noise is free. Any voice given to a tone without the flag has its `NON` bit cleared.

### Oscillators

What section 8 comes to with great depths. A replacement has to do the same:

- **Steps below 0.** Target 5 with a depth above 1024 can make the other's step negative. Its position then
  goes down, and is **not** brought back into the period below 0; see "Great steps" in section 8 for what the
  shapes do there. Triangle and saw are below -32767 soon. If the step turns positive again the position
  climbs back from where it is. Past the lowest number it wraps to the highest; at 2048 and above one period
  is still taken off once in each evaluation.

### A turn

As before, the grains run at the start only go on while the countdown is exactly 0; a delay below 0 waits for
the first tick, and is none in a later turn.

**Loops need no delay.** The first `0x16` that jumps back in a turn (the grains run at one start, or in one
tick) does so as before; each further one, of whichever loop, adds 1 tick to the delay of the `0x15` it goes
to. A loop without any delay thus runs two rounds in each turn and hangs nothing. `0x26` with a voice sounding
also hangs a release part, except in a choice: it counts for the choice each time it runs, and when the count
is used up the choice's skip moves the position on from the grain `0x26` itself. If the skip is 0, in the last
run, it hangs. A replacement has to do the same where the original does not hang. Jumps to a mark, a sound
that goes on as itself (`0x08`) and loops in a release part, where delays are ignored, still hang the driver
if they have no end.

**`0x08`** goes on as another sound as in 2.9.13, but:

- The volumes are as above, and the old voices go in the way that this version silences voices.
- The *base volume* is the new record's. The factor *l* that "keep" compares with becomes the new record's volume,
  whatever the old one was, until the next tone or the next change of volume or pan works it out again. So if that
  volume is not the present *l* (127 without an oscillator), a `0x1B` with "keep" and the same pan in between
  counts as a change, and is passed on. A replacement has to do the same.
- One that gives way because of the limit is stopped as "Giving way" says.

### Children

Sounds and the ones they start form a **tree**, not a row: a child belongs to the sound whose grain started
it. Volume, pan, bend and pitch offset go from any sound to all below it, not only from the first one, and
stops, pauses and continuing too. The grains 0x1B to 0x1D reach what is below their sound.

**Order.** A sound's children are kept in the order in which they were started, and all of this goes through
them **from the oldest to the newest**, each with everything below it before the next one, and does the sound
itself **last**. That is the order of the writes to the chip, and of the random numbers that release parts
draw. `0x06` looks for each child from the oldest on, too. When a sound ends and the one above takes its
children over, they go behind the children that are there, in their own order.

`0x05`:

- The arguments for volume and pan, and the registers the child begins with, are as in 2.9.13.
- The grain does nothing in a sound that gives way (below), and draws nothing then.
- A child that is not above its limit starts as in section 3; a name that is not found starts nothing, as in
  PAL.

`0x06` stops the sound's own children that play that record, with all that is below them, one after another
until there is none. It does not look further down. *Fault:* a child that stays active for its release part is
still found, and so stopped a second time: its release part is not heard. (Not so from 3.1.4 on. A replacement
for 3.1.3 has to do the same.)

### Ending

- **Grains run out**: a sound with no voice and no children ends at once; one that has either waits.
- **A waiting sound ends in its next turn** in any case if it has neither voices nor children, as in 2.9.13. But a
  child that is stopped and has a release voice, or a child of its own, stays with the sound above, which waits
  for it.
- When a sound has run its grains and loses its last voice, it ends at that moment if it has no children, or
  if there is a sound above it, which then takes the children over. The one above ends with it if it has no
  child, no voice and no grains left. This holds also when the last voice is lost by a stop: stopping a child
  that only waits for its voice takes a parent that only waits for the child along, in the same call. (From
  3.1.4 on that is when the child's release is over, or in the call if it is silenced or stopped the second
  time.) If the child still had grains to run, the parent ends in its next turn in 3.1.3. As before, the
  release part is not played on this way. It is if the sound ends in its own turn.
- **End** (section 5: a failing grain, or grains that run out with nothing left) now stops all sounds below as
  well.

**Stopping** one sound: it counts as stopping from now on. Then all below it are stopped, each in the same
way; then the numbered steps below.

So the sounds above are stopping already while the release part of one below runs, but a sibling that has not
had its turn is not. That matters if the part goes over with `0x08` to a record with a limit that a sound
above plays. In 3.1.7 that one does not count and is not chosen. In 3.1.4 it counts, but if it is chosen it is
left alone, and the one below goes over. In 3.1.3 it does count; if it is chosen it is stopped the second
time, so its own release part is not played, and the fault of `0x08` below comes on top.

1. If silence is asked for ("stop all", unloading, export 30 with silence), **the release part does not run**.
   The oscillators are unlinked and the voices silenced. As this holds for all sounds below too, none of them
   is left, and the sound is freed.
2. Otherwise, with a release part: the voices are keyed off and let go, and the part runs as in section 5. If
   it leaves a voice *or a child*, the sound stays active until these are gone, and its oscillators go on.
   With neither, the sound is freed.
3. Without one: the oscillators are unlinked, the voices are keyed off, or silenced if the sound is paused,
   and the sound is freed.
4. In 3 a sound that still has a child, because that one plays its release part, stays active and waits for
   it. Its oscillators are gone all the same, and its voices are then keyed off, also if it is paused.

A sound **that is already stopping** and is stopped again: all below it are stopped, its voices are keyed off,
or **silenced if it is paused or silence is asked for**, and let go, no part runs, and it is freed. If a child
stays active all the same, for its own release part, the sound above takes it over; without a sound above
there is the fault with error 0x78 below. So a second stop command cuts a release part. The same happens in
the turn after a release part that ended by failing: the grain fails again, and the sound is stopped the
second time, before its voices are keyed on. Such a part is not heard, but nothing hangs. A replacement has to
do the same.

**Giving way.** When a sound is stopped because of flag 2 or a limit, its release part runs, but in it the
grains 0x01, 0x09 and 0x05 do nothing. That holds also for the sounds that are below it at that moment, and
for each as long as it lasts; not for one that joins them later.

**A sound that ends in its own start** joins the active sounds before it is stopped, so before any child that
its release part starts *(read, not run)*. If it has a voice from its release part it is not forgotten: it
keeps its place, and is freed when the voice ends, or by "stop all". The start gives 0. "Voices without a
sound" (section 5) do not happen any more.

A chain is not cut any more either.

**A starter that stops itself.** If a grain `0x05` starts a sound for which its own sound has to go, because
of flag 2 or a limit, the starter is stopped before the child begins. The child takes the free place with the
lowest number.

- If that is **the starter's own place**, the driver takes the child for the starter for the rest of the turn.
  A replacement has to do the same: error 0x75 is reported (values 0), and the child belongs to nobody. The
  grain that the child would have run next is passed over, and counts for a choice that runs in the child
  *(the choice: read, not run)*; with no grain after it, the child has run its grains. The one after it gets
  its delay, and if that is 0 or less it runs now, with those that follow. The child has no other turn in this
  tick, **and neither has any sound that became active after the starter**.
- If it is another place, or the child does not come to be, the original goes on with the starter although it
  is gone, reads from low memory, and the child hangs on it, out of the reach of "stop all", which then waits.
  A replacement runs nothing more of the starter, and the child belongs to nobody. It has its first turn as
  section 4 says.

Faults that a replacement must not copy, because they hang the driver or lose a place or a voice for good:

- "Stop all" passes over sounds that are stopping and over children, and then waits. If a sound is stopping
  and waits for a child that is not (one its release part has started), nothing stops the child: the voices
  are silenced, but the command returns only when the child's grains have run out, which can be never. A
  replacement stops every sound.
- If a sound with none above it, whose release part has started a child, is stopped again, and the child then
  stays active for its own release part (from 3.1.4 on also just for a voice that dies away), error 0x78 is
  reported and both are freed, though the child's voices sound. Nobody owns those voices any more, and from
  3.1.4 on error 0x74 follows when they end. A replacement frees the first sound and lets the child end as a
  sound of its own; nothing else is to be heard.
- `0x08` in a child, if the limit of the new record chooses a sound above it: that sound is stopped with all
  below it, so also the one that runs the grain. The original goes on with it all the same: one of the 64
  places is lost for ever, and a tone may play without a sound. In a replacement the sound has ended, and runs
  nothing more.

### Section 13 in this version

As before, except: a loop without a delay hangs only in a release part; volumes and pans from -6 to -37 are
registers; a failing release part is stopped (above); `0x08` to itself without a delay never ends; error 0x0A
for a choice inside a choice has the same values as before.

### Exported functions

**Play one grain** (export 87) knows the bank now, so grains with data and names work. The sound's volumes are
the record's and 1024. Registers, choice and oscillators are still what the last user of the place left, so
only grains that use none of them can be relied on. **Record changed** (export 109) works on sounds without a
parent and passes the volume down the tree; the fault with oscillator 0 is still there, and a replacement has
to do the same.

**End the grains** (export 128: handle): keys off the voices of a sound and lets go of them, in 3.1.4 and
3.1.7 too, and runs no more of its grains. The sound's children go on, and it with them. If it has none it
ends in its next turn, and its release part, if it has one, is played then. A sound that has run its grains
already and only waits loses its voices as if they had ended: without children, or with a sound above it, it
is gone in the call, without its release part, and a parent that only waits for it too.

### What the disc uses

43 different block banks, with 12,995 sounds and 100,677 grains:

| Types | Grains |
|---|---|
| `0x01`; `0x09` | 65,493; 64 |
| `0x04`; `0x05` | 5,022; 77 |
| `0x14`; `0x15` and `0x16`; `0x17`; `0x18` | 882; 466 each; 1; 75 |
| `0x19`; `0x27` | 10,734; 596 |
| `0x1A`; `0x1B`; `0x1D` | 5,525; 10,968; 45 |
| `0x1E`; `0x1F` | 13; 249 |
| `0x2B` | 1 |

Tone flags 1, 2, 4, 8 and 0x10; volumes -1, -2, -4 and -5; pan -5; registers 0, 1 and 3; volume channels 0 and
3; record flags 1, 2, 4, 8, 0x10 and 0x20 with limits from 1 to 5. A few tones have a center note from 0 up.
No bank has names or global registers.

## 3.1.4

Differences from 3.1.3. There are no other grains than in that version.

**Unknown grains.** Types 0x0A to 0x13 fail with error 0x5F and the type as the first value. A type above 0x2C
is caught too: the same error with the type, and the sound ends.

**Volume.** The level is limited to 32766 before the pan, so a loud sound stays at the loudest and does not
turn over.

**Voices stay with a sound in their release.** Keying off by the grain `0x29`, or by a stop with release, no
longer lets go of the voices. They belong to the sound until their envelopes have ended or they are stolen,
so:

- a stopped sound, with or without a release part, stays active until then, with the same handle
  ([30-sounds.md](30-sounds.md)); its place among the 64 is taken as long;
- volume, pan, bend, pitch, pause and continuing still reach these voices, and new values are written; so do
  its oscillators, which go on until the last voice is gone;
- `0x26` waits for voices keyed off by `0x29`, and running out of grains after `0x29` does not end the sound
  at once. `0x2A` still lets go.

Stopping without a release part: the grains end; without a voice the oscillators are unlinked and the sound is
freed, or waits for its children; with voices they are keyed off and the sound waits for them, also when it is
paused. With a release part the same, but the part runs after the key-off, and the oscillators are unlinked if
no voice is left then, though a child may be. A second stop keys off, or silences if it is paused, lets go,
and frees the sound, as in 3.1.3; but it ends the grains first. A voice that is silenced in this way is keyed
off as well in the next tick. So a sound with a voice whose release part has failed, and which still has a
position, also takes a parent that only waits for it along in the call.

**Giving way** (flag 2, limits): a sound that is already stopping is left alone with everything below it, also
a child that is not stopping yet; its release part goes on. In 3.1.3 it was stopped the second time.

**`0x06`** takes each child off the sound before it stops it. So it is stopped once and its release part is
heard, on its own: a later stop, pause or volume of the parent does not reach it.

**Stopping with silence** (export 30 with silence, unloading, "stop all") silences and frees a sound that is
stopping already. One without a voice is freed, or waits for its children if some of them stay. One with a
voice, paused or not, is **only keyed off**: its grains end, no release part runs, and it stays with its
handle until its voices have died away. "Stop all" then silences all 48 voices, which ends these sounds after
all, so it does not write each voice twice as in 3.1.3 and 3.1.7. For what is left after an unload see
[40-banks.md](40-banks.md).

**Oscillators outlive a shutdown.** As the unloading in a shutdown only keys off what plays, the oscillators
of a sound that still has a voice when the tick is ended are still running when the driver ends. (The tick
goes on for a while in a shutdown, longer if a stream plays: a sound whose release is over by then ends as
usual and leaves nothing.) The next start frees all sounds and voices, but does not end these oscillators.
They go on from where they stand, evaluated on every even tick as before. They count among the 10, stay before
the new ones in the order, and one of the random shape draws its random numbers, which every later sound can
notice. What they compute reaches no sound and no voice, and nothing is written or reported; but one with
target 5 or 6 goes on changing the others that its sound has left. An oscillator of this kind ends when a new
sound gets the place among the 64 that its own sound had, before the first grain of the new one. Places are
given from the lowest free one up. Export 87 is the exception: it does not end the oscillators left in the
place it takes. They work on the new sound then, so its volume, pan, pitch offset or bend are changed and
written, and end with it as its own do; if the export frees the sound at once because it has no voice, they
run on. Neither 0x18 nor another shutdown with a start ends an oscillator that is left. A sound that was
stopping already at the shutdown, or that had no voice, leaves nothing behind. A replacement has to do the
same.

**A sound with flag 2 that starts its own record**: the old one waits, stopping, for the new one, which
becomes its child, and so on. This works, and a stop command on the first handle ends all. The old one's
grains do not end: after the grain 0x05 step 3 and 4 of section 4 are done as usual, from the position the
stop has left. That is "none", which counts as -1. So **its grain 0 comes next**, with its own delay, in the
same turn if that is 0. If the grain 0x05 was the last one of a running choice, the choice's skip is added, so
the grain whose index is the skip comes next. (With a release part that has failed, the position is that of
the failed grain, and the one after it comes next *(read, not run)*.) The same goes for a starter that stops
itself through a limit *(read, not run)*. A replacement has to do the same. **Only a sound with a release part
gives way** in this version: its tones and children stay out from now on. That is asked of each sound by
itself, so one below a sound without a release part gives way if it has one of its own. A starter without a
release part plays its grains again with all of them, and so starts its record once more when it comes to the
grain 0x05. (If the old one has neither a voice nor a child it is freed, and all goes as in 3.1.3.) But "stop
all" (the fault above) never returns while it goes on.

**The disc** (the demo on the European disc of *Sly 2*) has 30 block banks, with 878 sounds and 2538 grains,
of the types 0x01, 0x04, 0x14 to 0x24, 0x27 to 0x29 and 0x2B. No tone has a flag other than 1; one record in
five has a flag or a limit, two have the flag 0x8000, which is not read. Five oscillators, in three of the
banks, have a step so great that their sine leaves its table (section 8, "Great steps"). Six more banks are of
the old format and are refused.

## 3.1.4, pre-release 24

As in 3.1.4 with one difference, which 3.1.7 has too:

**Stopping with silence** (export 30 with silence, unloading, "stop all") silences every sound at once, as in 3.1.3,
and frees it. So no oscillator is left after a shutdown.

All else is as in 3.1.4 and not as in 3.1.7: the grains `0x0A` and `0x0B` are unknown and fail with error 0x5F, a
sound that gives way to itself needs a release part for its tones and children to stay out, and sounds that are being
stopped count for the limits.

## 3.1.7

The version of *Sly 3: Honor Among Thieves*. Differences from 3.1.4:

**New grains.** Both have their arguments in the grain data and take no time:

| Type | Arguments | What it does |
|---|---|---|
| `0x0A` | s16 ducker @0, s16 channel that triggers it @2, s32 mask @4, s32 level @8, s32 time down @12, s32 time up @16 | sets a ducker as command `0x60` does ([20-voices.md](20-voices.md)); -1 for the channel switches it off. A number outside 0 to 3 does nothing. It stays set when the sound is over |
| `0x0B` | five s32: mask of cores @0, type @4, depth @8, delay @12, feedback @16 | sets the reverb as command `0x50` does. The depth is on the scale of 1024: *depth* x 32767 / 1024. For each of the last four, -1 means what the core has now: core 1 if the mask is 2, else core 0; for the depth its left side |

**Stopping with silence** silences every sound at once, as in 3.1.3, and frees it. So no oscillator is left
after a shutdown.

**Giving way** no longer needs a release part: a sound with flag 2 that starts its own record goes on from
grain 0 as in 3.1.4, but its tones and children stay out in any case.

**Limits** do not see sounds that are being stopped ([30-sounds.md](30-sounds.md)).

**The disc** has 39 different block banks, with 13,572 sounds and 109,536 grains: the types of *Sly 2* and
`0x23` and `0x24` (4 each); 6 of type `0x2B`, 43 of `0x09`. None has `0x0A` or `0x0B`. Some 2,000 tones have
flag 0x40, which this driver does not read.
