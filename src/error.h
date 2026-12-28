/* SPDX-License-Identifier: MIT */
#ifndef ERROR_H
#define ERROR_H

#include "iop.h"
#include "snd989.h"

/* Tells the game's handler, or prints a line if it has none. */
void report_error_with(enum snd_error code, u32 a, u32 b, u32 c, u32 d);
static inline void report_error(enum snd_error code) { report_error_with(code, 0, 0, 0, 0); }

/* What the driver prints: anything besides its banner, and which names it does not find */
extern bool messages_on, name_messages_on;
#define MESSAGE(...) ((void)(messages_on ? printf(__VA_ARGS__) : 0))

#endif
