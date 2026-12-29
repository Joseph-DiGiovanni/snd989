/* SPDX-License-Identifier: MIT
 *
 * What is the same for sounds of all types: handles, the row of playing sounds, families, and the
 * commands. */
#include "sound.h"

#include "bank.h"
#include "error.h"
#include "iop.h"
#include "music.h"
#include "ramp.h"
#include "thread.h"
#include "tick.h"

static const struct sound_class *const classes[SOUND_TYPES] = {
    [SOUND_SEQUENCE] = MUSIC ? &sequence_class : NULL, [SOUND_GROUP] = MUSIC ? &group_class : NULL,
    [SOUND_PART] = MUSIC ? &sequence_class : NULL, [SOUND_STREAM] = &stream_class,
    [SOUND_BLOCK] = &block_class};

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

/* The types that a command has a use for. Handles of others, and one that is none, are looked at only by
 * commands that do not go by the type, so that they are no errors elsewhere. */
enum {
    ANY_TYPE = 0xFF, ALL_TYPES = 0x3F, WITH_NOTE = 1 << SOUND_BLOCK, WITH_MODIFIER = ALL_TYPES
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
    if (type < (MUSIC ? SOUND_SEQUENCE : SOUND_STREAM) || type >= SOUND_TYPES ||
        (MUSIC && type == SOUND_PART) || !(types >> type & 1))
        return NULL;
    if (index >= pools[type].count) {
        report_error_with(ERR_HANDLE_PLACE, handle, 0, 0, 0);
        return NULL;
    }
    s = place(type, index);
    return s->handle == handle && sound_plays(s) ? s : NULL;
}

struct sound *sound_find(u32 handle) { return find_of_types(handle, ANY_TYPE); }

/* The same for a command that changes its voices, for which it has to wait when another thread has their
 * lock. There are commands that a stream does without. */
static struct sound *find_to_change(u32 handle, u32 types, bool streams_wait)
{
    struct sound *s = find_of_types(handle, types);

    if (s && (s->type != SOUND_STREAM || streams_wait) && voices_wait_for_lock())
        s = voices_closing() ? NULL : find_of_types(handle, types);
    return s;
}

struct sound *sound_find_to_change(u32 handle) { return find_to_change(handle, ANY_TYPE, true); }

/* The playing sounds */

/* There are never so many. This ends a walk among sounds that start new ones all the time. */
enum { MOST_STEPS = 256 };

void sound_walk_start(struct sound_walk *walk)
{
    walk->at = NULL;
    walk->over = false;
    walk->steps = 0;
    walk->outer = walks;
    walks = walk;
}

struct sound *sound_walk_next(struct sound_walk *walk)
{
    struct sound *s = walk->at ? walk->at->next : first_sound;

    if (!s || walk->over || ++walk->steps > MOST_STEPS)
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

struct sound *sound_first(void) { return first_sound; }

void sound_leave_parent(struct sound *s)
{
    struct sound **link;

    if (!s->parent)
        return;
    link = &s->parent->first_child;
    while (*link != s)
        link = &(*link)->sibling;
    *link = s->sibling;
    s->parent = s->sibling = NULL;
}

static void leave_stop(struct sound *s)
{
    if (!s->stop_link)
        return;
    *s->stop_link = s->stop_next;
    if (s->stop_next)
        s->stop_next->stop_link = s->stop_link;
    s->stop_link = NULL;
}

/* A sound that gets others below it while its stop is still to come has them stopped before itself. The original
 * does not come to them if the one that has left them was the last below it. */
static void stop_before(struct sound *parent, struct sound *child)
{
    FOR_EACH_BELOW (s, child) {
        if (!s->stop_link)
            s->stopped_again = s->stopping;
        leave_stop(s);
        s->stop_next = parent;
        s->stop_link = parent->stop_link;
        *s->stop_link = s;
        parent->stop_link = &s->stop_next;
    }
}

void sound_end(struct sound *s)
{
    const bool is_followed = s->sibling;

    s->handle &= ~SND_HANDLE_PLAYING;
    s->ends_pass = false;
    ramps_give_back(s);
    while (s->first_child) {
        struct sound *child = s->first_child;
        sound_leave_parent(child);
        if (!s->parent)
            continue;
        sound_add_child(s->parent, child);
        if (is_followed && s->parent->stop_link)
            stop_before(s->parent, child);
    }
    sound_leave_parent(s);
    leave_stop(s);
    /* What is started in place of the last one is not for a walk that stands on it. */
    for (struct sound_walk *w = walks; w; w = w->outer)
        if (w->at == s) {
            w->at = s->prev;
            w->over |= !s->next;
        }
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
        if (ended)
            sound_stop(s, false);
        if (last) {
            s->ends_pass = false;
            break;
        }
    }
    sound_walk_end(&walk);
}

/* Families */

void sound_add_child(struct sound *parent, struct sound *s)
{
    struct sound **end = &parent->first_child;

    while (*end)
        end = &(*end)->sibling;
    *end = s;
    s->parent = parent;
    s->sibling = NULL;
}

struct sound *sound_first_below(struct sound *top)
{
    while (top->first_child)
        top = top->first_child;
    return top;
}

struct sound *sound_next_below(const struct sound *top, struct sound *s)
{
    if (s == top)
        return NULL;
    return s->sibling ? sound_first_below(s->sibling) : s->parent;
}

struct sound *sound_next_down(const struct sound *top, struct sound *s)
{
    if (s->first_child)
        return s->first_child;
    while (s != top && !s->sibling)
        s = s->parent;
    return s == top ? NULL : s->sibling;
}

bool sound_is_stopping_below(const struct sound *top, const struct sound *s)
{
    while (s != top && !s->stopping)
        s = s->parent;
    return s->stopping;
}

/* What is to be stopped is written down first, because stopping one can start others, and end any. One that
 * another stop has already on its list goes over to this one's. The sounds above count as stopping while
 * those below are stopped. */
static void stop_below(struct sound *top, bool silence, bool only_new)
{
    struct sound *list = NULL, **end = &list;

    FOR_EACH_BELOW (s, top) {
        if (only_new && sound_is_stopping_below(top, s))
            continue;
        leave_stop(s);
        s->stopped_again = s->stopping;
        s->stop_next = NULL;
        s->stop_link = end;
        *end = s;
        end = &s->stop_next;
    }
    while (list) {
        struct sound *s = list;
        leave_stop(s);
        for (struct sound *above = s; above != top; above->stopping = true)
            above = above->parent;
        class_of(s)->stop(s, silence);
    }
}

void sound_stop(struct sound *s, bool silence) { stop_below(s, silence, false); }
void sound_stop_new(struct sound *s) { stop_below(s, false, true); }

static void sound_pause_family(struct sound *top)
{
    FOR_EACH_BELOW (s, top)
        class_of(s)->pause(s);
}

static void sound_continue_family(struct sound *top)
{
    FOR_EACH_BELOW (s, top)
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
            sound_stop(s, silence);
    sound_walk_end(&walk);
}

/* Commands */

u32 snd_play(s32 bank, s32 index, s32 volume, s32 pan, s32 modifier, s32 bend)
{
    u32 handle;

    if (!tick_hold())
        return 0;
    handle = bank_play((void *)bank, index, volume, pan, modifier, bend);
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
    struct sound *s;

    if (!tick_hold())
        return;
    s = find_to_change(handle, ALL_TYPES, false);
    if (s)
        sound_pause_family(s);
    tick_release();
}

void snd_continue(u32 handle)
{
    struct sound *s;

    if (!tick_hold())
        return;
    s = find_to_change(handle, ALL_TYPES, false);
    if (s)
        sound_continue_family(s);
    tick_release();
}

/* What a command does to channels waits for the lock only if there is a sound to do it to. */
static void set_channels_paused(u32 channels, bool paused)
{
    struct sound_walk walk;
    struct sound *s = first_sound;

    if (!tick_hold())
        return;
    while (s && (s->type == SOUND_STREAM || !(channels >> s->channel & 1) || s->paused == paused))
        s = s->next;
    if (s && !voices_get_ready()) {
        tick_release();
        return;
    }
    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk)))
        if (channels >> s->channel & 1 && s->paused != paused) {
            if (paused)
                sound_pause_family(s);
            else
                sound_continue_family(s);
        }
    sound_walk_end(&walk);
    tick_release();
}

void snd_pause_channels(u32 channels) { set_channels_paused(channels, true); }
void snd_continue_channels(u32 channels) { set_channels_paused(channels, false); }

/* A block sound keeps its voices when it is stopped, so there is nothing to wait for. */
static bool stop_waits(const struct sound *s) { return s->type == SOUND_STREAM || sound_is_music(s); }

void snd_stop_sound(u32 handle)
{
    struct sound *s;

    if (!tick_hold())
        return;
    s = sound_find(handle);
    if (s && stop_waits(s) && voices_wait_for_lock())
        s = voices_closing() ? NULL : sound_find(handle);
    if (s)
        sound_stop(s, false);
    tick_release();
}

void sounds_stop_channels(u32 channels)
{
    struct sound_walk walk;
    struct sound *s = first_sound;

    if (!tick_hold())
        return;
    while (s && (!stop_waits(s) || !(channels >> s->channel & 1)))
        s = s->next;
    if (s && !voices_get_ready()) {
        tick_release();
        return;
    }
    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk)))
        if (channels >> s->channel & 1)
            sound_stop(s, false);
    sound_walk_end(&walk);
    tick_release();
}

/* What fades away after a stop ends with its voices, and one that waits for a child a tick after that. The
 * original waits for ever for a child that nothing has told to stop. */
static void stop_what_waits(void)
{
    struct sound_walk walk;
    struct sound *s;

    if (!tick_hold())
        return;
    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk)))
        if (s->type == SOUND_BLOCK)
            sound_stop(s, true);
    sound_walk_end(&walk);
    tick_release();
}

void snd_stop_all(void)
{
    static const u32 all_voices[CORES] = {0xFFFFFF, 0xFFFFFF};
    struct sound_walk walk;
    struct sound *s;

    if (!tick_hold())
        return;
    if (!voices_get_ready()) {
        tick_release();
        return;
    }
    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk)))
        if (!s->parent && !s->stopping)
            sound_stop(s, true);
    sound_walk_end(&walk);
    voices_lock();
    voices_silence(all_voices);
    voices_unlock();
    tick_release();
    while (*(struct sound *volatile *)&first_sound) {
        DelayThread(SLOW_POLL);
        stop_what_waits();
    }
}

s32 sound_new_volume(const struct sound *s, s32 volume, s32 base)
{
    if (volume == SND_VOLUME_KEEP)
        return min_s32(s->volume, FULL_VOLUME);     /* it can have been started with more */
    if (volume < 0)
        return min_s32(-volume, FULL_VOLUME);
    return min_s32(volume * base >> 10, FULL_VOLUME);
}

void sound_set_volume_pan(struct sound *s, s32 volume, s32 pan)
{
    /* A ramp of music goes on from the new volume. */
    if (!sound_is_music(s) && volume >= 0 && (volume != SND_VOLUME_KEEP || s->type == SOUND_STREAM))
        ramp_end_volume(s);
    class_of(s)->set_volume_pan(s, volume, pan);
}

void snd_set_volume_pan(u32 handle, s32 volume, s32 pan)
{
    struct sound *s;

    if (!tick_hold())
        return;
    s = find_to_change(handle, ALL_TYPES, true);
    if (s)
        sound_set_volume_pan(s, volume, pan);
    tick_release();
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
    struct sound *s;

    if (!tick_hold())
        return;
    s = find_to_change(handle, WITH_NOTE, false);
    if (s)
        class_of(s)->set_note(s, note);
    tick_release();
}

s32 snd_get_note(u32 handle)
{
    const struct sound *s;
    s32 note;

    if (!tick_hold())
        return 0;
    s = find_of_types(handle, WITH_NOTE);
    note = s ? class_of(s)->get_note(s) : 0;
    tick_release();
    return note;
}

void snd_set_bend(u32 handle, s32 bend)
{
    struct sound *s;

    if (!tick_hold())
        return;
    s = find_to_change(handle, WITH_NOTE, false);
    if (s)
        set_bend(s, bend);
    tick_release();
}

s32 snd_get_bend(u32 handle)
{
    const struct sound *s = find_of_types(handle, WITH_NOTE);
    return s ? class_of(s)->get_bend(s) : 0;
}

void snd_set_modifier(u32 handle, s32 modifier)
{
    struct sound *s;

    if (!tick_hold())
        return;
    s = find_to_change(handle, WITH_MODIFIER, false);
    if (s)
        set_modifier(s, modifier);
    tick_release();
}

/* A new bend of music does not wait for the lock. */
static struct sound *find_for_part(u32 handle, bool waits)
{
    return waits || !handle_is_of_music(handle) ? sound_find_to_change(handle) : sound_find(handle);
}

/* Lets the tick go between two things that are set. It or another thread may end the sound there, and so it is looked
 * for anew. */
static struct sound *find_after_tick(u32 handle, bool waits)
{
    tick_release();
    tick_hold_inside();
    return find_for_part(handle, waits);
}

u32 snd_set_several(u32 handle, u32 what, s32 volume, s32 pan, s32 modifier, s32 bend)
{
    enum { SMOOTH_TIME = 30 };      /* for half a circle */
    enum { LEVEL = SND_SET_VOLUME | SND_SET_PAN | SND_SET_PAN_SMOOTHLY };
    struct sound *s;
    bool found;

    if (!tick_hold())
        return 0;
    s = find_for_part(handle, what & (SND_SET_VOLUME | SND_SET_PAN | SND_SET_MODIFIER));
    found = s;
    if (s) {
        bool pan_now = (what & (SND_SET_PAN | SND_SET_PAN_SMOOTHLY)) == SND_SET_PAN;
        if (pan_now || what & SND_SET_VOLUME)
            sound_set_volume_pan(s, what & SND_SET_VOLUME ? volume : SND_VOLUME_KEEP,
                                 pan_now ? pan : SND_PAN_KEEP);
        if (what & SND_SET_PAN_SMOOTHLY)
            ramp_pan(s, pan, PAN_SHORTER_WAY, SMOOTH_TIME, RAMP_TIME_OF_RANGE);
    }
    if (s && what & SND_SET_MODIFIER) {
        if (what & LEVEL)
            s = find_after_tick(handle, true);
        if (s)
            set_modifier(s, modifier);
    }
    if (s && what & SND_SET_BEND) {
        if (what & (LEVEL | SND_SET_MODIFIER))
            s = find_after_tick(handle, false);
        if (s)
            set_bend(s, bend);
    }
    tick_release();
    return found ? handle : 0;
}
