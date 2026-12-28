/* SPDX-License-Identifier: MIT
 *
 * Loading banks and sequences from the disc, from files, and from the memory of either processor. */
#include "load.h"

#include "callbacks.h"
#include "error.h"
#include "iop.h"
#include "memory.h"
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

    if (sceSifGetOtherData(&state, (const void *)address, to, size, 0) >= 0)
        return true;
    load_error = LOAD_TOO_SHORT;
    return false;
}

static bool source_read_main(const struct source *from, u32 offset, u32 size, void *destination)
{
    enum { UNIT = 16, MOST = 0x3FFF0 };
    u32 address = from->place + from->offset + offset;
    u8 *to = destination;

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

/* Sequences, which can only be kept */

struct file_part {
    u32 offset, size;
};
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

/* Enters what has been loaded into the list. Groups must be of the later format; one that is not is freed. */
static bool accept_music(struct music_block *music)
{
    enum { FIRST_GROUP_VERSION = 2 };

    if (music->tag == TAG_GROUP && music->version < FIRST_GROUP_VERSION) {
        load_error = LOAD_WRONG_FORMAT;
        report_error(ERR_OLD_MUSIC);
        memory_free(music);
        return false;
    }
    music_prepare(music);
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

enum { PART_BANK, PART_SAMPLES, PART_MUSIC, PARTS };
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

static bool allocate_sample_memory(struct bank *bank, u32 spu_address, u32 spu_size)
{
    struct sample_place place = sample_place(bank);
    u32 got;

    if (spu_size) {
        *place.size = spu_size;
        if (spu_size < place.needed)
            report_error_with(ERR_SAMPLE_PLACE_SMALL, spu_size, place.needed, 0, 0);
    }
    if (spu_address) {
        *place.address = spu_address;
        bank->flags &= ~BANK_CHOOSES_ADDRESS;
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

static bool send_samples(void *from, u32 spu_address, u32 size)
{
    if (transfer_and_wait(from, spu_address, size))
        return true;
    load_error = LOAD_TRANSFER_FAILED;
    return false;
}

/* Brings the samples into the chip's memory, piece by piece as the buffer allows. */
static bool load_samples(const struct source *from, const struct file_part *samples, struct bank *bank,
                         u8 *buffer, u32 buffer_size, u32 spu_address, u32 spu_size)
{
    struct sample_place place = sample_place(bank);
    bool allocated = false;
    u32 size;

    for (u32 done = 0; done < samples->size; done += size) {
        size = min_u32(samples->size - done, buffer_size);
        if (from->in_memory) {
            buffer = (u8 *)from->place + from->offset + samples->offset;
        } else if (!from->read(from, samples->offset + done, size, buffer)) {
            report_error(ERR_BANK_NOT_READ);
            break;
        }
        if (!allocated)
            allocated = allocate_sample_memory(bank, spu_address, spu_size);
        if (!allocated || !send_samples(buffer, *place.address + done, size)) {
            report_error(ERR_SAMPLES_NOT_SENT);
            break;
        }
        if (size == samples->size - done)
            return true;
    }
    if (allocated)
        snd_spu_free(*place.address, *place.size);
    return false;
}

/* Fills the memory for the bank's body, and the chip's with its samples. */
static struct bank *load_body(const struct source *from, const struct container *c, u8 *memory, u8 *buffer,
                              u32 buffer_size, u32 spu_address, u32 spu_size)
{
    const struct file_part *body = &c->parts[PART_BANK], *samples = &c->parts[PART_SAMPLES];
    bool has_music = c->count == PARTS;
    struct bank *bank = (struct bank *)(memory + (has_music ? sizeof(struct music_block *) : 0));

    if (!from->read(from, body->offset, body->size, bank)) {
        report_error(ERR_BANK_BODY_NOT_READ);
        return NULL;
    }
    if (bank->tag == TAG_BLOCK_BANK && bank->version < FIRST_BLOCK_VERSION) {
        report_error(ERR_OLD_BLOCK_BANK);
        return NULL;
    }
    if (has_music) {
        bank->flags |= BANK_HAS_MUSIC;
        *music_of_bank(bank) = NULL;
    }
    if (samples->size == 0) {
        *sample_place(bank).size = 0;
    } else if (!load_samples(from, samples, bank, buffer, buffer_size, spu_address, spu_size)) {
        return NULL;
    }
    if (bank->tag == TAG_BLOCK_BANK)
        block_bank_prepare((struct block_bank *)bank);
    else
        music_bank_prepare((struct music_bank *)bank);
    return bank;
}

static struct bank *load_bank(const struct source *from, u32 spu_address, u32 spu_size)
{
    struct container c;
    struct bank *bank;
    u8 *memory, *buffer = NULL;
    s32 buffer_size;

    load_error = LOAD_OK;
    if (!from->read(from, 0, sizeof c, &c)) {
        report_error(ERR_BANK_NOT_READ);
        return NULL;
    }
    if (c.kind != 1 && c.kind != 3) {
        load_error = LOAD_WRONG_FORMAT;
        report_error(ERR_NOT_A_BANK);
        return NULL;
    }
    memory = memory_alloc(c.parts[PART_BANK].size + (c.count >= PARTS ? sizeof(struct music_block *) : 0),
                          MEMORY_BANK, NULL);
    if (!memory) {
        load_error = LOAD_NO_MEMORY;
        report_error_with(ERR_NO_BANK_MEMORY, c.parts[PART_BANK].size, 0, 0, 0);
        return NULL;
    }
    buffer_size = c.parts[PART_SAMPLES].size;
    if (!from->in_memory && buffer_size) {
        /* As much as there is; the samples then come in several pieces. */
        buffer = memory_alloc(c.parts[PART_SAMPLES].size, MEMORY_TRANSFER, &buffer_size);
        if (!buffer) {
            load_error = LOAD_NO_MEMORY;
            report_error(ERR_NO_TRANSFER_MEMORY);
            memory_free(memory);
            return NULL;
        }
    }
    bank = load_body(from, &c, memory, buffer, buffer_size, spu_address, spu_size);
    if (buffer)
        memory_free(buffer);
    if (!bank)
        memory_free(memory);
    if (bank && c.count == PARTS) {
        *music_of_bank(bank) = load_music(from, c.parts[PART_MUSIC].offset);
        if (!*music_of_bank(bank)) {
            report_error(ERR_BANK_MUSIC);
            snd_unload_bank((s32)bank);
            return NULL;
        }
    }
    if (bank)
        callback_bank((s32)bank, true);
    return bank;
}

static s32 load_bank_alone(const struct source *from, u32 spu_address, u32 spu_size)
{
    struct bank *bank;

    WaitSema(load_lock);
    bank = load_bank(from, spu_address, spu_size);
    SignalSema(load_lock);
    return (s32)bank;
}

static s32 load_music_alone(const struct source *from)
{
    struct music_block *music;

    WaitSema(load_lock);
    music = load_music(from, 0);
    SignalSema(load_lock);
    return (s32)music;
}

/* Commands */

s32 snd_load_bank_disc(u32 sector, s32 offset, u32 spu_address, u32 spu_size)
{
    const struct source from = {source_read_disc, sector, offset, false};
    return load_bank_alone(&from, spu_address, spu_size);
}

s32 snd_load_bank_main(u32 address, u32 spu_address, u32 spu_size)
{
    const struct source from = {source_read_main, address, 0, false};
    return load_bank_alone(&from, spu_address, spu_size);
}

s32 snd_load_bank_iop(u32 address, u32 spu_address, u32 spu_size)
{
    const struct source from = {source_read_iop, address, 0, true};
    return load_bank_alone(&from, spu_address, spu_size);
}

s32 snd_load_bank_file(const char *name, s32 offset, u32 spu_address, u32 spu_size)
{
    int file = open(name, O_RDONLY);
    const struct source from = {source_read_file, file, offset, false};
    s32 bank;

    if (file < 0) {
        load_error = LOAD_NOT_OPENED;
        return 0;
    }
    bank = load_bank_alone(&from, spu_address, spu_size);
    close(file);
    return bank;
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
