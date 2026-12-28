/* SPDX-License-Identifier: MIT
 *
 * What is the same for sounds of all types: handles, the row of playing sounds, families, and the
 * commands. */
#include "sound.h"

#include "bank.h"
#include "error.h"
#include "iop.h"
#include "ramp.h"
#include "thread.h"
#include "tick.h"

static const struct sound_class *const classes[SOUND_TYPES] = {
    [SOUND_SEQUENCE] = MUSIC ? &sequence_class : NULL, [SOUND_GROUP] = MUSIC ? &group_class : NULL,
    [SOUND_PART] = MUSIC ? &sequence_class : NULL,
    [SOUND_STREAM] = &stream_class, [SOUND_BLOCK] = &block_class};

static struct {
    u8 *sounds;
    u16 count, size;
} pools[SOUND_TYPES];

static struct sound *first_sound, *last_sound;
static struct sound_walk *walks;

const struct sound_class *class_of(const struct sound *s) { return classes[s->type]; }

/* Pools and handles */

static struct sound *place(enum sound_type type, u32 index)
{
    return (struct sound *)(pools[type].sounds + index * pools[type].size);
}

void sound_pool_set(enum sound_type type, void *sounds, u32 count, size_t size)
{
    pools[type].sounds = sounds;
    pools[type].count = count;
    pools[type].size = size;
    for (u32 i = 0; i < count; i++) {
        place(type, i)->type = type;
        place(type, i)->handle = (u32)type << HANDLE_TYPE_SHIFT | i << HANDLE_PLACE_SHIFT | 1;
    }
}

void sound_new_handle(struct sound *s)
{
    s->handle = SND_HANDLE_PLAYING | (s->handle & 0xFFFF0000) | ((s->handle + 1) & 0xFFFF);
}

struct sound *sound_find_place(enum sound_type type)
{
    for (u32 i = 0; i < pools[type].count; i++)
        if (!sound_plays(place(type, i)))
            return place(type, i);
    return NULL;
}

void sound_clear(struct sound *s)
{
    u32 handle = s->handle;
    u8 type = s->type;

    memset(s, 0, sizeof *s);
    s->handle = handle;
    s->type = type;
}

struct sound *sound_take_place(enum sound_type type)
{
    struct sound *s = sound_find_place(type);

    if (s)
        sound_clear(s);
    return s;
}

/* The types that a command has a use for. Handles of others, and one that is none, are looked at only by
 * commands that do not go by the type, so that they are no errors elsewhere. */
enum {
    ANY_TYPE = 0xFF, ALL_TYPES = 0x3F, WITH_NOTE = 1 << SOUND_TONE | 1 << SOUND_BLOCK,
    WITH_MODIFIER = ALL_TYPES
};

static struct sound *find_of_types(u32 handle, u32 types)
{
    u32 type = handle >> HANDLE_TYPE_SHIFT & HANDLE_TYPE_MASK,
        index = handle >> HANDLE_PLACE_SHIFT & HANDLE_PLACE_MASK;
    struct sound *s;

    if (handle == SND_NO_HANDLE && types == ANY_TYPE) {
        report_error(ERR_HANDLE);
        return NULL;
    }
    if (type >= SOUND_TYPES || type == SOUND_PART || !classes[type] || !(types >> type & 1))
        return NULL;
    if (index >= pools[type].count) {
        report_error_with(ERR_HANDLE_PLACE, handle, 0, 0, 0);
        return NULL;
    }
    s = place(type, index);
    return s->handle == handle && sound_plays(s) ? s : NULL;
}

struct sound *sound_find(u32 handle) { return find_of_types(handle, ANY_TYPE); }

/* The row of playing sounds */

/* There are never so many. This ends a walk among sounds that start new ones all the time. */
enum { MOST_STEPS = 256 };

void sound_walk_start(struct sound_walk *walk)
{
    walk->at = NULL;
    walk->steps = 0;
    walk->outer = walks;
    walks = walk;
}

struct sound *sound_walk_next(struct sound_walk *walk)
{
    struct sound *s = walk->at ? walk->at->next : first_sound;

    if (!s || ++walk->steps > MOST_STEPS)
        return NULL;
    walk->at = s;
    return s;
}

void sound_walk_end(struct sound_walk *walk) { walks = walk->outer; }

void sound_enter(struct sound *s)
{
    s->next = NULL;
    s->prev = last_sound;
    if (last_sound)
        last_sound->next = s;
    else
        first_sound = s;
    last_sound = s;
}

struct sound *sound_last(void) { return last_sound; }
struct sound *sound_first(void) { return first_sound; }

/* What came after the one that has left last. A stop needs it, as its sound can get followers until then. */
static struct sound *left_behind;

void sound_leave_family(struct sound *s)
{
    left_behind = s->follower;
    if (s->leader)
        s->leader->follower = s->follower;
    if (s->follower)
        s->follower->leader = s->leader;
    s->leader = s->follower = NULL;
}

void sound_end(struct sound *s)
{
    s->handle &= ~SND_HANDLE_PLAYING;
    ramps_give_back(s);
    sound_leave_family(s);
    for (struct sound_walk *w = walks; w; w = w->outer)
        if (w->at == s)
            w->at = s->prev;
    if (s->prev)
        s->prev->next = s->next;
    else if (first_sound == s)
        first_sound = s->next;
    if (s->next)
        s->next->prev = s->prev;
    else if (last_sound == s)
        last_sound = s->prev;
    s->next = s->prev = NULL;
}

void sounds_reset(void)
{
    first_sound = last_sound = NULL;
    walks = NULL;
    ramps_reset();
    if (MUSIC)
        music_reset();
    blocks_reset();
}

void sounds_tick(void)
{
    struct sound_walk walk;
    struct sound *s;

    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk))) {
        bool ended = class_of(s)->step && class_of(s)->step(s), last = s->ends_pass;
        if (!ended && !s->paused && sound_plays(s))
            ended = ramps_step(s);
        /* What a sound has started goes on without it, but a group's parts can not do without the group. */
        if (ended)
            sound_stop(s, false, s->type == SOUND_GROUP);
        if (last)
            break;
    }
    sound_walk_end(&walk);
}

/* Families */

static struct sound *family_end(struct sound *s)
{
    while (s->follower)
        s = s->follower;
    return s;
}

/* The new one may bring followers of its own. */
void sound_add_follower(struct sound *leader, struct sound *s)
{
    struct sound *end = family_end(leader);

    end->follower = s;
    s->leader = end;
}

void sound_stop(struct sound *s, bool silence, bool followers)
{
    for (int steps = 0; s && steps < MOST_STEPS; steps++) {
        left_behind = s->follower;      /* for one that does not leave now */
        class_of(s)->stop(s, silence);
        s = followers ? left_behind : NULL;
    }
}

static void sound_pause_family(struct sound *s)
{
    for (; s; s = s->follower)
        class_of(s)->pause(s);
}

static void sound_continue_family(struct sound *s)
{
    for (; s; s = s->follower)
        class_of(s)->resume(s);
}

void sound_pause_voices(struct sound *s)
{
    s->paused = true;
    voices_lock();
    voices_pause(s);
    voices_unlock();
}

void sound_resume_voices(struct sound *s)
{
    s->paused = false;
    voices_lock();
    voices_continue(s);
    voices_unlock();
}

void sound_voice_lost(struct sound *owner, struct voice *v)
{
    if (class_of(owner)->voice_lost)
        class_of(owner)->voice_lost(owner, v);
}

void sounds_stop_of_record(const void *record, bool silence)
{
    struct sound_walk walk;
    struct sound *s;

    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk)))
        if (s->record == record)
            sound_stop(s, silence, true);
    sound_walk_end(&walk);
}

bool any_sound_plays(void) { return first_sound; }

bool any_sound_plays_of(const void *from, const void *end)
{
    for (const struct sound *s = first_sound; s; s = s->next)
        if ((const u8 *)s->record >= (const u8 *)from && (const u8 *)s->record < (const u8 *)end)
            return true;
    return false;
}

/* Commands */

static struct sound_change begin_change(u32 handle, u32 types)
{
    struct sound_change change = {.call = CALL_GOES_ON};

    tick_hold();
    change.sound = find_of_types(handle, types);
    if (change.sound)
        change.call = voices_wait_for_lock();
    if (change.call != CALL_GOES_ON)
        change.sound = change.call == CALL_REFUSED ? NULL : find_of_types(handle, types);
    return change;
}

struct sound_change sound_begin_change(u32 handle) { return begin_change(handle, ANY_TYPE); }

void sound_end_change(struct sound_change change)
{
    voices_end_call(change.call);
    tick_release();
}

u32 snd_play(s32 bank, s32 index, s32 volume, s32 pan, s32 modifier, s32 bend)
{
    u32 handle = 0;
    enum voice_call call;

    tick_hold();
    call = voices_wait_for_lock();
    /* The bank may have been unloaded meanwhile. */
    if (call == CALL_GOES_ON || (call == CALL_HAS_WAITED && bank_is_loaded(bank)))
        handle = bank_play((void *)bank, index, volume, pan, modifier, bend);
    voices_end_call(call);
    tick_release();
    return handle;
}

u32 snd_is_playing(u32 handle)
{
    if (handle == 0 || handle == SND_NO_HANDLE)
        return handle;
    return sound_find(handle) ? handle : 0;
}

void snd_pause(u32 handle)
{
    struct sound_change change = begin_change(handle, ALL_TYPES);
    struct sound *s = change.sound;

    if (s)
        sound_pause_family(s);
    sound_end_change(change);
}

void snd_continue(u32 handle)
{
    struct sound_change change = begin_change(handle, ALL_TYPES);
    struct sound *s = change.sound;

    if (s)
        sound_continue_family(s);
    sound_end_change(change);
}

static bool any_to_pause(u32 channels, bool paused)
{
    for (const struct sound *s = first_sound; s; s = s->next)
        if (channels >> s->channel & 1 && s->paused != paused)
            return true;
    return false;
}

static void set_channels_paused(u32 channels, bool paused)
{
    struct sound_walk walk;
    struct sound *s;
    enum voice_call call;

    tick_hold();
    call = any_to_pause(channels, paused) ? voices_wait_for_lock() : CALL_GOES_ON;
    sound_walk_start(&walk);
    while (call != CALL_REFUSED && (s = sound_walk_next(&walk)))
        if (channels >> s->channel & 1 && s->paused != paused) {
            if (paused)
                sound_pause_family(s);
            else
                sound_continue_family(s);
        }
    sound_walk_end(&walk);
    voices_end_call(call);
    tick_release();
}

void snd_pause_channels(u32 channels) { set_channels_paused(channels, true); }
void snd_continue_channels(u32 channels) { set_channels_paused(channels, false); }

void snd_stop_sound(u32 handle)
{
    struct sound_change change = sound_begin_change(handle);
    struct sound *s = change.sound;

    if (s)
        sound_stop(s, false, true);
    sound_end_change(change);
}

void sounds_stop_channels(u32 channels)
{
    struct sound_walk walk;
    struct sound *s;

    tick_hold();
    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk)))
        if (channels >> s->channel & 1)
            sound_stop(s, false, true);
    sound_walk_end(&walk);
    tick_release();
}

void snd_stop_all(void)
{
    static const u32 all_voices[CORES] = {0xFFFFFF, 0xFFFFFF};
    struct sound_walk walk;
    struct sound *s;
    enum voice_call call;

    tick_hold();
    call = voices_wait_for_lock();
    if (call == CALL_REFUSED) {
        voices_end_call(call);
        tick_release();
        return;
    }
    sound_walk_start(&walk);
    /* What fades away after a stop with its family ends with its voices. */
    while ((s = sound_walk_next(&walk)))
        if (!s->leader && !s->was_behind)
            sound_stop(s, true, true);
    sound_walk_end(&walk);
    voices_lock();
    voices_silence(all_voices);
    voices_unlock();
    voices_end_call(call);
    tick_release();
    while (*(struct sound *volatile *)&first_sound)
        DelayThread(SLOW_POLL);
}

s32 sound_new_volume(const struct sound *s, s32 volume, s32 base)
{
    if (volume == SND_VOLUME_KEEP)
        return min_s32(s->volume, FULL_VOLUME);     /* it can have been started with more */
    if (volume < 0)
        return min_s32(-volume, FULL_VOLUME);
    return min_s32(volume * base >> 10, FULL_VOLUME);
}

static void set_volume_pan(struct sound *s, s32 volume, s32 pan)
{
    class_of(s)->set_volume_pan(s, volume, pan);
}

void snd_set_volume_pan(u32 handle, s32 volume, s32 pan)
{
    struct sound_change change = begin_change(handle, ALL_TYPES);
    struct sound *s = change.sound;

    if (s)
        set_volume_pan(s, volume, pan);
    sound_end_change(change);
}

static void set_bend(struct sound *s, s16 bend)
{
    if (class_of(s)->set_bend)
        class_of(s)->set_bend(s, bend);
}

static void set_modifier(struct sound *s, s16 modifier)
{
    if (class_of(s)->set_modifier)
        class_of(s)->set_modifier(s, modifier);
}

void snd_set_note(u32 handle, s32 note)
{
    struct sound_change change = begin_change(handle, WITH_NOTE);
    struct sound *s = change.sound;

    if (s)
        class_of(s)->set_note(s, note);
    sound_end_change(change);
}

s32 snd_get_note(u32 handle)
{
    const struct sound *s = find_of_types(handle, WITH_NOTE);
    return s ? class_of(s)->get_note(s) : 0;
}

void snd_set_bend(u32 handle, s32 bend)
{
    struct sound_change change = begin_change(handle, WITH_NOTE);
    struct sound *s = change.sound;

    if (s)
        set_bend(s, bend);
    sound_end_change(change);
}

s32 snd_get_bend(u32 handle)
{
    const struct sound *s = find_of_types(handle, WITH_NOTE);
    return s ? class_of(s)->get_bend(s) : 0;
}

void snd_set_modifier(u32 handle, s32 modifier)
{
    struct sound_change change = begin_change(handle, WITH_MODIFIER);
    struct sound *s = change.sound;

    if (s)
        set_modifier(s, modifier);
    sound_end_change(change);
}

s32 snd_get_nothing(u32 handle)
{
    (void)handle;
    return 0;
}

u32 sound_set_several(u32 handle, u32 what, s32 volume, s32 pan, s16 modifier, s16 bend)
{
    enum { SMOOTH_TIME = 30 };      /* for half a circle */
    struct sound_change change = sound_begin_change(handle);
    struct sound *s = change.sound;

    if (s) {
        bool pan_now = (what & (SND_SET_PAN | SND_SET_PAN_SMOOTHLY)) == SND_SET_PAN;
        if (pan_now || what & SND_SET_VOLUME)
            set_volume_pan(s, what & SND_SET_VOLUME ? volume : SND_VOLUME_KEEP, pan_now ? pan : SND_PAN_KEEP);
        if (what & SND_SET_PAN_SMOOTHLY)
            ramp_pan(s, pan, PAN_SHORTER_WAY, SMOOTH_TIME, RAMP_TIME_OF_HALF_CIRCLE);
        if (what & SND_SET_MODIFIER)
            set_modifier(s, modifier);
        if (what & SND_SET_BEND)
            set_bend(s, bend);
    }
    sound_end_change(change);
    return s ? handle : 0;
}
