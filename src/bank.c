/* SPDX-License-Identifier: MIT
 *
 * The banks that are loaded: their lists, and finding sounds in them. */
#include "bank.h"

#include "block_sound.h"
#include "error.h"
#include "iop.h"
#include "memory.h"
#include "spu_memory.h"
#include "tick.h"
#include "tone_sound.h"

enum { PROGRAM_TONES = 32 };            /* as many as a note looks at */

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

static struct bank *bank_of_handle(s32 handle)
{
    return handle == -1 ? &first_block_bank->head : (struct bank *)handle;
}

static void stop_sounds_of_bank(const struct bank *bank, bool silence)
{
    if (is_block_bank(bank)) {
        const struct block_bank *b = (const struct block_bank *)bank;
        for (s32 i = 0; i < b->sound_count; i++)
            sounds_stop_of_record(&b->sounds[i], silence);
    } else {
        const struct music_bank *m = (const struct music_bank *)bank;
        for (s32 i = 0; i < m->sound_count; i++)
            sounds_stop_of_record(&m->sounds[i], silence);
    }
}

static bool bank_plays(const struct bank *bank)
{
    if (is_block_bank(bank)) {
        const struct block_bank *b = (const struct block_bank *)bank;
        return any_sound_plays_of(b->sounds, b->sounds + b->sound_count);
    } else {
        const struct music_bank *m = (const struct music_bank *)bank;
        return any_sound_plays_of(m->sounds, m->sounds + m->sound_count);
    }
}

void snd_stop_bank_sounds(s32 bank, s32 silence)
{
    enum voice_call call;

    tick_hold();
    call = bank_plays((const struct bank *)bank) ? voices_wait_for_lock() : CALL_GOES_ON;
    if (call == CALL_GOES_ON || (call == CALL_HAS_WAITED && bank_is_loaded(bank)))
        stop_sounds_of_bank((const struct bank *)bank, silence);
    voices_end_call(call);
    tick_release();
}

static void unload_bank(struct bank *bank)
{
    struct block_bank *b = (struct block_bank *)bank;
    struct music_bank *m = (struct music_bank *)bank;
    bool is_block = is_block_bank(bank);
    u32 spu_size = is_block ? b->spu_size : m->spu_size;

    snd_stop_bank_sounds((s32)bank, true);
    if (is_block)
        LIST_REMOVE(first_block_bank, b);
    else
        LIST_REMOVE(first_music_bank, m);
    snd_spu_free(is_block ? b->spu_address : m->spu_address, spu_size);
    memory_free(bank);
}

bool bank_is_loaded(s32 handle)
{
    const struct bank *bank = bank_of_handle(handle);

    for (const struct block_bank *b = first_block_bank; b; b = b->next)
        if (&b->head == bank)
            return true;
    for (const struct music_bank *m = first_music_bank; m; m = m->next)
        if (&m->head == bank)
            return true;
    return false;
}

/* Another thread can have unloaded it while the call waited. */
static void unload_bank_of_call(struct bank *bank)
{
    enum voice_call call;

    tick_hold();
    call = bank_plays(bank) ? voices_wait_for_lock() : CALL_GOES_ON;
    if (call == CALL_GOES_ON || (call == CALL_HAS_WAITED && bank_is_loaded((s32)bank)))
        unload_bank(bank);
    voices_end_call(call);
    tick_release();
}

void snd_unload_bank(s32 handle)
{
    struct bank *bank = (struct bank *)handle;

    if (handle == 0 || handle == -1)
        report_error(ERR_UNLOAD_NO_BANK);
    else if (bank_is_loaded(handle))
        unload_bank_of_call(bank);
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

/* Programs */

const struct program *bank_program(const struct music_bank *bank, s32 number)
{
    if (number < 0 || number >= bank->program_count) {
        report_error(ERR_NO_PROGRAM);
        return NULL;
    }
    return &bank->programs[number];
}

const struct tone *program_next_tone(const struct program *program, s32 note, const struct tone *after)
{
    const struct tone *end = program->tones + min_s32(program->tone_count, PROGRAM_TONES);

    for (const struct tone *t = after ? after + 1 : program->tones; t < end; t++)
        if (note >= t->low_note && note <= t->high_note)
            return t;
    return NULL;
}

/* Sounds of a bank */

/* A record of a music bank, NULL for one that has nothing to play. */
static const struct music_record *music_record(const struct bank *bank, s32 index)
{
    const struct music_bank *m = (const struct music_bank *)bank;

    if (index < 0 || index >= m->sound_count || !m->sounds[index].program_bank.id)
        return NULL;
    return &m->sounds[index];
}

u32 bank_play(struct bank *handle, s32 index, s32 volume, s32 pan, s16 modifier, s16 bend)
{
    struct bank *bank = bank_of_handle((s32)handle);
    const struct music_record *r;

    if (!bank)
        return 0;
    if (is_block_bank(bank)) {
        const struct block_start start = {volume, pan, modifier, bend};
        return block_play((struct block_bank *)bank, index, &start);
    }
    r = music_record(bank, index);
    if (!r)
        return 0;
    switch (r->kind) {
    case RECORD_TONE_1:
    case RECORD_TONE_EXCLUSIVE:
    case RECORD_TONE_3:
        return tone_sound_play(r->program_bank.bank, r, volume, pan, modifier, bend);
    default:
        return 0;
    }
}

s32 snd_does_loop(s32 handle, s32 index)
{
    const struct bank *bank = bank_of_handle(handle);
    const struct music_record *r;

    if (!bank)
        return 0;
    if (is_block_bank(bank))
        return ((const struct block_bank *)bank)->sounds[index].flags & BLOCK_LOOPS;
    r = music_record(bank, index);
    return r && (r->kind == RECORD_TONE_3 || r->kind == RECORD_GROUP ||
                 (r->kind == RECORD_SEQUENCE && !r->repeats));
}

s32 snd_bank_note(s32 handle, s32 index)
{
    const struct bank *bank = bank_of_handle(handle);
    const struct music_record *r;

    if (!bank)
        return 0;
    if (is_block_bank(bank))
        return BLOCK_NOTE * 128;
    r = music_record(bank, index);
    return r && r->kind >= RECORD_TONE_1 && r->kind <= RECORD_TONE_3 ? r->note * 128 + r->fine : 0;
}
