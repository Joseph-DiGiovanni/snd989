/* SPDX-License-Identifier: MIT
 *
 * From volumes and pans to what the chip gets. */
#include "volume.h"

#include "callbacks.h"
#include "ducker.h"
#include "error.h"
#include "iop.h"
#include "ring.h"
#include "snd989.h"
#include "pan_tables.h"
#include "tick.h"
#include "voice.h"

enum { LEVEL_MAX = FULL_VOLUME * LEVEL_UNIT, PAN_UNIT = 16383 };

static s32 channel_volumes[CHANNELS];
static s16 output_mode;
static const struct pan_entry *pan_table = constant_power_pan;

/* Pairs */

static void choose_signs(struct volume_pair *pair, s32 left, s32 right, bool behind)
{
    const struct volume_pair old = *pair;

    if (!behind) {
        bool negative;
        if ((old.left < 0) == (old.right < 0))
            negative = old.left < 0;
        else
            negative = abs_s32(old.left) > abs_s32(old.right) ? old.left < 0 : old.right < 0;
        pair->left = negative ? -left : left;
        pair->right = negative ? -right : right;
    } else if (output_mode == OUTPUT_PLAIN_STEREO) {
        pair->left = left;
        pair->right = right;
    } else {
        /* One side is turned round: the one that is so already, or that with the smaller change. */
        bool turn_right;
        if ((old.left < 0) != (old.right < 0))
            turn_right = old.right < 0;
        else
            turn_right = old.left < 0 ? right > left : right < left;
        pair->left = turn_right ? left : -left;
        pair->right = turn_right ? -right : right;
    }
}

void volume_set_pair_with(const struct pan_entry *table, struct volume_pair *pair, s32 level, s32 angle)
{
    const struct pan_entry *entry;
    s32 place;

    if (!level || output_mode == OUTPUT_MONO) {
        pair->left = pair->right = level;
        return;
    }
    place = wrap_angle(angle + 90);
    if (place < 180) {
        entry = &table[place];
        choose_signs(pair, level * entry->left / PAN_UNIT, level * entry->right / PAN_UNIT, false);
    } else {
        entry = &table[place - 180];
        choose_signs(pair, level * entry->right / PAN_UNIT, level * entry->left / PAN_UNIT, true);
    }
}

void volume_set_pair(struct volume_pair *pair, s32 level, s32 angle)
{
    volume_set_pair_with(pan_table, pair, level, angle);
}

void snd_set_pan_table(const void *table) { pan_table = table; }
void volume_choose_pan_table(bool linear) { pan_table = linear ? linear_pan : constant_power_pan; }

s32 midi_pan_angle(s32 value) { return value < 64 ? 270 + value * 90 / 64 : (value - 64) * 90 / 63; }
s32 snd_midi_pan(s32 pan) { return midi_pan_angle((s8)pan); }

/* Channels */

s32 volume_scale(s32 value, s32 channel)
{
    s32 volume;

    if (channel >= SOUND_CHANNELS)
        return value;
    volume = channel_volumes[channel];
    volume = ducker_scale(volume, channel);
    value = min_s32(value, LEVEL_MAX) * volume / SND_VOLUME_FULL;
    return value < 0 ? -(value * value / LEVEL_MAX) : value * value / LEVEL_MAX;
}

s32 volume_of_game(s32 volume, s32 base)
{
    return min_s32((volume == SND_VOLUME_KEEP ? SND_VOLUME_FULL : volume) * base >> 10, FULL_VOLUME);
}

static void set_channel_volume(s32 channel, s32 volume)
{
    enum voice_call call;

    tick_hold();
    call = channel >= 0 && channel < SOUND_CHANNELS ? voices_wait_for_lock() : CALL_GOES_ON;
    if (call == CALL_REFUSED) {
        voices_end_call(call);
        tick_release();
        return;
    }
    if (channel >= 0 && channel < CHANNELS)
        channel_volumes[channel] = volume;
    callback_channel_volume(channel, volume);
    if (channel == MASTER_CHANNEL) {
        /* The first core's sound goes through the second's, whose volume so is that of all. */
        u16 master = volume * PAN_UNIT / SND_VOLUME_FULL;
        sceSdSetParam(SD_MVOLL | 1, master);
        sceSdSetParam(SD_MVOLR | 1, master);
    } else if (channel >= 0 && channel < SOUND_CHANNELS) {
        voices_write_channel_volumes(1u << channel);
        ring_channel_changed(channel);
    }
    voices_end_call(call);
    tick_release();
}

void snd_set_channel_volume(s32 channel, s32 volume)
{
    if (channel == NO_CHANNEL) {
        report_error(ERR_CHANNEL_NOT_SETTABLE);
        return;
    }
    volume = clamp_s32(volume, 0, SND_VOLUME_FULL);
    if (channel < 0 || channel >= CHANNELS || channel_volumes[channel] != volume)
        set_channel_volume(channel, volume);
}

s32 snd_get_channel_volume(s32 channel)
{
    return channel >= 0 && channel < CHANNELS ? channel_volumes[channel] : 0;
}

void snd_set_output_mode(s32 mode) { output_mode = mode; }
s32 snd_get_output_mode(void) { return output_mode; }

static void set_up_mixer(u32 flags)
{
    static const struct {
        u16 entry, value;
    } settings[] = {
        {SD_MMIX | 0, 0x0F00},      /* voices, dry and to the reverb */
        {SD_MMIX | 1, 0x0F0C},      /* and the first core's sound */
        {SD_MVOLL | 0, 0x3FFF}, {SD_MVOLR | 0, 0x3FFF},
        {SD_EVOLL | 0, 0}, {SD_EVOLR | 0, 0}, {SD_EVOLL | 1, 0}, {SD_EVOLR | 1, 0},
        {SD_AVOLL | 1, 0x7FFF}, {SD_AVOLR | 1, 0x7FFF},
    };

    for (size_t i = 0; i < COUNT_OF(settings); i++)
        sceSdSetParam(settings[i].entry, settings[i].value);
    sceSdSetCoreAttr(SD_CORE_SPDIF_MODE, (flags & SND_START_DVD ? SD_SPDIF_MEDIA_DVD : 0) |
                                             (flags & SND_START_MAY_COPY ? 0 : SD_SPDIF_COPY_PROHIBIT));
    sceSdSetCoreAttr(SD_CORE_EFFECT_ENABLE | 0, 0);
}

void volume_start(u32 flags)
{
    if (!(flags & SND_START_LEAVE_CHIP))
        set_up_mixer(flags);
    for (s32 channel = 0; channel < SOUND_CHANNELS; channel++)
        snd_set_channel_volume(channel, SND_VOLUME_FULL);
    set_channel_volume(MASTER_CHANNEL, SND_VOLUME_FULL);
}
