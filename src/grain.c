/* SPDX-License-Identifier: MIT
 *
 * What each type of grain does. A grain that moves the position leaves it one before the grain to go to. */
#include "block_sound.h"

#include "error.h"

/* The nearest grain of a type before or behind the present one, or -1 */
static s32 find_grain(const struct block_sound *b, s32 type, s32 direction)
{
    const struct block_record *record = block_record(b);

    for (s32 i = b->position + direction; i >= 0 && i < record->grain_count; i += direction)
        if (record->grains[i].type == type)
            return i;
    return -1;
}

static s32 fail(enum snd_error error, u32 number)
{
    report_error_with(error, number, 0, 0, 0);
    return GRAIN_FAILED;
}

s32 grain_run(struct block_sound *b, const struct grain *g)
{
    s32 place;

    switch (g->type) {
    case GRAIN_NONE:
    case GRAIN_2:
    case GRAIN_3:
    case GRAIN_WAIT:
    case GRAIN_LOOP_START:
        return 0;
    case GRAIN_TONE:
        block_play_tone(b, &g->tone);
        return 0;
    case GRAIN_LOOP_END:
        place = find_grain(b, GRAIN_LOOP_START, -1);
        if (place < 0)
            return fail(ERR_LOOP_WITHOUT_START, 0);
        b->position = place - 1;
        return 0;
    case GRAIN_LOOP_LEAVE:
        place = find_grain(b, GRAIN_LOOP_END, 1);
        if (place < 0)
            return fail(ERR_LOOP_WITHOUT_END, 0);
        b->position = place;
        return 0;
    case GRAIN_END:
        return GRAIN_FAILED;
    default:
        return GRAIN_FAILED;
    }
}
