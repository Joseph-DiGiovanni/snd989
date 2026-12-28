/* SPDX-License-Identifier: MIT */
#ifndef TONE_SOUND_H
#define TONE_SOUND_H

#include "bank.h"

/* Plays the tones of a program that cover a record's note. The result is a handle, or 0. */
u32 tone_sound_play(const struct music_bank *bank, const struct music_record *record, s32 volume, s32 pan,
                    s16 modifier, s16 bend);

#endif
