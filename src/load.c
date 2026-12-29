/* SPDX-License-Identifier: MIT
 *
 * Loading banks and sequences from the disc, from files, and from the memory of either processor. */
#include "load.h"

#include "callbacks.h"
#include "error.h"
#include "iop.h"
#include "memory.h"
#include "music.h"
#include "spu_memory.h"
#include "thread.h"
#include "transfer.h"

enum { SECTOR = 2048 };

/* The driver's own reasons for a failed load; smaller numbers are those of the disc library. */
enum load_error {
    LOAD_OK = 0, LOAD_NOT_STARTED = 0x30, LOAD_NOT_OPENED = 0x100, LOAD_TOO_SHORT, LOAD_NO_MEMORY,
    LOAD_NO_SPU_MEMORY, LOAD_TRANSFER_BUSY, LOAD_TRANSFER_FAILED, LOAD_WRONG_FORMAT = 0x107
};
static s32 load_error;

/* Only one load at a time, whichever thread serves it. */
static int load_lock;

bool load_init(void)
{
    if (load_lock <= 0)
        load_lock = sema_make(1);
    if (load_lock <= 0)
        report_error(ERR_NO_LOAD_SEMAPHORE);
    return load_lock > 0;
}

s32 snd_load_error(void) { return load_error; }

/* A place to read from. Offsets count from its beginning. */
struct source {
    bool (*read)(const struct source *from, u32 offset, u32 size, void *to);
    u32 place;                          /* sector, file or address */
    u32 offset;
    bool in_memory;                     /* the samples can be sent from where they are */
};

/* Disc: parts of sectors go through a buffer that keeps the last one. Sector 0 stands for none. */

static u8 sector_buffer[SECTOR] __attribute__((aligned(16)));
static u32 buffered_sector;

static s32 read_sectors(u32 sector, u32 count, void *to)
{
    s32 error;

    if (!snd_read_to_iop(sector, count, to)) {
        MESSAGE("989snd: the disc does not read sector %u\n", sector);
        return LOAD_NOT_STARTED;
    }
    snd_read_sync(CD_SYNC_WAIT);
    error = snd_read_error();
    return error;
}

static s32 buffer_sector(u32 sector)
{
    s32 error;

    if (sector == buffered_sector)
        return LOAD_OK;
    buffered_sector = 0;
    error = read_sectors(sector, 1, sector_buffer);
    if (!error)
        buffered_sector = sector;
    return error;
}

static s32 read_bytes(u32 sector, u32 offset, u32 size, u8 *to)
{
    s32 error = LOAD_OK;

    sector += offset / SECTOR;
    offset %= SECTOR;
    while (size > 0 && !error) {
        u32 count;
        if (offset || size < SECTOR) {
            count = min_u32(SECTOR - offset, size);
            error = buffer_sector(sector);
            if (!error)
                memcpy(to, sector_buffer + offset, count);
            sector++;
            offset = 0;
        } else {
            count = size & ~(SECTOR - 1u);
            error = read_sectors(sector, count / SECTOR, to);
            sector += count / SECTOR;
        }
        to += count;
        size -= count;
    }
    return error;
}

/* The main processor is told that the disc is in use, and then how it went. */
static bool read_disc(u32 sector, u32 offset, u32 size, void *to)
{
    s32 error;

    snd_read_sync(CD_SYNC_WAIT);
    status_send(1, 0);
    error = read_bytes(sector, offset, size, to);
    if (error)
        load_error = error;
    status_send(0, error);
    return !error;
}

s32 snd_read_bytes(u32 sector, u32 offset, u32 size, void *to)
{
    bool done;

    WaitSema(load_lock);
    done = read_disc(sector, offset, size, to);
    SignalSema(load_lock);
    return done;
}

static bool source_read_disc(const struct source *from, u32 offset, u32 size, void *to)
{
    if (from->place)
        return read_disc(from->place, from->offset + offset, size, to);
    load_error = LOAD_TOO_SHORT;        /* sector 0 can not be used, whatever the offset is */
    return false;
}

static bool source_read_file(const struct source *from, u32 offset, u32 size, void *to)
{
    lseek(from->place, from->offset + offset, SEEK_SET);
    if (read(from->place, to, size) == (int)size)
        return true;
    load_error = LOAD_TOO_SHORT;
    return false;
}

static bool source_read_iop(const struct source *from, u32 offset, u32 size, void *to)
{
    memcpy(to, (const u8 *)from->place + from->offset + offset, size);
    return true;
}

/* The main processor's memory: whole units of 16 bytes go where they belong, parts of them through a
 * buffer. */
static bool fetch(u32 address, void *to, u32 size)
{
    struct sif_receive state;
    return sceSifGetOtherData(&state, (const void *)address, to, size, 0) >= 0;
}

static bool read_main(u32 address, u8 *to, u32 size)
{
    enum { UNIT = 16, MOST = 0x3FFF0 };

    while (size > 0) {
        u32 skip = address % UNIT, count;
        if (skip || size < UNIT) {
            u32 unit[UNIT / 4];
            count = min_u32(UNIT - skip, size);
            if (!fetch(address - skip, unit, UNIT))
                return false;
            memcpy(to, (const u8 *)unit + skip, count);
        } else {
            count = min_u32(size & ~(UNIT - 1u), MOST);
            if (!fetch(address, to, count))
                return false;
        }
        address += count;
        to += count;
        size -= count;
    }
    return true;
}

static bool source_read_main(const struct source *from, u32 offset, u32 size, void *to)
{
    if (read_main(from->place + from->offset + offset, to, size))
        return true;
    load_error = LOAD_TOO_SHORT;
    return false;
}

u32 snd_read_main(u32 address, void *to, u32 size) { return read_main(address, to, size) ? size : 0; }

struct file_part {
    u32 offset, size;
};

/* Sequences */

struct music_head {
    u32 kind, count;
    struct file_part data;
};

static struct music_block *allocate_music(u32 size)
{
    struct music_block *music = memory_alloc(size, MEMORY_MUSIC, NULL);

    if (!music) {
        load_error = LOAD_NO_MEMORY;
        report_error_with(ERR_NO_MUSIC_MEMORY, size, 0, 0, 0);
    }
    return music;
}

/* Looks at what has been loaded. Groups must be of the later format; one that is not is freed. */
static bool accept_music(struct music_block *music)
{
    enum { FIRST_GROUP_VERSION = 2 };

    if (music->tag == TAG_GROUP && music->version < FIRST_GROUP_VERSION) {
        load_error = LOAD_WRONG_FORMAT;
        report_error(ERR_OLD_MUSIC);
        memory_free(music);
        return false;
    }
    return true;
}

static struct music_block *load_music(const struct source *from, u32 offset)
{
    struct music_head head;
    struct music_block *music;

    if (!from->read(from, offset, sizeof head, &head))
        return NULL;
    music = allocate_music(head.data.size);
    if (!music)
        return NULL;
    if (!from->read(from, offset + head.data.offset, head.data.size, music)) {
        memory_free(music);
        return NULL;
    }
    return accept_music(music) ? music : NULL;
}

/* Banks */

enum { PART_BANK, PART_SAMPLES, PART_MUSIC, PARTS };        /* without music the last one is left out */
struct container {
    u32 kind, count;
    struct file_part parts[PARTS];
};
_Static_assert(sizeof(struct container) == 0x20, "as in the file");

/* Where a bank keeps the place of its samples */
struct sample_place {
    u32 *address, *size;
    u32 needed;
};

static struct sample_place sample_place(struct bank *bank)
{
    if (bank->tag == TAG_BLOCK_BANK) {
        struct block_bank *b = (struct block_bank *)bank;
        return (struct sample_place){&b->spu_address, &b->spu_size, b->sample_size};
    }
    struct music_bank *m = (struct music_bank *)bank;
    return (struct sample_place){&m->spu_address, &m->spu_size, m->spu_size};
}

/* Where the caller wants the samples: 0 for what the bank says */
struct wanted_place {
    u32 address, size;
    bool of_caller;                     /* it has the memory already, and keeps it */
};

static bool allocate_sample_memory(struct bank *bank, const struct wanted_place *wanted)
{
    struct sample_place place = sample_place(bank);
    u32 got;

    if (wanted->size) {
        *place.size = wanted->size;
        if (wanted->size < place.needed)
            report_error_with(ERR_SAMPLE_PLACE_SMALL, wanted->size, place.needed, 0, 0);
    }
    if (wanted->address) {
        *place.address = wanted->address;
        bank->flags &= ~BANK_CHOOSES_ADDRESS;
    }
    if (wanted->of_caller && !(bank->flags & BANK_CHOOSES_ADDRESS)) {
        bank->flags |= BANK_PLACE_OF_CALLER;
        return true;
    }
    if (bank->flags & BANK_CHOOSES_ADDRESS)
        got = *place.address = snd_spu_alloc(*place.size);
    else
        got = snd_spu_alloc_at(*place.address, *place.size);
    if (got)
        return true;
    load_error = LOAD_NO_SPU_MEMORY;
    if (bank->flags & BANK_CHOOSES_ADDRESS)
        report_error_with(ERR_NO_SAMPLE_MEMORY, *place.size, 0, 0, 0);
    else
        report_error_with(ERR_SAMPLE_PLACE_TAKEN, *place.size, *place.address, 0, 0);
    return false;
}

/* The samples of a bank on their way into the chip's memory */
struct sample_load {
    struct bank *bank;
    struct wanted_place place;
    u32 sent;
    bool allocated;
};

/* Sends the next of them, the first ones to memory that is taken now. */
static bool send_samples(struct sample_load *s, void *from, u32 size)
{
    if (!s->allocated)
        s->allocated = allocate_sample_memory(s->bank, &s->place);
    if (s->allocated) {
        if (transfer_and_wait(from, *sample_place(s->bank).address + s->sent, size)) {
            s->sent += size;
            return true;
        }
        load_error = LOAD_TRANSFER_FAILED;
    }
    report_error(ERR_SAMPLES_NOT_SENT);
    return false;
}

static void free_samples(struct sample_load *s)
{
    if (s->allocated && !(s->bank->flags & BANK_PLACE_OF_CALLER))
        snd_spu_free(*sample_place(s->bank).address, *sample_place(s->bank).size);
    s->allocated = false;
}

/* Brings them there piece by piece as the buffer allows. */
static bool load_samples(const struct source *from, const struct file_part *samples, struct sample_load *s,
                         u8 *buffer, u32 buffer_size)
{
    while (s->sent < samples->size) {
        u32 size = min_u32(samples->size - s->sent, buffer_size);
        if (from->in_memory) {
            buffer = (u8 *)from->place + from->offset + samples->offset;
        } else if (!from->read(from, samples->offset + s->sent, size, buffer)) {
            report_error_with(ERR_BANK_NOT_READ, load_error, 0, 0, 0);
            break;
        }
        if (!send_samples(s, buffer, size))
            break;
    }
    if (s->sent == samples->size)
        return true;
    free_samples(s);
    return false;
}

static bool accept_container(const struct container *c)
{
    if (c->kind == 1 || c->kind == 3)
        return true;
    load_error = LOAD_WRONG_FORMAT;
    report_error(ERR_NOT_A_BANK);
    return false;
}

/* The memory for a bank's body, with a word before it if there are sequences to come with it */
static struct bank *allocate_bank(const struct container *c)
{
    u32 size = c->parts[PART_BANK].size, word = MUSIC && c->count >= PARTS ? sizeof(struct music_block *) : 0;
    u8 *memory = memory_alloc(size + word, MEMORY_BANK, NULL);

    if (!memory) {
        load_error = LOAD_NO_MEMORY;
        report_error_with(ERR_NO_BANK_MEMORY, size, 0, 0, 0);
        return NULL;
    }
    return (struct bank *)(memory + word);
}

/* Gives back the memory of a bank that has not been loaded. */
static void free_bank(const struct container *c, struct bank *bank)
{
    memory_free(MUSIC && c->count >= PARTS ? (void *)music_of_bank(bank) : (void *)bank);
}

/* Looks at a body that has just come. False if it can not be used. */
static bool accept_body(const struct container *c, struct bank *bank)
{
    if (bank->tag == TAG_BLOCK_BANK && bank->version < FIRST_BLOCK_VERSION) {
        report_error(ERR_OLD_BLOCK_BANK);
        return false;
    }
    bank->flags &= ~BANK_PLACE_OF_CALLER;
    if (MUSIC && c->count >= PARTS) {
        bank->flags |= BANK_HAS_MUSIC;
        *music_of_bank(bank) = NULL;
    }
    if (c->parts[PART_SAMPLES].size == 0)
        *sample_place(bank).size = 0;
    return true;
}

static void prepare_bank(struct bank *bank)
{
    if (bank->tag == TAG_BLOCK_BANK)
        block_bank_prepare((struct block_bank *)bank);
    else
        music_bank_prepare((struct music_bank *)bank);
}

/* After the bank itself, whose instruments the sequences look for */
static void prepare_music_of_bank(struct bank *bank, struct music_block *music)
{
    music_prepare(music);
    *music_of_bank(bank) = music;
}

/* Fills the memory for the bank's body, and the chip's with its samples. */
static bool load_body(const struct source *from, const struct container *c, struct bank *bank, u8 *buffer,
                      u32 buffer_size, const struct wanted_place *place)
{
    const struct file_part *body = &c->parts[PART_BANK];
    struct sample_load samples = {.bank = bank, .place = *place};

    if (!from->read(from, body->offset, body->size, bank)) {
        report_error_with(ERR_BANK_BODY_NOT_READ, load_error, 0, 0, 0);
        return false;
    }
    return accept_body(c, bank) && load_samples(from, &c->parts[PART_SAMPLES], &samples, buffer, buffer_size);
}

static struct bank *load_bank(const struct source *from, const struct wanted_place *place)
{
    struct container c;
    struct bank *bank;
    struct music_block *music = NULL;
    u8 *buffer = NULL;
    s32 buffer_size;
    bool loaded;

    load_error = LOAD_OK;
    if (!from->read(from, 0, sizeof c, &c)) {
        report_error_with(ERR_BANK_NOT_READ, load_error, 0, 0, 0);
        return NULL;
    }
    if (!accept_container(&c))
        return NULL;
    bank = allocate_bank(&c);
    if (!bank)
        return NULL;
    buffer_size = c.parts[PART_SAMPLES].size;
    if (!from->in_memory && buffer_size) {
        /* As much as there is; the samples then come in several pieces. */
        buffer = memory_alloc(c.parts[PART_SAMPLES].size, MEMORY_TRANSFER, &buffer_size);
        if (!buffer) {
            load_error = LOAD_NO_MEMORY;
            report_error(ERR_NO_TRANSFER_MEMORY);
            free_bank(&c, bank);
            return NULL;
        }
    }
    loaded = load_body(from, &c, bank, buffer, buffer_size, place);
    if (buffer)
        memory_free(buffer);
    if (!loaded) {
        free_bank(&c, bank);
        return NULL;
    }
    if (MUSIC && c.count == PARTS) {
        music = load_music(from, c.parts[PART_MUSIC].offset);
        if (!music) {
            struct sample_load samples = {.bank = bank, .allocated = *sample_place(bank).size};
            report_error(ERR_BANK_MUSIC);
            free_samples(&samples);
            free_bank(&c, bank);
            return NULL;
        }
    }
    prepare_bank(bank);
    if (MUSIC && music)
        prepare_music_of_bank(bank, music);
    if (!MUSIC && c.count == PARTS)
        report_error(ERR_MUSIC_LEFT_OUT);
    callback_bank((s32)bank, true);
    return bank;
}

static s32 load_bank_alone(const struct source *from, const struct wanted_place *place)
{
    struct bank *bank;

    WaitSema(load_lock);
    bank = load_bank(from, place);
    SignalSema(load_lock);
    return (s32)bank;
}

/* Commands */

s32 snd_load_bank_disc(u32 sector, s32 offset, u32 spu_address, u32 spu_size, s32 place_of_caller)
{
    const struct source from = {source_read_disc, sector, offset, false};
    const struct wanted_place place = {spu_address, spu_size, place_of_caller};
    return load_bank_alone(&from, &place);
}

s32 snd_load_bank_main(u32 address, u32 spu_address, u32 spu_size, s32 place_of_caller)
{
    const struct source from = {source_read_main, address, 0, false};
    const struct wanted_place place = {spu_address, spu_size, place_of_caller};
    return load_bank_alone(&from, &place);
}

s32 snd_load_bank_iop(u32 address, u32 spu_address, u32 spu_size, s32 place_of_caller)
{
    const struct source from = {source_read_iop, address, 0, true};
    const struct wanted_place place = {spu_address, spu_size, place_of_caller};
    return load_bank_alone(&from, &place);
}

s32 snd_load_bank_file(const char *name, s32 offset, u32 spu_address, u32 spu_size, s32 place_of_caller)
{
    int file = open(name, O_RDONLY);
    const struct source from = {source_read_file, file, offset, false};
    const struct wanted_place place = {spu_address, spu_size, place_of_caller};
    s32 bank;

    if (file < 0) {
        load_error = LOAD_NOT_OPENED;
        return 0;
    }
    bank = load_bank_alone(&from, &place);
    close(file);
    return bank;
}

#if MUSIC
static s32 load_music_alone(const struct source *from)
{
    struct music_block *music;

    WaitSema(load_lock);
    music = load_music(from, 0);
    if (music)
        music_prepare(music);
    SignalSema(load_lock);
    return (s32)music;
}

s32 snd_load_music_disc(u32 sector, s32 offset)
{
    const struct source from = {source_read_disc, sector, offset, false};
    return load_music_alone(&from);
}

s32 snd_load_music_file(const char *name, s32 offset)
{
    int file = open(name, O_RDONLY);
    const struct source from = {source_read_file, file, offset, false};
    s32 music;

    if (file < 0)
        return 0;
    music = load_music_alone(&from);
    close(file);
    return music;
}
#endif

/* A bank whose file the game hands over in pieces. There is one such load at a time, and the next piece is
 * always taken for its next. */

enum { SAMPLE_UNIT = 16 };              /* samples go to the chip in multiples of this */

/* What a piece brings about, for the game; more than this is the bank */
enum piece_result { PIECE_FAILED, PIECE_WANTS_MORE };

struct piece {
    u8 *data;
    u32 size;
};

static struct {
    enum { NO_LOAD, IN_BODY, IN_SAMPLES, WITH_MUSIC } state;
    u32 place;                          /* of the next byte in the file */
    struct container container;
    struct sample_load samples;
    bool samples_begun;
    u32 rest_size;                      /* of samples that wait for the rest of their unit */
    u8 rest[SAMPLE_UNIT] __attribute__((aligned(16)));
} pieces;

/* Its sequences: NULL until their head has come */
static struct {
    struct music_head head;
    struct music_block *block;
} music_pieces;

static void advance(struct piece *p, u32 count)
{
    pieces.place += count;
    p->data += count;
    p->size -= count;
}

/* Passes over what is before a part of the file. True when the piece has some of the part or what follows. */
static bool go_to(struct piece *p, u32 place)
{
    if (pieces.place < place)
        advance(p, min_u32(place - pieces.place, p->size));
    return p->size;
}

/* Copies what a piece has of the body. True when all of it has come. */
static bool take_body(struct piece *p)
{
    const struct file_part *part = &pieces.container.parts[PART_BANK];
    u32 count;

    if (!go_to(p, part->offset))
        return false;
    count = min_u32(part->offset + part->size - pieces.place, p->size);
    memcpy((u8 *)pieces.samples.bank + (pieces.place - part->offset), p->data, count);
    advance(p, count);
    return pieces.place == part->offset + part->size;
}

/* Puts what a piece has into the unit that has begun. */
static void fill_rest(struct piece *p, u32 whole)
{
    u32 size = min_u32(whole - pieces.rest_size, p->size);

    memcpy(pieces.rest + pieces.rest_size, p->data, size);
    pieces.rest_size += size;
    advance(p, size);
}

/* Sends what a piece has of the samples. What does not fill a unit waits for the next one. */
static bool take_samples(struct piece *p, const struct wanted_place *place)
{
    const struct file_part *part = &pieces.container.parts[PART_SAMPLES];
    struct sample_load *s = &pieces.samples;
    u32 left, size;

    if (!go_to(p, part->offset))
        return true;
    if (!pieces.samples_begun) {
        pieces.samples_begun = true;
        s->place = *place;
    }
    if (pieces.rest_size) {
        size = min_u32(part->size - s->sent, SAMPLE_UNIT);
        fill_rest(p, size);
        if (pieces.rest_size < size)
            return true;
        pieces.rest_size = 0;
        if (!send_samples(s, pieces.rest, size))
            return false;
    }
    left = part->size - s->sent;
    size = left <= p->size ? left : p->size & ~(SAMPLE_UNIT - 1u);
    if (size && !send_samples(s, p->data, size))
        return false;
    advance(p, size);
    if (size < left)
        fill_rest(p, SAMPLE_UNIT);
    return true;
}

static void give_up_pieces(void)
{
    if (pieces.state == NO_LOAD)
        return;
    if (MUSIC && music_pieces.block)
        memory_free(music_pieces.block);
    free_samples(&pieces.samples);
    free_bank(&pieces.container, pieces.samples.bank);
    pieces.state = NO_LOAD;
}

/* The first piece has the container whole, and what is between it and the bank's body. */
static bool begin_pieces(const struct piece *p)
{
    struct container *c = &pieces.container;

    memset(&pieces, 0, sizeof pieces);
    if (MUSIC)
        music_pieces.block = NULL;
    memcpy(c, p->data, min_u32(p->size, sizeof *c));
    if (p->size < (c->count >= PARTS ? sizeof *c : offsetof(struct container, parts[PART_MUSIC])) ||
        p->size < c->parts[PART_BANK].offset)
        c->kind = 0;
    if (!accept_container(c))
        return false;
    pieces.samples.bank = allocate_bank(c);
    if (!pieces.samples.bank)
        return false;
    pieces.state = IN_BODY;
    return true;
}

/* The same for a part of the sequences */
static bool take_of_music(struct piece *p, u32 place, u32 size, void *to)
{
    u32 count;

    place += pieces.container.parts[PART_MUSIC].offset;
    if (!go_to(p, place))
        return false;
    count = min_u32(place + size - pieces.place, p->size);
    memcpy((u8 *)to + (pieces.place - place), p->data, count);
    advance(p, count);
    return pieces.place == place + size;
}

/* The sequences of a bank, after its samples */
static s32 take_music(struct piece *p)
{
    const struct file_part *data = &music_pieces.head.data;
    struct bank *bank = pieces.samples.bank;

    if (!music_pieces.block) {
        if (!take_of_music(p, 0, sizeof music_pieces.head, &music_pieces.head))
            return PIECE_WANTS_MORE;
        music_pieces.block = allocate_music(data->size);
        if (!music_pieces.block) {
            report_error(ERR_BANK_MUSIC);
            give_up_pieces();
            return PIECE_FAILED;
        }
    }
    if (!take_of_music(p, data->offset, data->size, music_pieces.block))
        return PIECE_WANTS_MORE;
    if (!accept_music(music_pieces.block)) {
        music_pieces.block = NULL;
        give_up_pieces();
        return PIECE_FAILED;
    }
    pieces.state = NO_LOAD;
    prepare_bank(bank);
    prepare_music_of_bank(bank, music_pieces.block);
    return (s32)bank;
}

/* Goes on with a load as far as a piece allows. One that has failed is given up here. */
static s32 load_piece(struct piece *p, const struct wanted_place *place)
{
    const struct container *c = &pieces.container;

    if (pieces.state == NO_LOAD && !begin_pieces(p))
        return PIECE_FAILED;
    if (pieces.state == IN_BODY) {
        if (!take_body(p))
            return PIECE_WANTS_MORE;
        if (!accept_body(c, pieces.samples.bank)) {
            give_up_pieces();
            return PIECE_FAILED;
        }
        pieces.state = IN_SAMPLES;
    }
    if (pieces.state == IN_SAMPLES) {
        if (!take_samples(p, place)) {
            give_up_pieces();
            return PIECE_FAILED;
        }
        if (pieces.samples.sent < c->parts[PART_SAMPLES].size)
            return PIECE_WANTS_MORE;
        if (c->count != PARTS) {
            pieces.state = NO_LOAD;
            prepare_bank(pieces.samples.bank);
            return (s32)pieces.samples.bank;
        }
        if (!MUSIC && !go_to(p, c->parts[PART_MUSIC].offset))
            return PIECE_WANTS_MORE;
        pieces.state = WITH_MUSIC;
    }
    if (MUSIC)
        return take_music(p);
    /* Without music a bank with sequences can not come in pieces. The load stays until the game gives it
     * up. */
    report_error(ERR_MUSIC_LEFT_OUT);
    return PIECE_FAILED;
}

s32 snd_load_bank_piece(u32 address, u32 size, u32 spu_address, u32 spu_size, s32 place_of_caller)
{
    const struct wanted_place place = {spu_address, spu_size, place_of_caller};
    struct piece p = {(u8 *)address, size};
    s32 result = PIECE_FAILED;

    WaitSema(load_lock);
    if (address)
        result = load_piece(&p, &place);
    else
        give_up_pieces();
    SignalSema(load_lock);
    return result;
}

void load_give_up(void) { snd_load_bank_piece(0, 0, 0, 0, 0); }
