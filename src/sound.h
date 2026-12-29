/* SPDX-License-Identifier: MIT */
#ifndef SOUND_H
#define SOUND_H

#include "snd989.h"
#include "voice.h"

/* As handles have them. The one before these was for tones. Without music there are only streams and blocks. */
enum sound_type {
    SOUND_SEQUENCE = 1, SOUND_GROUP,
    SOUND_PART,                 /* a sequence of a group; the game has no handles for them */
    SOUND_STREAM, SOUND_BLOCK, SOUND_TYPES
};
enum { HANDLE_TYPE_SHIFT = 24, HANDLE_TYPE_MASK = 31, HANDLE_PLACE_SHIFT = 16, HANDLE_PLACE_MASK = 255 };

struct ramp;

/* What all types of sounds have in common; each has its own structure that begins with this. */
struct sound {
    struct sound *next, *prev;          /* the playing sounds, in the order in which they were started */
    struct sound *parent;               /* the one that has started it */
    struct sound *first_child, *sibling;    /* those it has started, the oldest first */
    struct sound *stop_next, **stop_link;   /* those that a stop has yet to come to */
    struct ramp *ramps;
    u32 handle;
    const void *record;                 /* of the bank */
    u8 type, channel;
    bool paused, stopping;
    bool stopped_again;                 /* for its class's stop: it was stopping already */
    bool ends_pass;                     /* no sound has its turn after it in this tick */
    s16 volume;                         /* 0 to 127, of block sounds 1024 for full */
    s16 pan;
    s16 modifier;                       /* added to the note, 1/128 of a semitone */
};

/* What a type of sound does its own way. A NULL is for what it does not do at all. */
struct sound_class {
    /* The work of a tick, also when it is paused. Returns true when the sound has ended. */
    bool (*step)(struct sound *);
    /* Ends it, with its voices' releases or without; it calls sound_end when nothing goes on. Those below it
     * have been stopped before. */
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
static inline bool handle_is_of_music(u32 handle)
{
    return MUSIC && (handle >> HANDLE_TYPE_SHIFT & HANDLE_TYPE_MASK) < SOUND_STREAM;
}
static inline bool sound_is_music(const struct sound *s) { return MUSIC && s->type < SOUND_STREAM; }

/* Sounds of a type live in an array of structures. */
void sound_pool_set(enum sound_type type, void *sounds, u32 count, size_t size);
/* The sound of a handle, NULL when it does not play any more. */
struct sound *sound_find(u32 handle);
/* The same for a command that changes its voices, which waits while another thread has their lock. */
struct sound *sound_find_to_change(u32 handle);
static inline bool sound_plays(const struct sound *s) { return s->handle & SND_HANDLE_PLAYING; }
/* The first place of a pool without a playing sound, or NULL. */
struct sound *sound_find_place(enum sound_type type);
/* Clears it but for its number. */
void sound_clear(struct sound *s);

void sounds_reset(void);
void blocks_reset(void);
void sounds_tick(void);

/* A sound is entered when it is ready to play, as the last one, and gets its handle. */
void sound_new_handle(struct sound *s);
void sound_enter(struct sound *s);
/* The one that has begun to play first, or NULL */
struct sound *sound_first(void);
/* Takes it out of all lists. Its handle is stale then. Its parent takes its children over, behind its own. */
void sound_end(struct sound *s);
/* Stops a sound and all below it. */
void sound_stop(struct sound *s, bool silence);
/* The same with release, but for those that are being stopped already and what is below them. */
void sound_stop_new(struct sound *s);
/* Whether s, or one above it that is not above top, is being stopped. */
bool sound_is_stopping_below(const struct sound *top, const struct sound *s);

/* Families are trees of sounds and those they start. What is done to a sound is done to all below it: the
 * oldest child first, each after what is below it, and the sound itself last. */
void sound_add_child(struct sound *parent, struct sound *s);
void sound_leave_parent(struct sound *s);
struct sound *sound_first_below(struct sound *top);
struct sound *sound_next_below(const struct sound *top, struct sound *s);
#define FOR_EACH_BELOW(s, top) \
    for (struct sound *s = sound_first_below(top); s; s = sound_next_below(top, s))
/* The other way round, a sound before those below it. After the last one comes NULL. */
struct sound *sound_next_down(const struct sound *top, struct sound *s);
/* What pausing and continuing are to a type whose voices do all of its sound. */
void sound_pause_voices(struct sound *s);
void sound_resume_voices(struct sound *s);
void sound_voice_lost(struct sound *owner, struct voice *v);

/* Stops the sounds of the volume channels in a mask, with those they have started. */
void sounds_stop_channels(u32 channels);

/* Stops the sounds that play from a record. */
void sounds_stop_of_record(const void *record, bool silence);

/* Goes through the playing sounds. Any of them may end, and new ones start, before the next is asked for. */
struct sound_walk {
    struct sound *at; /* the last one, or the one before it if that has ended; NULL at first */
    bool over;
    struct sound_walk *outer;
    u32 steps;
};
void sound_walk_start(struct sound_walk *walk);
struct sound *sound_walk_next(struct sound_walk *walk);
void sound_walk_end(struct sound_walk *walk);

/* A new volume and pan of the game's. A volume from 0 up ends a ramp, for streams also one that is kept. */
void sound_set_volume_pan(struct sound *s, s32 volume, s32 pan);
/* What a volume of the game makes of one on the scale of 127: SND_VOLUME_KEEP leaves it, a negative one is
 * the volume itself. */
s32 sound_new_volume(const struct sound *s, s32 volume, s32 base);

/* The note, with the fine note, that is split as the game's words are. */
static inline s8 note_of(s32 value) { return value / 128; }
static inline s8 fine_of(s32 value) { return value % 128; }

#endif
