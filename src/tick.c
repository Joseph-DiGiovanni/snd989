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

static int thread, timer, semaphore;
static u32 timer_compare;
static volatile bool stop_timer, timer_stopped;
static u32 ticks_owed;
static bool stopped;                    /* held for good */

static int hold_semaphore;              /* free while nobody holds the tick */
static volatile int hold_thread;        /* who does */
static s32 hold_depth;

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
    if (!BANKS_ONLY)
        reverb_tick();
    if (tick_count % 2 == 0)
        oscillators_tick();
    if (tick_count % 4 == 0)
        duckers_tick();
}

static void hold_by(int holder)
{
    hold_thread = holder;
    hold_depth = 1;
}

/* A game that has forgotten to give the lock back hears nothing any more, and is told why, always. */
static void tell_of_long_hold(void)
{
    enum { LONG = 2 * TICKS_PER_SECOND };

    if (ticks_owed % LONG)
        return;
    printf("989snd: the tick has been held for %u ticks\n", ticks_owed);
    if (voices_are_locked())
        printf("989snd: the voices are locked\n");
    else
        printf("989snd: thread %d holds it\n", hold_thread);
}

static void tick_thread(void *arg)
{
    (void)arg;
    for (;;) {
        SleepThread();
        ticks_owed++;
        if (!stopped && !voices_are_locked() && PollSema(hold_semaphore) == 0) {
            hold_by(thread);
            tick_first_owed = tick_count + 1;
            voices_find_ended();
            for (; ticks_owed > 0; ticks_owed--)
                tick_once();
            if (STREAMS)
                disc_watch();
            tick_release();
        } else {
            tell_of_long_hold();
        }
        SignalSema(semaphore);
    }
}

s32 snd_start_ticks(void)
{
    struct sys_clock second;

    USec2SysClock(1000000, &second);
    timer_compare = second.low / TICKS_PER_SECOND;
    ticks_owed = 0;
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
    tick_hold_inside();         /* so that it is not in the middle of one */
    stopped = true;
    thread_end(thread);
    tick_release();
    DeleteSema(semaphore);
}

u32 snd_get_ticks(void) { return tick_count; }

void tick_init(void) { hold_semaphore = sema_make(1); }
void tick_reset(void) { stopped = false; }

static volatile bool lent;

void tick_lend(bool on) { lent = on; }
bool tick_is_lent(void) { return lent; }

void tick_hold_inside(void)
{
    int self = GetThreadId();

    if (hold_thread == self) {
        hold_depth++;
        return;
    }
    WaitSema(hold_semaphore);
    hold_by(self);
}

bool tick_hold(void)
{
    if (hold_thread != GetThreadId()) {
        if (interrupts_are_off()) {
            report_error(ERR_WAIT_IN_INTERRUPT);
            return false;
        }
    }
    tick_hold_inside();
    return true;
}

bool tick_is_held_once(void) { return hold_depth == 1; }

void tick_release(void)
{
    if (--hold_depth > 0)
        return;
    hold_thread = 0;
    SignalSema(hold_semaphore);
}

void tick_let_go(void)
{
    if (hold_thread != GetThreadId() || hold_depth != 1)
        return;
    tick_release();
    tick_hold_inside();
}

void tick_wait(void) { WaitSema(semaphore); }
