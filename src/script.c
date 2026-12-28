/* SPDX-License-Identifier: MIT
 *
 * The scripts in system-exclusive events, with which the parts of a group start and stop each other and look
 * at what the game tells them. */
#include "music.h"

#include "block_sound.h"
#include "error.h"
#include "tick.h"

enum operation {
    OP_LEVEL_ABOVE,
    OP_LEVEL_IS,
    OP_LEVEL_BELOW,
    OP_STOP_PART,
    OP_BLOCK_BEGIN,
    OP_BLOCK_END,
    OP_REGISTER_BELOW,
    OP_REGISTER_ABOVE,
    OP_DEFINE_MACRO = 0x0B,
    OP_RUN_MACRO,
    OP_GO_TO_PART_OF_REGISTER,
    OP_START_PART_OF_REGISTER,
    OP_DEFINE_FILTER,
    OP_APPLY_FILTER,
    OP_GO_TO_PART,
    OP_START_PART,
    OP_SET_REGISTER,
    OP_REGISTER_UP,
    OP_REGISTER_DOWN,
    OP_REGISTER_IS,
    OPERATIONS
};
enum { SCRIPT_END = 0xF7 };

/* Bytes after the operation; the two definitions go on to an end of their own. */
static const u8 argument_bytes[OPERATIONS] = {
    [OP_LEVEL_ABOVE] = 1, [OP_LEVEL_IS] = 1, [OP_LEVEL_BELOW] = 1, [OP_STOP_PART] = 1,
    [OP_REGISTER_BELOW] = 2, [OP_REGISTER_ABOVE] = 2, [OP_DEFINE_MACRO] = 1, [OP_RUN_MACRO] = 1,
    [OP_GO_TO_PART_OF_REGISTER] = 1, [OP_START_PART_OF_REGISTER] = 1, [OP_DEFINE_FILTER] = 2,
    [OP_APPLY_FILTER] = 1, [OP_GO_TO_PART] = 1, [OP_START_PART] = 1, [OP_SET_REGISTER] = 2,
    [OP_REGISTER_UP] = 1, [OP_REGISTER_DOWN] = 1, [OP_REGISTER_IS] = 2
};

/* A test that fails has the next operation passed over, or all up to the end of the block that begins with
 * it. */
enum script_state { RUNNING, SKIPPING_ONE, SKIPPING_BLOCK };

static s8 music_level;                 /* the number that scripts of all music test, 0 to 127 */

static const u8 *after_end(const u8 *p)
{
    while (*p++ != SCRIPT_END)
        ;
    return p;
}

/* A definition is a source and triples of a channel and a range, up to an end. */
static void apply_filter(struct sequence *q, const u8 *filter)
{
    s32 value;

    if (!filter || filter[0] > GROUP_REGISTERS)
        return;
    value = filter[0] ? q->group->registers[filter[0] - 1] : music_level;
    for (const u8 *p = filter + 1; *p != SCRIPT_END; p += 3) {
        u16 channel = p[0] < MIDI_CHANNELS ? 1u << p[0] : 0;
        if (value >= (s8)p[1] && value <= (s8)p[2])
            q->muted &= ~channel;
        else
            q->muted |= channel;
    }
}

static enum event_result stop_part(struct sequence *q, u32 number)
{
    struct sequence_block *part;

    if (number >= (u32)q->group->block->head.part_count)
        return EVENT_DONE;
    part = q->group->block->parts[number];
    if (&part->part == q)
        return EVENT_ENDS_SEQUENCE;
    if (part_plays(part))
        sound_stop(&part->part.sound, false, false);
    return EVENT_DONE;
}

static bool is_test(u32 operation)
{
    return operation <= OP_LEVEL_BELOW || operation == OP_REGISTER_BELOW || operation == OP_REGISTER_ABOVE
        || operation == OP_REGISTER_IS;
}

static bool test_holds(const struct group *g, u32 operation, const u8 *p)
{
    s32 number = p[0] < GROUP_REGISTERS ? g->registers[p[0]] : 0, value = p[0];

    switch (operation) {
    case OP_LEVEL_ABOVE: return music_level > value;
    case OP_LEVEL_IS: return music_level == value + 1;      /* as the original has it */
    case OP_LEVEL_BELOW: return music_level < value;
    case OP_REGISTER_BELOW: return number < (s8)p[1];
    case OP_REGISTER_ABOVE: return number > (s8)p[1];
    default: return number == (s8)p[1];
    }
}

/* All operations but tests and those that only change the state of the script. What does not exist is passed
 * over. */
static enum event_result operate(struct sequence *q, u32 operation, const u8 *p)
{
    struct group *g = q->group;
    s8 none = 0, *number = p[0] < GROUP_REGISTERS ? &g->registers[p[0]] : &none;

    switch (operation) {
    case OP_STOP_PART:
        return stop_part(q, p[0]);
    case OP_GO_TO_PART_OF_REGISTER:
        part_start(g, max_s32(*number - 1, 0), &q->sound);
        return EVENT_ENDS_SEQUENCE;
    case OP_START_PART_OF_REGISTER:
        part_start(g, max_s32(*number - 1, 0), &q->sound);
        break;
    case OP_APPLY_FILTER:
        apply_filter(q, p[0] < GROUP_FILTERS ? g->filters[p[0]] : NULL);
        break;
    case OP_GO_TO_PART:
        part_start(g, p[0], &q->sound);
        return EVENT_ENDS_SEQUENCE;
    case OP_START_PART:
        part_start(g, p[0], &q->sound);
        break;
    case OP_SET_REGISTER:
        *number = p[1];
        break;
    case OP_REGISTER_UP:
        if (*number < REGISTER_MAX)
            ++*number;
        break;
    case OP_REGISTER_DOWN:
        if (*number > 0)
            --*number;
        break;
    }
    return EVENT_DONE;
}

/* A macro can run others, but none that has not ended yet, which would go on without an end. */
enum event_result script_run(struct sequence *q, const u8 **position)
{
    struct {
        const u8 *back;
        u32 macro;
    } calls[GROUP_MACROS];
    u32 depth = 0, unfinished = 0;          /* a bit for each macro */
    enum script_state state = RUNNING;
    struct group *g = q->group;
    const u8 *p = *position;

    if (!g) {
        /* Only groups have what scripts work on. */
        *position = after_end(p);
        return EVENT_DONE;
    }
    for (;;) {
        u32 operation = *p++;
        const u8 *arguments = p;

        if (operation == SCRIPT_END) {
            if (!depth)
                break;
            p = calls[--depth].back;
            unfinished &= ~(1u << calls[depth].macro);
            state = RUNNING;
            continue;
        }
        if (operation >= OPERATIONS)
            continue;
        p += argument_bytes[operation];
        switch (operation) {
        case OP_BLOCK_BEGIN:
            if (state == SKIPPING_ONE)
                state = SKIPPING_BLOCK;
            continue;
        case OP_BLOCK_END:
            if (state == SKIPPING_BLOCK)
                state = RUNNING;
            continue;
        case OP_DEFINE_MACRO:
            if (arguments[0] < GROUP_MACROS)
                g->macros[arguments[0]] = p;
            p = after_end(p);
            continue;
        case OP_DEFINE_FILTER:
            p = after_end(p);
            break;
        }
        if (operation > OP_REGISTER_ABOVE && operation < OP_DEFINE_MACRO)
            continue;
        if (state != RUNNING) {
            if (state == SKIPPING_ONE)
                state = RUNNING;
            continue;
        }
        if (is_test(operation)) {
            if (!test_holds(g, operation, arguments))
                state = SKIPPING_ONE;
        } else if (operation == OP_DEFINE_FILTER) {
            if (arguments[0] < GROUP_FILTERS)
                g->filters[arguments[0]] = arguments + 1;
        } else if (operation == OP_RUN_MACRO) {
            u32 macro = arguments[0];
            if (macro < GROUP_MACROS && g->macros[macro] && !(unfinished >> macro & 1)) {
                calls[depth].back = p;
                calls[depth++].macro = macro;
                unfinished |= 1u << macro;
                p = g->macros[macro];
            }
        } else if (operate(q, operation, arguments) == EVENT_ENDS_SEQUENCE) {
            return EVENT_ENDS_SEQUENCE;
        }
    }
    *position = p;
    return EVENT_DONE;
}

/* The level and the registers from outside */

void snd_set_level(s32 level) { music_level = clamp_s32(level, 0, REGISTER_MAX); }
s32 snd_get_level(void) { return music_level; }

static struct group *group_of_handle(u32 handle)
{
    if ((handle >> HANDLE_TYPE_SHIFT & HANDLE_TYPE_MASK) != SOUND_GROUP)
        return NULL;
    return group_of(sound_find(handle));
}

s32 snd_get_music_register(u32 handle, s32 number)
{
    const struct group *g = group_of_handle(handle);
    return g && (u32)number < GROUP_REGISTERS ? g->registers[number] : 0;
}

void snd_set_music_register(u32 handle, s32 number, s32 value)
{
    struct group *g;

    tick_hold();
    g = group_of_handle(handle);
    if ((u32)number >= GROUP_REGISTERS)
        report_error_with(ERR_MUSIC_REGISTER, number, (s16)value, 0, 0);
    else if (g)
        g->registers[number] = clamp_s32((s16)value, 0, REGISTER_MAX);
    tick_release();
}

/* The registers of music and block sounds, for commands that do not care which it is */

static s8 *registers_of(u32 handle, s32 *count)
{
    const u32 type = handle >> HANDLE_TYPE_SHIFT & HANDLE_TYPE_MASK;
    struct sound *s = type == SOUND_GROUP || type == SOUND_BLOCK ? sound_find(handle) : NULL;

    if (s && s->type == SOUND_GROUP) {
        *count = GROUP_REGISTERS;
        return group_of(s)->registers;
    }
    if (s && s->type == SOUND_BLOCK) {
        *count = BLOCK_REGISTERS;
        return block_of(s)->registers;
    }
    *count = 0;
    return NULL;
}

s32 snd_get_register(u32 handle, s32 number)
{
    s32 count;
    const s8 *registers = registers_of(handle, &count);

    return (u32)number < (u32)count ? registers[number] : 0;
}

void snd_set_register(u32 handle, s32 number, s32 value)
{
    s32 count;
    s8 *registers = registers_of(handle, &count);

    if (count == GROUP_REGISTERS)
        snd_set_music_register(handle, number, (s8)value);
    else if ((u32)number < (u32)count)
        registers[number] = value;
}

void snd_set_registers(u32 handle, const s8 *values)
{
    s32 count;
    s8 *registers = registers_of(handle, &count);

    for (s32 i = 0; i < count; i++)
        registers[i] = values[i];
}
