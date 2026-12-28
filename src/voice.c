/* SPDX-License-Identifier: MIT
 *
 * The 48 voices of the sound chip: who has them, and what is written to them. */
#include "voice.h"

#include "error.h"
#include "interrupts.h"
#include "sound.h"
#include "thread.h"
#include "tick.h"

enum { SILENT_CHECKS = 4 };             /* readings in a row of an envelope of 0 that end a voice */

struct voice voices[VOICES];

static struct voice *first_playing, *last_playing;
static u32 pending_on[CORES], pending_off[CORES];
static u32 reverb_marks[CORES];

/* The voices each channel may use, both included */
enum { RANGED_CHANNELS = NO_CHANNEL + 1 };
static struct {
    s8 first, last;
} ranges[RANGED_CHANNELS];

/* Among the threads that change voices; the tick is held meanwhile. */
static int change_semaphore;

/* The lock of the game and of other modules */
enum { MOST_WAITERS = 64 };             /* threads that wait for it */
static volatile bool locked;
static volatile s32 lock_waiters;
static volatile u32 refusals;           /* how often all that waited were sent away */
static volatile s32 leaving;            /* those of them that are still on their way out */
static volatile int lock_owner;         /* the thread that has taken it last, 0 when it is free */
static int lock_semaphore;

/* The locks */

void voices_lock(void)
{
    if (tick_runs)
        return;
    tick_hold();
    WaitSema(change_semaphore);
}

void voices_unlock(void)
{
    if (tick_runs)
        return;
    SignalSema(change_semaphore);
    tick_release();
}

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

/* Masks */

struct voice *mask_next(const u32 mask[CORES], const struct voice *after)
{
    int number = after ? voice_number(after) + 1 : 0;

    for (; number < CORE_VOICES; number++) {
        u32 rest = mask[0] >> number;
        if (!rest) {
            number = CORE_VOICES;
            break;
        }
        if (rest & 1)
            return &voices[number];
    }
    for (; number < VOICES; number++) {
        u32 rest = mask[1] >> (number - CORE_VOICES);
        if (!rest)
            break;
        if (rest & 1)
            return &voices[number];
    }
    return NULL;
}

/* The pool */

struct voice *voices_first_playing(void) { return first_playing; }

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
        change_semaphore = sema_make(1);
    }
    /* A stream that starts on a voice shows what the last sound left there, also after a restart. */
    for (struct voice *v = voices; v < voices + VOICES; v++)
        *v = (struct voice){.pair = v->pair};
    first_playing = last_playing = NULL;
    for (int core = 0; core < CORES; core++)
        pending_on[core] = pending_off[core] = reverb_marks[core] = 0;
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

void snd_feed_reverb(s32 on)
{
    enum { CORE_0_TO_REVERB = 3 };
    u16 mix = sceSdGetParam(SD_MMIX | 1);

    sceSdSetParam(SD_MMIX | 1, on ? mix | CORE_0_TO_REVERB : mix & ~CORE_0_TO_REVERB);
}

void snd_split_cores(s32 split, s32 feed_reverb)
{
    enum { MUSIC_CHANNEL = 1 };

    snd_feed_reverb(feed_reverb);
    if (split == 1) {
        set_all_ranges(CORE_VOICES, VOICES - 1);
        snd_set_voice_range(MUSIC_CHANNEL, 0, CORE_VOICES - 1);
    } else {
        set_all_ranges(0, VOICES - 1);
    }
}

static void list_remove(struct voice *v)
{
    if (v->prev)
        v->prev->next = v->next;
    else
        first_playing = v->next;
    if (v->next)
        v->next->prev = v->prev;
    else
        last_playing = v->prev;
}

/* From here on the voice is played and its end looked for. */
static void enter_playing(struct voice *v)
{
    if (v->state == VOICE_PLAYING) {
        report_error(ERR_VOICE_TWICE);
        list_remove(v);
    }
    v->state = VOICE_PLAYING;
    v->in_release = false;
    v->silent_checks = SILENT_CHECKS;
    v->next = NULL;
    v->prev = last_playing;
    if (last_playing)
        last_playing->next = v;
    else
        first_playing = v;
    last_playing = v;
}

void voice_free(struct voice *v)
{
    if (v->state == VOICE_PLAYING)
        list_remove(v);
    v->state = VOICE_FREE;
    v->owner = NULL;                /* the memory of streams goes away with them */
}

static bool voice_is_free(const struct voice *v) { return v->state == VOICE_FREE; }

/* Tells the owner that the voice is not its any more. */
static void leave_owner(struct voice *v)
{
    if (v->owner)
        sound_voice_lost(v->owner, v);
}

/* The voice that is the least loss, by priority and age, or NULL if all are too important. */
static struct voice *find_victim(s32 first, s32 last, s32 priority)
{
    struct voice *best = &voices[first];

    for (struct voice *v = best + 1; v <= &voices[last]; v++) {
        if (v->state == VOICE_RESERVED)
            continue;
        if (v->priority < best->priority ||
            (v->priority == best->priority && v->start_tick < best->start_tick))
            best = v;
    }
    if (best->priority > priority || best->priority >= PRIORITY_SAFE || best->state == VOICE_RESERVED)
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
        leave_owner(v);
        voice_free(v);
    }
    v->owner = NULL;
    v->state = VOICE_ALLOCATED;
    v->start_tick = tick_count;
    v->priority = priority;
    v->channel = channel;
    return v;
}

s32 snd_reserve_voice(s32 channel, s32 priority)
{
    struct voice *v;

    tick_hold();
    v = voice_allocate(channel, priority);
    if (v)
        v->state = VOICE_RESERVED;
    tick_release();
    return v ? voice_number(v) : -1;
}

void snd_free_voice(s32 number)
{
    /* It may have been stolen or silenced, and be another's now. */
    if (snd_voice_state(number) != VOICE_RESERVED)
        return;
    tick_hold();
    voice_free(&voices[number]);
    tick_release();
}

s32 snd_voice_state(s32 number) { return number >= 0 && number < VOICES ? voices[number].state : VOICE_FREE; }

/* Registers */

void voice_write_volume_pair(const struct voice *v, u16 left, u16 right)
{
    u16 entry = voice_entry(v);

    sceSdSetParam(SD_VOLL | entry, left);
    sceSdSetParam(SD_VOLR | entry, right);
}

void voice_write_volume(const struct voice *v)
{
    voice_write_volume_pair(v, volume_register(v->pair.left, v->channel),
                            volume_register(v->pair.right, v->channel));
}

void voice_write_pitch_value(const struct voice *v, u16 pitch)
{
    sceSdSetParam(SD_PITCH | voice_entry(v), pitch);
}

void voice_write_pitch_at(const struct voice *v, s8 note, s8 fine)
{
    s32 range = v->bend < 0 ? v->bend_down : v->bend_up;
    s32 bend = v->bend * range * 128 / (v->bend < 0 ? 32768 : 32767);
    s32 total = note * 128 + fine + v->modifier + bend;
    /* The center note keeps its 8 bits, so -128 stays what it is. */
    u32 pitch = sceSdNote2Pitch((s8)abs_s32(v->center_note), v->center_fine, total / 128, total % 128);

    if (v->center_note >= 0)
        pitch = pitch * 44100 / 48000;
    voice_write_pitch_value(v, pitch);
}

void voice_write_silence(const struct voice *v)
{
    voice_write_volume_pair(v, 0, 0);
    voice_write_pitch_value(v, 0);
}

void voice_join_dry_mix(const struct voice *v)
{
    int core = voice_core(v);
    u32 bit = voice_bit(v);

    sceSdSetSwitch(SD_VMIXL | core, sceSdGetSwitch(SD_VMIXL | core) | bit);
    sceSdSetSwitch(SD_VMIXR | core, sceSdGetSwitch(SD_VMIXR | core) | bit);
}

/* Starting and stopping */

void voice_set_tone(struct voice *v, const struct tone *tone)
{
    v->center_note = tone->center_note;
    v->center_fine = tone->center_fine;
    v->bend_down = tone->bend_down;
    v->bend_up = tone->bend_up;
    v->tone_volume = tone->volume;
    v->program_volume = FULL_VOLUME;
    v->tone_pan = tone->pan;
    v->tone_priority = tone->priority;
    v->tone_flags = tone->flags;
    /* A new level keeps the signs of the last one, and this is the first. */
    v->pair.left = v->pair.right = 0;
}

void voice_queue_key_on_only(struct voice *v) { mask_add(pending_on, v); }

void voice_queue_key_on(struct voice *v, bool reverb)
{
    if (reverb)
        mask_add(reverb_marks, v);
    else
        mask_remove(reverb_marks, v);
    voice_queue_key_on_only(v);
}

void voice_queue_key_off(struct voice *v)
{
    mask_remove(pending_on, v);
    mask_add(pending_off, v);
}

void voice_start(struct voice *v, struct sound *owner, const struct tone *tone)
{
    u16 entry = voice_entry(v);

    voice_write_volume(v);
    voice_join_dry_mix(v);
    voice_write_pitch(v);
    sceSdSetAddr(SD_SSA | entry, tone->sample);
    sceSdSetParam(SD_ADSR1 | entry, tone->adsr1);
    sceSdSetParam(SD_ADSR2 | entry, tone->adsr2);
    voice_queue_key_on(v, tone->flags & TONE_REVERB);
    v->owner = owner;
    v->start_tick = tick_count;
    enter_playing(v);
}

void voice_stop(struct voice *v)
{
    v->in_release = true;
    voice_queue_key_off(v);
    leave_owner(v);
}

void voice_let_go(struct voice *v)
{
    v->owner = NULL;
    v->priority = 0;
    enter_playing(v);
    voice_stop(v);
}

void voices_silence(const u32 mask[CORES])
{
    FOR_EACH_VOICE (v, mask) {
        leave_owner(v);
        if (v->state == VOICE_PLAYING || v->priority != PRIORITY_KEPT)
            voice_free(v);
        voice_write_volume_pair(v, 0, 0);
        voice_queue_key_off(v);
    }
}

void voices_end(const u32 mask[CORES], bool silence)
{
    if (silence)
        voices_silence(mask);
    else
        FOR_EACH_VOICE (v, mask)
            voice_stop(v);
}

/* The tick */

void voices_find_ended(void)
{
    struct voice *next;

    for (struct voice *v = first_playing; v; v = next) {
        next = v->next;
        if (mask_has(pending_on, v))
            continue;
        if (sceSdGetParam(SD_ENVX | voice_entry(v))) {
            v->silent_checks = SILENT_CHECKS;
        } else if (v->last_key == KEY_OFF) {
            leave_owner(v);
            voice_free(v);
            v->last_key = KEY_NONE;
        } else if (v->last_key == KEY_ON && --v->silent_checks == 0) {
            v->silent_checks = SILENT_CHECKS;
            voice_stop(v);
        }
    }
}

void voices_send_key_offs(void)
{
    if (mask_is_empty(pending_off))
        return;
    for (int core = 0; core < CORES; core++)
        sceSdSetSwitch(SD_KOFF | core, pending_off[core]);
    FOR_EACH_PENDING_VOICE (v, pending_off)
        v->last_key = KEY_OFF;
    pending_off[0] = pending_off[1] = 0;
}

void voices_send_key_ons(void)
{
    if (mask_is_empty(pending_on))
        return;
    for (int core = 0; core < CORES; core++) {
        sceSdSetSwitch(SD_VMIXEL | core, reverb_marks[core]);
        sceSdSetSwitch(SD_VMIXER | core, reverb_marks[core]);
    }
    for (int core = 0; core < CORES; core++)
        sceSdSetSwitch(SD_KON | core, pending_on[core]);
    FOR_EACH_PENDING_VOICE (v, pending_on)
        v->last_key = KEY_ON;
    pending_on[0] = pending_on[1] = 0;
}

/* Groups of voices */

void voices_pause(const struct sound *owner)
{
    for (struct voice *v = voices; v < voices + VOICES; v++)
        if (!voice_is_free(v) && v->owner == owner)
            voice_write_silence(v);
}

void voices_continue(const struct sound *owner)
{
    for (struct voice *v = voices; v < voices + VOICES; v++)
        if (!voice_is_free(v) && v->owner == owner) {
            voice_write_volume(v);
            voice_write_pitch(v);
        }
}

void voices_disown(const struct sound *owner)
{
    for (struct voice *v = voices; v < voices + VOICES; v++)
        if (v->owner == owner)
            v->owner = NULL;
}

static bool has_sound(const struct voice *v) { return v->state == VOICE_PLAYING || v->state == VOICE_STREAM; }

void voices_write_channel_volumes(u32 channels)
{
    voices_lock();
    for (struct voice *v = voices; v < voices + VOICES; v++)
        if (has_sound(v) && channels >> v->channel & 1)
            voice_write_volume(v);
    voices_unlock();
}

u32 voices_active_channels(void)
{
    u32 channels = 0;

    for (const struct voice *v = voices; v < voices + VOICES; v++)
        if (has_sound(v))
            channels |= 1u << v->channel;
    return channels;
}

u32 voices_in_use(int core)
{
    u32 mask = 0;

    for (int i = 0; i < CORE_VOICES; i++)
        if (!voice_is_free(&voices[core * CORE_VOICES + i]))
            mask |= 1u << i;
    return mask;
}

/* Keys pressed from outside */

void snd_key_on(s32 core, s32 voice, s32 reverb)
{
    voice_queue_key_on(&voices[core * CORE_VOICES + voice], reverb);
}

void snd_key_off(s32 core, s32 voice)
{
    struct voice *v = &voices[core * CORE_VOICES + voice];

    /* The sound that plays on a voice has to hear of it. */
    if (v->state == VOICE_PLAYING && v->owner)
        voice_stop(v);
    else
        voice_queue_key_off(v);
}
