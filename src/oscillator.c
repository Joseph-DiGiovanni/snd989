/* SPDX-License-Identifier: MIT
 *
 * The low-frequency oscillators of block sounds. Those that run are evaluated every second tick. */
#include "oscillator.h"

#include "block_sound.h"
#include "random.h"
#include "cosine.h"

enum { MOST_RUNNING = 10 };             /* in the whole driver */

enum target {
    TARGET_NONE, TARGET_VOLUME, TARGET_PAN, TARGET_MODIFIER, TARGET_BEND, TARGET_STEP, TARGET_DEPTH
};
enum shape { SHAPE_NONE, SHAPE_SINE, SHAPE_SQUARE, SHAPE_TRIANGLE, SHAPE_SAW, SHAPE_RANDOM };
enum { UPSIDE_DOWN = 1, RANDOM_START = 2 };

enum {
    POINTS = 2048,
    HALF = POINTS / 2,
    QUARTER = POINTS / 4,
    POINT_SHIFT = 16,
    PERIOD = POINTS << POINT_SHIFT
};
enum { PEAK = 32767 };

static struct oscillator *first_running;
static s32 running_count;

void oscillators_reset(void)
{
    first_running = NULL;
    running_count = 0;
}

/* Products keep their low 32 bits, whatever the depth. */
static s32 multiply(s32 a, s32 b) { return (s32)((u32)a * (u32)b); }

static void set_range(struct oscillator *o)
{
    switch (o->target) {
    case TARGET_VOLUME: o->range = block_record(o->sound)->volume * o->depth >> 10; break;
    case TARGET_PAN: o->range = 45 * o->depth >> 8; break;
    case TARGET_MODIFIER: o->range = 381 * o->depth >> 6; break;
    case TARGET_BEND: o->range = multiply(PEAK, o->depth) >> 10; break;
    }
}

static s32 cosine(s32 x)
{
    x &= POINTS - 1;
    if (x >= HALF)
        x = POINTS - x;
    return x <= QUARTER ? quarter_cosine[x] : -quarter_cosine[HALF - x];
}

static s32 triangle(s32 x)
{
    if (x < QUARTER)
        return PEAK * x / QUARTER;
    if (x < HALF + QUARTER)
        return PEAK - 2 * PEAK * (x - QUARTER) / HALF;
    return PEAK * (x - HALF - QUARTER) / QUARTER - PEAK;
}

static s32 draw(void) { return random_next() & 0x7FFF; }

/* A new value for each half of the period: the first is 0 or below, the second anything. */
static void draw_first_half(struct oscillator *o)
{
    s32 value = draw();

    o->held = random_next() & 1 ? -value : 0;
    o->first_half = true;
}

static s32 random_value(struct oscillator *o, s32 x)
{
    if (x < HALF && !o->first_half) {
        draw_first_half(o);
    } else if (x >= HALF && o->first_half) {
        o->held = (draw() - PEAK / 2) * 2;
        o->first_half = false;
    }
    return o->held;
}

static s32 shape_value(struct oscillator *o, s32 x)
{
    switch (o->shape) {
    case SHAPE_SINE: return cosine(x);
    case SHAPE_SQUARE: return x < o->width ? PEAK : -PEAK;
    case SHAPE_TRIANGLE: return triangle(x);
    case SHAPE_SAW: return x < HALF ? PEAK * x / (HALF - 1) : PEAK * (x - HALF) / HALF - PEAK;
    case SHAPE_RANDOM: return random_value(o, x);
    default: return 0;
    }
}

/* Stores what one of the sound's own numbers gets. Returns whether it is another than before, which one that
 * is too large for it always is, as in the original. */
static bool store(s16 *to, s32 value)
{
    bool changed = *to != value;

    *to = value;
    return changed;
}

/* What a depth of 1024 for 1 makes of a number, and then a value of an oscillator of it */
static s32 modulate(u32 number, u32 depth, s32 value) { return multiply(number * depth >> 10, value) >> 15; }

/* Takes the value at the position and moves on. A step that another oscillator has made negative leads below
 * 0, where the shapes go on as they are. Returns whether a number of the sound has changed. */
static bool evaluate(struct oscillator *o)
{
    struct lfo_values *lfo = &o->sound->lfo;
    struct oscillator *other = o->other < OSCILLATORS ? &o->sound->oscillators[o->other] : NULL;
    s32 value = shape_value(o, o->position >> POINT_SHIFT);

    if (o->flags & UPSIDE_DOWN)
        value = -value;
    o->position += 2 * o->step;
    if (o->position >= PERIOD)
        o->position -= PERIOD;
    switch (o->target) {
    case TARGET_VOLUME:
        return store(&lfo->volume, multiply(o->range, value - PEAK) >> 16);
    case TARGET_PAN:
        return store(&lfo->pan, multiply(o->range, value) >> 15);
    case TARGET_MODIFIER:
        return store(&lfo->modifier, multiply(o->range, value) >> 15);
    case TARGET_BEND:
        return store(&lfo->bend, multiply(o->range, value) >> 15);
    case TARGET_STEP:
        if (other)
            other->step = other->set_step + 256 * modulate(other->set_step / 256, o->depth, value);
        return false;
    case TARGET_DEPTH:
        if (!other)
            return false;
        other->depth = other->set_depth + modulate(other->set_depth, o->depth, value);
        set_range(other);
        return false;
    default:
        return false;
    }
}

void oscillators_tick(void)
{
    for (struct oscillator *o = first_running; o; o = o->next) {
        if (!evaluate(o))
            continue;
        if (o->target == TARGET_VOLUME || o->target == TARGET_PAN)
            block_refresh_level(o->sound);
        else
            block_refresh_pitch(o->sound);
    }
}

static void stop(struct oscillator *o)
{
    struct oscillator **link = &first_running;

    if (!o->running)
        return;
    while (*link != o)
        link = &(*link)->next;
    *link = o->next;
    o->running = false;
    running_count--;
}

void oscillators_stop(struct block_sound *b)
{
    for (int i = 0; i < OSCILLATORS; i++)
        stop(&b->oscillators[i]);
}

static bool run(struct oscillator *o)
{
    struct oscillator **end = &first_running;

    if (o->running)
        return true;
    if (running_count == MOST_RUNNING)
        return false;
    while (*end)
        end = &(*end)->next;
    *end = o;
    o->next = NULL;
    o->running = true;
    running_count++;
    return true;
}

void oscillator_set_up(struct block_sound *b, const struct oscillator_grain *g)
{
    struct oscillator *o = &b->oscillators[g->number];

    if (g->number >= OSCILLATORS)
        return;
    if (g->target == TARGET_NONE) {
        stop(o);
        o->target = TARGET_NONE;
        return;
    }
    o->sound = b;
    o->target = g->target;
    o->other = g->other;
    o->shape = g->shape;
    o->flags = g->flags;
    o->width = g->width;
    o->depth = o->set_depth = g->depth;
    o->step = o->set_step = g->step;
    set_range(o);
    o->position = (g->flags & RANDOM_START ? random_next() : g->start) % POINTS << POINT_SHIFT;
    if (o->shape == SHAPE_RANDOM)
        draw_first_half(o);
    /* The first value is there for the tones that follow; the sound itself hears of it at the next change. */
    if (run(o))
        evaluate(o);
}

/* Whichever oscillator is for the volume, the first one's range is what follows: a slip of the original. */
void oscillators_record_changed(struct block_sound *b)
{
    for (int i = 0; i < OSCILLATORS; i++)
        if (b->oscillators[i].target == TARGET_VOLUME && b->oscillators[i].shape != SHAPE_NONE)
            set_range(&b->oscillators[0]);
}
