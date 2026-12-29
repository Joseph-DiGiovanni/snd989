/* SPDX-License-Identifier: MIT
 *
 * Block sounds: small programs of grains that play samples. This is the player; grain.c has the grains. */
#include "block_sound.h"

#include "interrupts.h"
#include "iop.h"
#include "ramp.h"
#include "random.h"
#include "tick.h"

static struct block_sound block_sounds[BLOCK_SOUNDS];

void blocks_reset(void)
{
    sound_pool_set(SOUND_BLOCK, block_sounds, BLOCK_SOUNDS, sizeof block_sounds[0]);
    /* The oscillators of what played at a shutdown go on, for nobody, until their sound's place is taken again.
     * That is heard: they count among those that can run, and draw random numbers. The original does it, too. */
    for (int i = 0; i < BLOCK_SOUNDS; i++)
        block_sounds[i].voices[0] = block_sounds[i].voices[1] = 0;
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

/* Returns whether the voices have to hear of it: always when there is a volume, even the same. */
static bool set_own_volume_pan(struct block_sound *b, s32 volume, s32 pan)
{
    if (volume != SND_VOLUME_KEEP)
        b->sound.volume = abs_s32(volume);
    if (pan == SND_PAN_OF_BANK)
        b->game_pan = block_record(b)->pan;
    else if (pan != SND_PAN_KEEP)
        b->game_pan = pan;
    return compute_level(b) || volume != SND_VOLUME_KEEP;
}

/* Each sound passes on its own volume, which ends the volume ramps of those below. */
static void pass_on_volume(struct sound *top, s32 pan)
{
    for (struct sound *s = sound_next_down(top, top); s; s = sound_next_down(top, s)) {
        const struct block_sound *parent = block_of(s->parent);
        s32 volume = parent->sound.volume * parent->base_volume / FULL_VOLUME;
        if (volume >= 0)
            ramp_end_volume(s);
        set_own_volume_pan(block_of(s), volume, pan);
    }
    FOR_EACH_BELOW (s, top)
        write_level(block_of(s));
}

static void set_volume_pan(struct sound *s, s32 volume, s32 pan)
{
    if (set_own_volume_pan(block_of(s), volume, pan))
        pass_on_volume(s, pan);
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

void block_set_bend(struct sound *top, s16 bend)
{
    FOR_EACH_BELOW (s, top) {
        block_of(s)->game_bend = bend;
        block_refresh_pitch(block_of(s));
    }
}

static void set_modifier(struct sound *top, s16 modifier)
{
    FOR_EACH_BELOW (s, top) {
        block_of(s)->game_modifier = modifier;
        block_refresh_pitch(block_of(s));
    }
}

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

    if (b->gives_way)
        return;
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

void block_stop_voices(struct block_sound *b)
{
    const bool had_voices = block_has_voices(b);

    voices_stop(b->voices);
    /* As in the original, this only touches the lock of the game when there was nothing to stop. */
    if (!had_voices) {
        voices_lock();
        voices_unlock();
    }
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

/* Without a voice and a child there is nothing that a sound could wait for. */
static bool is_alone(const struct block_sound *b) { return !block_has_voices(b) && !b->sound.first_child; }

/* A sound without grains to run ends with its last voice, and leaves its children to its parent. If there is
 * none, it waits for them. A parent that has only waited for this one ends too. */
static void voice_lost(struct sound *s, struct voice *v)
{
    struct block_sound *b = block_of(s);
    struct sound *parent = s->parent;

    if (!mask_has(b->voices, v))
        return;
    mask_remove(b->voices, v);
    if (b->position != NO_POSITION || block_has_voices(b) || (s->first_child && !parent))
        return;
    end(b);
    if (parent && block_of(parent)->position == NO_POSITION && is_alone(block_of(parent)))
        end(block_of(parent));
}

/* Ends the voices one by one, as if they had come to their end by themselves. True if that has ended the
 * sound, and then perhaps its parent. */
static bool lose_voices(struct block_sound *b, bool silence)
{
    const u32 mask[CORES] = {b->voices[0], b->voices[1]};

    voices_lock();
    voices_end(mask, silence);
    voices_unlock();
    return !sound_plays(&b->sound);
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

enum turn {
    TURN_GOES_ON,
    TURN_ENDS_SOUND,
    TURN_WITHOUT_SOUND              /* it is gone, stopped by something that its grain has started */
};

/* Runs the grain at the position and moves on. */
static enum turn run_grain(struct block_sound *b)
{
    /* After a branch the first delay is still that of the record left behind, as in the original. */
    const struct block_record *record = block_record(b);
    const u32 handle = b->sound.handle;
    s32 extra;

    if (!nested_grains)
        grains_inside = 0;
    else if (++grains_inside > MOST_GRAINS_INSIDE)
        return TURN_ENDS_SOUND;
    nest_grains(1);
    extra = grain_run(b, &record->grains[b->position]);
    nest_grains(-1);
    if (b->sound.handle != handle && !b->sound.ends_pass)
        return TURN_WITHOUT_SOUND;
    if (extra < 0)
        return TURN_ENDS_SOUND;
    if (b->choice_grains && --b->choice_grains == 0)
        b->position += b->choice_skip;
    /* One that its own child has stopped has no position. Then it begins again, giving way, as in the
     * original. */
    b->position++;
    if (b->position < record->grain_count) {
        b->countdown = record->grains[b->position].delay + extra;
        return TURN_GOES_ON;
    }
    if (is_alone(b))
        return TURN_ENDS_SOUND;
    b->position = NO_POSITION;
    return TURN_GOES_ON;
}

/* More grains than this without a delay between them never end. */
enum { MOST_GRAINS_AT_ONCE = 4096 };

/* Runs the grains that are due: at the start only those without a delay, later also those with one below
 * 0. */
static enum turn run_grains(struct block_sound *b, bool at_start)
{
    enum turn turn = TURN_GOES_ON;

    b->has_looped = false;
    for (int grains = 0; turn == TURN_GOES_ON && b->position != NO_POSITION; grains++) {
        if (at_start ? b->countdown != 0 : b->countdown > 0)
            break;
        turn = grains < MOST_GRAINS_AT_ONCE ? run_grain(b) : TURN_ENDS_SOUND;
    }
    return turn;
}

static bool step(struct sound *s)
{
    struct block_sound *b = block_of(s);

    if (s->paused)
        return false;
    if (b->position == NO_POSITION)
        return is_alone(b);
    b->countdown--;
    return run_grains(b, false) == TURN_ENDS_SOUND;
}

/* The grains from a release part on have their turn, without their delays, when the sound is stopped. */
static s32 find_release_part(const struct block_record *record)
{
    for (s32 i = 0; i < record->grain_count - 1; i++)
        if (record->grains[i].type == GRAIN_RELEASE_PART)
            return i + 1;
    return NO_POSITION;
}

/* Returns false if the sound is gone. One that fails stays at the grain, and is stopped again when that has
 * its turn. */
static bool run_release_part(struct block_sound *b, s32 position)
{
    enum turn turn = TURN_GOES_ON;
    int grains = 0;

    b->position = position;
    while (turn == TURN_GOES_ON && b->position != NO_POSITION && ++grains <= MOST_GRAINS_AT_ONCE)
        turn = run_grain(b);
    if (turn == TURN_GOES_ON)
        b->position = NO_POSITION;
    return turn != TURN_WITHOUT_SOUND;
}

/* Ends the grains and keys the voices off. The sound waits for their releases, for what its release part
 * starts, and for its children. A second stop cuts that short; silence only leaves out the release part. */
static void stop(struct sound *s, bool silence)
{
    struct block_sound *b = block_of(s);
    const bool again = s->stopped_again, cut = silence || s->paused;
    s32 release_part;

    s->stopping = true;
    b->position = NO_POSITION;
    if (!again) {
        release_part = silence ? NO_POSITION : find_release_part(block_record(b));
        block_stop_voices(b);
        if (release_part != NO_POSITION && !grains_are_nested_deep() && !run_release_part(b, release_part))
            return;
        if (!is_alone(b)) {
            if (!block_has_voices(b))
                oscillators_stop(b);
            return;
        }
        end(b);
    } else if (!lose_voices(b, cut)) {
        end(b);
    }
}

void blocks_leave_bank(const struct block_bank *bank)
{
    const struct block_record *begin = bank->sounds, *end = begin + bank->sound_count;

    for (struct sound *s = sound_first(); s; s = s->next) {
        struct block_sound *b = block_of(s);
        if (s->type != SOUND_BLOCK)
            continue;
        if (b->first_record >= begin && b->first_record < end)
            b->first_record = NULL;
        if (block_record(b) >= begin && block_record(b) < end) {
            b->own_record = *block_record(b);
            s->record = &b->own_record;
            b->bank = NULL;
        }
    }
}

/* Starting */

/* Stops a sound for another one: what still runs of it and those below starts nothing, if it has a release
 * part. One that is being stopped already is left alone, with all below it. */
static void give_way(struct sound *top)
{
    FOR_EACH_BELOW (s, top)
        if (!sound_is_stopping_below(top, s) && find_release_part(block_record(block_of(s))) != NO_POSITION)
            block_of(s)->gives_way = true;
    sound_stop_new(top);
}

static void stop_others(const struct block_record *record)
{
    struct sound_walk walk;
    struct sound *s;

    sound_walk_start(&walk);
    while ((s = sound_walk_next(&walk)))
        if (s->record == record && !s->stopping)
            give_way(s);
    sound_walk_end(&walk);
}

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

static s32 start_volume(const struct block_start *start)
{
    return start->volume == SND_VOLUME_KEEP ? SND_VOLUME_FULL : start->volume;
}

static struct block_sound *take_block(struct block_bank *bank, const struct block_record *record,
                                      const struct block_start *start)
{
    struct block_sound *b = block_of(sound_find_place(SOUND_BLOCK));
    size_t head = sizeof b->sound;

    if (!b)
        return NULL;
    sound_clear(&b->sound);
    memset((u8 *)b + head, 0, offsetof(struct block_sound, oscillators) - head);
    b->sound.record = b->first_record = record;
    b->sound.channel = record->channel;
    b->bank = bank;
    b->starting = true;
    b->start_tick = tick_count;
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
    enum turn turn;

    if (index < 0 || index >= bank->sound_count)
        return NULL;
    record = &bank->sounds[index];
    record->flags |= BLOCK_STARTED;
    if (!record->grain_count)
        return NULL;
    if (record->flags & BLOCK_EXCLUSIVE)
        stop_others(record);
    if (!has_room(record, start_volume(start), !start->is_child, &choice))
        return NULL;
    if (choice)
        give_way(choice);
    b = take_block(bank, record, start);
    if (!b)
        return NULL;
    oscillators_stop(b);        /* which may still be there from before a shutdown */
    b->countdown = record->grains[0].delay;
    b->lfo_level = FULL_VOLUME;
    turn = run_grains(b, true);
    if (turn == TURN_WITHOUT_SOUND)
        return NULL;
    b->starting = false;
    sound_enter(&b->sound);
    if (turn == TURN_ENDS_SOUND) {
        sound_stop(&b->sound, false);   /* it may stay for its release part, but nobody has its handle */
        return NULL;
    }
    return b;
}

bool block_branch(struct block_sound *b, struct block_bank *bank, struct block_record *record)
{
    const u32 handle = b->sound.handle;
    struct sound *choice;

    block_end_voices(b, true);
    if (!has_room(record, b->sound.volume, false, &choice))
        return false;
    if (choice && choice != &b->sound)
        give_way(choice);
    if (b->sound.handle != handle || !record->grain_count)
        return false;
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
    stop_others(record);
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
    .set_volume_pan = set_volume_pan, .set_modifier = set_modifier, .set_bend = block_set_bend,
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

/* The voices go on into their releases without the sound, which waits for its children and ends in its next
 * turn, with its release part. One that has run its grains already ends at once. */
void snd_end_grains(u32 handle)
{
    struct sound *s;

    if (!tick_hold())
        return;
    s = find_block(handle);
    if (s && voices_wait_for_lock())
        s = voices_closing() ? NULL : find_block(handle);
    if (s && !lose_voices(block_of(s), false))
        block_of(s)->position = NO_POSITION;
    tick_release();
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
            sound_end(&b->sound);       /* oscillators from before a shutdown go on */
        } else {
            b->starting = false;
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
        if (s->type != SOUND_BLOCK || s->record != record || s->parent)
            continue;
        b->base_volume = record->volume;
        oscillators_record_changed(b);
        compute_level(b);
        pass_on_volume(s, SND_PAN_KEEP);
        block_refresh_pitch(b);
    }
    sound_walk_end(&walk);
    tick_release();
}
