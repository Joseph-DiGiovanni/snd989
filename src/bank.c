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
#include "music.h"
#include "spu_memory.h"
#include "tick.h"
#include "tone_sound.h"
#include "transfer.h"

enum { PROGRAM_TONES = 32 };            /* as many as a note looks at */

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
    for (s32 i = 0; i < bank->sound_count; i++)
        RELOCATE(bank->sounds[i].grains, bank->grains);
    for (s32 i = 0; i < bank->grain_count; i++)
        if (bank->grains[i].type == GRAIN_TONE)
            bank->grains[i].tone.sample += bank->spu_address;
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

/* The bank of an id, of music first. Sequences can only use one of those. */
static struct music_bank *bank_of_id(u32 id)
{
    struct music_bank *m = first_music_bank;

    while (m && m->head.id != id)
        m = m->next;
    return m;
}

struct music_bank *bank_of_number(s8 number)
{
    struct music_bank *m = first_music_bank;

    while (m && m->head.number != number)
        m = m->next;
    return m;
}

static void sequence_block_prepare(struct sequence_block *q)
{
    RELOCATE(q->events, q);
    q->bank = bank_of_id(q->bank_id);
    if (!q->bank)
        report_error_with(ERR_MUSIC_BANK_NOT_LOADED, q->bank_id, 0, 0, 0);
    LIST_APPEND(first_music, &q->head);
}

void music_prepare(struct music_block *music)
{
    struct group_block *g = (struct group_block *)music;

    if (music->tag != TAG_GROUP) {
        sequence_block_prepare((struct sequence_block *)music);
        return;
    }
    LIST_APPEND(first_music, music);
    for (s32 i = 0; i < music->part_count; i++) {
        RELOCATE(g->parts[i], g);
        g->parts[i]->part.sound.handle = 0;     /* only parts have room for it */
        sequence_block_prepare(g->parts[i]);
    }
}

/* Links. A record may be one of another bank, which it finds by an id or a number. The file's own values stay
 * in the record, so that each time is like the first. */

static bool is_music(const struct music_record *r)
{
    return r->kind == RECORD_SEQUENCE || r->kind == RECORD_GROUP;
}

static void copy_linked_record(struct music_record *r, struct music_bank *bank, bool program_only)
{
    const struct music_record *from;

    r->program_bank.bank = NULL;        /* it can not be played */
    if (!bank || r->part < 0 || r->part >= bank->sound_count)
        return;
    from = &bank->sounds[r->part];
    if (is_music(from))
        return;
    r->kind = from->kind;
    r->program = from->program;
    r->program_bank.bank = from->link_kind < RECORD_LINK ? bank : from->program_bank.bank;
    if (program_only)
        return;
    r->note = from->note;
    r->fine = from->fine;
    r->volume = from->volume;
    r->channel = from->channel;
    r->pan = from->pan;
}

static void link_music(struct music_record *r)
{
    struct music_block *music = first_music;

    while (music && music->id != r->music_id)
        music = music->next;
    r->music = music;
    if (!music)
        report_error_with(ERR_MUSIC_NOT_LOADED, r->music_id, 0, 0, 0);
}

static void link_record(struct music_record *r)
{
    if (is_music(r)) {
        link_music(r);
        return;
    }
    switch (r->link_kind) {
    case RECORD_LINK:
    case RECORD_PROGRAM_LINK:
        copy_linked_record(r, bank_of_id(r->link_id), r->link_kind == RECORD_PROGRAM_LINK);
        break;
    case RECORD_LINK_BY_NUMBER:
    case RECORD_PROGRAM_LINK_BY_NUMBER:
        copy_linked_record(r, bank_of_number(r->link_id), r->link_kind == RECORD_PROGRAM_LINK_BY_NUMBER);
        break;
    case RECORD_OTHER_PROGRAM:
    case RECORD_OTHER_PROGRAM_2:
    case RECORD_OTHER_PROGRAM_3:
        r->kind = r->link_kind - RECORD_OTHER_PROGRAM;
        r->program_bank.bank = bank_of_number(r->link_id);
        break;
    }
}

void snd_link_banks(void)
{
    tick_hold();
    for (struct music_bank *bank = first_music_bank; bank; bank = bank->next)
        for (s32 i = 0; i < bank->sound_count; i++)
            link_record(&bank->sounds[i]);
    tick_release();
}

/* Unloading */

static struct bank *bank_of_handle(s32 handle)
{
    return handle == -1 ? &first_block_bank->head : (struct bank *)handle;
}

static void remove_sequence_block(struct sequence_block *q)
{
    LIST_REMOVE(first_music, &q->head);
    voices_disown(&q->part.sound);
}

/* Whether a block is this music, or a part of it */
static bool belongs_to(const struct music_block *block, const struct music_block *music)
{
    const struct group_block *g = (const struct group_block *)music;

    if (block == music)
        return true;
    if (music->tag == TAG_GROUP)
        for (s32 i = 0; i < music->part_count; i++)
            if (block == &g->parts[i]->head)
                return true;
    return false;
}

static void unload_music(struct music_block *music)
{
    struct group_block *g = (struct group_block *)music;

    tick_hold();
    for (struct music_bank *bank = first_music_bank; bank; bank = bank->next)
        for (s32 i = 0; i < bank->sound_count; i++) {
            struct music_record *r = &bank->sounds[i];
            if (is_music(r) && r->music && belongs_to(r->music, music)) {
                sounds_stop_of_record(r, false);
                r->music = NULL;
            }
        }
    if (music->tag == TAG_GROUP) {
        LIST_REMOVE(first_music, music);
        for (s32 i = 0; i < music->part_count; i++)
            remove_sequence_block(g->parts[i]);
    } else {
        remove_sequence_block((struct sequence_block *)music);
    }
    tick_release();
    memory_free(music);
}

bool music_is_loaded(const struct music_block *music)
{
    for (const struct music_block *m = first_music; m; m = m->next)
        if (m == music)
            return true;
    return false;
}

static bool music_plays(const struct music_block *music)
{
    for (const struct music_bank *bank = first_music_bank; bank; bank = bank->next)
        for (const struct music_record *r = bank->sounds; r < bank->sounds + bank->sound_count; r++)
            if (is_music(r) && r->music && belongs_to(r->music, music) && any_sound_plays_of(r, r + 1))
                return true;
    return false;
}

void snd_unload_music(s32 handle)
{
    struct music_block *music = (struct music_block *)handle;
    enum voice_call call;

    tick_hold();
    call = music_is_loaded(music) && music_plays(music) ? voices_wait_for_lock() : CALL_GOES_ON;
    if (call != CALL_REFUSED && music_is_loaded(music))
        unload_music(music);
    voices_end_call(call);
    tick_release();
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

    callback_bank((s32)bank, false);
    if (bank->flags & BANK_HAS_MUSIC && *music_of_bank(bank))
        unload_music(*music_of_bank(bank));
    snd_stop_bank_sounds((s32)bank, true);
    if (is_block)
        LIST_REMOVE(first_block_bank, b);
    else
        LIST_REMOVE(first_music_bank, m);
    if (spu_size)
        snd_spu_free(is_block ? b->spu_address : m->spu_address, spu_size);
    memory_free(memory_of_bank(bank));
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

s32 snd_unload_bank(s32 handle)
{
    struct bank *bank = (struct bank *)handle;

    if (handle == 0 || handle == -1)
        report_error(ERR_UNLOAD_NO_BANK);
    else if (bank_is_loaded(handle))
        unload_bank_of_call(bank);
    else
        report_error(handle % 4 == 0 && is_block_bank(bank) ? ERR_UNLOAD_BLOCK_BANK : ERR_UNLOAD_MUSIC_BANK);
    return 0;
}

void banks_unload_all(void)
{
    while (first_music_bank)
        unload_bank(&first_music_bank->head);
    while (first_block_bank)
        unload_bank(&first_block_bank->head);
    while (first_music)
        unload_music(first_music);
}

void snd_announce_banks(void)
{
    for (struct block_bank *b = first_block_bank; b; b = b->next)
        callback_bank((s32)b, true);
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
        const struct block_start start = {volume, pan, modifier, bend, -1, -1, NULL};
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
    case RECORD_SEQUENCE:
        return sequence_play(r, volume, pan, modifier);
    case RECORD_GROUP:
        return group_play(r, volume, pan, modifier);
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
        .registers = flags & SND_WITH_REGISTERS ? p->registers : NULL,
    };
    struct bank *bank = NULL;
    s32 index;
    u32 handle = 0;
    enum voice_call call;

    if (flags & SND_WITH_BANK_HANDLE)
        bank = bank_of_handle(p->bank.handle);
    else
        bank = &bank_of_name(p->bank.name)->head;
    if (!bank)
        return 0;
    if (flags & SND_WITH_INDEX) {
        index = p->sound.index;
    } else {
        struct block_bank *named = (struct block_bank *)bank;
        if (!is_block_bank(bank) || !bank_find_name(&named, p->sound.name, &index))
            return 0;
    }
    if (!is_block_bank(bank))
        return snd_play((s32)bank, index, start.volume, start.pan, start.modifier, start.bend);
    tick_hold();
    call = voices_wait_for_lock();
    if (call == CALL_GOES_ON || (call == CALL_HAS_WAITED && bank_is_loaded((s32)bank)))
        handle = block_play((struct block_bank *)bank, index, &start);
    voices_end_call(call);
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
