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
static struct voice *noises[CORES];     /* the last voice of each core that noise has got, until it is free */
static s32 noise_priorities[CORES];     /* what they have started with; a new volume does not change it */

/* The voices each channel may use, both included */
enum { RANGED_CHANNELS = NO_CHANNEL + 1 };
static struct {
    s8 first, last;
} ranges[RANGED_CHANNELS];

/* The lock of the game and of other modules. It belongs to a thread, which has to release it as often as it
 * has taken it. */
static volatile s32 lock_depth;
static volatile int lock_thread;        /* 0 on its way to one that waits for it */
static volatile s32 lock_waiters;
static volatile s32 waiting_calls;      /* for it, the driver's functions and export 71 */
static volatile bool closing;           /* the driver shuts down */
static int lock_semaphore;
static int turn_semaphore;              /* of the driver's functions that wait for it */

/* The lock */

static bool have_lock(void) { return lock_depth > 0 && lock_thread == GetThreadId(); }
bool voices_are_locked(void) { return lock_depth > 0 && lock_thread != GetThreadId(); }

void voices_lock(void) { tick_hold_inside(); }
void voices_unlock(void) { tick_release(); }

static void count_waiting_call(s32 change)
{
    int state;

    CpuSuspendIntr(&state);
    waiting_calls += change;
    CpuResumeIntr(state);
}

s32 snd_lock_voices(s32 wait, u32 mark)
{
    int state, error, self = GetThreadId();
    bool interrupts_were_off = CpuSuspendIntr(&state) == KE_CPUDI, taken = !lock_depth || lock_thread == self;

    if (taken) {
        lock_depth++;
        lock_thread = self;
    } else if (wait && !interrupts_were_off) {
        lock_waiters++;
        waiting_calls++;
    }
    CpuResumeIntr(state);
    if (wait && interrupts_were_off)
        report_error_with(ERR_WAIT_IN_INTERRUPT, mark, 0, 0, 0);
    if (taken || !wait || interrupts_were_off)
        return taken;
    /* The lock is handed over: it stays taken when it is given to a thread that waits. */
    error = WaitSema(lock_semaphore);
    if (error)
        report_error_with(ERR_LOCK_WAIT, error, 0, 0, 0);
    lock_thread = self;
    taken = !closing;
    if (!taken)
        snd_unlock_voices();
    count_waiting_call(-1);
    return taken;
}

/* Whoever has the lock may use the driver's functions, so the tick can not be held for the time of waiting. The
 * first call that waits keeps its place all the same, because the others wait for their turn behind it, the most
 * urgent in front. It holds the tick before it gives the lock back, so that nobody comes in between. */
bool voices_wait_for_lock(void)
{
    bool taken;

    if (!voices_are_locked() || !tick_is_held_once())
        return false;
    count_waiting_call(1);
    tick_release();
    WaitSema(turn_semaphore);
    taken = snd_lock_voices(true, 0);
    tick_hold_inside();
    if (taken)
        snd_unlock_voices();
    SignalSema(turn_semaphore);
    count_waiting_call(-1);
    return true;
}

bool voices_closing(void) { return closing; }
bool voices_get_ready(void) { return !voices_wait_for_lock() || !closing; }

/* The calls that wait come back without having done anything, since nobody may be left who gives the lock back. */
void voices_close(void)
{
    if (!have_lock()) {
        WaitSema(turn_semaphore);
        snd_lock_voices(true, 0);
        SignalSema(turn_semaphore);
    }
    closing = true;
    while (have_lock())         /* it counts */
        snd_unlock_voices();
    while (waiting_calls)
        DelayThread(SLOW_POLL);
    closing = false;
}

void snd_unlock_voices(void)
{
    int state;
    bool hand_over;

    if (!have_lock()) {
        report_error(ERR_LOCK_NOT_TAKEN);
        return;
    }
    if (lock_depth > 1) {
        lock_depth--;
        return;
    }
    CpuSuspendIntr(&state);
    hand_over = lock_waiters > 0;
    if (hand_over)
        lock_waiters--;
    lock_depth = hand_over;
    lock_thread = 0;
    CpuResumeIntr(state);
    /* This does not work with interrupts off. The lock is free then, and who waits is woken by the next
     * release. */
    if (hand_over && SignalSema(lock_semaphore)) {
        CpuSuspendIntr(&state);
        lock_waiters++;
        lock_depth = 0;
        CpuResumeIntr(state);
    }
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
        lock_semaphore = sema_make(0);
        turn_semaphore = sema_make_by_priority(1);
    }
    /* A stream that starts on a voice shows what the last sound left there, also after a restart. */
    for (struct voice *v = voices; v < voices + VOICES; v++)
        *v = (struct voice){.pair = v->pair};
    first_playing = last_playing = NULL;
    noises[0] = noises[1] = NULL;
    for (int core = 0; core < CORES; core++)
        pending_on[core] = pending_off[core] = reverb_marks[core] = 0;
    set_all_ranges(0, VOICES - 1);
    lock_depth = 0;
    lock_waiters = 0;
}

void snd_set_voice_range(s32 channel, s32 first, s32 last)
{
    if (channel < 0 || channel >= RANGED_CHANNELS)
        return;
    ranges[channel].first = max_s32(first, 0);
    ranges[channel].last = min_s32(last, VOICES - 1);
}

int voices_core_of_channel(s32 channel)
{
    u32 place = min_u32(channel, NO_CHANNEL);
    int first = ranges[place].first / CORE_VOICES;

    return first == ranges[place].last / CORE_VOICES ? first : NO_CORE;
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
    if (noises[voice_core(v)] == v)
        noises[voice_core(v)] = NULL;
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

static bool is_protected(const struct voice *v)
{
    return v->state == VOICE_RESERVED || v->tone_flags & TONE_KEPT;
}

/* The voice that is the least loss, by priority and age, or NULL if all are too important. A protected one at
 * the beginning is the measure for the others too, as in the original. */
static struct voice *find_victim(s32 first, s32 last, s32 priority)
{
    struct voice *best = &voices[first];

    for (struct voice *v = best + 1; v <= &voices[last]; v++) {
        if (is_protected(v))
            continue;
        if (v->priority < best->priority ||
            (v->priority == best->priority && v->start_tick < best->start_tick))
            best = v;
    }
    if (best->priority > priority || best->priority >= PRIORITY_SAFE || is_protected(best))
        return NULL;
    return best;
}

/* Sets or clears the bit of a voice in a switch of its core. */
static void switch_voice(u16 entry, const struct voice *v, bool on)
{
    u32 mask;

    entry |= voice_core(v);
    mask = sceSdGetSwitch(entry);
    sceSdSetSwitch(entry, on ? mask | voice_bit(v) : mask & ~voice_bit(v));
}

/* What a voice has played is not to be heard on until the new key-on. */
static void quiet(const struct voice *v, bool noise)
{
    voice_write_volume_pair(v, 0, 0);
    switch_voice(SD_NON, v, noise);
}

static struct voice *allocate_among(s32 first, s32 last, s32 channel, s32 priority)
{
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
    v->tone_flags = 0;
    quiet(v, false);
    return v;
}

struct voice *voice_allocate(s32 channel, s32 priority)
{
    u32 place = min_u32(channel, NO_CHANNEL);
    return allocate_among(ranges[place].first, ranges[place].last, channel, priority);
}

/* The clock of the noise is one for a core. So only one that is more important than the last can have it,
 * which then goes on with the new clock. One of a priority below 0 is not even as important as none. */
static struct voice *allocate_noise(s32 channel, s32 priority)
{
    u32 place = min_u32(channel, NO_CHANNEL);

    for (int core = 0; core < CORES; core++) {
        s32 first = max_s32(ranges[place].first, core * CORE_VOICES);
        s32 last = min_s32(ranges[place].last, core * CORE_VOICES + CORE_VOICES - 1);
        const struct voice *old = noises[core];
        struct voice *v;

        if (first > last || (old ? noise_priorities[core] : -1) >= priority || (old && is_protected(old)))
            continue;
        v = allocate_among(first, last, channel, priority);
        if (v) {
            quiet(v, true);
            noises[core] = v;
            noise_priorities[core] = priority;
            return v;
        }
    }
    return NULL;
}

struct voice *voice_allocate_tone(s32 channel, s32 priority, u32 flags)
{
    return flags & TONE_NOISE ? allocate_noise(channel, priority) : voice_allocate(channel, priority);
}

s32 snd_reserve_voice(s32 channel, s32 priority)
{
    struct voice *v;

    if (!tick_hold())
        return -1;
    v = voice_allocate(channel, priority);
    if (v)
        v->state = VOICE_RESERVED;
    tick_release();
    return v ? voice_number(v) : -1;
}

void snd_free_voice(s32 number)
{
    /* It may have been stolen or silenced, and be another's now. */
    if (snd_voice_state(number) != VOICE_RESERVED || !tick_hold())
        return;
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

void voice_write_noise_clock(const struct voice *v)
{
    enum { BEND_RANGE = 32, CLOCK_MAX = 63 };
    s32 clock = v->center_note + v->bend * BEND_RANGE / 32767;

    sceSdSetCoreAttr(SD_CORE_NOISE_CLOCK | voice_core(v), clamp_s32(clock, 0, CLOCK_MAX));
}

void voice_write_silence(const struct voice *v)
{
    voice_write_volume_pair(v, 0, 0);
    voice_write_pitch_value(v, 0);
}

void voice_join_dry_mix(const struct voice *v)
{
    switch_voice(SD_VMIXL, v, true);
    switch_voice(SD_VMIXR, v, true);
}

/* Starting and stopping */

void voice_set_tone(struct voice *v, const struct tone *tone)
{
    v->center_note = tone->center_note;
    v->center_fine = tone->center_fine;
    v->bend_down = tone->bend_down;
    v->bend_up = tone->bend_up;
    v->tone_volume = tone->volume;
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

void voice_start(struct voice *v, struct sound *owner, const struct tone *tone, u32 sample)
{
    u16 entry = voice_entry(v);
    bool noise = tone->flags & TONE_NOISE;

    voice_write_volume(v);
    switch_voice(SD_VMIXL, v, !(tone->flags & TONE_NOT_DRY));
    switch_voice(SD_VMIXR, v, !(tone->flags & TONE_NOT_DRY));
    switch_voice(SD_NON, v, noise);
    if (noise) {
        voice_write_noise_clock(v);
    } else {
        voice_write_pitch(v);
        sceSdSetAddr(SD_SSA | entry, sample);
    }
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
}

void voice_let_go(struct voice *v)
{
    v->priority = 0;
    v->tone_flags = TONE_KEPT;          /* nobody can take it until it is silent */
    enter_playing(v);
    voice_stop(v);
}

static struct sound closed_and_paused = {.type = SOUND_STREAM, .paused = true};

void voices_forget_streams(void)
{
    for (struct voice *v = voices; v < voices + VOICES; v++)
        if (v->owner && v->owner->type == SOUND_STREAM)
            v->owner = v->owner->paused ? &closed_and_paused : NULL;
}

void voices_forget_paused(void)
{
    for (struct voice *v = voices; v < voices + VOICES; v++)
        if (v->owner == &closed_and_paused)
            v->owner = NULL;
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

void voices_stop(const u32 mask[CORES])
{
    FOR_EACH_VOICE (v, mask)
        voice_stop(v);
}

void voices_end(const u32 mask[CORES], bool silence)
{
    if (silence) {
        voices_silence(mask);
        return;
    }
    FOR_EACH_VOICE (v, mask) {
        voice_stop(v);
        leave_owner(v);
    }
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
            /* A sample that has run out leaves nothing to wait for. */
            v->silent_checks = SILENT_CHECKS;
            voice_stop(v);
            leave_owner(v);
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

#if MUSIC
struct voice *voices_next_of(const struct sound *owner, const struct voice *after)
{
    struct voice *v = after ? after->next : first_playing;

    while (v && v->owner != owner)
        v = v->next;
    return v;
}
#endif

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

/* Those of paused sounds have none now. */
static bool has_sound(const struct voice *v)
{
    return (v->state == VOICE_PLAYING || v->state == VOICE_STREAM) && !(v->owner && v->owner->paused);
}

void voices_write_channel_volumes(u32 channels)
{
    voices_lock();
    if (!voices_get_ready()) {
        voices_unlock();
        return;
    }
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
