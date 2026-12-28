/* SPDX-License-Identifier: MIT */
#ifndef VOICE_H
#define VOICE_H

#include "iop.h"
#include "volume.h"

enum { CORES = 2, BOTH_CORES = 3, CORE_VOICES = 24, VOICES = CORES * CORE_VOICES };

/* Voices with these priorities are safe from others. Those of the ring, of streams and of the game with the
 * higher one even keep their voice when all are silenced. */
enum { FIRST_LOOP_ADDRESS = 0x5000 };   /* below all of the driver's samples, while there is no other */
enum { PRIORITY_SAFE = 126, PRIORITY_KEPT = 127 };

enum voice_state { VOICE_FREE, VOICE_PLAYING, VOICE_ALLOCATED, VOICE_RESERVED, VOICE_STREAM };

/* How far the key-off of a voice has come */
/* What has last been written for a voice of the chip, whoever had it */
enum voice_key { KEY_NONE, KEY_ON, KEY_OFF };

/* A sample and how it is to sound, as banks have it */
struct tone {
    s8 priority;
    s8 volume; /* in a block sound a negative one stands for a register or chance; so does a pan */
    s8 center_note;         /* negative: the sample was made for 48000 Hz, else for 44100 */
    s8 center_fine;
    s16 pan;
    s8 low_note, high_note;
    s8 bend_down, bend_up;  /* semitones */
    u16 adsr1, adsr2;
    u16 flags;
    u32 sample;             /* offset among the bank's samples */
    u32 number;
};
enum { TONE_REVERB = 1, TONE_PRIORITY_RULE = 6, TONE_NOISE = 8 };
_Static_assert(sizeof(struct tone) == 24, "as in the file");

/* The envelope of sounds that bring their own: full at once, and silent at once when keyed off */
enum { STEADY_ADSR1 = 0x000F, STEADY_ADSR2 = 0x1FC0 };
static inline u32 pitch_of_rate(u32 rate) { return rate * 4096 / 48000; }

struct sound;

/* What a voice needs of its tone is copied, so that it can go on when the bank has been unloaded. */
struct voice {
    struct voice *next, *prev;      /* the playing voices, in the order in which they were started */
    struct sound *owner;
    const struct sound *pause_of;   /* of a stream's voice, also when it has been let go: whose pause holds its
                                     * volume back, or NULL */
    u32 start_tick;
    struct volume_pair pair;        /* without the channel's volume */
    u8 state, last_key;
    bool in_release;
    u8 silent_checks;               /* how many more readings of a silent envelope end it */
    u8 priority, channel;
    /* pitch */
    s8 note, fine;
    s8 center_note, center_fine, bend_down, bend_up;
    s16 bend, modifier;
    /* the parts of the level that belong to the tone, and what the types of sounds keep here */
    s8 tone_volume;
    s8 program_volume;              /* music and tone sounds */
    s16 tone_pan;                   /* the program's included */
    s8 velocity;                    /* music */
    u8 midi_channel;
    bool sustained;
    s8 tone_priority;               /* block sounds */
    u8 tone_flags;
};
extern struct voice voices[VOICES];

void voices_reset(void);

/* The parts of the tick */
void voices_find_ended(void);
void voices_send_key_offs(void);
void voices_send_key_ons(void);

/* For the time of a change, against the tick and other threads. The tick itself does not need it, but may
 * call what does. */
void voices_lock(void);
void voices_unlock(void);
/* Whether the game has taken the lock that it can hold. Then nothing of the tick happens. */
bool voices_are_locked(void);
/* For a function that is to change sounds, when it has found something to change. While another thread has the lock of
 * the game it waits, and gives true: what has been looked up has to be looked up again. So the calls of other modules
 * wait after command 0x43, and the game's own commands go on. */
bool voices_wait_for_lock(void);
/* Waits in the same way. False when the driver has been shut down meanwhile: then the function is to do nothing. */
bool voices_get_ready(void);
/* Whether the driver shuts down, for a function that has waited and would look something up again */
bool voices_closing(void);
/* For the shutdown: takes the lock, by waiting for it if another thread has it, and sends all home that wait. */
void voices_close(void);
/* Whether this thread has the lock. */
bool voices_are_mine(void);

/* What follows is for whoever has the lock, or runs in the tick. */

/* Takes a voice for a channel, a free one or one of another sound that is not more important, and silences
 * it. NULL if there is none. */
struct voice *voice_allocate(s32 channel, s32 priority);
void voice_free(struct voice *v);

/* The same for a tone, whose flags may protect it from others, or want the noise of a core. */
struct voice *voice_allocate_tone(s32 channel, s32 priority, u32 flags);

/* Copies the tone's part, and sets the levels' to the tone's own. */
void voice_set_tone(struct voice *v, const struct tone *tone);
/* Writes all of the voice's registers and queues its key-on. The sample is an address in the chip's memory.
 * */
void voice_start(struct voice *v, struct sound *owner, const struct tone *tone, u32 sample);
/* Queues the key-off; the owner then does not have the voice any more. */
void voice_stop(struct voice *v);
/* A voice of a stream or the ring goes through its release like any other. */
void voice_let_go(struct voice *v);
/* Before the memory of streams goes away. Voices that still die away then keep to the pause there was, until there
 * is memory for new ones. */
void voices_forget_streams(void);
void voices_forget_paused(void);
/* Cuts voices off at once, whatever they are used for. */
void voices_silence(const u32 mask[CORES]);
/* Stops, or cuts off, the voices of a mask. */
void voices_end(const u32 mask[CORES], bool silence);

void voice_queue_key_on(struct voice *v, bool reverb);
/* This one leaves the reverb as it was with the voice's last sound. */
void voice_queue_key_on_only(struct voice *v);
void voice_queue_key_off(struct voice *v);

void voice_write_volume(const struct voice *v);
void voice_write_pitch_at(const struct voice *v, s8 note, s8 fine);
/* What noise has in place of a pitch: the clock of its core, moved by the bend. */
void voice_write_noise_clock(const struct voice *v);
static inline void voice_write_pitch(const struct voice *v) { voice_write_pitch_at(v, v->note, v->fine); }
void voice_write_pitch_value(const struct voice *v, u16 pitch);
void voice_write_silence(const struct voice *v);
void voice_join_dry_mix(const struct voice *v);
void voice_write_volume_pair(const struct voice *v, u16 left, u16 right);

/* For all voices of a sound, the ones in their release included */
void voices_pause(const struct sound *owner);
void voices_continue(const struct sound *owner);
void voices_disown(const struct sound *owner);

/* Writes the volumes of the voices of channels again, a bit for each. */
void voices_write_channel_volumes(u32 channels);
/* The channels, a bit for each, that have voices, also of paused sounds. */
u32 voices_active_channels(void);
/* The voices of a core that are not free, a bit for each. */
u32 voices_in_use(int core);

static inline int voice_number(const struct voice *v) { return v - voices; }
static inline int voice_core(const struct voice *v) { return v >= voices + CORE_VOICES; }
static inline u32 voice_bit(const struct voice *v)
{
    int number = voice_number(v);
    return 1u << (number >= CORE_VOICES ? number - CORE_VOICES : number);
}
/* What the voice adds to a register's number */
static inline u16 voice_entry(const struct voice *v)
{
    int number = voice_number(v);
    return number >= CORE_VOICES ? (number - CORE_VOICES) << 1 | 1 : number << 1;
}
static inline void mask_add(u32 mask[CORES], const struct voice *v) { mask[voice_core(v)] |= voice_bit(v); }
static inline void mask_remove(u32 mask[CORES], const struct voice *v)
{
    mask[voice_core(v)] &= ~voice_bit(v);
}
static inline bool mask_has(const u32 mask[CORES], const struct voice *v)
{
    return mask[voice_core(v)] & voice_bit(v);
}
static inline bool mask_is_empty(const u32 mask[CORES]) { return !(mask[0] | mask[1]); }

/* The start of the row of playing voices */
struct voice *voices_first_playing(void);

/* Go through the voices of a mask in rising order. The mask must not change meanwhile. The first one examines all
 * voices, as the original does for whatever is done to a sound: games can notice how long that takes. The second
 * one, for the end of a tick, goes from one to the next. */
#define FOR_EACH_VOICE(v, mask) \
    for (struct voice *v = voices; v < voices + VOICES; v++) \
        if (!mask_has(mask, v)) \
            ; \
        else
struct voice *mask_next(const u32 mask[CORES], const struct voice *after);
#define FOR_EACH_PENDING_VOICE(v, mask) \
    for (struct voice *v = mask_next(mask, NULL); v; v = mask_next(mask, v))

#endif
