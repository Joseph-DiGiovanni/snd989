/* SPDX-License-Identifier: MIT
 *
 * The sequences and groups that are loaded, the links from the records of music banks to them, and the
 * instruments. */
#include "music.h"

#include "error.h"
#include "memory.h"
#include "tick.h"

enum { PROGRAM_TONES = 32 };            /* as many as a note looks at */

static struct music_block *first_music;

/* What a load has brought */

void programs_prepare(struct music_bank *bank)
{
    RELOCATE(bank->programs, bank);
    RELOCATE(bank->tones, bank);
    for (s32 i = 0; i < bank->sound_count; i++)
        bank->sounds[i].music = NULL;
    for (s32 i = 0; i < bank->program_count; i++)
        RELOCATE(bank->programs[i].tones, bank);
    for (s32 i = 0; i < bank->tone_count; i++)
        bank->tones[i].sample += bank->spu_address;
}

/* A sequence names the bank of its instruments, which has to be there first. */
static void sequence_block_prepare(struct sequence_block *q)
{
    struct music_bank *m = banks_first_of_music();

    while (m && m->head.id != q->bank_id)
        m = m->next;
    RELOCATE(q->events, q);
    q->bank = m;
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
        g->parts[i]->part.sound.handle = 0;     /* only parts have room for it */
        sequence_block_prepare(g->parts[i]);
    }
}

/* Links */

void music_link(struct music_record *r)
{
    struct music_block *music = first_music;

    while (music && !(music->id == r->music_id && (music->tag == TAG_SEQUENCE || music->tag == TAG_GROUP)))
        music = music->next;
    r->music = music;
    if (!music)
        report_error_with(ERR_MUSIC_NOT_LOADED, r->music_id, 0, 0, 0);
}

/* Unloading */

/* The voices of a part that has been stopped go on with their release, but the part's memory goes away.
 * What it was paused with stays silent. */
static void remove_sequence_block(struct sequence_block *q)
{
    static struct sound paused = {.type = SOUND_PART, .paused = true};

    LIST_REMOVE(first_music, &q->head);
    for (struct voice *v = voices; v < voices + VOICES; v++)
        if (v->owner == &q->part.sound)
            v->owner = q->part.sound.paused ? &paused : NULL;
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

void music_unload(struct music_block *music)
{
    struct group_block *g = (struct group_block *)music;

    tick_hold_inside();
    for (struct music_bank *bank = banks_first_of_music(); bank; bank = bank->next)
        for (s32 i = 0; i < bank->sound_count; i++) {
            struct music_record *r = &bank->sounds[i];
            if (record_is_music(r) && r->music && belongs_to(r->music, music)) {
                sounds_stop_of_record(r, false);
                r->music = NULL;
            }
        }
    if (music->tag == TAG_SEQUENCE)
        remove_sequence_block((struct sequence_block *)music);
    else
        LIST_REMOVE(first_music, music);
    if (music->tag == TAG_GROUP)
        for (s32 i = 0; i < music->part_count; i++)
            remove_sequence_block(g->parts[i]);
    tick_release();
    memory_free(music);
}

void snd_unload_music(s32 handle)
{
    for (struct music_block *m = first_music; m; m = m->next)
        if (m == (void *)handle) {
            music_unload(m);
            return;
        }
}

void music_unload_all(void)
{
    while (first_music)
        music_unload(first_music);
}

/* Instruments */

struct music_bank *bank_of_number(s8 number)
{
    struct music_bank *m = banks_first_of_music();

    while (m && m->head.number != number)
        m = m->next;
    return m;
}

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
