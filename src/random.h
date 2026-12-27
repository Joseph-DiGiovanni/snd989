/* SPDX-License-Identifier: MIT */
#ifndef RANDOM_H
#define RANDOM_H

#include "types.h"

/* The same row of numbers each time the module is loaded, 0 to 65535. */
void random_init(void);
u32 random_next(void);

#endif
