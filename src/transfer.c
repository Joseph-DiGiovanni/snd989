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
