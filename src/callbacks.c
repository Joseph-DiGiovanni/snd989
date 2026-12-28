/* SPDX-License-Identifier: MIT
 *
 * What other modules hang into the driver: functions it calls, and functions the game can call through it. */
#include "callbacks.h"

#include "error.h"

static const struct snd_callbacks *callbacks;
static struct snd_extension *extensions;

void snd_set_callbacks(const struct snd_callbacks *table) { callbacks = table; }

void callback_bank(s32 bank, bool loaded)
{
    if (callbacks && callbacks->bank)
        callbacks->bank(bank, loaded);
}

void callback_channel_volume(s32 channel, s32 volume)
{
    if (callbacks && callbacks->channel_volume)
        callbacks->channel_volume(channel, volume);
}

struct snd_extension *snd_find_extension(s32 number)
{
    struct snd_extension *e = extensions;

    while (e && e->number != number)
        e = e->next;
    return e;
}

s32 snd_add_extension(struct snd_extension *extension)
{
    struct snd_extension **end = &extensions;

    if (snd_find_extension(extension->number)) {
        report_error_with(ERR_EXTENSION_TAKEN, extension->number, extension->number, 0, 0);
        return 0;
    }
    while (*end)
        end = &(*end)->next;
    extension->next = NULL;
    extension->reserved = 0;
    *end = extension;
    return 1;
}

s32 snd_remove_extension(struct snd_extension *extension)
{
    for (struct snd_extension **link = &extensions; *link; link = &(*link)->next)
        if ((*link)->number == extension->number) {
            *link = (*link)->next;
            return 1;
        }
    report_error_with(ERR_EXTENSION_NOT_FOUND, extension->number, extension->number, 0, 0);
    return 0;
}

s32 extension_call(s32 number, s32 function, const s32 a[5], bool *found)
{
    const struct snd_extension *e = snd_find_extension(number);

    *found = false;
    if (!e) {
        report_error_with(ERR_NO_EXTENSION, number, number, 0, 0);
        return 0;
    }
    if (function < 0 || function >= e->count) {
        report_error_with(ERR_NO_EXTENSION_FUNCTION, number, 0, 0, 0);
        return 0;
    }
    *found = true;
    return e->functions[function](a[0], a[1], a[2], a[3], a[4]);
}

/* A number that the scripts of music test. Without music the game can still keep one here. */
static s32 level;

void snd_set_level(s32 value) { level = clamp_s32(value, 0, 127); }
s32 snd_get_level(void) { return level; }

/* 1524 pitch steps are the octave that a game takes for a doubling, reached at 741 miles an hour. */
s32 snd_speed_modifier(s32 miles_an_hour) { return miles_an_hour * 1524 / 741; }
