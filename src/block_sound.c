/* SPDX-License-Identifier: MIT
 *
 * Block sounds: small programs of grains that play samples. This is the player; grain.c has the grains. */
#include "block_sound.h"

#include "interrupts.h"
#include "iop.h"
#include "random.h"
#include "tick.h"

static struct block_sound block_sounds[BLOCK_SOUNDS];

void blocks_reset(void)
{
    sound_pool_set(SOUND_BLOCK, block_sounds, BLOCK_SOUNDS, sizeof block_sounds[0]);
    oscillators_reset();
}

/* Volume and pan */

/* The pan of a tone draws in to the front as the game's volume falls, in records that want it. */
static s32 narrowed_pan(const struct block_sound *b, s32 pan)
{
    enum { ALL_AT = 854, NONE_AT = 170 };
    s32 volume = b->sound.volume;

    if (!(block_record(b)->flags & BLOCK_NARROWS) || volume >= ALL_AT)
        return pan;
    if (volume <= NONE_AT)
        return 0;
    if (pan <= 180)
        return pan * (volume - NONE_AT) / (ALL_AT - NONE_AT);
    return 360 - (360 - pan) * (volume - NONE_AT) / (ALL_AT - NONE_AT);
}

/* The priority of a tone, of which a part can fall with the game's volume. */
static s8 tone_priority(const struct block_sound *b, s8 priority, u32 flags)
{
    enum { FIFTH = 2, HALF = 4, WHOLE = FIFTH | HALF, FULL_FROM = 950 };
    s32 part;

    switch (flags & TONE_PRIORITY_RULE) {
    case FIFTH: part = priority / 5; break;
    case HALF: part = priority / 2; break;
    case WHOLE: part = priority; break;
    default: return priority;
    }
    if (b->sound.volume > FULL_FROM)
        return priority;
    return priority - (part - part * b->sound.volume / FULL_FROM);
}

/* The level of a tone: the volumes of the record, the tone, the oscillators and the game, each squared. The
 * game's has no upper limit, and may make the product longer than 32 bits, of which the low ones are left. */
static void set_level(const struct block_sound *b, struct voice *v)
{
    s32 game = volume_square(b->sound.volume * FULL_VOLUME >> 10);
    s32 level = LEVEL_UNIT * volume_square(b->base_volume) * volume_square(v->tone_volume) / FULL_VOLUME;

    level = level * volume_square(b->lfo_level) / FULL_VOLUME;
    level = level * game / FULL_VOLUME;
    volume_set_pair(&v->pair, level, b->sound.pan + narrowed_pan(b, v->tone_pan));
}

/* Returns whether the pan or the oscillators' volume are not what they were. */
static bool compute_level(struct block_sound *b)
{
    s32 pan = wrap_angle(b->game_pan + b->lfo.pan);
    s32 lfo_level = clamp_s32(FULL_VOLUME + b->lfo.volume, 0, FULL_VOLUME);
    bool changed = lfo_level != b->lfo_level || pan != b->sound.pan;

    b->lfo_level = lfo_level;
    b->sound.pan = pan;
    return changed;
}

static void write_level(struct block_sound *b)
{
    voices_lock();
    FOR_EACH_VOICE (v, b->voices) {
        set_level(b, v);
        v->priority = tone_priority(b, v->tone_priority, v->tone_flags);
        if (!b->sound.paused)
            voice_write_volume(v);
    }
    voices_unlock();
}

void block_refresh_level(struct block_sound *b)
{
    if (compute_level(b))
        write_level(b);
}

static void set_volume_pan(struct sound *s, s32 volume, s32 pan);

/* The first of a family tells the others. */
static void pass_on_volume(struct block_sound *b, s32 pan)
{
    s32 volume = b->sound.volume * b->base_volume / FULL_VOLUME;

    if (!b->sound.leader)
        for (struct sound *s = b->sound.follower; s; s = s->follower)
            set_volume_pan(s, volume, pan);
}

static void set_volume_pan(struct sound *s, s32 volume, s32 pan)
{
    struct block_sound *b = block_of(s);

    if (volume != SND_VOLUME_KEEP)
        b->sound.volume = abs_s32(volume);
    if (pan == SND_PAN_OF_BANK)
        b->game_pan = block_record(b)->pan;
    else if (pan != SND_PAN_KEEP)
        b->game_pan = pan;
    if (compute_level(b) || volume != SND_VOLUME_KEEP) {
        pass_on_volume(b, pan);
        write_level(b);
    }
}

/* Pitch */

static void write_pitch(struct block_sound *b)
{
    voices_lock();
    FOR_EACH_VOICE (v, b->voices) {
        v->bend = b->bend;
        v->modifier = b->sound.modifier;
        /* The voice itself keeps the note it was started with, and has that again after a pause. */
        if (b->sound.paused)
            continue;
        if (v->tone_flags & TONE_NOISE)
            voice_write_noise_clock(v);
        else
            voice_write_pitch_at(v, b->note, b->fine);
    }
    voices_unlock();
}

static void compute_pitch(struct block_sound *b)
{
    b->bend = clamp_s32(b->game_bend + b->lfo.bend, -0x8000, 0x7FFF);
    b->sound.modifier = b->game_modifier + b->lfo.modifier;
}

void block_refresh_pitch(struct block_sound *b)
{
    compute_pitch(b);
    write_pitch(b);
}

static void set_one_bend(struct sound *s, s16 bend)
{
    block_of(s)->game_bend = bend;
    block_refresh_pitch(block_of(s));
}

static void set_one_modifier(struct sound *s, s16 modifier)
{
    block_of(s)->game_modifier = modifier;
    block_refresh_pitch(block_of(s));
}

/* Sets one sound, or the whole family from its first. */
static void set_family(struct sound *s, void (*set)(struct sound *, s16), s16 value)
{
    if (!s->leader)
        for (struct sound *other = s->follower; other; other = other->follower)
            set(other, value);
    set(s, value);
}

static void set_bend(struct sound *s, s16 bend) { set_family(s, set_one_bend, bend); }
static void set_modifier(struct sound *s, s16 modifier) { set_family(s, set_one_modifier, modifier); }
void block_set_bend(struct block_sound *b, s16 bend) { set_bend(&b->sound, bend); }

static void set_note(struct sound *s, s32 note)
{
    block_of(s)->note = note_of(note);
    block_of(s)->fine = fine_of(note);
    block_refresh_pitch(block_of(s));
}

static s32 get_note(const struct sound *s)
{
    const struct block_sound *b = (const struct block_sound *)s;
    return b->note * 128 + b->fine;
}

static s32 get_bend(const struct sound *s) { return ((const struct block_sound *)s)->game_bend; }

/* Registers */

/* They belong to the game, and outlast the driver's shutdown. */
static s8 global_registers[GLOBAL_REGISTERS];

static s8 *global_register(s32 number)
{
    return number >= 1 && number <= GLOBAL_REGISTERS ? &global_registers[number - 1] : NULL;
}

s8 block_register(const struct block_sound *b, s32 number)
{
    const s8 *global = global_register(-number);

    if ((u32)number < BLOCK_REGISTERS)
        return b->registers[number];
    return global ? *global : 0;
}

void block_set_register(struct block_sound *b, s32 number, s32 value)
{
    s8 *global = global_register(-number);

    if ((u32)number < BLOCK_REGISTERS)
        b->registers[number] = value;
    else if (global)
        *global = value;
}

s8 block_argument_register(const struct block_sound *b, s32 argument)
{
    return block_register(b, argument > BLOCK_RANDOM ? -1 - argument : argument - BLOCK_RANDOM);
}

/* Voices */

static s32 tone_volume(const struct block_sound *b, s32 volume)
{
    if (volume >= 0)
        return volume;
    if (volume == BLOCK_RANDOM)
        return random_next() & 127;
    return max_s32(block_argument_register(b, volume), 0);
}

static s32 tone_pan(const struct block_sound *b, s32 pan)
{
    if (pan >= 0)
        return wrap_angle(pan);
    if (pan == BLOCK_RANDOM)
        return random_next() % 360;
    return wrap_angle(block_argument_register(b, pan) * 360 / 127);
}

void block_play_tone(struct block_sound *b, const struct tone *tone, u32 sample)
{
    struct voice *v;

    compute_level(b);
    voices_lock();
    v = voice_allocate_tone(b->sound.channel, tone_priority(b, tone->priority, tone->flags), tone->flags);
    if (v) {
        voice_set_tone(v, tone);
        v->tone_volume = tone_volume(b, tone->volume);
        v->tone_pan = tone_pan(b, tone->pan);
        v->note = b->note;
        v->fine = b->fine;
        v->bend = b->bend;
        v->modifier = b->sound.modifier;
        set_level(b, v);
        voice_start(v, &b->sound, tone, sample);
        mask_add(b->voices, v);
    }
    voices_unlock();
}

void block_end_voices(struct block_sound *b, bool silence)
{
    const u32 mask[CORES] = {b->voices[0], b->voices[1]};

    b->voices[0] = b->voices[1] = 0;
    voices_lock();
    voices_end(mask, silence);
    voices_unlock();
}

static void end(struct block_sound *b)
{
    oscillators_stop(b);
    sound_end(&b->sound);
}

static bool only_waits_for_followers(const struct block_sound *b)
{
    return b->position == NO_POSITION && !block_has_voices(b);
}

/* A sound without grains to run ends with its last voice, and then the first of the family if it only waited
 * for this one. A first sound waits on as long as there are others; if the last of them goes in another way, it
 * ends in its next turn. */
static void voice_lost(struct sound *s, struct voice *v)
{
    struct block_sound *b = block_of(s);
    struct sound *leader = s->leader;

    if (!mask_has(b->voices, v))
        return;
    mask_remove(b->voices, v);
    if (!only_waits_for_followers(b) || (!leader && s->follower))
        return;
    end(b);
    if (leader && !leader->follower && !leader->stopping && only_waits_for_followers(block_of(leader)))
        end(block_of(leader));
}

/* Running the grains */

/* A grain that starts or stops others runs theirs. The depth is limited for the stack: `make stack` shows
 * what the threads have left with it. The number is for sounds that go on starting each other. */
enum { MOST_NESTED_GRAINS = 8, MOST_GRAINS_INSIDE = 1024 };
static volatile s8 nested_grains;
static s32 grains_inside;

bool grains_are_nested_deep(void) { return nested_grains >= MOST_NESTED_GRAINS; }

static void nest_grains(s32 more)
{
    int state = interrupts_off();
    nested_grains += more;
    interrupts_back(state);
}

/* Runs the grain at the position and moves on. Returns false when the sound ends with it. */
static bool run_grain(struct block_sound *b)
{
    /* After a branch the first delay is still that of the record left behind, as in the original. */
    const struct block_record *record = block_record(b);
    s32 extra;

    if (!nested_grains)
        grains_inside = 0;
    else if (++grains_inside > MOST_GRAINS_INSIDE)
        return false;
    nest_grains(1);
    b->runs = true;
    extra = grain_run(b, &record->grains[b->position]);
    b->runs = false;
    nest_grains(-1);
    if (extra < 0 || b->ends)
        return false;
    if (b->choice_grains && --b->choice_grains == 0)
        b->position += b->choice_skip;
    b->position++;
    if (b->position >= record->grain_count) {
        if (!block_has_voices(b) && (!b->sound.follower || b->sound.leader))
            return false;
        b->position = NO_POSITION;
    } else {
        b->countdown = record->grains[b->position].delay + extra;
    }
    return true;
}

/* More grains than this without a delay between them are a loop that would never end. */
enum { MOST_GRAINS_AT_ONCE = 4096 };

static bool step(struct sound *s)
{
    struct block_sound *b = block_of(s);
    int grains = 0;

    if (s->paused)
        return false;
    if (b->position == NO_POSITION)
        return !s->stopping && !s->follower && !block_has_voices(b);
    b->countdown--;
    while (b->countdown <= 0 && b->position != NO_POSITION)
        if (!run_grain(b) || ++grains > MOST_GRAINS_AT_ONCE)
            return true;
    return false;
}

/* The grains from a release part on have their turn, without their delays, when the sound is stopped. */
static s32 find_release_part(const struct block_record *record)
{
    for (s32 i = 0; i < record->grain_count - 1; i++)
        if (record->grains[i].type == GRAIN_RELEASE_PART)
            return i + 1;
    return NO_POSITION;
}

static void stop(struct sound *s, bool silence)
{
    struct block_sound *b = block_of(s);
    s32 release_part;

    if (b->runs) {
        /* It has started or stopped something that stops it. What runs the grain does so after it. */
        b->ends = true;
        return;
    }
    release_part = find_release_part(block_record(b));
    b->ends = false;
    s->stopping = true;
    if (release_part != NO_POSITION && !silence && !grains_are_nested_deep()) {
        int grains = 0;
        block_end_voices(b, false);
        b->position = release_part;
        while (b->position != NO_POSITION && run_grain(b) && ++grains <= MOST_GRAINS_AT_ONCE)
            ;
        b->position = NO_POSITION;
        if (block_has_voices(b)) {
            s->was_behind |= s->leader != NULL;
            sound_leave_family(s);
            return;
        }
    }
    if (b->position == NO_POSITION) {
        /* It ends with its last voice, as at any other loss. */
        const u32 mask[CORES] = {b->voices[0], b->voices[1]};
        voices_lock();
        voices_end(mask, silence || s->paused);
        voices_unlock();
        if (!sound_plays(s))
            return;
    }
    block_end_voices(b, silence || s->paused);
    end(b);
}

/* Starting */

/* Whether the limit of a record lets another sound of it play, if need be when *choice, which is quieter or
 * older, gives way. When the game starts one, those that have gone over to other records count too. */
static bool has_room(const struct block_record *record, s32 volume, bool for_game, struct sound **choice)
{
    struct sound *best = NULL;
    s32 count = 0;

    *choice = NULL;
    if (!(record->flags & BLOCK_LIMITED))
        return true;
    for (struct sound *s = sound_first(); s; s = s->next) {
        const struct block_sound *b = block_of(s);
        if (s->type != SOUND_BLOCK || (s->record != record && !(for_game && b->first_record == record)))
            continue;
        count++;
        if (!best || (record->flags & BLOCK_QUIETEST_GOES && s->volume < best->volume) ||
            (record->flags & BLOCK_OLDEST_GOES && (s32)(b->start_tick - block_of(best)->start_tick) < 0))
            best = s;
    }
    if (count < record->limit)
        return true;
    *choice = best;
    return best && (record->flags & BLOCK_OLDEST_GOES ||
                    (record->flags & BLOCK_QUIETEST_GOES && volume > best->volume));
}

/* One whose release part is at work can not be stopped for what that starts: the original goes on doing so
 * until it crashes. */
static bool can_give_way(struct sound *s) { return !(s->stopping && block_of(s)->runs); }

static s32 start_volume(const struct block_start *start)
{
    return start->volume == SND_VOLUME_KEEP ? SND_VOLUME_FULL : start->volume;
}

static struct block_sound *take_block(struct block_bank *bank, const struct block_record *record,
                                      const struct block_start *start)
{
    struct block_sound *b = block_of(sound_take_place(SOUND_BLOCK));
    size_t head = sizeof b->sound;

    if (!b)
        return NULL;
    memset((u8 *)b + head, 0, sizeof *b - head);
    b->sound.record = b->first_record = record;
    b->start_tick = tick_count;
    b->sound.channel = record->channel;
    b->bank = bank;
    b->base_volume = start->base_volume == -1 ? record->volume : start->base_volume;
    b->sound.volume = start_volume(start);
    b->game_pan = start->pan;
    if (start->pan == SND_PAN_OF_BANK || start->pan == SND_PAN_KEEP)
        b->game_pan = start->base_pan == -1 ? record->pan : start->base_pan;
    b->game_bend = start->bend;
    b->game_modifier = start->modifier;
    b->note = BLOCK_NOTE;
    memcpy(b->registers, start->registers, sizeof b->registers);
    /* It is brought into range at the first tone. A ramp from before that can tell. */
    b->sound.pan = b->game_pan;
    compute_pitch(b);
    sound_new_handle(&b->sound);
    return b;
}

struct block_sound *block_start(struct block_bank *bank, s32 index, const struct block_start *start)
{
    struct block_record *record;
    struct sound *choice;
    struct block_sound *b;
    int grains = 0;
    bool goes_on = true;

    if (index < 0 || index >= bank->sound_count)
        return NULL;
    record = &bank->sounds[index];
    record->flags |= BLOCK_STARTED;
    if (!record->grain_count)
        return NULL;
    if (record->flags & BLOCK_EXCLUSIVE)
        sounds_stop_of_record(record, false);
    if (!has_room(record, start_volume(start), !start->is_child, &choice) || (choice && !can_give_way(choice)))
        return NULL;
    if (choice)
        sound_stop(choice, false, true);
    if (record->flags & BLOCK_EXCLUSIVE || choice) {
        struct sound *last;

        /* One that stops its own starter, with no sound behind that, has its first turn in the next tick. */
        last = sound_last();
        if (last && last->type == SOUND_BLOCK && block_of(last)->ends)
            last->ends_pass = true;
    }
    b = take_block(bank, record, start);
    if (!b)
        return NULL;
    b->countdown = record->grains[0].delay;
    b->lfo_level = FULL_VOLUME;
    while (goes_on && b->countdown == 0 && b->position != NO_POSITION)
        goes_on = run_grain(b) && ++grains <= MOST_GRAINS_AT_ONCE;
    if (!goes_on || (b->countdown == 0 && !block_has_voices(b) && !b->sound.follower)) {
        sound_stop(&b->sound, false, false);
        if (sound_plays(&b->sound))     /* with its release part */
            sound_enter(&b->sound);
        return NULL;
    }
    sound_enter(&b->sound);
    return b;
}

bool block_branch(struct block_sound *b, struct block_bank *bank, struct block_record *record)
{
    struct sound *choice;

    block_end_voices(b, true);
    if (!has_room(record, b->sound.volume, false, &choice) || !record->grain_count)
        return false;
    if (choice && choice != &b->sound) {
        if (!can_give_way(choice))
            return false;
        sound_stop(choice, false, true);
        if (b->ends)                    /* it was behind that one */
            return false;
    }
    b->bank = bank;
    b->sound.record = record;
    b->sound.channel = record->channel;
    b->base_volume = record->volume;
    /* A slip of the original: the next volume or pan is compared with this one. */
    b->lfo_level = record->volume;
    b->choice_grains = 0;
    b->position = -1;
    return true;
}

/* What comes before a start from outside: the wait for the lock, and the stop of the record's other sounds, a part of
 * its own. False if the bank has gone meanwhile. Not inline, for the stack of the start. */
static __attribute__((noinline)) bool make_way(const struct block_bank *bank, const struct block_record *record)
{
    if (voices_wait_for_lock() && (voices_closing() || !bank_is_loaded(&bank->head)))
        return false;
    if (!(record->flags & BLOCK_EXCLUSIVE))
        return true;
    sounds_stop_of_record(record, false);
    tick_let_go();
    return voices_get_ready() && bank_is_loaded(&bank->head);
}

u32 block_play(struct block_bank *bank, s32 index, const struct block_start *start)
{
    const struct block_sound *b;

    if (index >= 0 && index < bank->sound_count && bank->sounds[index].grain_count
        && !make_way(bank, &bank->sounds[index]))
        return 0;
    b = block_start(bank, index, start);
    return b ? b->sound.handle : 0;
}

const struct sound_class block_class = {
    .step = step, .stop = stop, .pause = sound_pause_voices, .resume = sound_resume_voices,
    .set_volume_pan = set_volume_pan, .set_modifier = set_modifier, .set_bend = set_bend,
    .set_note = set_note, .get_note = get_note, .get_bend = get_bend, .voice_lost = voice_lost};

/* The registers from outside */

static struct sound *find_block(u32 handle)
{
    return (handle >> HANDLE_TYPE_SHIFT & HANDLE_TYPE_MASK) == SOUND_BLOCK ? sound_find(handle) : NULL;
}

static s8 *registers_of(u32 handle)
{
    struct sound *s = find_block(handle);
    return s ? block_of(s)->registers : NULL;
}

s32 snd_get_register(u32 handle, s32 number)
{
    const s8 *registers = registers_of(handle);
    return registers && (u32)number < BLOCK_REGISTERS ? registers[number] : 0;
}

void snd_set_register(u32 handle, s32 number, s32 value)
{
    s8 *registers = registers_of(handle);

    if (registers && (u32)number < BLOCK_REGISTERS)
        registers[number] = value;
}

void snd_set_registers(u32 handle, const s8 *values)
{
    s8 *registers = registers_of(handle);

    if (registers)
        memcpy(registers, values, BLOCK_REGISTERS);
}

s32 snd_get_global_register(s32 number)
{
    const s8 *global = global_register(number);
    return global ? *global : 0;
}

void snd_set_global_register(s32 number, s32 value)
{
    s8 *global = global_register(number);

    if (global)
        *global = value;
}

/* For editors of sounds */

u32 snd_play_grain(s32 handle, s32 index, s32 grain)
{
    static const struct block_start plain = {.volume = SND_VOLUME_FULL, .base_volume = -1, .base_pan = -1};
    struct block_bank *bank = (struct block_bank *)handle;
    const struct block_record *record = &bank->sounds[index];
    struct block_sound *b;
    u32 result = 0;

    grain = (s16)grain;
    if (!record->grain_count)
        return 0;
    if (!tick_hold())
        return 0;
    b = take_block(bank, record, &plain);
    if (b) {
        s32 extra;
        b->position = grain;
        extra = grain_run(b, &record->grains[grain]);
        b->position = NO_POSITION;
        b->countdown = max_s32(extra, 0);
        if (grain + 1 < record->grain_count)
            b->countdown += record->grains[grain + 1].delay;
        if (b->countdown == 0 && !block_has_voices(b)) {
            end(b);
        } else {
            sound_enter(&b->sound);
            result = b->sound.handle;
        }
    }
    tick_release();
    return result;
}

void snd_record_changed(const void *changed)
{
    const struct block_record *record = changed;
    struct sound_walk walk;
    struct sound *s;

    if (!tick_hold())
        return;
    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk))) {
        struct block_sound *b = block_of(s);
        if (s->type != SOUND_BLOCK || s->record != record || s->leader)
            continue;
        b->base_volume = record->volume;
        oscillators_record_changed(b);
        compute_level(b);
        pass_on_volume(b, SND_PAN_KEEP);
        write_level(b);
        block_refresh_pitch(b);
    }
    sound_walk_end(&walk);
    tick_release();
}
