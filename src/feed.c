/* SPDX-License-Identifier: MIT */
#include "feed.h"

#include "error.h"
#include "iop.h"
#include "transfer.h"

/* The block is fetched and sent back as so many bytes. The rest means nothing. */
enum { BLOCK_BYTES = 64 };

bool fetch_from_main(const void *from, void *to, u32 bytes)
{
    struct sif_receive state;
    return sceSifGetOtherData(&state, from, to, bytes, 0) >= 0;
}

void feed_open(struct feed *f, struct control_block *block)
{
    u32 words[BLOCK_BYTES / 4] __attribute__((aligned(16)));

    f->block = block;
    f->is_lost = !fetch_from_main(block, words, sizeof words);
    if (f->is_lost) {
        report_error(ERR_CONTROL_NOT_FETCHED);
        return;
    }
    memcpy(&f->own, words, sizeof f->own);
    f->own.taken = 0;
}

/* The place so many bytes further on, which may be more than one time around */
static u8 *place_after(const struct feed *f, u32 bytes)
{
    return f->own.ring + (f->own.next - f->own.ring + bytes) % f->own.size;
}

bool feed_look(struct feed *f, void *to, u32 bytes)
{
    const u8 *from = f->own.next;
    u8 *place = to;

    while (bytes > 0 && !f->is_lost) {
        u32 part = min_u32(bytes, f->own.ring + f->own.size - from);
        if (!fetch_from_main(from, place, part))
            break;
        place += part;
        bytes -= part;
        from = f->own.ring;
    }
    if (bytes > 0)
        report_error(ERR_STREAM_NOT_FETCHED);
    return bytes == 0;
}

bool feed_take(struct feed *f, void *to, u32 bytes)
{
    u32 words[BLOCK_BYTES / 4] __attribute__((aligned(16))) = {0};

    if (!feed_look(f, to, bytes))
        return false;
    f->own.next = place_after(f, bytes);
    f->own.taken += bytes;
    memcpy(words, &f->own, sizeof f->own);
    send_to_main(words, f->block, sizeof words);
    return true;
}

void feed_align(struct feed *f, u32 unit, u32 more)
{
    u32 beyond = (f->own.next - f->own.ring) % unit;

    f->own.next = place_after(f, (beyond ? unit - beyond : 0) + more);
}
