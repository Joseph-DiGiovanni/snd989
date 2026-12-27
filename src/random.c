/* SPDX-License-Identifier: MIT
 *
 * A generalized feedback shift register: each number is one 103 places on in a ring of 250, by exclusive
 * or. */
#include "random.h"

enum { NUMBERS = 250, OTHER = 103 };

static u16 numbers[NUMBERS];
static u8 place;

/* The generator that fills the ring: 15 bits of a linear congruence. */
static u32 seed_draw(u32 *state)
{
    *state = *state * 22695477 + 1;
    return *state >> 16 & 0x7FFF;
}

void random_init(void)
{
    u32 state = 12345;

    for (int i = 0; i < NUMBERS; i++)
        numbers[i] = seed_draw(&state);
    for (int i = 0; i < NUMBERS; i++)
        if (seed_draw(&state) > 0x4000)
            numbers[i] |= 0x8000;
    /* Sixteen of them get each its own highest bit, so that every bit goes through the longest period. */
    for (int bit = 0; bit < 16; bit++) {
        u16 *n = &numbers[11 * bit + 3];
        *n = (*n & 0xFFFF >> bit) | 0x8000 >> bit;
    }
    place = 0;
}

u32 random_next(void)
{
    u32 other = place + OTHER < NUMBERS ? place + OTHER : place + OTHER - NUMBERS;
    u32 number = numbers[place] ^= numbers[other];

    if (++place == NUMBERS)
        place = 0;
    return number;
}
