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
enum { NO_END = 0xFFFFFFFF };
enum { TWO_SECTORS_FROM = 2000 }; /* an offset beyond which the header may cross a sector's end */

enum { TAG_VAG = TAG('V', 'A', 'G', 'p'), TAG_VAG_LITTLE = TAG('p', 'G', 'A', 'V') };
enum { TAG_VPK = TAG(' ', 'K', 'P', 'V') };

/* Flags of a block of the chip's sound format, in its second byte */
enum { FLAG_END = 1, FLAG_REPEAT = 2, FLAG_START = 4 };
struct block_flag {
    s32 block;                  /* bytes from the piece's beginning */
    u8 flags;
};
enum { MOST_FLAGS = 3 };        /* the driver sets in a piece */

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
static bool is_in_place(const struct stream_half *h) { return h->piece != h->data; }
static int half_index(const struct stream_half *h) { return h != &h->buffer->halves[0]; }

/* A byte of a piece. In front of it is the piece of another buffer, which the original changes, too. NULL for
 * what is not the streams' memory. */
static u8 *byte_of_piece(const struct stream_half *h, s32 at)
{
    u8 *byte = h->piece + at;
    return is_in_place(h) || byte >= stream_memory.data ? byte : NULL;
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
    b->stream = f->stream;
    b->last_in_chip = b->cut_next = b->watched = false;
    b->next_offset = 0;
    b->played = 0;
    for (int i = 0; i < HALVES; i++) {
        struct stream_half *h = &b->halves[i];
        h->state = HALF_FREE;
        h->in_chip = false;
        h->read_due = false;
    }
}

static bool is_busy(const struct stream_buffer *b)
{
    for (int i = 0; i < HALVES; i++)
        if (b->halves[i].state == HALF_READING || b->halves[i].state == HALF_SENDING)
            return true;
    return false;
}

/* One that has been given back may still be written to. */
static bool is_free(const struct stream_buffer *b) { return !b->file && !is_busy(b); }

bool buffers_take(struct stream_file *f, s32 count)
{
    int state = interrupts_off();
    s32 found = 0;

    for (s32 i = 0; i < stream_memory.count; i++)
        found += is_free(&stream_memory.buffers[i]) && may_use(f, i);
    if (found >= count)
        for (s32 i = 0; count > 0; i++)
            if (is_free(&stream_memory.buffers[i]) && may_use(f, i)) {
                take_buffer(f, &stream_memory.buffers[i]);
                stream_memory.buffers[i].idle_ticks = 0;    /* that of a VPK's first one goes on where it was */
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
        while (i < count && may_use(f, first + i) && (is_free(&all[first + i]) || &all[first + i] == own))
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

    for (struct stream_buffer *b = f->buffers; b; b = b->next) {
        for (int i = 0; i < HALVES; i++) {
            if (b->halves[i].state != HALF_SENDING)
                transfer_forget(&b->halves[i].send);
            if (b->halves[i].read.is_empty)
                disc_cancel(&b->halves[i].read);
        }
        b->file = NULL;
    }
    f->buffers = NULL;
    f->state = FILE_NONE;
    interrupts_back(state);
}

bool file_is_quiet(const struct stream_file *f)
{
    if (f->reads_header)
        return false;
    for (const struct stream_buffer *b = f->buffers; b; b = b->next)
        if (is_busy(b))
            return false;
    return true;
}

static struct stream_buffer *next_in_row(const struct stream_buffer *b);
static void free_row(struct stream_half *h);
static void give_row_back(struct stream_half *h);

void file_cancel_transfers(struct stream_file *f)
{
    for (struct stream_buffer *b = f->buffers; b; b = next_in_row(b) ? NULL : b->next)
        for (int i = 0; i < HALVES; i++)
            if (b->halves[i].state == HALF_SENDING && transfer_cancel(&b->halves[i].send))
                give_row_back(&b->halves[i]);
}

void file_cancel_reads(struct stream_file *f)
{
    for (struct stream_buffer *b = f->buffers; b; b = next_in_row(b) ? NULL : b->next)
        for (int i = 0; i < HALVES; i++)
            if (b->halves[i].state == HALF_READING && disc_cancel(&b->halves[i].read)) {
                free_row(&b->halves[i]);
                f->reads_header = false;        /* there is no other read before that has ended */
            } else if (b->halves[i].read.is_empty) {
                disc_cancel(&b->halves[i].read);
            }
}

/* Reading */

static void piece_read(struct disc_request *r, s32 error);
static void start_read(struct disc_request *r, s32 error);
static void header_read(struct disc_request *r, s32 error);

/* `first` is for a read from where the disc has just been, or has to go back to at once. A feed only knows
 * what comes next, whatever the offset. */
static void queue_read(struct stream_half *h, u32 offset, u32 bytes, u8 *to,
                       void (*done)(struct disc_request *, s32), bool first)
{
    struct stream_buffer *b = h->buffer;

    h->read.medium = b->file->medium;
    h->read.place = b->place + (h->read.medium == MEDIUM_DISC ? offset / SECTOR_BYTES : offset);
    h->read.feed = &b->feed;
    h->read.bytes = bytes;
    h->read.look = done == header_read;
    h->read.to = to;
    h->read.ignore_errors = b->file->ignore_errors;
    h->row = b->file->interleaved ? b->file->channel_count : 1;
    h->read.context = h;
    h->read.done = done;
    if (first)
        disc_go_on(&h->read, b->file->interleaved);     /* as the original does with a VPK */
    else
        disc_queue(&h->read);
}

/* Up to the end of the sound. Of a file without an end it is always more than a piece. */
static u32 bytes_left(const struct stream_buffer *b)
{
    return b->file->endless ? NO_END : b->total - b->next_offset;
}

static bool has_more(const struct stream_buffer *b)
{
    return b->file->joined || b->file->endless || b->next_offset < b->total;
}

/* A file in the IOP's memory is sent to the chip from where it is, with the driver's flags in it for as long
 * as that takes. The copy is for what more than flags is changed of: the ends of a loop, and a last block
 * that has to be moved. */
static bool stays_in_place(const struct stream_half *h)
{
    const struct stream_file *f = h->buffer->file;

    return f->medium == MEDIUM_IOP && (f->interleaved || !f->loop) && !(h->last && h->length == BLOCK);
}

/* Reads the next piece of a channel. When a file that is joined ends in it, the rest of the half is for the
 * start of the file, without its header and first block, if that is worth a read; else the next piece begins
 * with it. */
static void read_piece(struct stream_half *h)
{
    struct stream_buffer *b = h->buffer;
    const struct stream_file *f = b->file;
    u32 left = bytes_left(b), offset = b->next_offset;
    u32 size = min_u32(left, half_bytes());
    bool in_place;

    h->cut = b->cut_next ? b->head + BLOCK : 0;
    h->length = size - h->cut;
    h->last = left <= half_bytes();
    h->ends_round = false;
    h->joined_sectors = 0;
    b->cut_next = false;
    b->next_offset += size;
    if (h->last && f->joined) {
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
        }
    }
    /* What the original takes from there is a whole half, with what lies behind the file, unless the start of
     * the file comes there. */
    if (f->medium == MEDIUM_IOP && (!h->joined_sectors || size > half_bytes() - SECTOR_BYTES))
        size = half_bytes();
    in_place = stays_in_place(h);
    h->piece = in_place ? (u8 *)b->place + offset : h->data;
    queue_read(h, offset, size, in_place ? NULL : h->data, piece_read,
               f->reads_header && offset == 0 && b == f->buffers);
}

/* The next piece of all channels of a file that has them side by side */
static void read_row(struct stream_half *first)
{
    struct stream_buffer *lead = first->buffer;
    struct stream_file *f = lead->file;
    u32 left = bytes_left(lead), row = f->channel_count * half_bytes();
    u32 offset = lead->next_offset * f->channel_count;
    int half = half_index(first);
    bool in_place = false;
    u8 *piece = NULL;

    for (struct stream_buffer *b = lead; b; b = b->next) {
        struct stream_half *h = &b->halves[half];
        h->state = HALF_READING;
        h->length = min_u32(left, half_bytes());
        h->last = left <= half_bytes();
        h->ends_round = false;
        h->cut = h->joined_sectors = 0;
        if (b == lead) {
            in_place = stays_in_place(h);
            piece = in_place ? (u8 *)b->place + offset : h->data;
        }
        h->piece = piece;
        piece += half_bytes();
    }
    queue_read(first, offset, row, in_place ? NULL : first->data, piece_read,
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

static void fail(struct stream *s);

/* Whether the last round of a VPK has left a request behind that has not had its turn. The first piece then takes
 * its place, but with one for the second piece the original ends the stream. */
static bool is_still_asked_for(const struct stream_buffer *b, int half) { return b->halves[half].read.is_empty; }

static void report_read_queued(const struct stream_buffer *b)
{
    report_error_with(ERR_HALF_QUEUED_TWICE, voice_number(voice_of_buffer(b)), 0, 0, 0);
}

/* Asks for the pieces of both halves of all channels; those that follow are asked for when a half has been
 * sent. Of a pair, the disc is at the left file now and goes there again after both pieces of the right
 * one. */
static void ask_for_start(struct stream_file *f)
{
    struct stream_buffer *left = f->buffers, *right = f->interleaved ? NULL : left->next;

    if (is_still_asked_for(left, 0))
        report_read_queued(left);
    ask_for_piece(left, 0);
    if (right) {
        ask_for_piece(right, 0);
        /* Its offset can make it need a second half that the left one does not. The original goes by that. */
        if (left->total > half_bytes())
            ask_for_piece(right, 1);
    }
    if (has_more(left) && is_still_asked_for(left, 1)) {
        report_read_queued(left);
        fail(f->stream);
        return;
    }
    ask_for_piece(left, 1);
}

/* Sending */

/* The only block of a last piece may not be the first of the half, where the voice would hear it. In a VPK
 * the original sees to that for the first channel alone. */
static bool moves_block(const struct stream_half *h)
{
    const struct stream_file *f = h->buffer->file;

    return h->length == BLOCK && (!f->interleaved || h->buffer == f->buffers);
}

/* The flags that keep the voice in the buffer: from the end of a half it goes on to the loop address, which
 * the driver sets to the other half. The last block of a file never sounds. The places are counted from the
 * end as it is: with a size that is no multiple of a block they are bytes of sound, and nothing marks the end.
 * The original plays on behind it then, and so has this one. */
static int flags_of_piece(const struct stream_half *h, struct block_flag flags[MOST_FLAGS])
{
    const struct stream_buffer *b = h->buffer;
    const s32 end = h->length;

    if (h->last && b->file->loop && !b->file->interleaved) {
        /* All of it is in this half, where the voice goes round by itself. */
        flags[0] = (struct block_flag){b->head, FLAG_START | FLAG_REPEAT};
        flags[1] = (struct block_flag){b->head + BLOCK, FLAG_REPEAT};
        flags[2] = (struct block_flag){end - 2 * BLOCK, FLAG_END | FLAG_REPEAT};
        return 3;
    }
    if (end == BLOCK || end == 2 * BLOCK) {
        flags[0] = (struct block_flag){0, FLAG_END};
        flags[1] = (struct block_flag){BLOCK, FLAG_START | FLAG_REPEAT | FLAG_END};
        return moves_block(h) ? 2 : 1;
    }
    if (!h->last) {
        flags[0] = (struct block_flag){0, FLAG_START | FLAG_REPEAT};
        flags[1] = (struct block_flag){BLOCK, FLAG_REPEAT};
        flags[2] = (struct block_flag){end - BLOCK, FLAG_END | FLAG_REPEAT};
        return 3;
    }
    flags[0] = (struct block_flag){0, FLAG_START};
    flags[1] = (struct block_flag){end - 2 * BLOCK, FLAG_END};
    flags[2] = (struct block_flag){end - BLOCK, FLAG_START | FLAG_REPEAT | FLAG_END};
    return 3;
}

/* A short last piece in the memory of others has its marks in the piece before it, which is to be sent with them. */
static bool marks_piece_before(const struct stream_half *h)
{
    return is_in_place(h) && h->last && h->length < 2 * BLOCK - 1;
}

static void flag_piece(struct stream_half *h)
{
    struct block_flag flags[MOST_FLAGS];
    int count = flags_of_piece(h, flags), flagged = 0;

    if (moves_block(h)) {
        memcpy(h->piece + BLOCK, h->piece, BLOCK);
        memset(h->piece, 0, BLOCK);
    }
    for (int i = 0; i < count; i++) {
        u8 *flag = byte_of_piece(h, flags[i].block + 1);
        if (!flag)
            continue;
        h->flagged[flagged] = flag;
        h->kept_flags[flagged++] = *flag;
        *flag = flags[i].flags;
    }
    h->flag_count = flagged;
}

/* The file gets its own flags back. */
static void unflag_piece(const struct stream_half *h)
{
    if (!is_in_place(h))
        return;
    for (int i = h->flag_count - 1; i >= 0; i--)
        *h->flagged[i] = h->kept_flags[i];
}

/* The channel after this one whose piece goes the same way, in one read and one transfer: a file that has
 * them side by side is treated so, all others channel by channel. */
static struct stream_buffer *next_in_row(const struct stream_buffer *b)
{
    return b->file->interleaved ? b->next : NULL;
}

/* Whether the buffers have been given back in the meantime, with the end of their stream */
static bool is_left_over(struct stream_half *first)
{
    if (first->buffer->file)
        return false;
    for (int i = 0; i < first->row; i++) {
        struct stream_half *h = &first->buffer[i].halves[half_index(first)];
        if (h->state == HALF_SENDING)
            unflag_piece(h);
        h->state = HALF_FREE;
    }
    return true;
}

/* The voice, which is in the other half, is led to the new piece. */
static void piece_arrived(struct transfer *t)
{
    struct stream_half *first = t->context;
    struct stream_buffer *lead = first->buffer;

    if (!lead->file || stream_is_ending(lead->file->stream) || !first->in_chip)
        return;
    for (struct stream_buffer *b = lead; b; b = next_in_row(b)) {
        stream_set_loop_address(b, b->halves[half_index(first)].chip);
        if (b->file->interleaved)
            stream_set_loop_address(b, b->halves[half_index(first)].chip);  /* so does the original */
    }
}

static void piece_sent(struct transfer *t)
{
    struct stream_half *first = t->context;
    struct stream_buffer *lead = first->buffer;
    int half = half_index(first);

    if (is_left_over(first))
        return;
    if (stream_is_ending(lead->file->stream)) {
        give_row_back(first);
        return;
    }
    for (struct stream_buffer *b = lead; b; b = next_in_row(b)) {
        struct stream_half *h = &b->halves[half];
        unflag_piece(h);
        h->in_chip = true;
        if (h->last)
            b->last_in_chip = true;
    }
    for (struct stream_buffer *b = lead; b; b = next_in_row(b))
        b->halves[half].state = HALF_FREE;
    read_if_free(lead, half);
    /* The original also asks for what comes behind the end, which matters for the next round. */
    if (lead->file->interleaved && lead->file->loop && first->state == HALF_FREE && !has_more(lead))
        disc_queue_empty(&first->read);
    stream_piece_arrived(lead->file);
}

static void send_piece(struct stream_half *h)
{
    int half = half_index(h);

    h->send.size = 0;
    for (struct stream_buffer *b = h->buffer; b; b = next_in_row(b)) {
        if (is_in_place(&b->halves[half]) && !marks_piece_before(&b->halves[half]))
            flag_piece(&b->halves[half]);
        b->halves[half].state = HALF_SENDING;
        h->send.size += half_bytes();
    }
    h->read_due = true;                 /* for the piece after it */
    h->send.from = h->piece;
    h->send.spu_address = h->chip;
    h->send.context = h;
    h->send.arrived = piece_arrived;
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
    if (h->state == HALF_SENDING) {     /* it waits for a channel yet */
        transfer_queue(&h->send);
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

/* The same for one that was to be sent */
static void give_row_back(struct stream_half *h)
{
    for (struct stream_buffer *b = h->buffer; b; b = next_in_row(b))
        unflag_piece(&b->halves[half_index(h)]);
    free_row(h);
}

static void fail(struct stream *s)
{
    s->sound.stopping = true;
    file_cancel_reads(&s->files[0]);
    file_cancel_reads(&s->files[1]);
    file_cancel_transfers(&s->files[0]);
    file_cancel_transfers(&s->files[1]);
}

/* A read that has outlived its stream. In the original it ends the one that has the stream's place by now. */
static bool is_read_left_over(struct stream_half *h)
{
    struct stream *s = h->buffer->stream;

    if (!is_left_over(h))
        return false;
    if (sound_plays(&s->sound))
        fail(s);
    return true;
}

/* What feeds a VPK has the header at a multiple of a half, and the sound a sector further. */
static bool pass_header(struct stream_file *f)
{
    return !f->interleaved || !is_feed(f->medium) || feed_align(&f->buffers->feed, half_bytes(), SECTOR_BYTES);
}

static void piece_is_there(struct stream_half *h)
{
    struct stream_file *f = h->buffer->file;

    if (stream_is_ending(f->stream)) {
        free_row(h);
        return;
    }
    for (struct stream_buffer *b = h->buffer; b; b = next_in_row(b)) {
        struct stream_half *each = &b->halves[half_index(h)];
        if (!is_in_place(each) || marks_piece_before(each))
            flag_piece(each);           /* the memory of others is changed only while it is sent */
        each->state = HALF_FULL;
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

    if (is_read_left_over(h))
        return;
    if (error) {
        free_row(h);
        fail(h->buffer->file->stream);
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
    struct stream_buffer *b = h->buffer;

    if (is_read_left_over(h))
        return;
    /* What feeds a loop has the file's beginning again at a multiple of a half. */
    if (!error && h->ends_round && is_feed(b->file->medium))
        error = !feed_align(&b->feed, half_bytes(), 0);
    if (error) {
        free_row(h);
        fail(b->file->stream);
        return;
    }
    if (h->cut)
        memmove(h->data, h->data + h->cut, h->length);
    if (h->ends_round) {
        /* The last block, which does not sound, and the one before it lose their marks. */
        u8 *mark = byte_of_piece(h, h->length + 1);
        if (mark)
            *mark = 0;
        mark = h->length > 0 ? byte_of_piece(h, h->length - BLOCK + 1) : NULL;
        if (mark)
            *mark = 0;
    }
    if (!stream_is_ending(b->file->stream)) {
        if (h->joined_sectors) {
            read_joined(h);
            return;
        }
        if (!h->length) {
            /* There was only the last block, which does not sound. */
            read_piece(h);
            return;
        }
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
        b->total = f->endless ? NO_END : b->head + f->size;
        b->volume = FULL_VOLUME;
        b->part = 0;
        b->pan = f->channel_count == 1 ? 0 : b == f->buffers ? LEFT_PAN : RIGHT_PAN;
    }
    f->joined = f->loop && !f->endless && f->buffers->total > half_bytes();
    return true;
}

static bool start_vpk(struct stream_file *f, const struct vpk_head *head)
{
    /* The header may lie in a buffer that is used for something else from here on. */
    const struct feed feed = f->buffers->feed;
    u32 place = f->buffers->place, count = head->channel_count, size = head->size, rate = head->rate;
    struct vpk_channel channels[VOICES];
    u32 i = 0;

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
        b->head = 0;
        b->total = f->endless ? NO_END : size;
        b->volume = channels[i].volume;
        b->part = channels[i].part % STREAM_PARTS;
        b->pan = channels[i].pan;
    }
    f->buffers->feed = feed;
    if (f == present_file(f->stream))
        f->stream->channel_count = count;
    return true;
}

/* For a game the stream is as before its start from here on, which it hears of as an error. */
static void not_a_stream(const struct stream_buffer *b)
{
    struct stream *s = b->file->stream;

    report_error_with(ERR_NOT_A_STREAM, is_feed(b->file->medium) ? (u32)b->feed.own.ring : b->place,
                      b->head - FILE_HEAD, 0, 0);
    s->settled = s->settled && !s->sound.paused;
    s->has_begun = s->sound.paused = s->own_volumes = false;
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

    if (is_read_left_over(h))
        return;
    h->state = HALF_FREE;
    if (stream_is_ending(f->stream)) {
        f->reads_header = false;
        return;
    }
    if (error)
        good = false;
    else if (tag == TAG_VAG || tag == TAG_VAG_LITTLE)
        good = start_vag(f, head);
    else if (tag == TAG_VPK && start_vpk(f, head)) {
        bool is_past = pass_header(f);
        good = stream_take_voices(f) && is_past;
    } else if (tag != TAG_VPK)
        not_a_stream(b);
    if (!good)
        fail(f->stream);
    else if (f->interleaved && !f->size && !f->endless)
        f->state = FILE_ENDED;          /* there is nothing to play */
    else
        ask_for_start(f);
    f->reads_header = false;
}

static bool open_feeds(struct stream_file *f)
{
    for (struct stream_buffer *b = f->buffers; b; b = b->next)
        if (!feed_open(&b->feed, (struct control_block *)b->place, f->stream->sound.handle,
                       f->medium != MEDIUM_FEED, f->medium == MEDIUM_FEED_IN_MAIN))
            return false;
    return true;
}

void file_load(struct stream_file *f)
{
    struct stream_half *h = &f->buffers->halves[0];

    f->reads_header = true;
    f->interleaved = f->joined = f->row_moved = false;
    f->size = f->rate = 0;
    f->state = FILE_LOADING;
    h->state = HALF_READING;
    if (is_feed(f->medium) && !open_feeds(f)) {
        h->state = HALF_FREE;
        f->reads_header = false;
        f->stream->sound.stopping = true;
        return;
    }
    queue_read(h, 0, h->buffer->head - FILE_HEAD > TWO_SECTORS_FROM ? 2 * SECTOR_BYTES : SECTOR_BYTES,
               h->data, header_read, false);
}

void file_reload(struct stream_file *f)
{
    for (struct stream_buffer *b = f->buffers; b; b = b->next) {
        b->last_in_chip = b->watched = false;
        b->next_offset = 0;
        b->played = 0;
        for (int i = 0; i < HALVES; i++)
            b->halves[i].in_chip = false;
    }
    f->row_moved = false;
    f->state = FILE_LOADING;
    if (pass_header(f))
        ask_for_start(f);
    else
        fail(f->stream);
}

/* As much as a voice needs is in the chip: everything, or both halves and the piece after them in the IOP. */
bool file_is_loaded(const struct stream_file *f)
{
    const struct stream_buffer *b = f->buffers;

    if (f->reads_header)
        return false;
    if (b->total <= half_bytes()) {
        for (; b; b = b->next)
            if (!b->halves[0].in_chip)
                return false;
        return true;
    }
    /* The left one of a longer pair decides, whose second piece is read after both of the right one. */
    if (!b->halves[0].in_chip)
        return false;
    if (b->total <= HALVES * half_bytes() || f->row_moved)
        return b->halves[1].in_chip;
    /* A longer file has a piece in reserve, and the second may still be on its way to the chip. */
    return b->halves[0].state == HALF_FULL
           && (b->halves[1].in_chip || b->halves[1].state == HALF_SENDING);
}
