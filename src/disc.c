/* SPDX-License-Identifier: MIT
 *
 * The disc drive. Streams read through here: a thread starts one read at a time, and another takes care of
 * what has been read. Other data is read by the disc library directly. */
#include "disc.h"

#include "error.h"
#include "interrupts.h"
#include "iop.h"
#include "thread.h"
#include "tick.h"

enum { STREAM_TRIES = 50, DIRECT_TRIES = 100 };

/* Errors besides those of the disc library */
enum { READ_ERROR = -1 };

enum user { NOBODY, STREAM };

static bool running;                    /* there is streaming */
static int start_thread, done_thread, idle_semaphore;
static struct cd_mode mode;
static u8 last_spin = 1;                /* also for reads after streaming has ended */

static struct disc_request *volatile queue;
static struct disc_request *stream_read;        /* the one under way */
static volatile u8 user;                        /* of the read under way */
static volatile bool start_works, done_works;   /* the threads are not asleep */
static volatile bool read_over;
static volatile s32 over_reason;

/* The drive */

static void disc_interrupt(int reason)
{
    if (user == NOBODY || read_over)
        return;
    over_reason = reason;
    read_over = true;
    iWakeupThread(done_thread);
}

/* Returns 0, or the error of a drive that refuses. */
static s32 start_read(enum user who, u32 sector, u32 count, void *to)
{
    s32 error;

    read_over = false;
    user = who;
    sceCdCallback(disc_interrupt);
    if (sceCdRead(sector, count, to, &mode))
        return 0;
    user = NOBODY;
    error = sceCdGetError();
    return error ? error : READ_ERROR;
}

/* Reads for streams */

static void wake(int thread) { WakeupThread(thread); }

static u32 sectors_of(const struct disc_request *r) { return (r->bytes + SECTOR_BYTES - 1) / SECTOR_BYTES; }

void disc_queue_first(struct disc_request *r)
{
    int state = interrupts_off();

    r->next = queue;
    queue = r;
    interrupts_back(state);
    wake(start_thread);
}

void disc_queue(struct disc_request *r)
{
    struct disc_request **end;
    int state = interrupts_off();

    r->next = NULL;
    end = (struct disc_request **)&queue;
    while (*end)
        end = &(*end)->next;
    *end = r;
    interrupts_back(state);
    wake(start_thread);
}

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
    interrupts_back(state);
    return found;
}

/* Takes the first request when the drive is free. Those that do not need it wait for their turn. */
static struct disc_request *take_request(void)
{
    int state = interrupts_off();
    struct disc_request *r = user == NOBODY ? queue : NULL;

    if (r)
        queue = r->next;
    interrupts_back(state);
    return r;
}

/* No tick may end the stream and give its buffers away in between. */
static void request_done(struct disc_request *r, s32 error)
{
    tick_hold();
    r->done(r, error);
    tick_release();
}

static void start_stream_read(struct disc_request *r)
{
    s32 error;

    stream_read = r;
    error = start_read(STREAM, r->place, sectors_of(r), r->to);
    if (error) {
        report_error_with(ERR_STREAM_READ_NOT_STARTED, error, r->place, sectors_of(r), (u32)r->to);
        request_done(r, error);
    }
}

static void finish_stream_read(s32 error)
{
    struct disc_request *r = stream_read;

    if (error)
        report_error_with(ERR_STREAM_READ, error, r->place, sectors_of(r), (u32)r->to);
    user = NOBODY;
    request_done(r, error);
}

/* The threads */

static bool is_idle(void) { return user == NOBODY && !queue && !start_works && !done_works; }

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
        while ((r = take_request()))
            start_stream_read(r);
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
        error = over_reason == CD_READ_DONE ? sceCdGetError() : READ_ERROR;
        read_over = false;
        if (user == STREAM)
            finish_stream_read(error);
        done_works = false;
        tell_if_idle();
        wake(start_thread);
    }
}

bool disc_start(int priority, u8 spin)
{
    last_spin = spin;
    mode = (struct cd_mode){.tries = STREAM_TRIES, .spin = spin};
    queue = NULL;
    user = NOBODY;
    read_over = start_works = done_works = false;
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

void disc_end(void)
{
    running = false;
    wait_until_idle();
    sceCdCallback(NULL);
    sceCdStop();
    sceCdSync(CD_SYNC_WAIT);
    thread_end(start_thread);
    thread_end(done_thread);
    DeleteSema(idle_semaphore);
}

/* Commands */

s32 snd_read_to_iop(u32 sector, u32 count, void *to)
{
    struct cd_mode direct = {.tries = DIRECT_TRIES, .spin = last_spin};
    return sceCdRead(sector, count, to, &direct);
}

s32 snd_read_sync(s32 how) { return sceCdSync(how); }
s32 snd_read_error(void) { return sceCdGetError(); }
s32 snd_break_read(void) { return sceCdBreak(); }

s32 snd_is_disc_idle(s32 wait)
{
    if (!running) {
        report_error(ERR_IDLE_NOT_STREAMING);
        return 1;
    }
    if (!wait && !is_idle())
        return 0;
    wait_until_idle();
    sceCdCallback(NULL);
    return 1;
}
