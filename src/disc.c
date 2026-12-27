/* SPDX-License-Identifier: MIT
 *
 * The disc drive, for banks and for other modules. */
#include "iop.h"
#include "snd989.h"

enum { DIRECT_TRIES = 100 };
/* Commands */

s32 snd_read_to_iop(u32 sector, u32 count, void *to)
{
    struct cd_mode direct = {.tries = DIRECT_TRIES, .spin = 1};
    return sceCdRead(sector, count, to, &direct);
}

s32 snd_read_sync(s32 how) { return sceCdSync(how); }
s32 snd_read_error(void) { return sceCdGetError(); }
s32 snd_break_read(void) { return sceCdBreak(); }
