/* SPDX-License-Identifier: MIT */
#include "transfer.h"

#include "interrupts.h"
#include "iop.h"
#include "snd989.h"
#include "thread.h"
#include "tick.h"

static volatile bool channel_taken[TRANSFER_CHANNELS];
static int channel_free;                        /* a semaphore: one has been given back since the last wait */
static int arrived;                             /* and one for the transfer that a load waits for */

static volatile bool is_lent[TRANSFER_CHANNELS];                /* somebody took the channel for longer */

#if STREAMS
/* Streams have one thread that starts transfers, and a less urgent one for what follows from the end of each.
 * Both wait for a semaphore, so that wakeups do not add up. The second one can be kept waiting by the first for
 * as long as pieces wait: then they go to the chip one at a time, on one channel and the other in turn, and
 * no reads are asked for. The original does so. */
/* Both need less than one of the other threads, and banks are read in pieces that go by what memory is left. */
enum { SEND_STACK_SIZE = 512, SENT_STACK_SIZE = STACK_SIZE - SEND_STACK_SIZE };
static int start_thread, done_thread;
static int start_semaphore, done_semaphore;     /* 0 while there is no streaming */
static struct transfer *volatile queue;         /* waiting for a channel, first to last */
static struct transfer *volatile under_way[TRANSFER_CHANNELS];  /* up to the end of what follows */
static volatile bool is_over[TRANSFER_CHANNELS];                /* the chip has all of it */
static volatile bool start_works, done_works;   /* the threads are not asleep */
#endif

void transfers_reset(void)
{
    if (!channel_free) {
        channel_free = sema_make(0);
        arrived = sema_make(0);
    }
    for (int i = 0; i < TRANSFER_CHANNELS; i++)
        channel_taken[i] = false;
}

static int take_channel(bool for_long)
{
    int channel = 0, state = interrupts_off();

    while (channel < TRANSFER_CHANNELS && channel_taken[channel])
        channel++;
    if (channel < TRANSFER_CHANNELS) {
        channel_taken[channel] = true;
        is_lent[channel] = for_long;
    }
    interrupts_back(state);
    if (channel == TRANSFER_CHANNELS)
        return NO_TRANSFER_CHANNEL;
    sceSdSetTransIntrHandler(channel, NULL, NULL);
    return channel;
}

s32 snd_take_transfer_channel(void) { return take_channel(true); }

void snd_give_transfer_channel(s32 channel)
{
    channel_taken[channel] = false;
    SignalSema(channel_free);
#if STREAMS
    if (queue && start_semaphore)
        SignalSema(start_semaphore);
#endif
}

/* It does not sleep, and less urgent threads have to wait, too, as in the original. The transfer that has the
 * channel ends by itself; only for those who took both for longer is there no end to be sure of. */
static int take_channel_and_wait(bool for_long)
{
    int channel;

    while ((channel = take_channel(for_long)) == NO_TRANSFER_CHANNEL)
        if (is_lent[0] && is_lent[1])
            WaitSema(channel_free);
    return channel;
}

int transfer_take_channel_and_wait(void) { return take_channel_and_wait(true); }

void transfers_wait_until_free(void)
{
    while (channel_taken[0] || channel_taken[1])
        WaitSema(channel_free);
}

enum { ARRIVAL_POLL = 1666 };          /* microseconds */

static int transfer_arrived(int channel, void *arg)
{
    (void)arg;
    channel_taken[channel] = false;
    iSignalSema(channel_free);
    iSignalSema(arrived);
    return 0;
}

bool transfer_and_wait(void *from, u32 spu_address, u32 size)
{
    int channel;

    while ((channel = take_channel(false)) == NO_TRANSFER_CHANNEL)
        DelayThread(SLOW_POLL);
    while (PollSema(arrived) == 0)
        ;
    sceSdSetTransIntrHandler(channel, transfer_arrived, NULL);
    if (sceSdVoiceTrans(channel, SD_TRANS_WRITE, from, spu_address, size) < (int)size) {
        sceSdSetTransIntrHandler(channel, NULL, NULL);
        snd_give_transfer_channel(channel);
        return false;
    }
    /* The end does not wake it. A program can tell by the time that a load takes. */
    while (PollSema(arrived) != 0)
        DelayThread(ARRIVAL_POLL);
    return true;
}

/* The queue for streams */

#if STREAMS
static int transfer_interrupt(int channel, void *arg)
{
    (void)arg;
    channel_taken[channel] = false;
    is_over[channel] = true;
    iSignalSema(channel_free);
    iSignalSema(done_semaphore);
    return 0;
}

/* Only a channel that nobody has and whose last piece has been followed up gets one. */
static void start_piece(int channel)
{
    struct transfer *t;
    int state;

    if (channel_taken[channel] || under_way[channel])
        return;
    state = interrupts_off();
    if (!channel_taken[channel])
        while (queue && queue->unwanted)
            queue = queue->next;
    t = queue;
    if (t && !channel_taken[channel]) {
        queue = t->next;
        channel_taken[channel] = true;
        is_lent[channel] = is_over[channel] = false;
        under_way[channel] = t;
    }
    interrupts_back(state);
    if (!under_way[channel])
        return;
    sceSdSetTransIntrHandler(channel, transfer_interrupt, NULL);
    sceSdVoiceTrans(channel, SD_TRANS_WRITE, t->from, t->spu_address, t->size);
}

static void sleep_start_thread(void)
{
    start_works = false;
    WaitSema(start_semaphore);
    start_works = true;
}

/* While a piece waits for a channel whose last one has not been followed up, and the other channel is at a
 * transfer, this thread waits for the end of that without a sleep. If somebody has that channel for longer, it
 * must not: the original then stops all streams. */
static void send_loop(void *arg)
{
    bool has_slept = false;

    (void)arg;
    for (;;) {
        if (!has_slept && (!queue || (channel_taken[0] && channel_taken[1])))
            sleep_start_thread();
        has_slept = false;
        if (under_way[0] && under_way[1] && !channel_taken[0] && !channel_taken[1])
            sleep_start_thread();
        start_piece(0);
        if (channel_taken[1] || under_way[1]) {
            int busy = channel_taken[1];
            if (!channel_taken[busy] || channel_taken[busy ^ 1] || !queue)
                continue;
            if (is_lent[busy])
                sleep_start_thread();
            else
                while (channel_taken[busy] && !channel_taken[busy ^ 1] && queue)
                    ;                   /* a bank can take the other channel, and then there is time to sleep */
        } else if (queue) {
            start_piece(1);
        } else {
            sleep_start_thread();
            has_slept = true;
        }
    }
}

static bool follow_up(int channel)
{
    struct transfer *t = under_way[channel];
    bool early;

    if (!t || !is_over[channel])
        return false;
    /* No tick may end the stream and give its buffers away in between. */
    early = tick_is_lent();
    if (early)
        t->arrived(t);
    tick_hold_inside();
    if (!early)
        t->arrived(t);
    t->done(t);
    tick_release();
    under_way[channel] = NULL;
    SignalSema(start_semaphore);
    return true;
}

static void sent_loop(void *arg)
{
    bool any;

    (void)arg;
    for (;;) {
        done_works = false;
        WaitSema(done_semaphore);
        done_works = true;
        do {
            any = follow_up(0);
            any |= follow_up(1);
        } while (any);
        if (queue)
            SignalSema(start_semaphore);
    }
}

static void end_threads(void)
{
    if (start_thread > 0)
        thread_end(start_thread);
    if (done_thread > 0)
        thread_end(done_thread);
    DeleteSema(start_semaphore);
    DeleteSema(done_semaphore);
    start_semaphore = done_semaphore = 0;
}

bool transfer_thread_start(int priority)
{
    queue = NULL;
    start_works = done_works = false;
    start_semaphore = sema_make(0);
    done_semaphore = sema_make(0);
    start_thread = thread_start(send_loop, priority, SEND_STACK_SIZE);
    done_thread = thread_start(sent_loop, priority + 1, SENT_STACK_SIZE);
    if (start_thread > 0 && done_thread > 0)
        return true;
    end_threads();
    return false;
}

void transfer_thread_end(void)
{
    /* They must not be ended while one holds the tick or the chip still reads. */
    while (start_works || done_works || queue || under_way[0] || under_way[1])
        wait_a_little();
    end_threads();
    for (int channel = 0; channel < TRANSFER_CHANNELS; channel++)
        if (!channel_taken[channel])
            sceSdSetTransIntrHandler(channel, NULL, NULL);
}

static bool is_under_way(const struct transfer *t)
{
    return under_way[0] == t || under_way[1] == t;
}

/* One that waits already keeps its place, but the original forgets all that has come behind it. */
void transfer_queue(struct transfer *t)
{
    int state = interrupts_off();
    struct transfer **place = (struct transfer **)&queue;

    if (!is_under_way(t)) {
        while (*place && *place != t)
            place = &(*place)->next;
        *place = t;
        t->next = NULL;
        t->unwanted = false;
    }
    interrupts_back(state);
    SignalSema(start_semaphore);
}

/* It stays in the queue, and counts as waiting, until a channel is free for it or its stream has gone: the
 * original looks only then whether a piece is still wanted. */
bool transfer_cancel(struct transfer *t)
{
    int state = interrupts_off();
    bool waits = !is_under_way(t);

    if (waits)
        t->unwanted = true;
    interrupts_back(state);
    return waits;
}

void transfer_forget(struct transfer *t)
{
    int state = interrupts_off();
    struct transfer **link = (struct transfer **)&queue;

    while (*link && *link != t)
        link = &(*link)->next;
    if (*link)
        *link = t->next;
    interrupts_back(state);
}
#endif

/* To the main processor. The kernel copies the list, but reads the data when their turn comes. */

static void arrival_in_main(void *thread) { iWakeupThread((int)thread); }

bool send_to_main(const void *from, void *to, int size)
{
    struct sif_dma dma = {.from = (void *)from, .to = to, .size = size};
    int queued, state = interrupts_off();

    queued = sceSifSetDmaIntr(&dma, 1, arrival_in_main, (void *)GetThreadId());
    interrupts_back(state);
    if (!queued)
        return false;
    /* A short one is over by now, and then no other thread comes in between. Other wakeups may come before that
     * of the transfer. */
    while (sceSifDmaStat(queued) >= 0)
        SleepThread();
    return true;
}

/* The status packet: two parts of 16 bytes, each with one word of meaning. */
static u32 status_address;

void status_set_address(u32 address) { status_address = address; }

static void send_word(s32 value, u32 offset)
{
    s32 words[4] = {value};
    send_to_main(words, (void *)(status_address + offset), sizeof words);
}

void status_send(s32 reading, s32 error)
{
    enum { READING = 0, ERROR = 16 };

    if (!status_address)
        return;
    /* Whoever sees the end of the reading finds the error in place. */
    if (reading)
        send_word(reading, READING);
    send_word(error, ERROR);
    if (!reading)
        send_word(reading, READING);
}
