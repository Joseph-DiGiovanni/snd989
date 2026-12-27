/* SPDX-License-Identifier: MIT
 *
 * The volumes of the channels and what the chip gets of them. */
#include "volume.h"

#include "error.h"
#include "iop.h"
#include "snd989.h"

enum { PAN_UNIT = 16383 };

static s32 channel_volumes[CHANNELS];
static s16 output_mode;

/* Channels */

void snd_set_channel_volume(s32 channel, s32 volume)
{
    if (channel == NO_CHANNEL) {
        report_error(ERR_CHANNEL_NOT_SETTABLE);
        return;
    }
    volume = clamp_s32(volume, 0, SND_VOLUME_FULL);
    if (channel >= 0 && channel < CHANNELS)
        channel_volumes[channel] = volume;
    if (channel == MASTER_CHANNEL) {
        /* The first core's sound goes through the second's, whose volume so is that of all. */
        u16 master = volume * PAN_UNIT / SND_VOLUME_FULL;
        sceSdSetParam(SD_MVOLL | 1, master);
        sceSdSetParam(SD_MVOLR | 1, master);
    }
}

s32 snd_get_channel_volume(s32 channel)
{
    return channel >= 0 && channel < CHANNELS ? channel_volumes[channel] : 0;
}

void snd_set_output_mode(s32 mode) { output_mode = mode; }
s32 snd_get_output_mode(void) { return output_mode; }

void volume_start(void)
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
    sceSdSetCoreAttr(SD_CORE_SPDIF_MODE, 0);
    sceSdSetCoreAttr(SD_CORE_EFFECT_ENABLE | 0, 0);
    for (s32 channel = NO_CHANNEL; channel < CHANNELS; channel++)
        channel_volumes[channel] = SND_VOLUME_FULL;
    for (s32 channel = 0; channel < SOUND_CHANNELS; channel++)
        snd_set_channel_volume(channel, SND_VOLUME_FULL);
    snd_set_channel_volume(MASTER_CHANNEL, SND_VOLUME_FULL);
}
