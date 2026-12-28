/* SPDX-License-Identifier: MIT */
#ifndef MUSIC_H
#define MUSIC_H

#include "bank.h"

enum { MIDI_CHANNELS = 16, GROUP_REGISTERS = 16, GROUP_MACROS = 16, GROUP_FILTERS = 16 };
enum { REGISTER_MAX = 127 };

struct sequence_block;
struct group;

/* What a script did to the sequence that runs it */
enum event_result { EVENT_DONE, EVENT_ENDS_SEQUENCE };

/* A playing sequence. Those of a group lie in the bank, in the room that the file has for them. */
struct sequence {
    struct sound sound;
    const struct sequence_block *block;
    struct group *group;                    /* NULL for one that was started alone */
    const struct music_bank *bank;          /* of its instruments; a bank select changes it */
    const u8 *position;                     /* in the events */
    u32 tempo;                              /* microseconds per quarter note */
    s32 countdown;                          /* ticks until the next event, -1 before the first tick */
    s32 pulses_per_tick, carry;             /* in hundredths */
    u16 sustained, muted;                   /* a bit for each channel */
    u8 status;                              /* of the last event, for those without one */
    u8 repeats;                             /* 0 for without end */
    bool has_time;                          /* since it was last at the beginning */
    s16 bends[MIDI_CHANNELS];
    u8 programs[MIDI_CHANNELS], volumes[MIDI_CHANNELS], pans[MIDI_CHANNELS];
};

struct sequence_block {
    struct music_block head;
    u32 bank_id;
    struct music_bank *bank;                /* the driver's, as `next` and what the file has room for below */
    u8 *events;
    u32 unused_1;
    u32 tempo;
    s16 pulses_per_quarter;
    u16 unused_2;
    u32 handle;                             /* its type tells silent parts from others */
    struct sequence part;                   /* when it plays as a part of a group */
};
enum { SEQUENCE_STATE_ROOM = 176 };
_Static_assert(offsetof(struct sequence_block, part) == 0x2C, "as in the file");
_Static_assert(sizeof(struct sequence) <= SEQUENCE_STATE_ROOM,
               "a part's state fits into its place in the file");

struct group_block {
    struct music_block head;
    struct sequence_block *parts[];
};

struct group {
    struct sound sound;
    struct group_block *block;
    s8 registers[GROUP_REGISTERS];
    const u8 *macros[GROUP_MACROS];         /* first operation; NULL for one that is not defined */
    const u8 *filters[GROUP_FILTERS];
};

u32 sequence_play(const struct music_record *record, s32 volume, s32 pan, s16 modifier);
u32 group_play(const struct music_record *record, s32 volume, s32 pan, s16 modifier);

/* Starts a part as one that `from` asks for: it takes over the volume and so on. */
void part_start(struct group *g, s32 number, const struct sound *from);
bool part_plays(const struct sequence_block *part);

/* Runs a script from its first operation on; *position is left after its end. */
enum event_result script_run(struct sequence *q, const u8 **position);

/* All of a group's registers; those of the game's own numbers are in snd989.h. */
void music_set_registers(u32 handle, const s8 *values);

/* Functions of the library that do one thing to a part of a group that plays. They get the address of the
 * part's `handle` in the bank. */
void snd_music_note_on(void *part);
void snd_music_note_off(void *part);
void snd_music_bend(void *part);
void snd_music_let_go(void *part);
void snd_music_reset_channels(void *part);

static inline struct group *group_of(struct sound *s) { return (struct group *)s; }

#endif
