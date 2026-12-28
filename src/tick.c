/* SPDX-License-Identifier: MIT
 *
 * The clock of the driver: a hardware timer wakes a thread 240 times a second, and all that goes on by itself
 * is done there, in the order of tick_once. */
#include "tick.h"

#include "disc.h"
#include "ducker.h"
#include "error.h"
#include "interrupts.h"
#include "module.h"
#include "oscillator.h"
#include "reverb.h"
#include "sound.h"
#include "thread.h"
#include "voice.h"

u32 tick_count, tick_first_owed;
volatile bool tick_runs;

static int thread, timer, semaphore;
static u32 timer_compare;
static volatile bool stop_timer, timer_stopped;
static volatile s32 hold_count;
static u32 ticks_owed;

static u32 timer_interrupt(void *arg)
{
    (void)arg;
    if (stop_timer) {
        timer_stopped = true;
        return 0;
    }
    iWakeupThread(thread);
    return timer_compare;
}

static void tick_once(void)
{
    tick_count++;
    sounds_tick();
    voices_send_key_offs();
    voices_send_key_ons();
    reverb_tick();
    if (tick_count % 2 == 0)
        oscillators_tick();
    if (tick_count % 4 == 0)
        duckers_tick();
}

static void tick_thread(void *arg)
{
    (void)arg;
    for (;;) {
        SleepThread();
        ticks_owed++;
        voices_wake_forgotten();
        if (hold_count <= 0 && !voices_are_locked()) {
            tick_runs = true;
            tick_first_owed = tick_count + 1;
            voices_find_ended();
            for (; ticks_owed > 0; ticks_owed--)
                tick_once();
            disc_watch();
            tick_runs = false;
        }
        SignalSema(semaphore);
    }
}

s32 snd_start_ticks(void)
{
    struct sys_clock second;

    USec2SysClock(1000000, &second);
    timer_compare = second.low / TICKS_PER_SECOND;
    hold_count = 0;
    ticks_owed = 0;
    tick_runs = false;
    stop_timer = timer_stopped = false;
    semaphore = sema_make(0);
    thread = thread_start(tick_thread, module_options.tick_priority, LARGE_STACK_SIZE);
    timer = AllocHardTimer(TC_SYSCLOCK, 32, 1);
    SetTimerHandler(timer, timer_compare, timer_interrupt, NULL);
    SetupHardTimer(timer, TC_SYSCLOCK, 0, 1);
    StartHardTimer(timer);
    return 0;
}

void snd_stop_ticks(void)
{
    stop_timer = true;
    do {
        DelayThread(SLOW_POLL);
    } while (!timer_stopped);
    StopHardTimer(timer);
    FreeHardTimer(timer);
    thread_end(thread);
    DeleteSema(semaphore);
}

u32 snd_get_ticks(void) { return tick_count; }

void tick_hold(void)
{
    int state = interrupts_off();
    hold_count++;
    interrupts_back(state);
}

void tick_release(void)
{
    int state = interrupts_off();
    bool held = hold_count > 0;
    if (held)
        hold_count--;
    interrupts_back(state);
    if (!held)
        report_error(ERR_HOLD_COUNT);
}

void tick_wait(void) { WaitSema(semaphore); }
