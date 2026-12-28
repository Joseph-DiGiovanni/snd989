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

static void reset_factors(void)
{
    for (int i = 0; i < SOUND_CHANNELS; i++)
        factors[i] = FULL;
}

void duckers_reset(void)
{
    for (int i = 0; i < DUCKERS; i++)
        duckers[i].trigger = NO_TRIGGER;
    reset_factors();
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

/* The factors of all the channels that have changed get the level of each ducker that moves, whether it is
 * for them or for one before it. The original does so, and a game can hear it. */
void duckers_tick(void)
{
    u32 active = 0, changed = 0;

    for (int i = 0; i < DUCKERS; i++)
        if (duckers[i].trigger != NO_TRIGGER)
            active = 1;
    if (!active)
        return;
    active = voices_active_channels();
    for (int i = 0; i < DUCKERS; i++) {
        s32 level = duckers[i].level;

        if (duckers[i].trigger == NO_TRIGGER)
            continue;
        if (active >> duckers[i].trigger & 1)
            level = max_s32(level - duckers[i].step_down, duckers[i].goal);
        else
            level = min_s32(level + duckers[i].step_up, FULL);
        if (level != duckers[i].level) {
            if (!changed)
                reset_factors();
            changed |= duckers[i].channels;
            duckers[i].level = level;
        }
        for (int channel = 0; channel < SOUND_CHANNELS; channel++)
            if (changed >> channel & 1)
                factors[channel] = min_s32(factors[channel], level);
    }
    if (changed)
        voices_write_channel_volumes(changed);
}
