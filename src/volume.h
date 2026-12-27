/* SPDX-License-Identifier: MIT */
#ifndef VOLUME_H
#define VOLUME_H

#include "types.h"

/* Volume channels: some for sounds, one whose sounds are not scaled, and the master. */
enum {
    SOUND_CHANNELS = 7,
    NO_CHANNEL = SOUND_CHANNELS,
    MASTER_CHANNEL,
    CHANNELS = MASTER_CHANNEL + 8
};

enum output_mode { OUTPUT_STEREO, OUTPUT_MONO, OUTPUT_PLAIN_STEREO };

void volume_start(void);

#endif
