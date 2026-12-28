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

void duckers_reset(void)
{
    for (int i = 0; i < DUCKERS; i++)
        duckers[i].trigger = NO_TRIGGER;
    for (int i = 0; i < SOUND_CHANNELS; i++)
        factors[i] = FULL;
}

s32 ducker_scale(s32 volume, s32 channel) { return volume * factors[channel] / FULL; }

static s32 step_of_time(s32 way, s32 time)
{
    s32 steps = max_s32(time * STEPS_PER_TIME >> 16, 1);
    return max_s32(way / steps, 1);
}

void snd_set_ducker(s32 number, const struct snd_ducker *d)
{
    if (number < 0 || number >= DUCKERS)
        return;
    tick_hold();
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

/* While no ducker is on, or all that are on rest at the full level, the channels stay as they are, even if one that
 * turned them down is gone. The original does so, and a game can hear it. */
void duckers_tick(void)
{
    u32 active;
    bool any = false, at_work = false;

    for (int i = 0; i < DUCKERS; i++)
        any |= duckers[i].trigger != NO_TRIGGER;
    if (!any)
        return;
    active = voices_active_channels();
    if (!active)
        return;
    for (int i = 0; i < DUCKERS; i++) {
        bool triggered;

        if (duckers[i].trigger == NO_TRIGGER)
            continue;
        triggered = active >> duckers[i].trigger & 1;
        at_work |= duckers[i].channels && (triggered || duckers[i].level != FULL);
        if (triggered)
            duckers[i].level = max_s32(duckers[i].level - duckers[i].step_down, duckers[i].goal);
        else
            duckers[i].level = min_s32(duckers[i].level + duckers[i].step_up, FULL);
    }
    if (!at_work)
        return;
    for (int channel = 0; channel < SOUND_CHANNELS; channel++) {
        s32 factor = factor_of(channel);

        if (factor == factors[channel])
            continue;
        factors[channel] = factor;
        voices_write_channel_volumes(1u << channel);
    }
}
