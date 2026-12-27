/* SPDX-License-Identifier: MIT
 *
 * The reverb of the two cores: type, depth, fades of the depth, and the memory they work in. */
#include "reverb.h"

#include "error.h"
#include "iop.h"
#include "spu_memory.h"
#include "tick.h"
#include "transfer.h"
#include "voice.h"

/* Clearing the memory of a new type is given this many ticks before the reverb is switched on. */
enum { SETTLE_TICKS = 10 };
enum side { LEFT, RIGHT, SIDES };

/* What each type needs, the sizes of the chip's well-known presets */
static const u32 type_bytes[REVERB_TYPES] = {128,   9920,  8000,  18496, 28640,
                                             44512, 63168, 98368, 98368, 15360};

struct fade {
    s16 goal;
    s32 step;                           /* 0 when none runs */
};
static struct core_reverb {
    s32 type;
    s16 depth[SIDES];
    struct fade fades[SIDES];
    u32 memory;                         /* 0 for none */
    s32 reserved_type;                  /* the memory is kept for all up to the size of this one */
    u8 settling;                        /* ticks until it is switched on */
} cores[CORES] = {{.type = REVERB_NONE}, {.type = REVERB_NONE}};
static u8 channel_ticks[TRANSFER_CHANNELS];     /* until a channel that clears memory is given back */

/* Memory that was taken or reserved belongs to the driver that has been shut down, whose list of free memory
 * is gone, and so a type that needs some is not set any more. The depths and their fades go on. */
void reverb_reset(void)
{
    for (int core = 0; core < CORES; core++) {
        struct core_reverb *r = &cores[core];
        if (r->type > REVERB_OFF)
            r->type = REVERB_NONE;
        r->reserved_type = REVERB_OFF;
        r->memory = 0;
        r->settling = 0;
    }
    memset(channel_ticks, 0, sizeof channel_ticks);
}

static bool type_exists(s32 type) { return type >= 0 && type < REVERB_TYPES; }

static void write_depth(int core, s32 left, s32 right)
{
    sceSdSetParam(SD_EVOLL | core, left);
    sceSdSetParam(SD_EVOLR | core, right);
}

static void show_depth(int core)
{
    if (!cores[core].settling)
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

/* Without the bytes a smaller type leaves at its end the area would not end where the chip ends it, but the
 * chip only looks at the unit of 128 KB. */
static void clear_memory(int core, s32 type)
{
    int channel = transfer_take_channel_and_wait();

    sceSdClearEffectWorkArea(core, channel, type);
    channel_ticks[channel] = SETTLE_TICKS;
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
        sceSdSetEffectAttr(core, &effect);
        return;
    }
    if (r->reserved_type != REVERB_OFF && type_bytes[type] > type_bytes[r->reserved_type]) {
        report_error(ERR_REVERB_TOO_LARGE);
        return;
    }
    switch_off(core);
    if (type != REVERB_OFF && r->reserved_type == REVERB_OFF) {
        r->memory = spu_alloc_reverb(type_bytes[type]);
        if (!r->memory) {
            r->type = REVERB_NONE;
            report_error(ERR_NO_REVERB_MEMORY);
            return;
        }
    }
    tick_hold();
    r->type = type;
    drop_fades(r);
    r->settling = 0;
    tick_release();
    if (type != REVERB_OFF)
        sceSdSetAddr(SD_EEA | core, r->memory + type_bytes[type] - 1);
    sceSdSetEffectAttr(core, &effect);
    if (type != REVERB_OFF) {
        clear_memory(core, type);
        r->settling = SETTLE_TICKS;
    }
}

#define FOR_EACH_CORE(core, mask) for (int core = 0; core < CORES; core++) if ((mask) >> core & 1)

void snd_set_reverb_type(u32 mask, s32 type)
{
    if (type_exists(type))
        FOR_EACH_CORE (core, mask)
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
    if (!type_exists(type))
        return;
    FOR_EACH_CORE (core, mask) {
        struct core_reverb *r = &cores[core];
        set_type(core, type, delay, feedback);
        tick_hold();
        r->depth[LEFT] = r->depth[RIGHT] = depth;
        show_depth(core);
        tick_release();
    }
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
        if (sides == BOTH_SIDES) {
            /* A slip of the original's, which takes the core's number for a mask of cores */
            FOR_EACH_CORE (other, core) {
                start_fade(other, LEFT, depth, ticks);
                start_fade(other, RIGHT, depth, ticks);
            }
        } else {
            start_fade(core, sides == ONLY_LEFT ? LEFT : RIGHT, depth, ticks);
        }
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

void reverb_tick(void)
{
    for (int core = 0; core < CORES; core++) {
        struct core_reverb *r = &cores[core];
        if (r->settling && --r->settling == 0) {
            show_depth(core);
            sceSdSetCoreAttr(SD_CORE_EFFECT_ENABLE | core, 1);
        }
    }
    for (int core = 0; core < CORES; core++) {
        step_fade(core, LEFT);
        step_fade(core, RIGHT);
    }
    for (int channel = 0; channel < TRANSFER_CHANNELS; channel++)
        if (channel_ticks[channel] && --channel_ticks[channel] == 0)
            snd_give_transfer_channel(channel);
}

void reverb_give_transfer_channels(void)
{
    for (int channel = 0; channel < TRANSFER_CHANNELS; channel++)
        if (channel_ticks[channel]) {
            channel_ticks[channel] = 0;
            snd_give_transfer_channel(channel);
        }
}
