/* SPDX-License-Identifier: MIT
 *
 * The parts of a bank file as they lie in memory, and the banks that are loaded. */
#ifndef BANK_H
#define BANK_H

#include "sound.h"
#include "voice.h"

/* The offsets of the file are made into pointers at loading. */
enum { TAG_BLOCK_BANK = TAG('S', 'B', 'l', 'k'), TAG_MUSIC_BANK = TAG('S', 'B', 'v', '2') };
enum { TAG_SEQUENCE = TAG('M', 'I', 'D', ' '), TAG_GROUP = TAG('M', 'M', 'I', 'D') };

enum bank_flags {
    BANK_CHOOSES_ADDRESS = 4,   /* the driver decides where the samples go */
    BANK_PLACE_OF_CALLER = 8,   /* the driver's: the memory for the samples is not to be given back */
    BANK_HAS_MUSIC = 0x10,      /* the driver's: loaded with sequences of its own */
    BANK_HAS_NAMES = 0x100, BANK_HAS_USER_DATA = 0x200
};

/* What both kinds of banks begin with */
struct bank {
    u32 tag, version;                   /* of block banks FIRST_BLOCK_VERSION or later */
    u32 flags;
    u32 id;
    s8 number;
    u8 unused[3];
};

enum { FIRST_BLOCK_VERSION = 2 };       /* before it grains had 40 bytes */

struct block_record {
    s8 volume;
    s8 channel;
    s16 pan;
    s8 grain_count;
    s8 limit;                           /* how many may play at once, with BLOCK_LIMITED */
    u16 flags;
    struct grain *grains;
};
enum block_record_flags {
    BLOCK_LOOPS = 1, BLOCK_EXCLUSIVE = 2, BLOCK_NARROWS = 4,
    BLOCK_LIMITED = 8, BLOCK_QUIETEST_GOES = 0x10, BLOCK_OLDEST_GOES = 0x20,
    BLOCK_STARTED = 0x4000
};

struct sound_name {
    char name[16];
    s16 index;
    s16 unused;
};
struct name_block {
    char bank_name[8];
    struct sound_name *names;
    u32 unused[3];
    s16 first_of_hash[32];
};

struct block_bank {
    struct bank head;
    s16 unused_1;
    s16 sound_count, grain_count, sample_count;
    struct block_record *sounds;
    struct grain *grains;
    u32 spu_address;
    u32 sample_size;
    u32 spu_size;
    struct block_bank *next;
    u8 *grain_data;                     /* what grains have beyond their 8 bytes */
    struct name_block *names;           /* these two only with their flags */
    const u8 (*user_data)[16];
};
_Static_assert(sizeof(struct block_bank) == 0x40, "as in the file");

/* Without the option MUSIC these banks can be loaded, linked and asked about, but nothing plays them. */
struct program {
    s8 tone_count;
    s8 volume;
    s16 pan;
    struct tone *tones;
};

enum record_kind {
    RECORD_TONE_1 = 1, RECORD_TONE_EXCLUSIVE, RECORD_TONE_3, RECORD_SEQUENCE, RECORD_GROUP,
    RECORD_LINK, RECORD_PROGRAM_LINK, RECORD_LINK_BY_NUMBER, RECORD_PROGRAM_LINK_BY_NUMBER,
    RECORD_OTHER_PROGRAM, RECORD_OTHER_PROGRAM_2, RECORD_OTHER_PROGRAM_3
};
struct music_record {
    u32 kind;
    union {
        u32 id;                         /* until the banks have been linked */
        struct music_bank *bank;        /* 0: there is none */
    } program_bank;
    u32 link_id;
    union {
        u32 music_id;                   /* sequences and groups */
        struct {
            s8 link_kind, program, note, fine;
        };
    };
    s16 volume;
    u8 repeats;
    s8 channel;
    s16 pan;
    s8 part;                            /* of a group, or the record of another bank */
    u8 unused;
    void *music;                        /* the block of the sequence or the group */
};
_Static_assert(sizeof(struct music_record) == 28, "as in the file");

struct music_bank {
    struct bank head;
    s16 sound_count, program_count, tone_count, sample_count;
    struct music_record *sounds;
    struct program *programs;
    struct tone *tones;
    u32 spu_address;
    u32 spu_size;
    struct music_bank *next;
};
_Static_assert(sizeof(struct music_bank) == 0x34, "as in the file");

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

void banks_unload_all(void);
bool bank_is_loaded(const struct bank *bank);

/* The music bank that has been loaded first; the others follow it */
struct music_bank *banks_first_of_music(void);

static inline bool record_is_music(const struct music_record *r)
{
    return r->kind == RECORD_SEQUENCE || r->kind == RECORD_GROUP;
}

u32 bank_play(struct bank *bank, s32 index, s32 volume, s32 pan, s16 modifier, s16 bend);

/* Entering what a load has brought into the lists, and taking it out */
void block_bank_prepare(struct block_bank *bank);
void music_bank_prepare(struct music_bank *bank);

/* The sound of a name, in one bank or in all: false if there is none. *bank is NULL for all. */
bool bank_find_name(struct block_bank **bank, const char *name, s32 *index);
/* The user data of a sound, sent to the main processor */
s32 bank_send_sound_data(s32 bank, const char *bank_name, s32 index, const char *name, u32 address);

#endif
