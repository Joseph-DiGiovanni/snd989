/* SPDX-License-Identifier: MIT
 *
 * What each type of grain does. A grain that moves the position leaves it one before the grain to go to. */
#include "block_sound.h"

#include "callbacks.h"
#include "error.h"
#include "random.h"
#include "reverb.h"

/* 0 to count - 1, and 0 for a count of 0. The sign of the count does not matter: there are banks with ranges
 * whose ends have changed places. */
static s32 random_below(s32 count)
{
    s32 number = random_next();
    return count ? number % count : 0;
}

/* The record a grain names, by its index in the sound's bank or by a name in all banks. NULL if there is
 * none. */
static struct block_record *find_record(const struct block_sound *b, const struct child_grain *g,
                                        struct block_bank **bank)
{
    s32 index = g->index;

    *bank = index < 0 ? NULL : b->bank;
    if (index < 0 && !bank_find_name(bank, g->name, &index))
        return NULL;
    return index < (*bank)->sound_count ? &(*bank)->sounds[index] : NULL;
}

/* A sign does not count, nor what is above 127. */
static s32 child_volume(const struct block_sound *b, s32 volume)
{
    if (volume == BLOCK_RANDOM)
        volume = random_next() & 127;
    else if (volume < 0)
        volume = block_argument_register(b, volume);
    return min_s32(abs_s32(volume), FULL_VOLUME);
}

static void start_child(struct block_sound *b, const struct child_grain *g)
{
    const u32 handle = b->sound.handle;
    const bool was_stopping = b->sound.stopping;
    struct block_start start = {.volume = b->sound.volume * b->base_volume / FULL_VOLUME,
                                .pan = b->sound.pan,
                                .modifier = b->game_modifier,
                                .bend = b->game_bend,
                                .base_volume = -1,
                                .base_pan = -1,
                                .is_child = true};
    struct block_bank *bank;
    struct block_record *record;
    struct block_sound *child;

    if (!b->base_volume || b->gives_way || grains_are_nested_deep())
        return;
    start.base_volume = child_volume(b, g->volume);
    /* The child gets the pan of this sound. That its own is not heard shows only in the random numbers. */
    if (g->pan == BLOCK_RANDOM)
        random_next();
    record = find_record(b, g, &bank);
    if (!record)
        return;
    memcpy(start.registers, b->registers, sizeof start.registers);
    child = block_start(bank, record - bank->sounds, &start);
    if (!child)
        return;
    if (b->sound.handle == handle) {
        sound_add_child(&b->sound, &child->sound);
    } else if (child == b && !was_stopping) {
        /* It has stopped this sound and got its place. The rest of the turn is done on it, as in the
         * original, and is the last of this tick. */
        report_error(ERR_CHILD_OF_TWO);
        b->sound.ends_pass = true;
    }
}

/* Each leaves the family, so that its release goes on by itself. */
static void stop_children(struct block_sound *b, const struct child_grain *g)
{
    const u32 handle = b->sound.handle;
    struct block_bank *bank;
    const struct block_record *record = find_record(b, g, &bank);
    struct sound *s = b->sound.first_child;

    while (record && s) {
        if (s->record != record) {
            s = s->sibling;
            continue;
        }
        sound_leave_parent(s);
        sound_stop(s, false);
        s = b->sound.handle == handle ? b->sound.first_child : NULL;
    }
}

/* The sound goes on as another one. */
static s32 branch(struct block_sound *b, const struct child_grain *g)
{
    struct block_bank *bank;
    struct block_record *record = find_record(b, g, &bank);

    return record && block_branch(b, bank, record) ? 0 : GRAIN_FAILED;
}

/* What the numbers of a choice are: how many runs of how many grains follow, and the last one played or the
 * next one, which is kept in the bank. */
enum { CHOICES, CHOICE_SIZE, CHOICE_STATE };

/* Plays one of the runs and passes over the others. */
static void choose(struct block_sound *b, const struct grain *g, s32 choice)
{
    s32 size = g->numbers[CHOICE_SIZE];

    b->choice_grains = size + 1;        /* this grain is counted too */
    b->choice_skip = (g->numbers[CHOICES] - choice - 1) * size;
    b->position += choice * size;
}

static s32 choose_random(struct block_sound *b, struct grain *g)
{
    s32 choice;

    if (b->choice_grains) {
        report_error_with(ERR_NESTED_RANDOM_CHOICE, b->bank->head.id,
                          block_record(b) - b->bank->sounds, b->position + 1, 0);
        return GRAIN_FAILED;
    }
    choice = random_below(g->numbers[CHOICES]);
    if (choice == g->numbers[CHOICE_STATE] && ++choice == g->numbers[CHOICES])
        choice = 0;
    g->numbers[CHOICE_STATE] = choice;
    choose(b, g, choice);
    return 0;
}

static s32 choose_in_turn(struct block_sound *b, struct grain *g)
{
    s32 choice = g->numbers[CHOICE_STATE];

    if (b->choice_grains) {
        report_error(ERR_NESTED_TURN_CHOICE);
        return GRAIN_FAILED;
    }
    g->numbers[CHOICE_STATE] = choice + 1 == g->numbers[CHOICES] ? 0 : choice + 1;
    choose(b, g, choice);
    return 0;
}

/* The nearest grain of a type before or behind the present one, or -1 */
static s32 find_grain(const struct block_sound *b, s32 type, s32 direction)
{
    const struct block_record *record = block_record(b);

    for (s32 i = b->position + direction; i >= 0 && i < record->grain_count; i += direction)
        if (record->grains[i].type == type)
            return i;
    return -1;
}

static bool go_to_marker(struct block_sound *b, s32 number)
{
    const struct block_record *record = block_record(b);

    for (s32 i = 0; i < record->grain_count; i++)
        if (record->grains[i].type == GRAIN_MARKER && record->grains[i].numbers[0] == number) {
            b->position = i - 1;
            return true;
        }
    return false;
}

static s32 fail(enum snd_error error, u32 number)
{
    report_error_with(error, number, 0, 0, 0);
    return GRAIN_FAILED;
}

/* A number between two, both included */
static s32 random_between(s32 low, s32 high) { return low + random_below(high - low + 1); }

static s32 random_bend(s32 percent)
{
    s32 bend = random_next() % 32767 * 65535 / 32767 - 32768;
    return bend * percent / 100;
}

/* A bend given on a scale of 127 */
static s32 bend_of(s32 amount) { return amount < 0 ? amount * 256 : amount * 32767 / 127; }

static bool test_register(s8 number, s32 test, s32 value)
{
    enum { BELOW, EQUAL, ABOVE };

    switch (test) {
    case BELOW: return number < value;
    case EQUAL: return number == value;
    case ABOVE: return number > value;
    default: return true;
    }
}

static s32 call_extension(struct block_sound *b, const struct extension_grain *g)
{
    /* Until its start is over, a sound does not count as one that plays. */
    const u32 handle = b->starting ? b->sound.handle & ~SND_HANDLE_PLAYING : b->sound.handle;
    const s32 arguments[5] = {handle, (s32)g->arguments, (s32)b};
    bool found;
    s32 result = extension_call(g->extension, g->function, arguments, &found);

    return found && result < 0 ? GRAIN_FAILED : result;
}

static void set_ducker(const struct ducker_grain *g)
{
    const struct snd_ducker ducker = {.trigger = g->trigger, .channels = g->channels, .level = g->level,
                                      .time_down = g->time_down, .time_up = g->time_up};
    snd_set_ducker(g->number, &ducker);
}

s32 grain_run(struct block_sound *b, struct grain *g)
{
    const s8 *numbers = g->numbers;
    const void *data = grain_data(b->bank, g);
    const struct tone *tone = data;
    const struct reverb_grain *reverb = data;
    s32 place;

    switch (g->type) {
    case GRAIN_NONE:
    case GRAIN_2:
    case GRAIN_3:
    case GRAIN_WAIT:
    case GRAIN_LOOP_START:
    case GRAIN_MARKER:
        return 0;
    case GRAIN_TONE:
        block_play_tone(b, tone, b->bank->spu_address + tone->sample);
        return 0;
    case GRAIN_NOISE:
        /* Without the flag for noise it plays what lies at the offset itself, as in the original. */
        block_play_tone(b, tone, tone->sample);
        return 0;
    case GRAIN_OSCILLATOR:
        oscillator_set_up(b, data);
        return 0;
    case GRAIN_START_CHILD:
        start_child(b, data);
        return 0;
    case GRAIN_STOP_CHILD:
        stop_children(b, data);
        return 0;
    case GRAIN_EXTENSION:
        return call_extension(b, data);
    case GRAIN_DUCKER:
        set_ducker(data);
        return 0;
    case GRAIN_REVERB:
        reverb_set_partly(reverb->cores, reverb->type, reverb->depth, reverb->delay, reverb->feedback);
        return 0;
    case GRAIN_BRANCH:
        return branch(b, data);
    case GRAIN_LOOP_END:
        place = find_grain(b, GRAIN_LOOP_START, -1);
        if (place < 0)
            return fail(ERR_LOOP_WITHOUT_START, 0);
        b->position = place - 1;
        /* Only one round more in a turn, so that a loop without delays leaves time for all else. */
        if (b->has_looped)
            return 1;
        b->has_looped = true;
        return 0;
    case GRAIN_LOOP_LEAVE:
        place = find_grain(b, GRAIN_LOOP_END, 1);
        if (place < 0)
            return fail(ERR_LOOP_WITHOUT_END, 0);
        b->position = place;
        return 0;
    case GRAIN_END:
        return GRAIN_FAILED;
    case GRAIN_CHOOSE_RANDOM:
        return choose_random(b, g);
    case GRAIN_CHOOSE_IN_TURN:
        return choose_in_turn(b, g);
    case GRAIN_WAIT_RANDOM:
        return random_below(grain_number(g) + 1);
    case GRAIN_BEND_RANDOM:
        block_set_bend(&b->sound, random_bend(numbers[0]));
        return 0;
    case GRAIN_BEND_SET:
        block_set_bend(&b->sound, bend_of(numbers[0]));
        return 0;
    case GRAIN_BEND_ADD:
        block_set_bend(&b->sound, clamp_s32(b->bend + numbers[0] * 32767 / 127, -0x8000, 0x7FFF));
        return 0;
    case GRAIN_REGISTER_SET:
        block_set_register(b, numbers[0], numbers[1]);
        return 0;
    case GRAIN_REGISTER_RANDOM:
        block_set_register(b, numbers[0], random_between(numbers[1], numbers[2]));
        return 0;
    case GRAIN_REGISTER_UP:
        block_set_register(b, numbers[0], min_s32(block_register(b, numbers[0]) + 1, 127));
        return 0;
    case GRAIN_REGISTER_DOWN:
        block_set_register(b, numbers[0], max_s32(block_register(b, numbers[0]) - 1, -128));
        return 0;
    case GRAIN_REGISTER_ADD:
        block_set_register(b, numbers[1], clamp_s32(block_register(b, numbers[1]) + numbers[0], -128, 127));
        return 0;
    case GRAIN_REGISTER_TEST:
        if (!test_register(block_register(b, numbers[0]), numbers[1], numbers[2]))
            b->position++;
        return 0;
    case GRAIN_GO_TO:
        return go_to_marker(b, numbers[0]) ? 0 : fail(ERR_NO_MARKER, 0);
    case GRAIN_GO_TO_RANDOM:
        place = random_between(numbers[0], numbers[1]);
        return go_to_marker(b, place) ? 0 : fail(ERR_NO_RANDOM_MARKER, place);
    case GRAIN_WAIT_FOR_VOICES:
        if (!block_has_voices(b))
            return 0;
        b->position--;
        return 1;
    case GRAIN_KEY_OFF:
        block_stop_voices(b);
        return 0;
    case GRAIN_SILENCE:
        block_end_voices(b, true);
        return 0;
    case GRAIN_REGISTER_COPY:
        block_set_register(b, numbers[1], block_register(b, numbers[0]));
        return 0;
    case GRAIN_RELEASE_PART:
        b->position = block_record(b)->grain_count - 1;
        return 0;
    default:
        return fail(ERR_UNKNOWN_GRAIN, g->type);
    }
}
