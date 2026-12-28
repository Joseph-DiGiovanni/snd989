/* SPDX-License-Identifier: MIT
 *
 * Music: sequences of MIDI events, alone or as the parts of a group. */
#include "music.h"

#include "error.h"
#include "iop.h"
#include "tick.h"

enum { SEQUENCES = 32, GROUPS = 4 };
enum { PROGRAM_TONES = 32 };            /* as many as a note looks at */
enum { NOT_BEGUN = -1 };
enum { HUNDREDTHS = 100, PAN_CENTER = 64 };

static struct sequence sequences[SEQUENCES];
static struct group groups[GROUPS];

static struct sequence *sequence_of(struct sound *s) { return (struct sequence *)s; }

void music_reset(void)
{
    sound_pool_set(SOUND_SEQUENCE, sequences, SEQUENCES, sizeof sequences[0]);
    sound_pool_set(SOUND_GROUP, groups, GROUPS, sizeof groups[0]);
}

/* Starting */

static void set_common(struct sound *s, const struct music_record *record, s32 volume, s32 pan, s16 modifier)
{
    s->record = record;
    s->channel = record->channel;
    s->volume = volume_of_game(volume, record->volume);
    s->pan = pan == SND_PAN_OF_BANK || pan == SND_PAN_KEEP ? record->pan : pan;
    s->modifier = modifier;
}

static void reset_channels(struct sequence *q)
{
    q->sustained = q->muted = 0;
    memset(q->bends, 0, sizeof q->bends);
    memset(q->programs, 0, sizeof q->programs);
    memset(q->volumes, FULL_VOLUME, sizeof q->volumes);
    memset(q->pans, PAN_CENTER, sizeof q->pans);
}

/* The state of a sequence that has not begun. */
static void reset_sequence(struct sequence *q, const struct sequence_block *block, u8 repeats)
{
    q->block = block;
    q->bank = block->bank;
    q->position = block->events;
    q->tempo = block->tempo;
    q->countdown = NOT_BEGUN;
    q->carry = 0;
    q->has_time = false;
    q->status = 0;
    q->repeats = repeats;
    reset_channels(q);
}

u32 sequence_play(const struct music_record *record, s32 volume, s32 pan, s16 modifier)
{
    const struct music_block *music = record->music;
    const struct sequence_block *block = record->music;
    struct sequence *q;

    if (!music) {
        report_error(ERR_SEQUENCE_NO_MUSIC);
        return 0;
    }
    if (music->tag == TAG_GROUP) {
        if (record->part < 0 || record->part >= music->part_count) {
            report_error(ERR_SEQUENCE_NO_PART);
            return 0;
        }
        block = ((const struct group_block *)music)->parts[record->part];
    }
    if (!block->bank)
        return 0;
    q = sequence_of(sound_take_place(SOUND_SEQUENCE));
    if (!q)
        return SND_NO_HANDLE;       /* what the original gives, and no handle at all */
    set_common(&q->sound, record, volume, pan, modifier);
    q->sound.ramp_base = record->volume;
    q->group = NULL;
    reset_sequence(q, block, record->repeats);
    sound_new_handle(&q->sound);
    sound_enter(&q->sound);
    return q->sound.handle;
}

bool part_plays(const struct sequence_block *part) { return sound_plays(&part->part.sound); }

void part_start(struct group *g, s32 number, const struct sound *from)
{
    struct sequence_block *block;
    struct sequence *q;

    if (number < 0 || number >= g->block->head.part_count)
        return;
    block = g->block->parts[number];
    if (part_plays(block) || !block->bank)
        return;
    q = &block->part;
    memset(&q->sound, 0, sizeof q->sound);
    q->sound.type = SOUND_PART;
    q->sound.handle = SND_HANDLE_PLAYING;
    q->sound.record = g->sound.record;
    q->sound.channel = from->channel;
    q->sound.volume = from->volume;
    q->sound.pan = from->pan;
    q->sound.modifier = from->modifier;
    q->sound.paused = from->paused;
    q->group = g;
    block->events[0] = 0;       /* a part begins at once, whatever its first time is */
    reset_sequence(q, block, 0);
    sound_enter(&q->sound);
    sound_add_follower(&g->sound, &q->sound);
}

u32 group_play(const struct music_record *record, s32 volume, s32 pan, s16 modifier)
{
    struct group_block *block = record->music;
    struct group *g;

    if (!block) {
        report_error(ERR_GROUP_NO_MUSIC);
        return 0;
    }
    for (g = groups; g < groups + GROUPS; g++)
        if (sound_plays(&g->sound) && g->block == block)
            return 0;
    g = group_of(sound_take_place(SOUND_GROUP));
    if (!g)
        return 0;
    set_common(&g->sound, record, volume, pan, modifier);
    /* ramp_base stays 0, as the original leaves it: each volume ramp of a group ends in silence. */
    g->block = block;
    memset(g->macros, 0, sizeof g->macros);
    memset(g->filters, 0, sizeof g->filters);
    sound_new_handle(&g->sound);
    part_start(g, 0, &g->sound);
    sound_enter(&g->sound);
    return g->sound.handle;
}

/* Instruments, those of tone sounds as well */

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

/* Notes */

static void set_level(const struct sequence *q, struct voice *v)
{
    s32 level = v->velocity * q->volumes[v->midi_channel] / FULL_VOLUME;

    level = level * LEVEL_UNIT * v->tone_volume / FULL_VOLUME;
    level = level * v->program_volume / FULL_VOLUME;
    level = level * q->sound.volume / FULL_VOLUME;
    volume_set_pair(&v->pair, level, midi_pan_angle(q->pans[v->midi_channel]) + q->sound.pan + v->tone_pan);
}

static void note_on(struct sequence *q, u32 channel, s8 key, s8 velocity)
{
    const struct program *program = bank_program(q->bank, q->programs[channel]);
    const struct tone *tone = NULL;

    if (!program)
        return;
    voices_lock();
    while ((tone = program_next_tone(program, key, tone))) {
        struct voice *v = voice_allocate(q->sound.channel, tone->priority);
        if (!v)
            continue;
        voice_set_tone(v, tone);
        v->program_volume = program->volume;
        v->tone_pan += program->pan;
        v->velocity = velocity;
        v->midi_channel = channel;
        v->sustained = false;
        v->note = key;
        v->fine = 0;
        v->bend = q->bends[channel];
        v->modifier = q->sound.modifier;
        set_level(q, v);
        voice_start(v, &q->sound, tone);
    }
    voices_unlock();
}

/* The voices of a sequence, those in their release included, in the order in which they were started. */
static struct voice *next_voice(const struct sequence *q, struct voice *v)
{
    while (v && v->owner != &q->sound)
        v = v->next;
    return v;
}
#define FOR_EACH_VOICE_OF(q, v) \
    for (struct voice *v = next_voice(q, voices_first_playing()); v; v = next_voice(q, v->next))

static void note_off(struct sequence *q, u32 channel, s8 key)
{
    bool hold = q->sustained >> channel & 1;

    voices_lock();
    FOR_EACH_VOICE_OF (q, v)
        if (v->midi_channel == channel && v->note == key) {
            if (hold)
                v->sustained = true;
            else
                voice_stop(v);
        }
    voices_unlock();
}

static void let_go_of_held(struct sequence *q, u32 channels)
{
    voices_lock();
    FOR_EACH_VOICE_OF (q, v)
        if (v->sustained && channels >> v->midi_channel & 1)
            voice_stop(v);
    voices_unlock();
}

static void set_bend(struct sequence *q, u32 channel, u32 wheel)
{
    q->bends[channel] = wheel * 65535 / 16383 - 32768;
    voices_lock();
    FOR_EACH_VOICE_OF (q, v)
        if (v->midi_channel == channel) {
            v->bend = q->bends[channel];
            voice_write_pitch(v);
        }
    voices_unlock();
}

/* Events. Each is read behind its status, and leaves the position at what follows it. */

static enum event_result control(struct sequence *q, u32 channel, u32 controller, u32 value)
{
    enum { BANK_SELECT = 0, VOLUME = 7, PAN = 10, SUSTAIN = 64, SWITCHED_ON = 64 };
    const struct music_bank *bank;

    switch (controller) {
    case BANK_SELECT:
        bank = bank_of_number(value);
        if (!bank) {
            report_error_with(ERR_NO_BANK_OF_NUMBER, value, 0, 0, 0);
            return EVENT_ENDS_SEQUENCE;
        }
        q->bank = bank;
        break;
    case VOLUME:
        q->volumes[channel] = value;
        break;
    case PAN:
        q->pans[channel] = value;
        break;
    case SUSTAIN:
        if (value >= SWITCHED_ON) {
            q->sustained |= 1u << channel;
        } else {
            q->sustained &= ~(1u << channel);
            let_go_of_held(q, 1u << channel);
        }
        break;
    }
    return EVENT_DONE;
}

/* A tempo with which there is no time to count ends the sequence. */
static enum event_result set_tempo(struct sequence *q, u32 tempo)
{
    s32 tens = q->block->pulses_per_quarter / 10;
    u32 tenth = tens > 0 ? tempo / tens : 0;

    if (!tenth)
        return EVENT_ENDS_SEQUENCE;
    q->tempo = tempo;
    q->pulses_per_tick = TICK_MICROSECONDS * 1000 / tenth;
    return EVENT_DONE;
}

static enum event_result meta_event(struct sequence *q)
{
    enum { END_OF_TRACK = 0x2F, TEMPO = 0x51, MOST_REPEATS = 128 };
    const u8 *p = q->position;

    switch (p[0]) {
    case END_OF_TRACK:
        if (q->repeats && q->repeats <= MOST_REPEATS && --q->repeats == 0)
            return EVENT_ENDS_SEQUENCE;
        /* A track without any time in it would go round here for ever. */
        if (!q->has_time)
            return EVENT_ENDS_SEQUENCE;
        q->has_time = false;
        q->position = q->block->events;
        return EVENT_DONE;
    case TEMPO:
        q->position = p + 5;
        return set_tempo(q, p[2] << 16 | p[3] << 8 | p[4]);
    default:
        report_error_with(ERR_META_EVENT, (s8)p[0], 0, 0, 0);
        return EVENT_ENDS_SEQUENCE;
    }
}

static enum event_result system_event(struct sequence *q)
{
    enum { SCRIPT = 0x75, END = 0xF7 };

    if (*q->position == SCRIPT) {
        q->position++;
        return script_run(q, &q->position);
    }
    report_error(ERR_SYSTEM_EVENT);
    while (*q->position++ != END)
        ;
    return EVENT_DONE;
}

static enum event_result event(struct sequence *q)
{
    u32 channel;
    const u8 *p;

    if (*q->position & 0x80)
        q->status = *q->position++;
    p = q->position;
    channel = q->status & 15;
    switch (q->status >> 4) {
    case 0x8:
        note_off(q, channel, p[0]);
        q->position += 2;
        break;
    case 0x9:
        if (!p[1])
            note_off(q, channel, p[0]);
        else if (!(q->muted >> channel & 1))
            note_on(q, channel, p[0], p[1]);
        q->position += 2;
        break;
    case 0xB:
        q->position += 2;
        return control(q, channel, p[0], p[1]);
    case 0xC:
        q->programs[channel] = p[0];
        q->position++;
        break;
    case 0xD:
        /* The converter writes note-offs like this, without a velocity. */
        note_off(q, channel, p[0]);
        q->position++;
        break;
    case 0xE:
        set_bend(q, channel, (p[0] & 0x7F) | (p[1] & 0x7F) << 7);
        q->position += 2;
        break;
    case 0xF:
        if (q->status == 0xFF)
            return meta_event(q);
        if (q->status == 0xF0)
            return system_event(q);
        /* fall through */
    default:
        report_error_with(ERR_EVENT, q->status & 0xF0, 0, 0, 0);
        return EVENT_ENDS_SEQUENCE;
    }
    return EVENT_DONE;
}

/* Time */

static u32 read_delta(struct sequence *q)
{
    u32 value = 0;

    do {
        value = value << 7 | (*q->position & 0x7F);
    } while (*q->position++ & 0x80);
    q->has_time |= value != 0;
    return value;
}

static u32 ticks_of_pulses(const struct sequence *q, u32 pulses)
{
    return (q->tempo * pulses / q->block->pulses_per_quarter - 1 + TICK_MICROSECONDS) / TICK_MICROSECONDS;
}

/* The time until the next event in ticks. What rounding takes or gives is carried on to the one after it. */
static void wait_for_next(struct sequence *q)
{
    s32 time = read_delta(q) * HUNDREDTHS + q->carry, ticks = 0;

    if (time >= q->pulses_per_tick / 2)
        ticks = ticks_of_pulses(q, time / HUNDREDTHS);
    q->countdown = ticks;
    q->carry = ticks ? time - q->pulses_per_tick * ticks : time;
}

static bool is_silent(const struct sequence *q)
{
    return q->group && (q->block->handle >> HANDLE_TYPE_SHIFT & HANDLE_TYPE_MASK) != SOUND_PART;
}

static bool step_sequence(struct sound *s)
{
    struct sequence *q = sequence_of(s);

    if (s->paused || is_silent(q))
        return false;
    if (q->countdown == NOT_BEGUN) {
        if (set_tempo(q, q->tempo) == EVENT_ENDS_SEQUENCE)
            return true;
        q->countdown = ticks_of_pulses(q, read_delta(q));
        q->carry = 0;
    } else {
        q->countdown--;
    }
    while (q->countdown == 0) {
        if (event(q) == EVENT_ENDS_SEQUENCE)
            return true;
        wait_for_next(q);
    }
    return false;
}

/* The rest of what sounds do */

static void stop_sequence(struct sound *s, bool silence)
{
    voices_lock();
    if (silence || s->paused) {
        u32 mask[CORES] = {0, 0};
        FOR_EACH_VOICE_OF (sequence_of(s), v)
            if (!v->in_release)
                mask_add(mask, v);
        voices_silence(mask);
    } else {
        for (struct voice *v = voices; v < voices + VOICES; v++)
            if (v->owner == s && !v->in_release)
                voice_stop(v);
    }
    voices_unlock();
    sound_end(s);
}

static void set_volume_pan(struct sound *s, s32 volume, s32 pan)
{
    const struct music_record *record = s->record;

    s->volume = sound_new_volume(s, volume, record->volume);
    if (pan == SND_PAN_OF_BANK)
        s->pan = record->pan;
    else if (pan != SND_PAN_KEEP)
        s->pan = pan;
}

static void set_sequence_volume_pan(struct sound *s, s32 volume, s32 pan)
{
    set_volume_pan(s, volume, pan);
    voices_lock();
    FOR_EACH_VOICE_OF (sequence_of(s), v) {
        set_level(sequence_of(s), v);
        if (!s->paused)
            voice_write_volume(v);
    }
    voices_unlock();
}

static void set_sequence_modifier(struct sound *s, s16 modifier)
{
    s->modifier = modifier;
    voices_lock();
    FOR_EACH_VOICE_OF (sequence_of(s), v) {
        v->modifier = modifier;
        if (!s->paused)
            voice_write_pitch(v);
    }
    voices_unlock();
}

const struct sound_class sequence_class = {
    .step = step_sequence, .stop = stop_sequence, .pause = sound_pause_voices, .resume = sound_resume_voices,
    .set_volume_pan = set_sequence_volume_pan, .set_modifier = set_sequence_modifier};

/* Groups have no voices. What is done to one is done to its parts, which are its followers. */

static bool step_group(struct sound *s) { return !s->follower; }

static void stop_group(struct sound *s, bool silence)
{
    (void)silence;
    sound_end(s);
}

static void pause_group(struct sound *s) { s->paused = true; }
static void resume_group(struct sound *s) { s->paused = false; }

static void set_group_volume_pan(struct sound *s, s32 volume, s32 pan)
{
    set_volume_pan(s, volume, pan);
    for (struct sound *part = s->follower; part; part = part->follower)
        set_sequence_volume_pan(part, volume, pan);
}

static void set_group_modifier(struct sound *s, s16 modifier)
{
    s->modifier = modifier;
    for (struct sound *part = s->follower; part; part = part->follower)
        set_sequence_modifier(part, modifier);
}

const struct sound_class group_class = {
    .step = step_group, .stop = stop_group, .pause = pause_group, .resume = resume_group,
    .set_volume_pan = set_group_volume_pan, .set_modifier = set_group_modifier};

static struct sequence_block *block_of_part(void *handle_word)
{
    return (struct sequence_block *)((u8 *)handle_word - offsetof(struct sequence_block, handle));
}

static u32 last_channel(const struct sequence *q) { return q->status & 15; }

/* NULL if the music is gone or the driver was shut down while the call waited for the voice lock. */
static struct sequence *begin_change_of_part(void *part, enum voice_call *call)
{
    struct sequence_block *block = block_of_part(part);

    tick_hold();
    *call = voices_wait_for_lock();
    if (*call == CALL_REFUSED || (*call == CALL_HAS_WAITED && !music_is_loaded(&block->head)))
        return NULL;
    return &block->part;
}

static void end_change_of_part(enum voice_call call)
{
    voices_end_call(call);
    tick_release();
}

void snd_music_note_on(void *part)
{
    enum voice_call call;
    struct sequence *q = begin_change_of_part(part, &call);

    if (q)
        note_on(q, last_channel(q), q->position[0], q->position[1]);
    end_change_of_part(call);
}

void snd_music_note_off(void *part)
{
    enum voice_call call;
    struct sequence *q = begin_change_of_part(part, &call);

    if (q)
        note_off(q, last_channel(q), q->position[0]);
    end_change_of_part(call);
}

void snd_music_bend(void *part)
{
    enum voice_call call;
    struct sequence *q = begin_change_of_part(part, &call);

    if (q)
        set_bend(q, last_channel(q), q->position[0] | q->position[1] << 7);
    end_change_of_part(call);
}

void snd_music_let_go(void *part)
{
    enum voice_call call;
    struct sequence *q = begin_change_of_part(part, &call);

    if (q) {
        u32 channel = 1u << last_channel(q);
        q->sustained &= ~channel;
        let_go_of_held(q, channel);
    }
    end_change_of_part(call);
}

void snd_music_reset_channels(void *part) { reset_channels(&block_of_part(part)->part); }
