/* SPDX-License-Identifier: MIT
 *
 * Duckers turn channels down while another channel has voices. They run every fourth tick. */
#include "ducker.h"

#include "snd989.h"
#include "tick.h"
#include "voice.h"
#include "volume.h"

enum { DUCKERS = 4, FULL = 0x10000, NO_TRIGGER = -1 };
enum { STEPS_PER_TIME = TICKS_PER_SECOND / 4 / 2 };     /* of a time of 0x10000, half a second */

static struct {
    s32 trigger;
    u32 channels;
    s32 goal, level;
    s32 step_down, step_up;
} duckers[DUCKERS];
static s32 factors[SOUND_CHANNELS];
static bool anything_ducked;            /* a factor is not FULL */

void duckers_reset(void)
{
    for (int i = 0; i < DUCKERS; i++)
        duckers[i].trigger = NO_TRIGGER;
    for (int i = 0; i < SOUND_CHANNELS; i++)
        factors[i] = FULL;
    anything_ducked = false;
}

s32 ducker_scale(s32 squared_volume, s32 channel)
{
    u32 factor = factors[channel];

    if (factor < FULL)
        factor = factor * factor >> 16;
    return squared_volume * factor >> 16;
}

static s32 step_of_time(s32 way, s32 time)
{
    s32 steps = max_s32(time * STEPS_PER_TIME >> 16, 1);
    return max_s32(way / steps, 1);
}

void snd_set_ducker(s32 number, const struct snd_ducker *d)
{
    if (number < 0 || number >= DUCKERS || !tick_hold())
        return;
    if (!d || d->trigger == NO_TRIGGER) {
        duckers[number].trigger = NO_TRIGGER;
    } else {
        duckers[number].trigger = d->trigger;
        duckers[number].channels = d->channels & ((1u << SOUND_CHANNELS) - 1);
        duckers[number].goal = d->level;
        duckers[number].level = FULL;
        duckers[number].step_down = step_of_time(FULL - d->level, d->time_down);
        duckers[number].step_up = step_of_time(FULL - d->level, d->time_up);
    }
    tick_release();
}

/* A channel gets the lowest level of the duckers that are for it, whether they move or not. */
static s32 factor_of(int channel)
{
    s32 factor = FULL;

    for (int i = 0; i < DUCKERS; i++)
        if (duckers[i].trigger != NO_TRIGGER && duckers[i].channels >> channel & 1)
            factor = min_s32(factor, duckers[i].level);
    return factor;
}

void duckers_tick(void)
{
    u32 active, changed = 0;
    bool any = false;

    for (int i = 0; i < DUCKERS; i++)
        any |= duckers[i].trigger != NO_TRIGGER;
    if (!any && !anything_ducked)
        return;
    active = any ? voices_active_channels() : 0;
    for (int i = 0; i < DUCKERS; i++) {
        if (duckers[i].trigger == NO_TRIGGER)
            continue;
        if (active >> duckers[i].trigger & 1)
            duckers[i].level = max_s32(duckers[i].level - duckers[i].step_down, duckers[i].goal);
        else
            duckers[i].level = min_s32(duckers[i].level + duckers[i].step_up, FULL);
    }
    anything_ducked = false;
    for (int channel = 0; channel < SOUND_CHANNELS; channel++) {
        s32 factor = factor_of(channel);
        if (factor != factors[channel])
            changed |= 1u << channel;
        if (factor != FULL)
            anything_ducked = true;
        factors[channel] = factor;
    }
    if (changed)
        voices_write_channel_volumes(changed);
}
