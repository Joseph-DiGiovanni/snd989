/* SPDX-License-Identifier: MIT
 *
 * The disc drive. While there is streaming all reads go through here: a thread starts one at a time, and
 * another takes care of what has been read. Without streaming, data is read by the disc library directly. */
#include "disc.h"

#include "error.h"
#include "feed.h"
#include "interrupts.h"
#include "iop.h"
#include "thread.h"
#include "tick.h"
#include "transfer.h"

enum { WATCH_TICKS = 2400 };            /* the most a read may take */
enum { STREAM_TRIES = 50, DIRECT_TRIES = 100 };
enum { AFTER_SMALL_READ = 1000 };       /* microseconds */

/* Errors besides those of the disc library */
enum { READ_ERROR = -1, READ_BROKEN_OFF = 1, READ_BUSY = 0x13, READ_NO_SECTORS = 0x22 };

/* Who has the drive. During a search the disc library reads for itself, and its signals are not for us. */
/* BOOKED is before a read begins, and for a request of a stream that needs nothing more of the drive. */
enum user { NOBODY, STREAM, BOOKED, DATA, SEARCH };

static bool running;                    /* there is streaming */
static int start_thread, done_thread, idle_semaphore;
static struct cd_mode mode;
static u8 last_spin;                    /* also for reads after streaming has ended */
static u32 piece_sectors;

static struct disc_request *volatile queue;
static struct disc_request *stream_read;        /* the one under way */
static struct disc_request *follower;           /* the one to start right after it */
static bool follows_with_tick;
static volatile bool finishing;                 /* a read is over, and what follows is being done */
static volatile u8 user;                        /* of the read under way */
static volatile bool start_works, done_works;   /* the threads are not asleep */
static volatile bool read_over;
static volatile s32 over_reason;
static s32 watched_ticks;
static bool last_was_small = true;      /* the drive's last read; before the first one this counts as well */
static u32 last_done_at;                /* the tick in which the last read of any kind was over */

/* The data that is being read, or the search for a file */
static struct {
    volatile bool active;
    bool is_search;
    volatile bool break_off;
    bool to_main;
    u8 *to;
    u32 sector, left, count;            /* sectors; those of the piece */
    s32 error;                          /* of the last read, also when there is none */
    volatile int waiting_thread;
} data;
static u8 *data_buffer;

/* The drive */

static void disc_interrupt(int reason)
{
    if ((user != STREAM && user != DATA) || read_over)
        return;
    over_reason = reason;
    read_over = true;
    iWakeupThread(done_thread);
}

/* Returns 0, or the error of a drive that refuses. */
static s32 start_read(enum user who, u32 sector, u32 count, void *to)
{
    s32 error;

    user = BOOKED;
    /* The original gives the drive a pause after a single sector. */
    if (last_was_small && last_done_at == tick_count)
        DelayThread(AFTER_SMALL_READ);
    last_was_small = count == 1;
    sceCdSync(CD_SYNC_WAIT_COMMAND);
    read_over = false;
    watched_ticks = 0;
    user = who;
    sceCdCallback(disc_interrupt);
    if (sceCdRead(sector, count, to, &mode))
        return 0;
    user = NOBODY;
    error = sceCdGetError();
    return error ? error : READ_ERROR;
}

void disc_watch(void)
{
    if ((user != STREAM && user != DATA) || ++watched_ticks <= WATCH_TICKS)
        return;
    MESSAGE("989snd: the disc does not finish a read for %s, breaking it off\n",
            user == STREAM ? "a stream" : "data");
    sceCdBreak();
    watched_ticks = 0;
}

/* Reads for streams */

static void wake(int thread) { WakeupThread(thread); }

static u32 sectors_of(const struct disc_request *r) { return (r->bytes + SECTOR_BYTES - 1) / SECTOR_BYTES; }

void disc_go_on(struct disc_request *r, bool with_tick)
{
    follower = r;
    follows_with_tick = with_tick;
}

static void put_last(struct disc_request *r, bool is_empty)
{
    struct disc_request **end;
    int state = interrupts_off();

    if (!r->is_empty) {
        r->next = NULL;
        end = (struct disc_request **)&queue;
        while (*end)
            end = &(*end)->next;
        *end = r;
    }
    r->is_empty = is_empty;
    interrupts_back(state);
    wake(start_thread);
}

void disc_queue(struct disc_request *r) { put_last(r, false); }
void disc_queue_empty(struct disc_request *r) { put_last(r, true); }

bool disc_cancel(struct disc_request *r)
{
    int state = interrupts_off();
    struct disc_request **link = (struct disc_request **)&queue;
    bool found;

    while (*link && *link != r)
        link = &(*link)->next;
    found = *link;
    if (found)
        *link = r->next;
    r->is_empty = false;
    interrupts_back(state);
    return found;
}

/* Takes the first request when the drive is free. Those that do not need it wait for their turn. */
static struct disc_request *take_request(void)
{
    int state = interrupts_off();
    struct disc_request *r = user == NOBODY ? queue : NULL;

    while (r && r->is_empty) {
        r->is_empty = false;
        r = r->next;
    }
    if (user == NOBODY)
        queue = r ? r->next : NULL;
    interrupts_back(state);
    return r;
}

/* A feed has reported its errors itself. */
static bool copy_from_memory(const struct disc_request *r)
{
    switch (r->medium) {
    case MEDIUM_IOP:
        if (r->to)
            memcpy(r->to, (const void *)r->place, r->bytes);
        return true;
    case MEDIUM_MAIN:
        if (fetch_from_main((const void *)r->place, r->to, r->bytes))
            return true;
        report_error(ERR_STREAM_NOT_FETCHED);
        return false;
    default:
        return r->look ? feed_look(r->feed, r->to, r->bytes) : feed_take(r->feed, r->to, r->bytes);
    }
}

static void start_stream_read(struct disc_request *r)
{
    s32 error;

    stream_read = r;
    if (r->medium == MEDIUM_DISC) {
        error = start_read(STREAM, r->place, sectors_of(r), r->to);
        if (!error)
            return;
        report_error_with(ERR_STREAM_READ_NOT_STARTED, error, r->place, sectors_of(r), (u32)r->to);
        user = BOOKED;
    } else {
        user = BOOKED;
        error = copy_from_memory(r) ? 0 : READ_ERROR;
    }
    /* What follows is left to the other thread, too. */
    over_reason = error;
    read_over = true;
    wake(done_thread);
}

/* No tick may end the stream and give its buffers away in between. */
static void request_done(struct disc_request *r, s32 error)
{
    struct disc_request *next;
    bool with_tick;

    tick_hold_inside();
    follower = NULL;
    finishing = true;
    r->done(r, error);
    finishing = false;
    next = follower;
    with_tick = next && follows_with_tick;
    if (!next)
        user = NOBODY;
    if (!with_tick)
        tick_release();
    tick_lend(with_tick);
    if (next)
        start_stream_read(next);
    if (with_tick) {
        tick_lend(false);
        tick_release();
    }
}

static void finish_stream_read(s32 error)
{
    struct disc_request *r = stream_read;

    if (error && !(r->ignore_errors && error != READ_ERROR))
        report_error_with(ERR_STREAM_READ, error, r->place, sectors_of(r), (u32)r->to);
    else
        error = 0;
    request_done(r, error);
}

/* Data */

static void finish_data(s32 error)
{
    bool to_main = data.to_main;        /* who waits may have the next read begin at once */

    data.error = error;
    data.active = false;
    if (data.waiting_thread)
        wake(data.waiting_thread);
    if (to_main)
        status_send(0, error);
}

static void start_data_read(void)
{
    s32 error;
    void *to = data.to_main ? data_buffer : data.to;

    if (!data.left) {
        finish_data(0);
        return;
    }
    data.count = min_u32(data.left, piece_sectors);
    error = start_read(DATA, data.sector, data.count, to);
    if (error) {
        report_error_with(ERR_DATA_NOT_STARTED, error, data.sector, data.count, (u32)to);
        finish_data(error);
    }
}

static void finish_data_read(s32 error)
{
    u32 bytes = data.count * SECTOR_BYTES;

    if (error) {
        report_error_with(ERR_DATA_READ, error, data.sector, data.count, (u32)data.to);
    } else if (data.to_main && !data.break_off) {
        if (!send_to_main(data_buffer, data.to, bytes)) {
            report_error(ERR_DATA_NOT_SENT);
            error = READ_ERROR;
        }
    }
    user = NOBODY;
    data.sector += data.count;
    data.to += bytes;
    data.left -= data.count;
    if (data.break_off)
        finish_data(READ_BROKEN_OFF);
    else if (error || !data.left)
        finish_data(error);
}

/* The threads */

static bool is_idle(void) { return user == NOBODY && !queue && !start_works && !done_works && !data.active; }

static void tell_if_idle(void)
{
    if (is_idle())
        SignalSema(idle_semaphore);
}

static void wait_until_idle(void)
{
    while (!is_idle())
        WaitSema(idle_semaphore);
    SignalSema(idle_semaphore);         /* for another thread that may wait too */
}

static void start_loop(void *arg)
{
    (void)arg;
    for (;;) {
        struct disc_request *r;

        SleepThread();
        start_works = true;
        /* A read that is to be broken off does not wait until the streams have all they want. */
        if (user == NOBODY && data.active && data.break_off)
            finish_data(READ_BROKEN_OFF);
        while ((r = take_request()))
            start_stream_read(r);
        if (user == NOBODY && data.active) {
            if (data.break_off) {
                finish_data(READ_BROKEN_OFF);
            } else if (data.is_search) {
                user = SEARCH;
                wake(data.waiting_thread);
            } else {
                start_data_read();
            }
        }
        start_works = false;
        tell_if_idle();
    }
}

static void done_loop(void *arg)
{
    (void)arg;
    for (;;) {
        s32 error;

        while (!read_over)
            SleepThread();
        done_works = true;
        last_done_at = tick_count;
        read_over = false;
        if (user == BOOKED) {
            request_done(stream_read, over_reason);
        } else {
            error = over_reason == CD_READ_DONE ? sceCdGetError() : READ_ERROR;
            if (user == STREAM)
                finish_stream_read(error);
            else if (user == DATA)
                finish_data_read(error);
        }
        done_works = false;
        tell_if_idle();
        wake(start_thread);
    }
}

bool disc_start(int priority, u32 sectors, u8 spin, void *buffer)
{
    last_spin = spin;
    mode = (struct cd_mode){.tries = STREAM_TRIES, .spin = spin};
    piece_sectors = sectors;
    data_buffer = buffer;
    queue = NULL;
    user = NOBODY;
    read_over = start_works = done_works = false;
    data.active = data.break_off = false;
    idle_semaphore = sema_make(0);
    start_thread = thread_start(start_loop, priority, STACK_SIZE);
    if (start_thread <= 0) {
        DeleteSema(idle_semaphore);
        report_error(ERR_NO_DISC_THREAD);
        return false;
    }
    done_thread = thread_start(done_loop, priority + 1, STACK_SIZE);
    if (done_thread <= 0) {
        thread_end(start_thread);
        DeleteSema(idle_semaphore);
        report_error(ERR_NO_DISC_DONE_THREAD);
        return false;
    }
    running = true;
    return true;
}

/* Whether another thread waits already */
static bool wait_for_data(void)
{
    if (data.waiting_thread) {
        report_error(ERR_DATA_SECOND_WAIT);
        return true;
    }
    data.waiting_thread = GetThreadId();
    while (data.active)
        SleepThread();
    data.waiting_thread = 0;
    return false;
}

void disc_end_data(void)
{
    enum { AGAIN = 33333 };             /* microseconds */

    running = false;
    while (data.active && wait_for_data())
        DelayThread(AGAIN);
}

void disc_end(void)
{
    wait_until_idle();
    sceCdCallback(NULL);
    sceCdStop();
    sceCdSync(CD_SYNC_WAIT);
    thread_end(start_thread);
    thread_end(done_thread);
    DeleteSema(idle_semaphore);
}

void disc_break_off(void) { sceCdBreak(); }

/* Commands */

static bool accept_data(u32 sector, u32 count, void *to, bool to_main)
{
    int state = interrupts_off();
    bool busy = data.active;

    data.active = true;
    interrupts_back(state);
    if (busy) {
        data.error = READ_BUSY;
        return false;
    }
    data.break_off = data.is_search = false;
    data.to_main = to_main;
    data.sector = sector;
    data.left = count;
    data.to = to;
    wake(start_thread);
    return true;
}

s32 snd_read_to_iop(u32 sector, u32 count, void *to)
{
    if (!running) {
        if (!count) {
            printf("989snd: a read of no sectors\n");
            return 0;
        }
        struct cd_mode direct = {.tries = DIRECT_TRIES, .spin = last_spin};
        return sceCdRead(sector, count, to, &direct);
    }
    return accept_data(sector, count, to, false);
}

static s32 refuse(enum snd_error cause, s32 error)
{
    data.error = error;
    report_error(cause);
    status_send(error == READ_BUSY, error);
    return 0;
}

/* Whether what needs the buffer for data can not begin now */
static bool refuse_data(void)
{
    if (!running)
        refuse(ERR_DATA_NOT_STREAMING, READ_ERROR);
    else if (!data_buffer)
        refuse(ERR_DATA_NO_BUFFER, READ_ERROR);
    else if (data.active)
        refuse(ERR_DATA_BUSY, READ_BUSY);
    else
        return false;
    return true;
}

s32 snd_read_to_main(u32 sector, u32 count, void *to)
{
    if (refuse_data())
        return 0;
    if (!count)
        return refuse(ERR_DATA_NO_SECTORS, READ_NO_SECTORS);
    return accept_data(sector, count, to, true);
}

/* What the disc library tells of a file; it begins with the first sector and the size in bytes. */
enum { FOUND_BYTES = 0x24 };

/* The search is done here, for the sake of the stacks of the disc's threads, once they have come to it. */
static s32 find_file(const char *path, void *to)
{
    s32 found;

    data.is_search = true;
    data.break_off = data.to_main = false;
    data.waiting_thread = GetThreadId();
    data.active = true;
    wake(start_thread);
    while (data.active && user != SEARCH)
        SleepThread();
    data.waiting_thread = 0;
    if (!data.active)
        return 0;
    found = sceCdSearchFile(to, path);
    user = NOBODY;
    data.active = false;
    tell_if_idle();
    wake(start_thread);
    return found != 0;
}

s32 snd_find_file(void *to, const char *path) { return !refuse_data() && find_file(path, to); }

s32 snd_find_file_for_main(void *to, const char *path)
{
    return !refuse_data() && find_file(path, data_buffer) && send_to_main(data_buffer, to, FOUND_BYTES);
}

s32 snd_read_sync(s32 how)
{
    if (!running)
        return sceCdSync(how);
    if (!data.active)
        return 0;
    if (how == CD_SYNC_POLL || how == CD_SYNC_POLL_COMMAND)
        return 1;
    return wait_for_data();
}

s32 snd_read_error(void) { return running ? data.error : sceCdGetError(); }

s32 snd_break_read(void)
{
    if (!running)
        return sceCdBreak();
    if (data.active) {
        data.break_off = true;
        wake(start_thread);
    }
    return 1;
}

s32 snd_is_disc_idle(s32 wait)
{
    if (!running) {
        report_error(ERR_IDLE_NOT_STREAMING);
        return 1;
    }
    /* Asked only, the original tells of the drive, not of streams' reads that wait or of what follows one. */
    if (!wait)
        return !data.active && (user == NOBODY || finishing);
    wait_until_idle();
    sceCdCallback(NULL);
    return 1;
}
