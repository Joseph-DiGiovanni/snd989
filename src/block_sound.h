/* SPDX-License-Identifier: MIT */
#ifndef BLOCK_SOUND_H
#define BLOCK_SOUND_H

#include "bank.h"

enum { BLOCK_NOTE = 60 };           /* that of every block sound until the game sets another */

enum grain_type { GRAIN_TONE = 1 };

struct grain {
    s32 type;
    s16 delay;
    u16 unused;
    union {
        struct tone tone;
        u8 room[32];
    };
};
_Static_assert(sizeof(struct grain) == 40, "as in the file");

#endif
