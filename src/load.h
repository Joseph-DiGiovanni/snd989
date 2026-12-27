/* SPDX-License-Identifier: MIT */
#ifndef LOAD_H
#define LOAD_H

#include "bank.h"

void load_init(void);

/* A bank with sequences of its own has their address in the word before it. */
static inline struct music_block **music_of_bank(struct bank *bank)
{
    return (struct music_block **)bank - 1;
}

/* What was allocated for it */
static inline void *memory_of_bank(struct bank *bank)
{
    return bank->flags & BANK_HAS_MUSIC ? (void *)music_of_bank(bank) : (void *)bank;
}

#endif
