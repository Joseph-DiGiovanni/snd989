/* SPDX-License-Identifier: MIT */
#ifndef VOICE_H
#define VOICE_H

#include "iop.h"
#include "volume.h"

enum { CORES = 2, BOTH_CORES = 3, CORE_VOICES = 24, VOICES = CORES * CORE_VOICES };

/* Voices with this priority are safe from others. */
enum { PRIORITY_SAFE = 126 };

enum voice_state { VOICE_FREE, VOICE_PLAYING, VOICE_ALLOCATED, VOICE_RESERVED, VOICE_STREAM };

/* A sample and how it is to sound, as banks have it */
struct tone {
    s8 priority;
    s8 volume;
    s8 center_note;         /* negative: the sample was made for 48000 Hz, else for 44100 */
    s8 center_fine;
    s16 pan;
    s8 low_note, high_note;
    s8 bend_down, bend_up;  /* semitones */
    u16 adsr1, adsr2;
    u16 flags;
    u32 sample;             /* address in the chip's memory */
    u32 number;
};
_Static_assert(sizeof(struct tone) == 24, "as in the file");

struct voice {
    u32 start_tick;
    u8 state;
    u8 priority;
};
extern struct voice voices[VOICES];

void voices_reset(void);

/* Whether the game has taken the lock that it can hold. Then nothing of the tick happens. */
bool voices_are_locked(void);

/* For a call that is about to change voices and holds the tick once. If the game or another module has the
 * lock, a call of a module waits for it, the most urgent thread first. The driver's own threads go on, among
 * them the one with the game's commands, and so does the thread that has the lock.
 * After a wait, what the call had found before may be gone, and it has the lock until it ends. It is refused
 * if the driver was shut down meanwhile: then it must not change anything. */
enum voice_call { CALL_GOES_ON, CALL_HAS_WAITED, CALL_REFUSED };
enum voice_call voices_wait_for_lock(void);
void voices_end_call(enum voice_call call);
/* Before a shutdown. The lock of whoever does that ends here, since nobody could release it later; for
 * another's it waits if there are sounds to stop. False if another shutdown has come first. */
bool voices_lock_ends(bool sounds_play);
/* Wakes all calls that wait, to be refused, and waits until they are gone. */
void voices_refuse_waiting(void);
/* In the tick: lets those go on that a release with interrupts off could not wake. */
void voices_wake_forgotten(void);

/* Takes a voice for a channel, a free one or one of another sound that is not more important. NULL if there
 * is none. */
struct voice *voice_allocate(s32 channel, s32 priority);
void voice_free(struct voice *v);

/* The voices of a core that are not free, a bit for each. */
u32 voices_in_use(int core);

static inline int voice_number(const struct voice *v) { return v - voices; }

#endif
