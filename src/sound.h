/* SPDX-License-Identifier: MIT */
#ifndef SOUND_H
#define SOUND_H

#include "snd989.h"
#include "voice.h"

enum sound_type {
    SOUND_TONE, SOUND_SEQUENCE, SOUND_GROUP,
    SOUND_PART,                 /* a sequence of a group; the game has no handles for them */
    SOUND_STREAM, SOUND_BLOCK, SOUND_TYPES
};
enum { HANDLE_TYPE_SHIFT = 24, HANDLE_TYPE_MASK = 31, HANDLE_PLACE_SHIFT = 16, HANDLE_PLACE_MASK = 255 };

struct ramp;

/* What all types of sounds have in common; each has its own structure that begins with this. */
struct sound {
    struct sound *next, *prev;          /* the playing sounds, in the order in which they were started */
    struct sound *follower, *leader;    /* its neighbors in the row of its family */
    struct ramp *ramps;
    u32 handle;
    const void *record;                 /* of the bank */
    u8 type, channel;
    bool paused, stopping;
    bool was_behind;                    /* another one of its family, and fades away without it */
    bool ends_pass;                     /* no sound has its turn after it in this tick */
    s16 volume;                         /* 0 to 127 */
    s16 pan;
    s16 modifier;                       /* added to the note, 1/128 of a semitone */
    s16 ramp_base;                      /* what a ramp's goal of 1024 stands for */
};

/* What a type of sound does its own way. A NULL is for what it does not do at all. */
struct sound_class {
    /* The work of a tick, also when it is paused. Returns true when the sound has ended. */
    bool (*step)(struct sound *);
    /* Ends it, with its voices' releases or without; it calls sound_end when nothing goes on. */
    void (*stop)(struct sound *, bool silence);
    void (*pause)(struct sound *);
    void (*resume)(struct sound *);
    void (*set_volume_pan)(struct sound *, s32 volume, s32 pan);
    void (*set_modifier)(struct sound *, s16 modifier);
    void (*set_bend)(struct sound *, s16 bend);
    void (*set_note)(struct sound *, s32 note);
    s32 (*get_note)(const struct sound *);
    s32 (*get_bend)(const struct sound *);
    void (*voice_lost)(struct sound *, struct voice *);
};
extern const struct sound_class sequence_class, group_class, stream_class, block_class;
const struct sound_class *class_of(const struct sound *s);

/* Sounds of a type live in an array of structures. */
void sound_pool_set(enum sound_type type, void *sounds, u32 count, size_t size);
/* The sound of a handle, NULL when it does not play any more. */
struct sound *sound_find(u32 handle);
static inline bool sound_plays(const struct sound *s) { return s->handle & SND_HANDLE_PLAYING; }
/* The first place of a pool without a playing sound, or NULL. */
struct sound *sound_find_place(enum sound_type type);
/* Clears it but for its number. */
void sound_clear(struct sound *s);
/* Both */
struct sound *sound_take_place(enum sound_type type);

void sounds_reset(void);
void music_reset(void);
void blocks_reset(void);
void sounds_tick(void);

/* A sound is entered when it is ready to play, at the end of the row, and gets its handle. */
void sound_new_handle(struct sound *s);
void sound_enter(struct sound *s);
/* The one that has begun to play last, or NULL */
struct sound *sound_last(void);
/* The one that has begun to play first, or NULL */
struct sound *sound_first(void);
/* Takes it out of all lists. Its handle is stale then. */
void sound_end(struct sound *s);
/* Without followers, only this one of its family. */
void sound_stop(struct sound *s, bool silence, bool followers);
void sound_add_follower(struct sound *leader, struct sound *s);
/* Its neighbors are joined. */
void sound_leave_family(struct sound *s);
/* What pausing and continuing are to a type whose voices do all of its sound. */
void sound_pause_voices(struct sound *s);
void sound_resume_voices(struct sound *s);
void sound_voice_lost(struct sound *owner, struct voice *v);

/* Stops the sounds of the volume channels in a mask, with those behind them in their families. */
void sounds_stop_channels(u32 channels);

/* Stops the sounds that play from a record. */
void sounds_stop_of_record(const void *record, bool silence);
/* Whether a sound plays, and whether one does whose record lies between the two. */
bool any_sound_plays(void);
bool any_sound_plays_of(const void *from, const void *end);
/* For commands that change a sound's voices: holds the tick and finds the sound, whose handle may have become
 * stale when a call had to wait for the voice lock. */
struct sound_change {
    struct sound *sound;
    enum voice_call call;
};
struct sound_change sound_begin_change(u32 handle);
void sound_end_change(struct sound_change change);

/* Goes through the playing sounds. Any of them may end, and new ones start, before the next is asked for. */
struct sound_walk {
    struct sound *at; /* the last one, or the one before it if that has ended; NULL at first */
    struct sound_walk *outer;
    u32 steps;
};
void sound_walk_start(struct sound_walk *walk);
struct sound *sound_walk_next(struct sound_walk *walk);
void sound_walk_end(struct sound_walk *walk);

/* What a volume of the game makes of one on the scale of 127: SND_VOLUME_KEEP leaves it, a negative one is
 * the volume itself. */
s32 sound_new_volume(const struct sound *s, s32 volume, s32 base);

/* The command that sets several things at once; `what` is a mask of SND_SET_... */
u32 sound_set_several(u32 handle, u32 what, s32 volume, s32 pan, s16 modifier, s16 bend);

/* The note, with the fine note, that is split as the game's words are. */
static inline s8 note_of(s32 value) { return value / 128; }
static inline s8 fine_of(s32 value) { return value % 128; }

#endif
