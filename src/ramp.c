/* SPDX-License-Identifier: MIT
 *
 * Ramps move the volume, pan, note or bend of a sound to a goal over time. */
#include "ramp.h"

#include "iop.h"
#include "music.h"
#include "tick.h"

enum ramp_kind { RAMP_VOLUME, RAMP_PAN, RAMP_NOTE, RAMP_BEND };
enum { RAMPS = 64, FRACTION = 32 };         /* volume and pan take steps of 1/32 */

struct ramp {
    struct ramp *next;
    bool taken;
    u8 kind;
    bool ends_sound;                        /* a fade that stops the sound when it arrives */
    s8 direction;                           /* of a pan, and of steps of 1 */
    u32 period, countdown;                  /* ticks between steps of 1; 0 for a step every tick */
    s32 step;
    s32 goal;
};

static struct ramp ramps[RAMPS];

void ramps_reset(void)
{
    for (int i = 0; i < RAMPS; i++)
        ramps[i].taken = false;
}

static struct ramp **find_ramp(struct sound *s, enum ramp_kind kind)
{
    struct ramp **link = &s->ramps;

    while (*link && (*link)->kind != kind)
        link = &(*link)->next;
    return link;
}

static void give_back(struct ramp **link)
{
    struct ramp *r = *link;

    if (!r)
        return;
    *link = r->next;
    r->taken = false;
}

void ramps_give_back(struct sound *s)
{
    while (s->ramps)
        give_back(&s->ramps);
}

void ramp_end_volume(struct sound *s) { give_back(find_ramp(s, RAMP_VOLUME)); }

static s32 present_value(const struct sound *s, enum ramp_kind kind)
{
    const struct sound_class *c = class_of(s);

    switch (kind) {
    case RAMP_VOLUME: return s->volume;
    case RAMP_PAN: return s->pan;
    case RAMP_NOTE: return c->get_note ? c->get_note(s) : 0;
    default: return c->get_bend ? c->get_bend(s) : 0;
    }
}

static void set_value(struct sound *s, enum ramp_kind kind, s32 value)
{
    const struct sound_class *c = class_of(s);

    switch (kind) {
    /* As if by the game, so that a step that is not above 0 ends the ramp: one that has begun below 0. */
    case RAMP_VOLUME: sound_set_volume_pan(s, -value, SND_PAN_KEEP); break;
    case RAMP_PAN: sound_set_volume_pan(s, SND_VOLUME_KEEP, value); break;
    case RAMP_NOTE: c->set_note(s, value); break;
    case RAMP_BEND: c->set_bend(s, value); break;
    }
}

/* The way from one pan to another, positive for up, in the direction asked for. */
static s32 pan_distance(s32 from, s32 to, s32 direction)
{
    s32 distance = to - from;
    s32 up = distance < 0 ? distance + 360 : distance, down = distance > 0 ? distance - 360 : distance;

    return direction > 0 ? up : down;
}

/* The pan may be outside of the circle, and then neither way need be shorter than half of it, nor the distance have
 * the sign of the direction. */
static s32 shorter_way(s32 from, s32 to)
{
    return abs_s32(pan_distance(from, to, PAN_UP)) <= 180 ? PAN_UP : PAN_DOWN;
}

static s32 distance_to(enum ramp_kind kind, s32 from, s32 to, s32 direction)
{
    return kind == RAMP_PAN ? pan_distance(from, to, direction) : to - from;
}

static bool passes(s32 from, s32 to, s32 goal)
{
    return to > from ? from < goal && to >= goal : from > goal && to <= goal;
}

static s32 one_circle_nearer(s32 pan) { return pan < 0 ? 360 : pan >= 360 ? -360 : 0; }

/* One step of a pan, to the goal when it would pass it. A pan outside of 0 to 359 is brought nearer by one
 * circle, and may pass the goal there too. One that something else than the ramp has put on the goal goes on,
 * all the way round to it. */
static s32 step_pan(s32 from, s32 to, s32 goal)
{
    s32 shift = one_circle_nearer(to);

    if (passes(from, to, goal) || passes(from + shift, to + shift, goal))
        return goal;
    return (s16)to + one_circle_nearer((s16)to);        /* far outside it goes round in 16 bits */
}

/* One step of a value: to the goal when it would pass it, or when the value is beyond it already. */
static s32 step_value(const struct ramp *r, s32 value)
{
    s32 next;

    if (r->period)
        next = value + r->direction;
    else if (r->kind == RAMP_VOLUME || r->kind == RAMP_PAN)
        next = (value * FRACTION + r->step) >> 5;
    else {
        /* The step's sign counts: one longer than 32767 has the wrong one, and gets there at once. One of 0,
         * from a time that is too long for its product with the way, never does. */
        next = value + r->step;
        return (r->step < 0 && next <= r->goal) || (r->step > 0 && next >= r->goal) ? r->goal : next;
    }
    if (r->kind == RAMP_PAN)
        return step_pan(value, next, r->goal);
    return r->direction * next >= r->direction * r->goal ? r->goal : next;
}

/* A step can end the volume's ramp. If that is the next one, it takes its step all the same, as in the
 * original. */
bool ramps_step(struct sound *s)
{
    struct ramp *next;

    for (struct ramp *r = s->ramps; r; r = next) {
        s32 value;

        next = r->next;
        if (r->period) {
            if (--r->countdown)
                continue;
            r->countdown = r->period;
        }
        value = step_value(r, present_value(s, r->kind));
        set_value(s, r->kind, value);
        if (value == r->goal) {
            if (r->taken)
                give_back(find_ramp(s, r->kind));
            if (r->ends_sound)
                return true;
        }
    }
    return false;
}

static struct ramp *take_ramp(struct sound *s, enum ramp_kind kind)
{
    struct ramp *r = *find_ramp(s, kind);

    if (r)
        return r;
    for (r = ramps; r < ramps + RAMPS; r++)
        if (!r->taken) {
            r->taken = true;
            r->next = s->ramps;
            s->ramps = r;
            r->kind = kind;
            return r;
        }
    return NULL;
}

/* The time for a way of what `ticks` would be for all of the range */
static s32 time_of_way(s32 way, s32 ticks, s32 range) { return ticks * abs_s32(way) / range; }

static void start_ramp(struct sound *s, enum ramp_kind kind, s32 goal, s32 direction, s32 ticks, s32 mode)
{
    s32 distance = distance_to(kind, present_value(s, kind), goal, direction), length = abs_s32(distance);
    struct ramp **running = find_ramp(s, kind), *r;

    if (ticks == 0) {
        give_back(running);
        if (kind != RAMP_PAN || s->pan != goal)
            set_value(s, kind, goal);
        return;
    }
    if (distance == 0) {
        give_back(running);
        if (kind == RAMP_NOTE || kind == RAMP_BEND)
            set_value(s, kind, goal);
        return;
    }
    if (mode == RAMP_TIME_BETWEEN_GOALS && *running) {
        /* A fade that ends the sound counts as one to its special number. */
        s32 old = (*running)->ends_sound ? SND_VOLUME_FADE_AND_STOP : (*running)->goal;
        s32 between = distance_to(kind, old, goal, direction);
        if (between == 0) {
            give_back(running);
            set_value(s, kind, goal);
            return;
        }
        ticks = max_s32(abs_s32(distance * ticks / between), 1);
    }
    r = take_ramp(s, kind);
    if (!r) {
        set_value(s, kind, goal);
        return;
    }
    r->ends_sound = false;
    r->goal = goal;
    r->direction = distance < 0 ? -1 : 1;
    r->period = length < ticks ? ticks / length : 0;
    r->countdown = r->period;
    r->step = kind == RAMP_VOLUME || kind == RAMP_PAN ? distance * FRACTION / ticks : (s16)(distance / ticks);
}

static void ramp_volume(struct sound *s, s32 volume, s32 ticks, s32 mode)
{
    bool ends_sound = volume == SND_VOLUME_FADE_AND_STOP;
    s32 goal = ends_sound ? 0 : volume;
    s32 range = s->type == SOUND_STREAM || sound_is_music(s) ? FULL_VOLUME : SND_VOLUME_FULL;
    struct ramp *r;

    if (sound_is_music(s))
        goal = min_s32(goal * music_ramp_base(s) >> 10, FULL_VOLUME);
    if (s->type == SOUND_STREAM)
        goal = min_s32(goal * FULL_VOLUME >> 10, FULL_VOLUME);
    if (mode == RAMP_TIME_OF_RANGE)
        ticks = time_of_way(goal - s->volume, ticks, range);
    if (ends_sound && ticks == 0) {
        ramp_end_volume(s);             /* it may play on with its release part */
        sound_stop(s, false);
        return;
    }
    start_ramp(s, RAMP_VOLUME, goal, 0, ticks, mode);
    r = *find_ramp(s, RAMP_VOLUME);
    if (r)
        r->ends_sound = ends_sound;
}

void ramp_pan(struct sound *s, s32 pan, s32 direction, s32 ticks, s32 mode)
{
    direction = clamp_s32(direction, PAN_DOWN, PAN_UP);
    if (ticks)
        pan = wrap_angle(pan);          /* a target outside of the circle could never be met */
    if (direction == PAN_SHORTER_WAY)
        direction = shorter_way(s->pan, pan);
    if (mode == RAMP_TIME_OF_RANGE && pan_distance(s->pan, pan, direction))      /* a whole turn is no way */
        ticks = time_of_way(pan_distance(s->pan, pan, direction), ticks, 180);
    start_ramp(s, RAMP_PAN, pan, direction, ticks, mode);
}

static void ramp_note(struct sound *s, s32 note, s32 ticks, s32 mode)
{
    if (present_value(s, RAMP_NOTE))
        start_ramp(s, RAMP_NOTE, note, 0, ticks, mode);
}

static void ramp_bend(struct sound *s, s32 bend, s32 ticks, s32 mode)
{
    if (!class_of(s)->set_bend)
        return;
    if (mode == RAMP_TIME_OF_RANGE)
        ticks = time_of_way((s16)bend - present_value(s, RAMP_BEND), ticks, 0xFFFF);
    start_ramp(s, RAMP_BEND, (s16)bend, 0, ticks, mode);
}

/* Commands */

typedef void (*ramp_function)(struct sound *s, s32 value, s32 ticks, s32 mode);

/* What is done at once has to do with the voices, and a ramp not yet. */
static struct sound *find_for_ramp(u32 handle, s32 ticks)
{
    return ticks ? sound_find(handle) : sound_find_to_change(handle);
}

static void ramp_of_handle(ramp_function ramp, u32 handle, s32 value, s32 ticks, s32 mode)
{
    struct sound *s;

    if (!tick_hold())
        return;
    if (handle_is_of_music(handle) && ramp != ramp_volume)
        s = sound_find(handle);         /* music has no note and no bend, and nothing to wait for */
    else
        s = find_for_ramp(handle, ticks);
    if (s)
        ramp(s, value, ticks, mode);
    tick_release();
}

void snd_ramp_volume(u32 handle, s32 volume, s32 ticks, s32 mode)
{
    ramp_of_handle(ramp_volume, handle, volume, ticks, mode);
}

void snd_ramp_note(u32 handle, s32 note, s32 ticks, s32 mode)
{
    ramp_of_handle(ramp_note, handle, note, ticks, mode);
}
void snd_ramp_bend(u32 handle, s32 bend, s32 ticks, s32 mode)
{
    ramp_of_handle(ramp_bend, handle, bend, ticks, mode);
}

void snd_ramp_pan(u32 handle, s32 pan, s32 direction, s32 ticks, s32 mode)
{
    struct sound *s;

    if (!tick_hold())
        return;
    s = find_for_ramp(handle, ticks);
    if (s)
        ramp_pan(s, pan, direction, ticks, mode);
    tick_release();
}
