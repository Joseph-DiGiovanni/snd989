/* SPDX-License-Identifier: MIT */
#include "error.h"

static snd_error_handler error_handler;
bool messages_on = true, name_messages_on = true;

void snd_set_error_handler(snd_error_handler handler) { error_handler = handler; }

void report_error_with(enum snd_error code, u32 a, u32 b, u32 c, u32 d)
{
    if (error_handler)
        error_handler(code, a, b, c, d);
    else
        MESSAGE("989snd: error %d (%u, %u, %u, %u)\n", code, a, b, c, d);
}

s32 snd_function_gone(void)
{
    report_error(ERR_FUNCTION_GONE);
    return 0;
}
