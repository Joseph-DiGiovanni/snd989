/* SPDX-License-Identifier: MIT
 *
 * The banks that are loaded: their lists, the links between them, and finding sounds in them. */
#include "bank.h"

#include "block_sound.h"
#include "callbacks.h"
#include "error.h"
#include "iop.h"
#include "load.h"
#include "memory.h"
#include "spu_memory.h"
#include "tick.h"
#include "transfer.h"

static struct block_bank *first_block_bank;
static struct music_bank *first_music_bank;
static struct music_block *first_music;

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

static void name_block_prepare(struct name_block *names)
{
    RELOCATE(names->names, names);
}

void block_bank_prepare(struct block_bank *bank)
{
    RELOCATE(bank->sounds, bank);
    RELOCATE(bank->grains, bank);
    RELOCATE(bank->grain_data, bank);
    for (s32 i = 0; i < bank->sound_count; i++) {
        RELOCATE(bank->sounds[i].grains, bank->grains);
        bank->sounds[i].flags &= ~BLOCK_STARTED;
    }
    if (bank->head.flags & BANK_HAS_NAMES) {
        RELOCATE(bank->names, bank);
        name_block_prepare(bank->names);
    }
    if (bank->head.flags & BANK_HAS_USER_DATA)
        RELOCATE(bank->user_data, bank);
    LIST_APPEND(first_block_bank, bank);
}

void music_bank_prepare(struct music_bank *bank)
{
    RELOCATE(bank->sounds, bank);
    for (s32 i = 0; i < bank->sound_count; i++) {
        struct music_record *r = &bank->sounds[i];
        if (r->kind >= RECORD_TONE_1 && r->kind <= RECORD_GROUP)
            r->program_bank.bank = bank;
    }
    LIST_APPEND(first_music_bank, bank);
}

/* A sequence names the bank of its instruments, which has to be there first. */
static void sequence_block_prepare(struct sequence_block *q)
{
    const struct music_bank *m = first_music_bank;

    while (m && m->head.id != q->bank_id)
        m = m->next;
    if (!m)
        report_error_with(ERR_MUSIC_BANK_NOT_LOADED, q->bank_id, 0, 0, 0);
    LIST_APPEND(first_music, &q->head);
}

void music_prepare(struct music_block *music)
{
    struct group_block *g = (struct group_block *)music;

    if (music->tag == TAG_SEQUENCE) {
        sequence_block_prepare((struct sequence_block *)music);
        return;
    }
    /* Anything else than the two is kept, too, but no record finds it. */
    LIST_APPEND(first_music, music);
    if (music->tag != TAG_GROUP)
        return;
    for (s32 i = 0; i < music->part_count; i++) {
        RELOCATE(g->parts[i], g);
        sequence_block_prepare(g->parts[i]);
    }
}

/* Links. Nothing plays music, but the game is told when a record's is missing. */

static void find_music(u32 id)
{
    const struct music_block *music = first_music;

    while (music && !(music->id == id && (music->tag == TAG_SEQUENCE || music->tag == TAG_GROUP)))
        music = music->next;
    if (!music)
        report_error_with(ERR_MUSIC_NOT_LOADED, id, 0, 0, 0);
}

void snd_link_banks(void)
{
    tick_hold();
    for (struct music_bank *bank = first_music_bank; bank; bank = bank->next)
        for (s32 i = 0; i < bank->sound_count; i++) {
            struct music_record *r = &bank->sounds[i];
            r->program_bank.bank = bank;
            if (r->kind == RECORD_SEQUENCE || r->kind == RECORD_GROUP)
                find_music(r->music_id);
        }
    tick_release();
}

/* Unloading */

static void unload_music(struct music_block *music)
{
    struct group_block *g = (struct group_block *)music;

    tick_hold();
    LIST_REMOVE(first_music, music);
    if (music->tag == TAG_GROUP)
        for (s32 i = 0; i < music->part_count; i++)
            LIST_REMOVE(first_music, &g->parts[i]->head);
    tick_release();
    memory_free(music);
}

void snd_unload_music(s32 handle)
{
    for (struct music_block *m = first_music; m; m = m->next)
        if (m == (void *)handle) {
            unload_music(m);
            return;
        }
}

static void stop_sounds_of_bank(const struct bank *bank, bool silence)
{
    if (is_block_bank(bank)) {
        const struct block_bank *b = (const struct block_bank *)bank;
        for (s32 i = 0; i < b->sound_count; i++)
            sounds_stop_of_record(&b->sounds[i], silence);
    }
}

static bool any_plays(const struct bank *bank)
{
    const struct block_bank *b = (const struct block_bank *)bank;
    struct sound_walk walk;
    const struct sound *s;

    if (!is_block_bank(bank))
        return false;
    sound_walk_start(&walk);
    do {
        s = sound_walk_next(&walk);
    } while (s && ((struct block_record *)s->record < b->sounds ||
                   (struct block_record *)s->record >= b->sounds + b->sound_count));
    sound_walk_end(&walk);
    return s;
}

void snd_stop_bank_sounds(s32 bank, s32 silence)
{
    if (!tick_hold())
        return;
    if (any_plays((const struct bank *)bank)) {
        if (!voices_get_ready()) {
            tick_release();
            return;
        }
        stop_sounds_of_bank((const struct bank *)bank, silence);
    }
    tick_release();
}

bool bank_is_loaded(const struct bank *bank)
{
    for (const struct block_bank *b = first_block_bank; b; b = b->next)
        if (&b->head == bank)
            return true;
    for (const struct music_bank *m = first_music_bank; m; m = m->next)
        if (&m->head == bank)
            return true;
    return false;
}

/* What another thread has started of a bank while the tick was let go. What is ending already is left alone. Not
 * inline, for the stack. */
static __attribute__((noinline)) void stop_new_sounds(const struct block_bank *b)
{
    struct sound_walk walk;
    struct sound *s;

    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk)))
        if (!s->stopping && (struct block_record *)s->record >= b->sounds
            && (struct block_record *)s->record < b->sounds + b->sound_count)
            sound_stop(s, true);
    sound_walk_end(&walk);
}

static void unload_bank(struct bank *bank)
{
    struct block_bank *b = (struct block_bank *)bank;
    struct music_bank *m = (struct music_bank *)bank;
    bool is_block = is_block_bank(bank);
    u32 spu_size = is_block ? b->spu_size : m->spu_size;

    if (bank->flags & BANK_HAS_MUSIC && *music_of_bank(bank))
        unload_music(*music_of_bank(bank));
    snd_stop_bank_sounds((s32)bank, true);
    if (is_block) {
        tick_let_go();
        if (!bank_is_loaded(bank))
            return;
        stop_new_sounds(b);
        LIST_REMOVE(first_block_bank, b);
    } else {
        LIST_REMOVE(first_music_bank, m);
    }
    if (spu_size)
        snd_spu_free(is_block ? b->spu_address : m->spu_address, spu_size);
    memory_free(memory_of_bank(bank));
}

static void announce_and_unload(struct bank *bank)
{
    callback_bank((s32)bank, false);
    unload_bank(bank);
}

void bank_take_back(struct bank *bank)
{
    tick_hold_inside();
    unload_bank(bank);
    tick_release();
}

s32 snd_unload_bank(s32 handle)
{
    struct bank *bank = (struct bank *)handle;

    if (handle == 0 || handle == -1) {
        report_error(ERR_UNLOAD_NO_BANK);
        return 0;
    }
    if (!tick_hold())
        return 0;
    if (bank_is_loaded(bank) && any_plays(bank) && !voices_get_ready()) {
        tick_release();
        return 0;
    }
    if (bank_is_loaded(bank))
        announce_and_unload(bank);
    else
        report_error(handle % 4 == 0 && is_block_bank(bank) ? ERR_UNLOAD_BLOCK_BANK : ERR_UNLOAD_MUSIC_BANK);
    tick_release();
    return 0;
}

void banks_unload_all(void)
{
    while (first_music_bank)
        announce_and_unload(&first_music_bank->head);
    while (first_block_bank)
        announce_and_unload(&first_block_bank->head);
    while (first_music)
        unload_music(first_music);
}

void snd_announce_banks(void)
{
    for (struct block_bank *b = first_block_bank; b; b = b->next)
        callback_bank((s32)b, true);
}

/* Sounds of a bank */

static struct bank *bank_of_handle(s32 handle)
{
    return handle == -1 ? &first_block_bank->head : (struct bank *)handle;
}

/* A record of a music bank, NULL for an empty one. */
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
    const struct block_start start = {.volume = volume, .pan = pan, .modifier = modifier, .bend = bend,
                                      .base_volume = -1, .base_pan = -1};

    if (!bank || !is_block_bank(bank))
        return 0;
    return block_play((struct block_bank *)bank, index, &start);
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

/* Sounds by name */

static bool same_name(const char *a, const char *b, int size)
{
    while (size-- > 0)
        if (*a++ != *b++)
            return false;
    return true;
}

static s32 find_in_bank(const struct block_bank *bank, const char *name)
{
    const struct name_block *names = bank->names;
    const struct sound_name *entry;
    s32 sum = (s8)name[0] + (s8)name[4] + (s8)name[8] + (s8)name[12];

    if (!(bank->head.flags & BANK_HAS_NAMES))
        return -1;
    entry = &names->names[names->first_of_hash[abs_s32(sum) % 32]];
    for (; entry->name[0] | entry->name[1] | entry->name[2] | entry->name[3]; entry++)
        if (same_name(entry->name, name, sizeof entry->name))
            return entry->index;
    return -1;
}

static struct block_bank *bank_of_name(const char *name)
{
    struct block_bank *b = first_block_bank;

    while (b && !(b->head.flags & BANK_HAS_NAMES &&
                  same_name(b->names->bank_name, name, sizeof b->names->bank_name)))
        b = b->next;
    if (!b && name_messages_on)
        printf("989snd: no bank with the name %.8s\n", name);
    return b;
}

bool bank_find_name(struct block_bank **bank, const char *name, s32 *index)
{
    struct block_bank *b = *bank ? *bank : first_block_bank;

    for (; b; b = b->next) {
        *index = find_in_bank(b, name);
        if (*index >= 0) {
            *bank = b;
            return true;
        }
        if (*bank)
            break;
    }
    if (name_messages_on)
        printf("989snd: no sound with the name %.16s\n", name);
    return false;
}

/* The block bank that a handle or, without one, a name stands for. False if there is none; *bank is NULL when
 * both are missing. */
static bool choose_bank(s32 handle, const char *bank_name, struct block_bank **bank)
{
    *bank = NULL;
    if (handle) {
        *bank = (struct block_bank *)handle;
        return is_block_bank(&(*bank)->head);
    }
    if (bank_name)
        *bank = bank_of_name(bank_name);
    return !bank_name || *bank;
}

u32 snd_play_named(s32 handle, const char *bank_name, const char *name, s32 volume, s32 pan, s32 modifier,
                   s32 bend)
{
    struct block_bank *bank;
    s32 index;

    if (!choose_bank(handle, bank_name, &bank) || !bank_find_name(&bank, name, &index))
        return 0;
    return snd_play((s32)bank, index, volume, pan, modifier, bend);
}

static const u8 *find_user_data(s32 handle, const char *bank_name, s32 index, const char *name)
{
    struct block_bank *bank;

    if (!choose_bank(handle, bank_name, &bank))
        return NULL;
    if (index == -1 ? !bank_find_name(&bank, name, &index) : !bank)
        return NULL;
    return bank->head.flags & BANK_HAS_USER_DATA ? bank->user_data[index] : NULL;
}

s32 snd_find_sound_data(s32 handle, const char *bank_name, s32 index, const char *name, void *to)
{
    const u8 *data = find_user_data(handle, bank_name, index, name);

    if (!data)
        return 0;
    memcpy(to, data, 16);
    return 1;
}

s32 bank_send_sound_data(s32 handle, const char *bank_name, s32 index, const char *name, u32 address)
{
    const u8 *data = find_user_data(handle, bank_name, index, name);

    if (!data)
        return 0;
    if (!send_to_main(data, (void *)address, 16)) {
        report_error(ERR_DATA_RECORD_NOT_SENT);
        return 0;
    }
    return 1;
}

u32 snd_play_with(const struct snd_play_params *p)
{
    u32 flags = p->flags;
    struct block_start start = {
        .volume = flags & SND_WITH_VOLUME ? p->volume : SND_VOLUME_FULL,
        .pan = flags & SND_WITH_PAN ? p->pan : SND_PAN_OF_BANK,
        .modifier = flags & SND_WITH_MODIFIER ? p->modifier : 0,
        .bend = flags & SND_WITH_BEND ? p->bend : 0,
        .base_volume = -1,
        .base_pan = -1,
    };
    struct bank *bank = NULL;
    s32 index;
    u32 handle;

    if (flags & SND_WITH_REGISTERS)
        memcpy(start.registers, p->registers, sizeof start.registers);
    if (flags & SND_WITH_BANK_HANDLE)
        bank = bank_of_handle(p->bank.handle);
    else if (p->bank.name[0])
        bank = &bank_of_name(p->bank.name)->head;
    if (!bank && (flags & (SND_WITH_BANK_HANDLE | SND_WITH_INDEX) || p->bank.name[0]))
        return 0;
    if (flags & SND_WITH_INDEX) {
        index = p->sound.index;
    } else {
        struct block_bank *named = (struct block_bank *)bank;
        if ((bank && !is_block_bank(bank)) || !bank_find_name(&named, p->sound.name, &index))
            return 0;
        bank = &named->head;
    }
    if (!tick_hold())
        return 0;
    handle = is_block_bank(bank) ? block_play((struct block_bank *)bank, index, &start)
        : bank_play(bank, index, start.volume, start.pan, start.modifier, start.bend);
    tick_release();
    return handle;
}

u32 snd_bank_spu_size(s32 handle)
{
    const struct bank *bank = (const struct bank *)handle;

    if (!bank)
        return 0;
    return is_block_bank(bank) ? ((const struct block_bank *)bank)->spu_size
                               : ((const struct music_bank *)bank)->spu_size;
}
