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

#if !STREAMS
/* In the place of an export that reads the disc */
s32 left_out(void)
{
    printf("989snd: this driver does not read the disc for others\n");
    return 0;
}
#endif

s32 snd_function_gone(void)
{
    report_error(ERR_FUNCTION_GONE);
    return 0;
}
