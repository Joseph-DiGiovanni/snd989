/* SPDX-License-Identifier: MIT
 *
 * The sound chip's memory: a list of the pieces that are free. Who has the others is not known here. */
#include "spu_memory.h"

#include "error.h"
#include "interrupts.h"
#include "iop.h"

enum {
    FIRST_ADDRESS = 0x5040,     /* what is below belongs to the chip and libsd */
    MEMORY_END = 0x200000,
    UNIT = 64,
    REVERB_UNIT = 0x20000,
    PIECES = 129
};

/* A place of the list without a piece has size 0. */
struct piece {
    u32 address, size;
    u32 since;          /* when it got this size: of equal ones the oldest is taken */
};
static struct piece pieces[PIECES];
static u32 changes;

static u32 round_size(u32 size) { return (size + UNIT - 1) & ~(UNIT - 1u); }

static void set_piece(struct piece *p, u32 address, u32 size)
{
    p->address = address;
    p->size = size;
    p->since = changes++;
}

static struct piece *empty_place(void)
{
    for (struct piece *p = pieces; p < pieces + PIECES; p++)
        if (!p->size)
            return p;
    return NULL;
}

void spu_memory_reset(void)
{
    memset(pieces, 0, sizeof pieces);
    set_piece(&pieces[0], FIRST_ADDRESS, MEMORY_END - FIRST_ADDRESS);
}

static bool better(const struct piece *p, const struct piece *best)
{
    return !best || p->size < best->size || (p->size == best->size && (s32)(p->since - best->since) < 0);
}

/* Takes a part out of a free piece. Fails when that leaves two pieces and the list has no place for the
 * second. */
static bool cut(struct piece *p, u32 address, u32 size)
{
    u32 before = address - p->address, after = p->address + p->size - (address + size);

    if (before && after) {
        struct piece *rest = empty_place();
        if (!rest)
            return false;
        /* The lower one first: of two of the same size it is the next to be taken. */
        set_piece(p, p->address, before);
        set_piece(rest, address + size, after);
    } else if (before) {
        set_piece(p, p->address, before);
    } else {
        set_piece(p, address + size, after);
    }
    return true;
}

u32 snd_spu_alloc(u32 size)
{
    struct piece *best = NULL;
    u32 address = 0;
    int state;

    size = round_size(size);
    if (!size)
        return 0;
    state = interrupts_off();
    for (struct piece *p = pieces; p < pieces + PIECES; p++)
        if (p->size >= size && better(p, best))
            best = p;
    if (best) {
        address = best->address;
        cut(best, address, size);
    }
    interrupts_back(state);
    if (!address)
        report_error_with(ERR_NO_SPU_MEMORY, size, 0, 0, 0);
    return address;
}

u32 snd_spu_alloc_at(u32 address, u32 size)
{
    enum snd_error error = ERR_SPU_PLACE_TAKEN;
    int state;

    size = round_size(size);
    state = interrupts_off();
    for (struct piece *p = pieces; p < pieces + PIECES; p++) {
        if (address - p->address >= p->size)
            continue;
        if (size > p->address + p->size - address) {
            error = ERR_SPU_PLACE_TOO_SMALL;
            break;
        }
        if (!cut(p, address, size))
            break;
        interrupts_back(state);
        return address;
    }
    interrupts_back(state);
    report_error(error);
    return 0;
}

void snd_spu_free(u32 address, u32 size)
{
    struct piece *before = NULL, *after = NULL, *place;
    int state;

    size = round_size(size);
    if (!size) {
        report_error_with(ERR_SPU_FREE_NOTHING, address, 0, 0, 0);
        return;
    }
    state = interrupts_off();
    for (struct piece *p = pieces; p < pieces + PIECES; p++) {
        if (!p->size)
            continue;
        if (p->address + p->size == address)
            before = p;
        else if (p->address == address + size)
            after = p;
    }
    if (before) {
        address = before->address;
        size += before->size;
        before->size = 0;
    }
    if (after) {
        size += after->size;
        after->size = 0;
    }
    place = empty_place();
    if (place)
        set_piece(place, address, size);
    interrupts_back(state);
    if (!place)
        report_error(ERR_SPU_LIST_FULL);
}

u32 snd_spu_total_free(void)
{
    u32 total = 0;
    int state = interrupts_off();

    for (int i = 0; i < PIECES; i++)
        total += pieces[i].size;
    interrupts_back(state);
    return total;
}

u32 snd_spu_largest_free(void)
{
    u32 largest = 0;
    int state = interrupts_off();

    for (int i = 0; i < PIECES; i++)
        if (pieces[i].size > largest)
            largest = pieces[i].size;
    interrupts_back(state);
    return largest;
}

static u32 reverb_end(const struct piece *p) { return (p->address + p->size) & ~(REVERB_UNIT - 1u); }

u32 spu_alloc_reverb(u32 size)
{
    struct piece *best = NULL;
    u32 address = 0;
    int state;

    size = round_size(size);
    state = interrupts_off();
    for (struct piece *p = pieces; p < pieces + PIECES; p++) {
        u32 end = reverb_end(p);
        if (p->size && end > p->address && end - p->address >= size && (!best || p->size < best->size))
            best = p;
    }
    if (best) {
        address = reverb_end(best) - size;
        if (!cut(best, address, size))
            address = 0;
    }
    interrupts_back(state);
    if (!address && snd_spu_total_free() >= size)
        report_error_with(ERR_REVERB_PLACE, size, 0, 0, 0);
    return address;
}

u32 snd_spu_free_piece(s32 from, u32 *address)
{
    for (s32 i = from; i >= 0 && i < PIECES; i++)
        if (pieces[i].size) {
            *address = pieces[i].address;
            return pieces[i].size;
        }
    return 0;
}

void snd_print_spu_memory(void)
{
    for (const struct piece *p = pieces; p < pieces + PIECES; p++)
        if (p->size)
            printf("989snd: free in the sound chip: %u (0x%x), %u bytes\n", p->address, p->address, p->size);
}
