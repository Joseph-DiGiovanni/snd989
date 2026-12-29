/* SPDX-License-Identifier: MIT
 *
 * The reverb of the two cores: type, depth, fades of the depth, and the memory they work in. */
#include "reverb.h"

#include "error.h"
#include "iop.h"
#include "spu_memory.h"
#include "thread.h"
#include "tick.h"
#include "transfer.h"
#include "voice.h"

enum side { LEFT, RIGHT, SIDES };

/* What each type needs, the sizes of the chip's well-known presets */
static const u32 type_bytes[REVERB_TYPES] = {128,   9920,  8000,  18496, 28640,
                                             44512, 63168, 98368, 98368, 15360};

struct fade {
    s16 goal;
    s32 step;                           /* 0 when none runs */
};
static struct core_reverb {
    s32 type, delay, feedback;
    s16 depth[SIDES];
    struct fade fades[SIDES];
    u32 memory;                         /* 0 for none */
    s32 reserved_type;                  /* the memory is kept for all up to the size of this one */
    enum { SETTLED, TO_CLEAR, CLEARING } state;     /* until it is settled the depth is only kept */
    int channel;                        /* that clears the memory */
} cores[CORES];

/* Memory that was reserved belongs to the driver that has been shut down, whose list of free memory is
 * gone. */
void reverb_reset(void)
{
    static bool restarted;
    /* None has been set yet; at a restart they are off. */
    s32 type = restarted ? REVERB_OFF : REVERB_NONE;

    restarted = true;
    for (int core = 0; core < CORES; core++)
        cores[core] = (struct core_reverb){.type = type};
}

static bool type_exists(s32 type) { return type >= 0 && type < REVERB_TYPES; }

static void write_depth(int core, s32 left, s32 right)
{
    sceSdSetParam(SD_EVOLL | core, left);
    sceSdSetParam(SD_EVOLR | core, right);
}

static void show_depth(int core)
{
    if (cores[core].state == SETTLED)
        write_depth(core, cores[core].depth[LEFT], cores[core].depth[RIGHT]);
}

static void drop_fades(struct core_reverb *r) { r->fades[LEFT].step = r->fades[RIGHT].step = 0; }

static void set_depth(int core, s32 left, s32 right)
{
    drop_fades(&cores[core]);
    cores[core].depth[LEFT] = left;
    cores[core].depth[RIGHT] = right;
    show_depth(core);
}

/* Lets the clearing for a type that is given up come to its end, before its memory goes to others. */
static void finish_clearing(struct core_reverb *r)
{
    bool clears;

    tick_hold_inside();
    clears = r->state == CLEARING;
    r->state = SETTLED;
    tick_release();
    if (!clears)
        return;
    while (!sceSdVoiceTransStatus(r->channel, 0))
        wait_a_little();
    snd_give_transfer_channel(r->channel);
}

static void switch_off(int core)
{
    struct core_reverb *r = &cores[core];

    if (r->type <= REVERB_OFF)
        return;
    sceSdSetCoreAttr(SD_CORE_EFFECT_ENABLE | core, 0);
    write_depth(core, 0, 0);
    if (r->reserved_type == REVERB_OFF && r->memory) {
        snd_spu_free(r->memory, type_bytes[r->type]);
        r->memory = 0;
    }
}

static void set_type(int core, s32 type, s32 delay, s32 feedback)
{
    const struct sd_effect effect = {.core = core, .mode = type, .delay = delay, .feedback = feedback};
    struct core_reverb *r = &cores[core];

    if (type == r->type) {
        r->delay = delay;
        r->feedback = feedback;
        sceSdSetEffectAttr(core, &effect);
        return;
    }
    if (r->reserved_type != REVERB_OFF && type_bytes[type] > type_bytes[r->reserved_type]) {
        report_error(ERR_REVERB_TOO_LARGE);
        return;
    }
    finish_clearing(r);
    switch_off(core);
    if (type != REVERB_OFF && r->reserved_type == REVERB_OFF) {
        r->memory = spu_alloc_reverb(type_bytes[type]);
        if (!r->memory) {
            r->type = REVERB_NONE;
            report_error(ERR_NO_REVERB_MEMORY);
            return;
        }
    }
    tick_hold_inside();
    r->type = type;
    r->delay = delay;
    r->feedback = feedback;
    drop_fades(r);
    /* A smaller type leaves bytes at the end of reserved memory, and the area then does not end where the
     * chip ends it, but the chip only looks at the unit of 128 KB. */
    if (type != REVERB_OFF)
        sceSdSetAddr(SD_EEA | core, r->memory + type_bytes[type] - 1);
    sceSdSetEffectAttr(core, &effect);
    if (type != REVERB_OFF)
        r->state = TO_CLEAR;
    tick_release();
}

#define FOR_EACH_CORE(core, mask) for (int core = 0; core < CORES; core++) if ((mask) >> core & 1)

/* A core can have none yet, and be told to keep that. */
static bool can_be_set(int core, s32 type) { return type_exists(type) || type == cores[core].type; }

void snd_set_reverb_type(u32 mask, s32 type)
{
    FOR_EACH_CORE (core, mask)
        if (can_be_set(core, type))
            set_type(core, type, 0, 0);
}

void snd_set_reverb_depth(u32 mask, s32 left, s32 right)
{
    tick_hold();
    FOR_EACH_CORE (core, mask)
        set_depth(core, left, right);
    tick_release();
}

void snd_set_reverb(u32 mask, s32 type, s32 depth, s32 delay, s32 feedback)
{
    FOR_EACH_CORE (core, mask) {
        struct core_reverb *r = &cores[core];
        if (!can_be_set(core, type))
            continue;
        set_type(core, type, delay, feedback);
        tick_hold();
        r->depth[LEFT] = r->depth[RIGHT] = depth;
        show_depth(core);
        tick_release();
    }
}

void reverb_set_partly(u32 mask, s32 type, s32 depth, s32 delay, s32 feedback)
{
    const struct core_reverb *r = &cores[mask == 2];

    snd_set_reverb(mask, type == REVERB_KEEP ? r->type : type,
                   depth == REVERB_KEEP ? r->depth[LEFT] : depth * 32767 / SND_VOLUME_FULL,
                   delay == REVERB_KEEP ? r->delay : delay, feedback == REVERB_KEEP ? r->feedback : feedback);
}

static void start_fade(int core, enum side side, s16 goal, s32 ticks)
{
    struct core_reverb *r = &cores[core];
    s32 distance = goal - r->depth[side];
    struct fade *f = &r->fades[side];

    f->step = 0;
    if (ticks == 0) {
        r->depth[side] = goal;
        show_depth(core);
        return;
    }
    if (distance == 0)
        return;
    f->goal = goal;
    /* A distance shorter than the time takes a step of 1 in every tick, and arrives early. */
    if (ticks < 0)
        f->step = distance;
    else if (abs_s32(distance) >= ticks)
        f->step = distance / ticks;
    else
        f->step = distance < 0 ? -1 : 1;
}

void snd_fade_reverb_depth(u32 mask, s32 depth, s32 ticks, s32 sides)
{
    enum { ONLY_LEFT = 1, BOTH_SIDES = 3 };

    tick_hold();
    FOR_EACH_CORE (core, mask) {
        if (sides == ONLY_LEFT || sides == BOTH_SIDES)
            start_fade(core, LEFT, depth, ticks);
        if (sides != ONLY_LEFT)
            start_fade(core, RIGHT, depth, ticks);
    }
    tick_release();
}

void snd_reserve_reverb(u32 mask, s32 type)
{
    if (!type_exists(type))
        return;
    FOR_EACH_CORE (core, mask) {
        struct core_reverb *r = &cores[core];
        if (r->type > REVERB_OFF)
            set_type(core, REVERB_OFF, 0, 0);
        if (r->reserved_type != REVERB_OFF)
            snd_spu_free(r->memory, type_bytes[r->reserved_type]);
        r->reserved_type = REVERB_OFF;
        r->memory = 0;
        if (type == REVERB_OFF)
            continue;
        r->memory = spu_alloc_reverb(type_bytes[type]);
        if (r->memory)
            r->reserved_type = type;
        else {
            r->type = REVERB_NONE;
            report_error(ERR_REVERB_RESERVE);
        }
    }
}

static void step_fade(int core, enum side side)
{
    struct core_reverb *r = &cores[core];
    struct fade *f = &r->fades[side];
    s32 left = f->goal - r->depth[side];

    if (!f->step)
        return;
    if (abs_s32(f->step) >= abs_s32(left) || (f->step < 0) != (left < 0)) {
        r->depth[side] = f->goal;
        f->step = 0;
    } else {
        r->depth[side] += f->step;
    }
    show_depth(core);
}

/* A new type begins with the clearing of its memory, as soon as there is a transfer channel for that, and is
 * switched on when it is over. */
static void settle(int core)
{
    struct core_reverb *r = &cores[core];

    if (r->state == TO_CLEAR) {
        r->channel = snd_take_transfer_channel();
        if (r->channel == NO_TRANSFER_CHANNEL)
            return;
        sceSdCleanEffectWorkArea(core, r->channel, r->type);
        r->state = CLEARING;
    } else if (r->state == CLEARING && sceSdVoiceTransStatus(r->channel, 0)) {
        r->state = SETTLED;
        show_depth(core);
        sceSdSetCoreAttr(SD_CORE_EFFECT_ENABLE | core, 1);
        snd_give_transfer_channel(r->channel);
    }
}

void reverb_tick(void)
{
    for (int core = 0; core < CORES; core++)
        settle(core);
    for (int core = 0; core < CORES; core++) {
        step_fade(core, LEFT);
        step_fade(core, RIGHT);
    }
}
