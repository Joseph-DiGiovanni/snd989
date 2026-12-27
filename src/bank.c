/* SPDX-License-Identifier: MIT
 *
 * The banks that are loaded: their lists, and what happens to them when they come and go. */
#include "bank.h"

#include "block_sound.h"
#include "error.h"
#include "memory.h"
#include "spu_memory.h"

static struct block_bank *first_block_bank;
static struct music_bank *first_music_bank;

static bool is_block_bank(const struct bank *bank) { return bank->tag == TAG_BLOCK_BANK; }

/* What was an offset from `base` becomes a pointer. */
#define RELOCATE(field, base) ((field) = (void *)((u8 *)(base) + (u32)(field)))

/* Adding an element to the end of a list, and taking one out */
#define LIST_APPEND(list, element) do { \
        __typeof__(&(list)) end_ = &(list); \
        while (*end_) \
            end_ = &(*end_)->next; \
        (element)->next = NULL; \
        *end_ = (element); \
    } while (0)
#define LIST_REMOVE(list, element) do { \
        __typeof__(&(list)) link_ = &(list); \
        while (*link_ && *link_ != (element)) \
            link_ = &(*link_)->next; \
        if (*link_) \
            *link_ = (element)->next; \
    } while (0)

/* What a load has brought */

void block_bank_prepare(struct block_bank *bank)
{
    RELOCATE(bank->sounds, bank);
    RELOCATE(bank->grains, bank);
    for (s32 i = 0; i < bank->sound_count; i++)
        RELOCATE(bank->sounds[i].grains, bank->grains);
    for (s32 i = 0; i < bank->grain_count; i++)
        if (bank->grains[i].type == GRAIN_TONE)
            bank->grains[i].tone.sample += bank->spu_address;
    LIST_APPEND(first_block_bank, bank);
}

void music_bank_prepare(struct music_bank *bank)
{
    RELOCATE(bank->sounds, bank);
    RELOCATE(bank->programs, bank);
    RELOCATE(bank->tones, bank);
    for (s32 i = 0; i < bank->sound_count; i++) {
        struct music_record *r = &bank->sounds[i];
        r->music = NULL;
        if (r->kind >= RECORD_TONE_1 && r->kind <= RECORD_GROUP)
            r->program_bank.bank = bank;
    }
    for (s32 i = 0; i < bank->program_count; i++)
        RELOCATE(bank->programs[i].tones, bank);
    for (s32 i = 0; i < bank->tone_count; i++)
        bank->tones[i].sample += bank->spu_address;
    LIST_APPEND(first_music_bank, bank);
}

/* Unloading */

static void unload_bank(struct bank *bank)
{
    struct block_bank *b = (struct block_bank *)bank;
    struct music_bank *m = (struct music_bank *)bank;
    bool is_block = is_block_bank(bank);
    u32 spu_size = is_block ? b->spu_size : m->spu_size;

    if (is_block)
        LIST_REMOVE(first_block_bank, b);
    else
        LIST_REMOVE(first_music_bank, m);
    snd_spu_free(is_block ? b->spu_address : m->spu_address, spu_size);
    memory_free(bank);
}

static bool is_loaded(const struct bank *bank)
{
    for (const struct block_bank *b = first_block_bank; b; b = b->next)
        if (&b->head == bank)
            return true;
    for (const struct music_bank *m = first_music_bank; m; m = m->next)
        if (&m->head == bank)
            return true;
    return false;
}

void snd_unload_bank(s32 handle)
{
    struct bank *bank = (struct bank *)handle;

    if (handle == 0 || handle == -1)
        report_error(ERR_UNLOAD_NO_BANK);
    else if (is_loaded(bank))
        unload_bank(bank);
    else
        report_error(handle % 4 == 0 && is_block_bank(bank) ? ERR_UNLOAD_BLOCK_BANK : ERR_UNLOAD_MUSIC_BANK);
}

void banks_unload_all(void)
{
    while (first_music_bank)
        unload_bank(&first_music_bank->head);
    while (first_block_bank)
        unload_bank(&first_block_bank->head);
}
