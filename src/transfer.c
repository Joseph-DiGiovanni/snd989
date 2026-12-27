/* SPDX-License-Identifier: MIT */
#include "transfer.h"

#include "interrupts.h"
#include "iop.h"
#include "snd989.h"
#include "thread.h"
#include "tick.h"

static volatile bool channel_taken[TRANSFER_CHANNELS];
static int channel_free;                        /* a semaphore: one has been given back since the last wait */
static int queue_thread;                        /* 0 while there is no streaming */
static struct transfer *volatile queue;         /* waiting for a channel, first to last */
static struct transfer *volatile finished;      /* `done` is to be called, last to first */
static struct transfer *volatile under_way[TRANSFER_CHANNELS];
static volatile bool works;                     /* the thread is not asleep */

void transfers_reset(void)
{
    if (!channel_free)
        channel_free = sema_make(0);
    for (int i = 0; i < TRANSFER_CHANNELS; i++)
        channel_taken[i] = false;
}

s32 snd_take_transfer_channel(void)
{
    int channel = 0, state = interrupts_off();

    while (channel < TRANSFER_CHANNELS && channel_taken[channel])
        channel++;
    if (channel < TRANSFER_CHANNELS)
        channel_taken[channel] = true;
    interrupts_back(state);
    if (channel == TRANSFER_CHANNELS)
        return NO_TRANSFER_CHANNEL;
    sceSdSetTransIntrHandler(channel, NULL, NULL);
    return channel;
}

void snd_give_transfer_channel(s32 channel)
{
    channel_taken[channel] = false;
    SignalSema(channel_free);
    if (queue)
        WakeupThread(queue_thread);
}

int transfer_take_channel_and_wait(void)
{
    int channel;

    while ((channel = snd_take_transfer_channel()) == NO_TRANSFER_CHANNEL)
        WaitSema(channel_free);
    return channel;
}

void transfers_wait_until_free(void)
{
    while (channel_taken[0] || channel_taken[1])
        WaitSema(channel_free);
}

static int transfer_arrived(int channel, void *arg)
{
    channel_taken[channel] = false;
    iSignalSema(channel_free);
    *(volatile bool *)arg = true;
    if (queue)
        iWakeupThread(queue_thread);
    return 0;
}

bool transfer_and_wait(void *from, u32 spu_address, u32 size)
{
    volatile bool arrived = false;
    int channel = transfer_take_channel_and_wait();

    sceSdSetTransIntrHandler(channel, transfer_arrived, (void *)&arrived);
    if (sceSdVoiceTrans(channel, SD_TRANS_WRITE, from, spu_address, size) < (int)size) {
        sceSdSetTransIntrHandler(channel, NULL, NULL);
        snd_give_transfer_channel(channel);
        return false;
    }
    /* The original does not sleep here either. Threads and modules of a lower priority stand still for so
     * long, and a game that asks one of them in each picture goes slower. One shows a text for a count of
     * these. */
    while (!arrived)
        ;
    return true;
}

/* The queue for streams */

static int transfer_interrupt(int channel, void *arg)
{
    struct transfer *t = under_way[channel];

    (void)arg;
    if (t) {
        under_way[channel] = NULL;
        t->next = finished;
        finished = t;
        channel_taken[channel] = false;
        iSignalSema(channel_free);
        iWakeupThread(queue_thread);
    }
    return 0;
}

static void start_waiting(void)
{
    int channel;

    while (queue && (channel = snd_take_transfer_channel()) != NO_TRANSFER_CHANNEL) {
        int state = interrupts_off();
        struct transfer *t = queue;
        queue = t->next;
        under_way[channel] = t;
        interrupts_back(state);
        sceSdSetTransIntrHandler(channel, transfer_interrupt, NULL);
        sceSdVoiceTrans(channel, SD_TRANS_WRITE, t->from, t->spu_address, t->size);
    }
}

static void finish_done(void)
{
    struct transfer *last_first, *in_order = NULL;
    int state = interrupts_off();

    last_first = finished;
    finished = NULL;
    interrupts_back(state);
    while (last_first) {
        struct transfer *t = last_first;
        last_first = t->next;
        t->next = in_order;
        in_order = t;
    }
    while (in_order) {
        struct transfer *t = in_order;
        in_order = t->next;
        /* No tick may end the stream and give its buffers away in between. */
        tick_hold();
        t->done(t);
        tick_release();
    }
}

static void transfer_thread(void *arg)
{
    (void)arg;
    for (;;) {
        SleepThread();
        works = true;
        finish_done();
        start_waiting();
        works = false;
    }
}

bool transfer_thread_start(int priority)
{
    queue = finished = NULL;
    works = false;
    queue_thread = thread_start(transfer_thread, priority, STACK_SIZE);
    return queue_thread > 0;
}

void transfer_thread_end(void)
{
    /* It must not be ended while it holds the tick or the chip still reads. */
    while (works || queue || finished || under_way[0] || under_way[1])
        wait_a_little();
    thread_end(queue_thread);
    for (int channel = 0; channel < TRANSFER_CHANNELS; channel++)
        if (!channel_taken[channel])
            sceSdSetTransIntrHandler(channel, NULL, NULL);
}

void transfer_queue(struct transfer *t)
{
    struct transfer **end;
    int state = interrupts_off();

    t->next = NULL;
    end = (struct transfer **)&queue;
    while (*end)
        end = &(*end)->next;
    *end = t;
    interrupts_back(state);
    WakeupThread(queue_thread);
}

bool transfer_cancel(struct transfer *t)
{
    int state = interrupts_off();
    struct transfer **link = (struct transfer **)&queue;
    bool found;

    while (*link && *link != t)
        link = &(*link)->next;
    found = *link;
    if (found)
        *link = t->next;
    interrupts_back(state);
    return found;
}

/* To the main processor. The kernel copies the list, but reads the data when their turn comes. */

bool send_to_main(const void *from, void *to, int size)
{
    struct sif_dma dma = {.from = (void *)from, .to = to, .size = size};
    int queued, state = interrupts_off();

    queued = sceSifSetDma(&dma, 1);
    interrupts_back(state);
    if (!queued)
        return false;
    while (sceSifDmaStat(queued) >= 0)
        ;
    return true;
}

/* The state of reads: two of the main processor's software registers, which commands to it set. */
static void set_main_register(u32 number, u32 value)
{
    enum { SET_REGISTER = 0x80000001 };
    struct {
        u32 header[4], number, value;
    } packet = {.number = number, .value = value};
    int state = interrupts_off(), queued = sceSifSendCmd(SET_REGISTER, &packet, sizeof packet, NULL, NULL, 0);

    interrupts_back(state);
    while (queued && sceSifDmaStat(queued) >= 0)
        ;
}

void status_send(s32 reading, s32 error)
{
    enum { READING = 8, ERROR = 9 };

    /* Whoever sees the end of the reading finds the error in place. */
    if (reading)
        set_main_register(READING, reading);
    set_main_register(ERROR, error);
    if (!reading)
        set_main_register(READING, reading);
}
