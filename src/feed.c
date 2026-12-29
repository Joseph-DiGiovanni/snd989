/* SPDX-License-Identifier: MIT */
#include "feed.h"

#include "error.h"
#include "iop.h"
#include "tick.h"
#include "transfer.h"

/* A block in the main processor's memory is fetched and sent back as so many bytes. */
enum { BLOCK_BYTES = 64, WORDS_SENT_BACK = 4 };

bool fetch_from_main(const void *from, void *to, u32 bytes)
{
    struct sif_receive state;
    return sceSifGetOtherData(&state, from, to, bytes, 0) >= 0;
}

bool feed_open(struct feed *f, struct control_block *block, u32 handle, bool block_in_main, bool ring_in_main)
{
    f->block = block;
    f->handle = handle;
    f->block_in_main = block_in_main;
    f->ring_in_main = ring_in_main;
    if (block_in_main) {
        u32 words[BLOCK_BYTES / 4] __attribute__((aligned(16)));
        if (!fetch_from_main(block, words, sizeof words)) {
            report_error(ERR_CONTROL_NOT_FETCHED);
            report_error(ERR_STREAM_NOT_FETCHED);
            return false;
        }
        memcpy(&f->own, words, sizeof f->own);
        /* Functions and semaphores of the main processor are of no use here. */
        f->own.before = f->own.after = NULL;
        f->own.semaphore = -1;
    } else {
        f->own = *block;
    }
    f->own.taken = 0;
    return true;
}

static bool refused(s32 result)
{
    if (result)
        report_error_with(ERR_SOURCE_REFUSED, result, 0, 0, 0);
    return result;
}

static s32 call(const struct feed *f, feed_function function, u32 bytes)
{
    s32 result;

    if (!function)
        return 0;
    tick_hold_inside();
    result = function(f->block, f->handle, bytes);
    tick_release();
    return result;
}

/* The place so many bytes further on, which may be more than one time around */
static u8 *place_after(const struct feed *f, u32 bytes)
{
    return f->own.ring + (f->own.next - f->own.ring + bytes) % f->own.size;
}

static bool copy(const struct feed *f, u8 *to, u32 bytes)
{
    const u8 *from = f->own.next;

    while (bytes > 0) {
        u32 part = min_u32(bytes, f->own.ring + f->own.size - from);
        if (!f->ring_in_main) {
            memcpy(to, from, part);
        } else if (!fetch_from_main(from, to, part)) {
            refused(-1);
            return false;
        }
        to += part;
        bytes -= part;
        from = f->own.ring;
    }
    return true;
}

static void send_block(const struct feed *f)
{
    u32 words[BLOCK_BYTES / 4] __attribute__((aligned(16))) = {0};

    memcpy(words, &f->own, WORDS_SENT_BACK * sizeof words[0]);
    send_to_main(words, f->block, sizeof words);
}

/* Goes on and tells the program that it can write over the bytes. The block has to be right before it hears
 * of them. Those that were only passed over are not counted in it, and one in the main processor's memory
 * shows them with the next piece. */
static bool go_on(struct feed *f, u32 bytes, bool count)
{
    f->own.next = place_after(f, bytes);
    if (count)
        f->own.taken += bytes;
    if (f->block_in_main) {
        if (count)
            send_block(f);
        return true;
    }
    f->block->next = f->own.next;
    f->block->taken = f->own.taken;
    if (f->own.semaphore != -1)
        SignalSema(f->own.semaphore);
    return !refused(call(f, f->own.after, bytes));
}

bool feed_look(struct feed *f, void *to, u32 bytes)
{
    s32 result = call(f, f->own.before, bytes);

    if (refused(result)) {
        /* The original takes it for that of the copy as well, for which below 0 is a failure. */
        if (result < 0)
            refused(result);
        return false;
    }
    return copy(f, to, bytes);
}

bool feed_take(struct feed *f, void *to, u32 bytes)
{
    return feed_look(f, to, bytes) && go_on(f, bytes, true);
}

bool feed_align(struct feed *f, u32 unit, u32 more)
{
    u32 beyond = (f->own.next - f->own.ring) % unit;
    u32 bytes = (beyond ? unit - beyond : 0) + more;

    return !bytes || go_on(f, bytes, false);
}
