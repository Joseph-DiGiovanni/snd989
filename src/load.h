/* SPDX-License-Identifier: MIT */
#ifndef LOAD_H
#define LOAD_H

#include "bank.h"

/* Makes what loads need at the first start. False if that fails. */
bool load_init(void);
/* Forgets a load in pieces that has begun. */
void load_give_up(void);

#endif
