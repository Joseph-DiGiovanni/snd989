/* SPDX-License-Identifier: MIT
 *
 * The way of a file from the disc into the sound chip. Its pieces are read into the free halves of the IOP's
 * buffers and wait there until the voice has left the half of the chip's memory they are for. All of this
 * happens in the threads of the disc and of the transfers; the tick only looks at the results. */
#include "stream.h"

#include "error.h"
#include "interrupts.h"
#include "iop.h"

enum { BLOCK = 16, FILE_HEAD = 48 };            /* bytes of an ADPCM block, and of a file's header */
enum { TWO_SECTORS_FROM = 2000 }; /* an offset beyond which the header may cross a sector's end */

enum { TAG_VAG = TAG('V', 'A', 'G', 'p'), TAG_VAG_LITTLE = TAG('p', 'G', 'A', 'V') };
enum { TAG_VPK = TAG(' ', 'K', 'P', 'V') };

/* Flags of a block of the chip's sound format */
enum { FLAG_END = 1, FLAG_REPEAT = 2, FLAG_START = 4 };

struct vag_head {
    u32 tag, version, unused;
    u32 size, rate;
};
struct vpk_channel {
    u8 volume, part;
    s16 pan;
};
struct vpk_head {
    u32 tag, size, unused, buffer_size, rate, channel_count;
    struct vpk_channel channels[];
};

static u32 half_bytes(void) { return stream_memory.half_bytes; }
static int half_index(const struct stream_half *h) { return h != &h->buffer->halves[0]; }

/* A byte of a piece. In front of it is the piece of another buffer, which the original changes, too. NULL for
 * what is not the streams' memory. The original sends a file in the IOP's memory from where it is, unless it
 * loops, so that the bytes in front are of the piece before. */
static u8 *byte_of_piece(const struct stream_half *h, s32 at)
{
    const struct stream_file *f = h->buffer->file;
    u8 *byte = h->data + at;

    if (at < 0 && f->medium == MEDIUM_IOP && !f->loop)
        return h->buffer->halves[!half_index(h)].data + half_bytes() + at;
    return byte >= stream_memory.data ? byte : NULL;
}

static u32 swap_bytes(u32 value)
{
    return value >> 24 | (value >> 8 & 0xFF00) | (value << 8 & 0xFF0000) | value << 24;
}

/* The buffers of a file */

static bool may_use(const struct stream_file *f, s32 number)
{
    return buffer_is_in_range(f->stream->sound.channel, number);
}

static void take_buffer(struct stream_file *f, struct stream_buffer *b)
{
    struct stream_buffer **end = &f->buffers;

    while (*end)
        end = &(*end)->next;
    *end = b;
    b->next = NULL;
    b->file = f;
    b->last_in_chip = b->cut_next = b->watched = false;
    b->next_offset = 0;
    b->outside = 0;
    b->played = 0;
    for (int i = 0; i < HALVES; i++) {
        struct stream_half *h = &b->halves[i];
        h->state = HALF_FREE;
        h->in_chip = false;
        h->read_due = false;
    }
}

bool buffers_take(struct stream_file *f, s32 count)
{
    int state = interrupts_off();
    s32 found = 0;

    for (s32 i = 0; i < stream_memory.count; i++)
        found += !stream_memory.buffers[i].file && may_use(f, i);
    if (found >= count)
        for (s32 i = 0; count > 0; i++)
            if (!stream_memory.buffers[i].file && may_use(f, i)) {
                take_buffer(f, &stream_memory.buffers[i]);
                count--;
            }
    interrupts_back(state);
    return count <= 0;
}

/* A file with many channels needs buffers that are neighbors; the one its header is in may be one of them. */
static bool take_row(struct stream_file *f, s32 count)
{
    int state = interrupts_off();
    struct stream_buffer *own = f->buffers, *all = stream_memory.buffers;
    bool found = false;

    for (s32 first = 0; !found && first + count <= stream_memory.count; first++) {
        s32 i = 0;
        while (i < count && (!all[first + i].file || &all[first + i] == own))
            i++;
        if (i < count)
            continue;
        found = true;
        own->file = NULL;
        f->buffers = NULL;
        for (i = 0; i < count; i++)
            take_buffer(f, &all[first + i]);
        f->row_moved = &all[first] != own;
    }
    interrupts_back(state);
    return found;
}

void file_give_back(struct stream_file *f)
{
    int state = interrupts_off();       /* a new stream may take each as soon as it is free */

    for (struct stream_buffer *b = f->buffers; b; b = b->next)
        b->file = NULL;
    f->buffers = NULL;
    f->state = FILE_NONE;
    interrupts_back(state);
}

bool file_is_quiet(const struct stream_file *f)
{
    if (f->reads_header)
        return false;
    for (const struct stream_buffer *b = f->buffers; b; b = b->next)
        for (int i = 0; i < HALVES; i++)
            if (b->halves[i].state == HALF_READING || b->halves[i].state == HALF_SENDING)
                return false;
    return true;
}

static struct stream_buffer *next_in_row(const struct stream_buffer *b);
static void free_row(struct stream_half *h);

void file_cancel_transfers(struct stream_file *f)
{
    for (struct stream_buffer *b = f->buffers; b; b = next_in_row(b) ? NULL : b->next)
        for (int i = 0; i < HALVES; i++)
            if (b->halves[i].state == HALF_SENDING && transfer_cancel(&b->halves[i].send))
                free_row(&b->halves[i]);
}

void file_cancel_reads(struct stream_file *f)
{
    for (struct stream_buffer *b = f->buffers; b; b = next_in_row(b) ? NULL : b->next)
        for (int i = 0; i < HALVES; i++)
            if (b->halves[i].state == HALF_READING && disc_cancel(&b->halves[i].read)) {
                free_row(&b->halves[i]);
                f->reads_header = false;        /* there is no other read before that has ended */
            }
}

/* Reading */

static void piece_read(struct disc_request *r, s32 error);
static void start_read(struct disc_request *r, s32 error);

/* `first` is for a read from where the disc has just been, or has to go back to at once. */
static void queue_read(struct stream_half *h, u32 offset, u32 bytes, u8 *to,
                       void (*done)(struct disc_request *, s32), bool first)
{
    const struct stream_buffer *b = h->buffer;

    h->read.medium = b->file->medium;
    h->read.place = b->place + (h->read.medium == MEDIUM_DISC ? offset / SECTOR_BYTES : offset);
    h->read.bytes = bytes;
    h->read.to = to;
    h->read.ignore_errors = b->file->ignore_errors;
    h->read.context = h;
    h->read.done = done;
    if (first)
        disc_queue_first(&h->read);
    else
        disc_queue(&h->read);
}

static bool has_more(const struct stream_buffer *b) { return b->file->joined || b->next_offset < b->total; }

/* Reads the next piece of a channel. When a file that is joined ends in it, the rest of the half is for the
 * start of the file, without its header and first block, if that is worth a read; else the next piece begins
 * with it. */
static void read_piece(struct stream_half *h)
{
    struct stream_buffer *b = h->buffer;
    u32 left = b->total - b->next_offset, offset = b->next_offset;
    u32 size = min_u32(left, half_bytes());

    h->cut = b->cut_next ? b->head + BLOCK : 0;
    h->length = size - h->cut;
    h->last = left <= half_bytes();
    h->ends_round = false;
    h->joined_sectors = 0;
    b->cut_next = false;
    b->next_offset += size;
    if (h->last && b->file->joined) {
        u32 room = half_bytes() - size + BLOCK, sectors = room / SECTOR_BYTES;
        h->last = false;
        h->ends_round = true;
        h->length -= BLOCK;
        if (room > SECTOR_BYTES && sectors * SECTOR_BYTES >= b->head + BLOCK) {
            h->joined_sectors = sectors;
            b->next_offset = sectors * SECTOR_BYTES;
        } else {
            b->next_offset = 0;
            b->cut_next = true;
            if (!h->length) {
                /* There was only the last block, which does not sound. */
                read_piece(h);
                return;
            }
        }
    }
    /* The original takes whole halves from the IOP's memory, with what lies behind the file, unless the start of
     * the file comes there. */
    if (b->file->medium == MEDIUM_IOP && (!h->joined_sectors || size > half_bytes() - SECTOR_BYTES))
        size = half_bytes();
    queue_read(h, offset, size, h->data, piece_read,
               b->file->reads_header && offset == 0 && b == b->file->buffers);
}

/* The next piece of all channels of a file that has them side by side */
static void read_row(struct stream_half *first)
{
    struct stream_buffer *lead = first->buffer;
    struct stream_file *f = lead->file;
    u32 left = lead->total - lead->next_offset, row = f->channel_count * half_bytes();
    int half = half_index(first);

    for (struct stream_buffer *b = lead; b; b = b->next) {
        struct stream_half *h = &b->halves[half];
        h->state = HALF_READING;
        h->length = min_u32(left, half_bytes());
        h->last = left <= half_bytes();
        h->ends_round = false;
        h->cut = h->joined_sectors = 0;
    }
    queue_read(first, lead->next_offset * f->channel_count, row, first->data, piece_read,
               f->reads_header && lead->next_offset == 0);
    lead->next_offset += half_bytes();
}

/* Reads the piece that is due for a half once the last one has gone from it. */
static void read_if_free(struct stream_buffer *b, int half)
{
    struct stream_half *h = &b->halves[half];
    int state = interrupts_off();
    bool now = h->read_due && h->state == HALF_FREE && !stream_is_ending(b->file->stream);

    if (now) {
        h->read_due = false;
        now = has_more(b);
        if (now)
            h->state = HALF_READING;
    }
    interrupts_back(state);
    if (!now)
        return;
    if (b->file->interleaved)
        read_row(h);
    else
        read_piece(h);
}

static void ask_for_piece(struct stream_buffer *b, int half)
{
    b->halves[half].read_due = true;
    read_if_free(b, half);
}

/* Asks for the pieces of both halves of all channels; those that follow are asked for when a half has been
 * sent. Of a pair, the disc is at the left file now and goes there again after both pieces of the right
 * one. */
static void ask_for_start(struct stream_file *f)
{
    struct stream_buffer *left = f->buffers, *right = f->interleaved ? NULL : left->next;

    ask_for_piece(left, 0);
    if (right) {
        ask_for_piece(right, 0);
        ask_for_piece(right, 1);
    }
    ask_for_piece(left, 1);
}

/* Sending */

static void set_flags(const struct stream_half *h, s32 block_at, u8 flags)
{
    u8 *byte = byte_of_piece(h, block_at + 1);
    if (byte)
        *byte = flags;
}

/* The flags that keep the voice in the buffer: from the end of a half it goes on to the loop address, which
 * the driver sets to the other half. The last block of a file never sounds. The places are counted from the
 * end as it is: with a size that is no multiple of a block they are bytes of sound, and nothing marks the
 * end. The original plays on behind it then, and so has this one. */
static void flag_piece(const struct stream_half *h)
{
    const struct stream_buffer *b = h->buffer;
    const s32 end = h->length;

    if (h->last && b->file->loop && !b->file->interleaved) {
        /* All of it is in this half, where the voice goes round by itself. */
        set_flags(h, b->head, FLAG_START | FLAG_REPEAT);
        set_flags(h, b->head + BLOCK, FLAG_REPEAT);
        set_flags(h, end - 2 * BLOCK, FLAG_END | FLAG_REPEAT);
    } else if (end == 2 * BLOCK) {
        set_flags(h, 0, FLAG_END);
    } else if (end == BLOCK) {
        memcpy(h->data + BLOCK, h->data, BLOCK);
        set_flags(h, BLOCK, FLAG_START | FLAG_REPEAT | FLAG_END);
        memset(h->data, 0, BLOCK);
        set_flags(h, 0, FLAG_END);
    } else if (!h->last) {
        set_flags(h, 0, FLAG_START | FLAG_REPEAT);
        set_flags(h, BLOCK, FLAG_REPEAT);
        set_flags(h, end - BLOCK, FLAG_END | FLAG_REPEAT);
    } else {
        set_flags(h, 0, FLAG_START);
        set_flags(h, end - 2 * BLOCK, FLAG_END);
        set_flags(h, end - BLOCK, FLAG_START | FLAG_REPEAT | FLAG_END);
    }
}

/* The channel after this one whose piece goes the same way, in one read and one transfer: a file that has
 * them side by side is treated so, all others channel by channel. */
static struct stream_buffer *next_in_row(const struct stream_buffer *b)
{
    return b->file->interleaved ? b->next : NULL;
}

static void piece_sent(struct transfer *t)
{
    struct stream_half *first = t->context;
    struct stream_buffer *lead = first->buffer;
    int half = half_index(first);

    disc_notice_break();
    if (stream_is_ending(lead->file->stream)) {
        free_row(first);
        stream_work_ended(lead->file);
        return;
    }
    for (struct stream_buffer *b = lead; b; b = next_in_row(b)) {
        struct stream_half *h = &b->halves[half];
        bool first_load = !h->in_chip;

        h->in_chip = true;
        /* The original notes the end of a VPK for its first channel alone, which then tells when it is over. */
        if (h->last && b == lead)
            b->last_in_chip = true;
        if (!first_load)
            stream_set_loop_address(b, h->chip);
    }
    for (struct stream_buffer *b = lead; b; b = next_in_row(b))
        b->halves[half].state = HALF_FREE;
    read_if_free(lead, half);
    stream_piece_arrived(lead->file);
}

static void send_piece(struct stream_half *h)
{
    int half = half_index(h);

    h->send.size = 0;
    for (struct stream_buffer *b = h->buffer; b; b = next_in_row(b)) {
        b->halves[half].state = HALF_SENDING;
        h->send.size += half_bytes();
    }
    h->read_due = true;                 /* for the piece after it */
    h->send.from = h->data;
    h->send.spu_address = h->chip;
    h->send.context = h;
    h->send.done = piece_sent;
    transfer_queue(&h->send);
}

bool file_refill(struct stream_buffer *b, int half)
{
    struct stream_half *h = &b->halves[half];

    if (b->file->interleaved && b != b->file->buffers)
        return true;                    /* the first channel does it for all */
    if (h->state == HALF_FULL) {
        send_piece(h);
        return true;
    }
    /* Nothing is to come when the end of the file is in the chip already. */
    return h->state == HALF_FREE && b->last_in_chip;
}

/* What has been read */

static void free_row(struct stream_half *h)
{
    for (struct stream_buffer *b = h->buffer; b; b = next_in_row(b))
        b->halves[half_index(h)].state = HALF_FREE;
}

static void fail(struct stream_file *f)
{
    struct stream *s = f->stream;

    f->failed = true;
    file_cancel_reads(&s->files[0]);
    file_cancel_reads(&s->files[1]);
    stream_work_ended(f);
}

static void piece_is_there(struct stream_half *h)
{
    struct stream_file *f = h->buffer->file;

    if (stream_is_ending(f->stream)) {
        free_row(h);
        stream_work_ended(f);
        return;
    }
    for (struct stream_buffer *b = h->buffer; b; b = next_in_row(b)) {
        flag_piece(&b->halves[half_index(h)]);
        b->halves[half_index(h)].state = HALF_FULL;
    }
    /* The first piece for a half need not wait for the voice. */
    if (!h->in_chip)
        send_piece(h);
    else
        stream_piece_arrived(f);
}

/* The end of a file of less than a block lies in front of its piece, and the start that follows it goes there,
 * too. It is read to the piece itself, and what the read would not have reached is kept. */
static void read_joined(struct stream_half *h)
{
    s32 bytes = h->joined_sectors * SECTOR_BYTES;

    if (h->length < 0)
        memcpy(h->behind, h->data + bytes + h->length, -h->length);
    queue_read(h, 0, bytes, h->data + max_s32(h->length, 0), start_read, true);
}

/* Brings what has been read to where the original has it, less that much at its beginning. */
static void move_in_front(struct stream_half *h, s32 cut)
{
    s32 front = -h->length, rest = half_bytes() - front;

    memmove(h->data, h->data + front, rest);
    memcpy(h->data + rest, h->behind, front);
    for (s32 i = -front; i < 0; i++) {
        u8 *byte = byte_of_piece(h, i);
        if (byte)
            *byte = h->data[i + cut];
    }
    memmove(h->data, h->data + cut, half_bytes() - cut);
}

/* The start of the file has been read behind its end: leaves out what is not to be played again. */
static void start_read(struct disc_request *r, s32 error)
{
    struct stream_half *h = r->context;
    s32 cut = h->buffer->head + BLOCK;
    u8 *end = h->data + h->length;

    if (error) {
        free_row(h);
        fail(h->buffer->file);
        return;
    }
    if (h->length < 0)
        move_in_front(h, cut);
    else
        memmove(end, end + cut, h->data + half_bytes() - (end + cut));
    h->length += h->joined_sectors * SECTOR_BYTES - cut;
    piece_is_there(h);
}

static void piece_read(struct disc_request *r, s32 error)
{
    struct stream_half *h = r->context;

    if (error) {
        free_row(h);
        fail(h->buffer->file);
        return;
    }
    if (h->cut)
        memmove(h->data, h->data + h->cut, h->length);
    if (h->ends_round) {
        /* The last block, which does not sound, and the one before it lose their marks. */
        set_flags(h, h->length, 0);
        if (h->length > 0)
            set_flags(h, h->length - BLOCK, 0);
    }
    if (h->joined_sectors && !stream_is_ending(h->buffer->file->stream)) {
        read_joined(h);
        return;
    }
    piece_is_there(h);
}

/* Headers */

static bool start_vag(struct stream_file *f, const struct vag_head *head)
{
    bool big_endian = head->tag == TAG_VAG;

    f->size = big_endian ? swap_bytes(head->size) : head->size;
    f->rate = big_endian ? swap_bytes(head->rate) : head->rate;
    f->interleaved = false;
    for (struct stream_buffer *b = f->buffers; b; b = b->next) {
        b->total = b->head + f->size;
        b->volume = FULL_VOLUME;
        b->part = 0;
        b->pan = f->channel_count == 1 ? 0 : b == f->buffers ? LEFT_PAN : RIGHT_PAN;
    }
    f->joined = f->loop && f->buffers->total > half_bytes();
    return true;
}

static bool start_vpk(struct stream_file *f, const struct vpk_head *head)
{
    /* The header may lie in a buffer that is used for something else from here on. */
    u32 place = f->buffers->place, count = head->channel_count, size = head->size, rate = head->rate;
    struct vpk_channel channels[VOICES];
    u32 i = 0;

    if (f == present_file(f->stream))
        stream_give_up_twin(f->stream);
    if (head->buffer_size != HALVES * half_bytes()) {
        report_error_with(ERR_STREAM_BUFFER_SIZE, HALVES * half_bytes(), head->buffer_size, 0, 0);
        return false;
    }
    if (count == 0 || count > VOICES || !take_row(f, count)) {
        report_error(ERR_NO_NEIGHBORS);
        return false;
    }
    memcpy(channels, head->channels, count * sizeof channels[0]);
    f->size = size;
    f->rate = rate;
    f->interleaved = true;
    f->joined = false;
    f->channel_count = count;
    for (struct stream_buffer *b = f->buffers; b; b = b->next, i++) {
        b->place = place + (f->medium == MEDIUM_DISC ? 1 : SECTOR_BYTES);
        b->head = FILE_HEAD;
        b->total = size;
        b->volume = channels[i].volume;
        b->part = channels[i].part % STREAM_PARTS;
        b->pan = channels[i].pan;
    }
    return true;
}

static void header_read(struct disc_request *r, s32 error)
{
    struct stream_half *h = r->context;
    struct stream_buffer *b = h->buffer;
    struct stream_file *f = b->file;
    const void *head = h->data + b->head - FILE_HEAD;
    /* Sound can only begin at a block of the chip's memory. */
    u32 tag = b->head % BLOCK == 0 ? *(const u32 *)head : 0;
    bool good = false;

    h->state = HALF_FREE;
    if (stream_is_ending(f->stream)) {
        f->reads_header = false;
        stream_work_ended(f);
        return;
    }
    if (error)
        good = false;
    else if (tag == TAG_VAG || tag == TAG_VAG_LITTLE)
        good = start_vag(f, head);
    else if (tag == TAG_VPK)
        good = start_vpk(f, head) && (f != present_file(f->stream) || stream_take_voices(f));
    else
        report_error_with(ERR_NOT_A_STREAM, b->place, b->head - FILE_HEAD, 0, 0);
    if (good)
        ask_for_start(f);
    else
        fail(f);
    f->reads_header = false;
}

void file_load(struct stream_file *f)
{
    struct stream_half *h = &f->buffers->halves[0];

    f->failed = false;
    f->reads_header = true;
    f->interleaved = f->joined = f->row_moved = false;
    f->size = f->rate = 0;
    f->state = FILE_LOADING;
    h->state = HALF_READING;
    queue_read(h, 0, h->buffer->head - FILE_HEAD > TWO_SECTORS_FROM ? 2 * SECTOR_BYTES : SECTOR_BYTES,
               h->data, header_read, false);
}

void file_reload(struct stream_file *f)
{
    for (struct stream_buffer *b = f->buffers; b; b = b->next) {
        b->last_in_chip = b->cut_next = b->watched = false;
        b->next_offset = 0;
        b->played = 0;
        for (int i = 0; i < HALVES; i++) {
            b->halves[i].in_chip = false;
            b->halves[i].state = HALF_FREE;     /* a loop can have a piece there that was not needed */
        }
    }
    f->row_moved = false;
    f->state = FILE_LOADING;
    ask_for_start(f);
}

/* As much as a voice needs is in the chip: everything, or both halves and the piece after them in the IOP. */
bool file_is_loaded(const struct stream_file *f)
{
    const struct stream_buffer *b = f->buffers;

    if (f->reads_header || f->failed)
        return false;
    for (const struct stream_buffer *each = b; each; each = each->next)
        if (!each->halves[0].in_chip)
            return false;
    /* For the rest the left one of a pair decides, whose second piece is read after both of the right one. */
    if (b->total <= half_bytes())
        return true;
    if (b->total <= HALVES * half_bytes() || f->row_moved)
        return b->halves[1].in_chip;
    /* A longer file has a piece in reserve, and the second may still be on its way to the chip. */
    return b->halves[0].state == HALF_FULL
           && (b->halves[1].in_chip || b->halves[1].state == HALF_SENDING);
}
