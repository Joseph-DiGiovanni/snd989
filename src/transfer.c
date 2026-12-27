/* SPDX-License-Identifier: MIT */
#include "transfer.h"

#include "interrupts.h"
#include "iop.h"
#include "snd989.h"
#include "thread.h"

static volatile bool channel_taken[TRANSFER_CHANNELS];
static int channel_free;                        /* a semaphore: one has been given back since the last wait */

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
