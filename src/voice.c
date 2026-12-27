/* SPDX-License-Identifier: MIT
 *
 * The 48 voices of the sound chip: who has them. */
#include "voice.h"

#include "error.h"
#include "interrupts.h"
#include "thread.h"
#include "tick.h"

struct voice voices[VOICES];

/* The voices each channel may use, both included */
enum { RANGED_CHANNELS = NO_CHANNEL + 1 };
static struct {
    s8 first, last;
} ranges[RANGED_CHANNELS];

/* The lock of the game and of other modules */
enum { MOST_WAITERS = 64 };             /* threads that wait for it */
static volatile bool locked;
static volatile s32 lock_waiters;
static volatile u32 refusals;           /* how often all that waited were sent away */
static volatile s32 leaving;            /* those of them that are still on their way out */
static volatile int lock_owner;         /* the thread that has taken it last, 0 when it is free */
static int lock_semaphore;

/* The locks */

bool voices_are_locked(void) { return locked; }

static void has_left(void)
{
    int state = interrupts_off();
    leaving--;
    interrupts_back(state);
}

s32 snd_lock_voices(s32 wait)
{
    int state, error;
    u32 before;
    bool interrupts_were_off = CpuSuspendIntr(&state) == KE_CPUDI, was_locked = locked;

    locked = true;
    before = refusals;
    if (was_locked && wait)
        lock_waiters++;
    if (!was_locked)
        lock_owner = GetThreadId();
    CpuResumeIntr(state);
    if (!was_locked)
        return 1;
    if (!wait)
        return 0;
    if (interrupts_were_off)
        report_error(ERR_LOCK_INTERRUPTS);
    /* The lock is handed over: it stays taken when it is given to a thread that waits. */
    error = WaitSema(lock_semaphore);
    if (error)
        report_error_with(ERR_LOCK_WAIT, error, 0, 0, 0);
    /* The driver was shut down, and nobody has the lock. */
    if (!error && refusals != before) {
        has_left();
        return 0;
    }
    lock_owner = GetThreadId();
    return 1;
}

void snd_unlock_voices(void)
{
    int state;
    bool hand_over;

    CpuSuspendIntr(&state);
    lock_owner = 0;
    hand_over = lock_waiters > 0;
    if (hand_over)
        lock_waiters--;
    else
        locked = false;
    CpuResumeIntr(state);
    if (!hand_over)
        return;
    /* In an interrupt handler only the second call works, elsewhere only the first. In a thread that has
     * interrupts off neither does: the lock is free then, and who waits is woken by the next release. */
    if (SignalSema(lock_semaphore) && iSignalSema(lock_semaphore)) {
        CpuSuspendIntr(&state);
        lock_waiters++;
        locked = false;
        CpuResumeIntr(state);
    }
}

/* It goes on if the lock was free, or the caller, an interrupt handler, can not wait. */
static enum voice_call wait_in_line(int thread)
{
    int state = interrupts_off();
    bool was_locked = locked;
    u32 before = refusals;

    if (was_locked)
        lock_waiters++;
    interrupts_back(state);
    if (!was_locked)
        return CALL_GOES_ON;
    if (WaitSema(lock_semaphore)) {
        state = interrupts_off();
        if (lock_waiters > 0)
            lock_waiters--;
        interrupts_back(state);
        return CALL_GOES_ON;
    }
    if (refusals != before)
        return CALL_REFUSED;
    lock_owner = thread;
    return CALL_HAS_WAITED;
}

enum voice_call voices_wait_for_lock(void)
{
    int thread;
    enum voice_call call;

    if (!locked)
        return CALL_GOES_ON;
    thread = GetThreadId();
    if (thread == lock_owner || thread_is_own(thread))
        return CALL_GOES_ON;
    /* While it waits it must not hold back the ticks, which a shutdown needs. */
    tick_release();
    call = wait_in_line(thread);
    tick_hold();
    return call;
}

void voices_end_call(enum voice_call call)
{
    /* Whoever wants to can have released it meanwhile, and another can have it. */
    if (call == CALL_HAS_WAITED && lock_owner == GetThreadId())
        snd_unlock_voices();
    if (call == CALL_REFUSED)
        has_left();
}

void voices_refuse_waiting(void)
{
    int state = interrupts_off();
    s32 waiters = lock_waiters;

    lock_waiters = lock_owner = 0;
    locked = false;
    refusals++;
    leaving += waiters;
    interrupts_back(state);
    while (waiters-- > 0)
        SignalSema(lock_semaphore);
    while (leaving > 0)
        wait_a_little();
}

bool voices_lock_ends(bool sounds_play)
{
    int thread = GetThreadId();
    enum voice_call call = CALL_GOES_ON;

    if (locked && (lock_owner == thread || (thread_is_own(lock_owner) && thread_is_own(thread))))
        voices_refuse_waiting();
    if (sounds_play)
        call = wait_in_line(thread);
    voices_end_call(call);
    return call != CALL_REFUSED;
}

void voices_wake_forgotten(void)
{
    if (locked || !lock_waiters)
        return;
    locked = true;
    snd_unlock_voices();
}

/* The pool */

static void set_all_ranges(s32 first, s32 last)
{
    for (int i = 0; i < RANGED_CHANNELS; i++) {
        ranges[i].first = first;
        ranges[i].last = last;
    }
}

void voices_reset(void)
{
    if (!lock_semaphore) {
        struct sema_param lock = {.attr = SA_THPRI, .initial = 0, .max = MOST_WAITERS};
        lock_semaphore = CreateSema(&lock);
    }
    memset(voices, 0, sizeof voices);
    set_all_ranges(0, VOICES - 1);
    /* Nobody waits: a shutdown has sent them all away. */
    locked = false;
    lock_owner = 0;
}

void snd_set_voice_range(s32 channel, s32 first, s32 last)
{
    if (channel < 0 || channel >= RANGED_CHANNELS)
        return;
    ranges[channel].first = max_s32(first, 0);
    ranges[channel].last = min_s32(last, VOICES - 1);
}

void snd_split_cores(s32 split)
{
    enum { MUSIC_CHANNEL = 1 };

    if (split == 1) {
        set_all_ranges(CORE_VOICES, VOICES - 1);
        snd_set_voice_range(MUSIC_CHANNEL, 0, CORE_VOICES - 1);
    } else {
        set_all_ranges(0, VOICES - 1);
    }
}

void voice_free(struct voice *v)
{
    v->state = VOICE_FREE;
}

static bool voice_is_free(const struct voice *v) { return v->state == VOICE_FREE; }

/* The voice that is the least loss, by priority and age, or NULL if all are too important. */
static struct voice *find_victim(s32 first, s32 last, s32 priority)
{
    struct voice *best = &voices[first];

    for (struct voice *v = best + 1; v <= &voices[last]; v++) {
        if (v->priority < best->priority ||
            (v->priority == best->priority && v->start_tick < best->start_tick))
            best = v;
    }
    if (best->priority > priority || best->priority >= PRIORITY_SAFE)
        return NULL;
    return best;
}

struct voice *voice_allocate(s32 channel, s32 priority)
{
    u32 place = min_u32(channel, NO_CHANNEL);
    s32 first = ranges[place].first, last = ranges[place].last;
    struct voice *v = NULL;

    for (s32 i = first; i <= last; i++)
        if (voice_is_free(&voices[i])) {
            v = &voices[i];
            break;
        }
    if (!v) {
        v = find_victim(first, last, priority);
        if (!v)
            return NULL;
        voice_free(v);
    }
    v->state = VOICE_ALLOCATED;
    v->start_tick = tick_count;
    v->priority = priority;
    return v;
}

s32 snd_reserve_voice(s32 channel, s32 priority)
{
    struct voice *v;

    tick_hold();
    v = voice_allocate(channel, priority);
    /* The first voice keeps the state of one that is just being started, which other modules can see. */
    if (v && v != voices)
        v->state = VOICE_RESERVED;
    tick_release();
    return v ? voice_number(v) : -1;
}

void snd_free_voice(s32 number)
{
    /* It may have been stolen or silenced, and be another's now. */
    if (snd_voice_state(number) != (number ? VOICE_RESERVED : VOICE_ALLOCATED))
        return;
    tick_hold();
    voice_free(&voices[number]);
    tick_release();
}

s32 snd_voice_state(s32 number) { return number >= 0 && number < VOICES ? voices[number].state : VOICE_FREE; }

/* Groups of voices */

u32 voices_in_use(int core)
{
    u32 mask = 0;

    for (int i = 0; i < CORE_VOICES; i++)
        if (!voice_is_free(&voices[core * CORE_VOICES + i]))
            mask |= 1u << i;
    return mask;
}
