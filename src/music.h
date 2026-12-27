/* SPDX-License-Identifier: MIT */
#ifndef MUSIC_H
#define MUSIC_H

#include "bank.h"

enum { MIDI_CHANNELS = 16 };

struct sequence_block;

/* What an event did to its sequence */
enum event_result { EVENT_DONE, EVENT_ENDS_SEQUENCE };

/* A playing sequence */
struct sequence {
    struct sound sound;
    const struct sequence_block *block;
    const struct music_bank *bank;          /* of its instruments; a bank select changes it */
    const u8 *position;                     /* in the events */
    u32 tempo;                              /* microseconds per quarter note */
    s32 countdown;                          /* ticks until the next event, -1 before the first tick */
    s32 pulses_per_tick, carry;             /* in hundredths */
    u16 sustained;                          /* a bit for each channel */
    u8 status;                              /* of the last event, for those without one */
    u8 repeats;                             /* 0 for without end */
    bool has_time;                          /* since it was last at the beginning */
    s16 bends[MIDI_CHANNELS];
    u8 programs[MIDI_CHANNELS], volumes[MIDI_CHANNELS], pans[MIDI_CHANNELS];
};

struct sequence_block {
    struct music_block head;
    u32 bank_id;
    struct music_bank *bank;                /* the driver's, as `next` */
    u8 *events;
    u32 unused_1;
    u32 tempo;
    s16 pulses_per_quarter;
    u16 unused_2;
};

u32 sequence_play(const struct music_record *record, s32 volume, s32 pan, s16 modifier);

#endif
