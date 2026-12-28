/* SPDX-License-Identifier: MIT
 *
 * Streams as sounds: starting and ending them, their voices, and the commands. */
#include "stream.h"

#include "error.h"
#include "interrupts.h"
#include "iop.h"
#include "memory.h"
#include "module.h"
#include "thread.h"
#include "tick.h"

enum { FILE_HEAD = 48, BLOCK = 16, BLOCK_SAMPLES = 28 };
enum { SMALLEST_HALF = 4096, HALF_UNIT = 2048 };
enum { QUEUED_FILES = 64 };
enum { CHANGE_TICKS = 10 };             /* a voice that changes halves sooner is not believed */
enum { MOST_DOUBTS = 8 };

struct stream_memory stream_memory;
static void *data_buffer;

static struct queued_file queued_files[QUEUED_FILES], *unused_files;

static struct {
    s16 first, last;
} buffer_ranges[NO_CHANNEL + 1];

bool buffer_is_in_range(s32 channel, s32 number)
{
    u32 place = min_u32(channel, NO_CHANNEL);
    return number >= buffer_ranges[place].first && number <= buffer_ranges[place].last;
}

void snd_set_buffer_range(s32 channel, s32 first, s32 last)
{
    if (channel < 0 || channel > NO_CHANNEL)
        return;
    buffer_ranges[channel].first = first;
    buffer_ranges[channel].last = last;
}

static struct stream *stream_of(struct sound *s) { return (struct stream *)s; }

static struct stream *find_stream(u32 handle)
{
    struct sound *s;

    if ((handle >> HANDLE_TYPE_SHIFT & HANDLE_TYPE_MASK) != SOUND_STREAM)
        return NULL;
    s = sound_find(handle);
    return s ? stream_of(s) : NULL;
}

/* Voices */

static struct voice *stream_voice(const struct stream *s, int i) { return &voices[s->voices[i]]; }

/* The second voice of a file of one channel comes after the first. */
static struct voice *twin_voice(const struct stream *s) { return stream_voice(s, 1); }

static struct voice *voice_of_buffer(const struct stream_buffer *b)
{
    int i = 0;

    for (const struct stream_buffer *other = b->file->buffers; other != b; other = other->next)
        i++;
    return stream_voice(b->file->stream, i);
}

static void set_loop_address(const struct voice *v, u32 chip)
{
    sceSdSetAddr(SD_LSAX | voice_entry(v), chip);
}

void stream_set_loop_address(const struct stream_buffer *b, u32 chip)
{
    const struct stream *s = b->file->stream;

    if (s->twin)
        set_loop_address(twin_voice(s), chip);
    set_loop_address(voice_of_buffer(b), chip);
}

static bool add_voice(struct stream *s)
{
    struct voice *v;

    if (s->voice_count == VOICES)
        return false;
    voices_lock();
    v = voice_allocate(s->sound.channel, PRIORITY_KEPT);
    if (v) {
        v->state = VOICE_STREAM;
        v->owner = &s->sound;
        s->voices[s->voice_count++] = voice_number(v);
    }
    voices_unlock();
    return v;
}

static void drop_voices(struct stream *s, int rest)
{
    voices_lock();
    while (s->voice_count > rest)
        voice_let_go(stream_voice(s, --s->voice_count));
    voices_unlock();
}

/* A file may have more channels or fewer than the one before it. */
static bool fit_voices(struct stream *s, int count)
{
    drop_voices(s, count);
    while (s->voice_count < count)
        if (!add_voice(s))
            return false;
    return true;
}

/* Volume and pitch */

static void compute_pair(struct stream *s, const struct stream_buffer *b, struct voice *v)
{
    s32 level = LEVEL_UNIT * s->sound.volume * b->volume / FULL_VOLUME * s->parts[b->part] / FULL_VOLUME;

    volume_set_pair(&v->pair, level, s->sound.pan + b->pan);
    if (s->twin) {
        struct voice *twin = twin_voice(s);
        twin->pair.left = v->pair.right;
        twin->pair.right = v->pair.left;
    }
}

static void write_volumes(struct stream *s)
{
    int i = 0;

    for (struct stream_buffer *b = present_file(s)->buffers; b && i < s->voice_count; b = b->next, i++) {
        struct voice *v = stream_voice(s, i);
        compute_pair(s, b, v);
        if (s->sound.paused)
            continue;
        voice_write_volume(v);
        if (s->twin) {
            /* The same two values, in the same order, for the other sides */
            const struct voice *twin = twin_voice(s);
            sceSdSetParam(SD_VOLR | voice_entry(twin), volume_register(twin->pair.right, twin->channel));
            sceSdSetParam(SD_VOLL | voice_entry(twin), volume_register(twin->pair.left, twin->channel));
        }
    }
}

/* The rate of the file, moved by the pitch modifier in 1/128ths of a semitone */
static u16 stream_pitch(const struct stream *s)
{
    enum { UP = 69432, ONE = 0x10000 };         /* a semitone */
    u32 pitch = pitch_of_rate(s->files[s->present].rate);
    s32 modifier = s->sound.modifier;

    if (!modifier)
        return pitch;
    for (s32 i = abs_s32(modifier) / 128; i > 0; i--)
        pitch = modifier > 0 ? pitch * UP / ONE : pitch * ONE / UP;
    if (modifier > 0)
        return pitch + (pitch * UP / ONE - pitch) * (modifier % 128) / 128;
    return pitch - (pitch - pitch * ONE / UP) * (-modifier % 128) / 128;
}

static void write_pitch(const struct stream *s)
{
    u16 pitch = stream_pitch(s);

    for (int i = 0; i < s->voice_count; i++)
        voice_write_pitch_value(stream_voice(s, i), pitch);
}

/* Playing a file */

static void start_voice(const struct stream *s, const struct stream_buffer *b, struct voice *v)
{
    u16 entry = voice_entry(v);

    if (s->sound.paused)
        voice_write_volume_pair(v, 0, 0);
    else
        voice_write_volume(v);
    voice_join_dry_mix(v);
    voice_write_pitch_value(v, s->sound.paused ? 0 : stream_pitch(s));
    sceSdSetAddr(SD_SSA | entry, b->halves[0].chip + b->head);
    sceSdSetParam(SD_ADSR1 | entry, STEADY_ADSR1);
    sceSdSetParam(SD_ADSR2 | entry, STEADY_ADSR2);
    voice_queue_key_on(v, b->file->reverb);
}

void stream_give_up_twin(struct stream *s)
{
    if (s->twin) {
        report_error(ERR_TWO_VOICES_OF_MANY);
        s->twin = false;
        voices_lock();
        if (s->has_begun)
            drop_voices(s, 1);
        else
            voice_free(stream_voice(s, --s->voice_count));      /* it has never sounded */
        voices_unlock();
    }
}

/* For a thread that holds the tick. A stop ends it: what gives the voices free may come only after that. */
static void wait_for_unlock(const struct stream *s)
{
    tick_release();
    while (voices_are_locked() && !stream_is_ending(s))
        wait_a_little();
    tick_hold();
}

bool stream_take_voices(struct stream_file *f)
{
    struct stream *s = f->stream;

    if (s->voice_count < f->channel_count && voices_are_locked())
        wait_for_unlock(s);
    if (f->interleaved)
        stream_give_up_twin(s);
    return fit_voices(s, f->channel_count + s->twin);
}

/* False when there are not enough voices for the file. */
static bool start_file(struct stream *s)
{
    struct stream_file *f = present_file(s);
    int i = 0;

    /* There is nothing in the only group of an empty VPK, and the only block of a file never sounds. */
    if (f->interleaved ? !f->size : f->size == BLOCK) {
        f->state = FILE_ENDED;
        s->has_begun = true;
        return true;
    }
    if (!stream_take_voices(f))
        return false;
    if (s->own_volumes) {
        s->sound.volume = sound_new_volume(&s->sound, f->volume, FULL_VOLUME);
        s->sound.pan = wrap_angle(f->pan);
    }
    voices_lock();
    f->state = FILE_PLAYING;
    for (struct stream_buffer *b = f->buffers; b; b = b->next, i++) {
        struct voice *v = stream_voice(s, i);
        v->pair.left = v->pair.right = 0;
        if (s->twin)
            b->pan = LEFT_PAN;
        compute_pair(s, b, v);
        if (s->twin)
            start_voice(s, b, twin_voice(s));
        start_voice(s, b, v);
        b->playing_half = 0;
        b->last_place = b->head;
        b->played = 0;
        b->changed_at = 0;
        b->watched = false;
        b->outside = 0;
        b->seen_incomplete = false;
    }
    s->has_begun = true;
    s->file_begun_at = tick_count;
    voices_unlock();
    return true;
}

/* A stream that waits for a file need not wait for the tick as well. */
void stream_piece_arrived(struct stream_file *f)
{
    struct stream *s = f->stream;

    if (f->state != FILE_LOADING || stream_is_ending(s))
        return;
    /* So the original says, though the present file has not begun. Of a pair the left one decides. */
    if (f != present_file(s))
        s->has_begun |= f->buffers->total <= stream_memory.half_bytes && f->buffers->halves[0].in_chip;
    else if (file_is_loaded(f) && !start_file(s))
        f->failed = true;
}

/* Notes how far the voice of a buffer is, and has the half it has left filled again. False when the file has
 * come to its end, or can not go on. */
static bool watch_voice(struct stream *s, struct stream_buffer *b)
{
    u16 entry = voice_entry(voice_of_buffer(b));
    u32 half_bytes = stream_memory.half_bytes, place = sceSdGetAddr(SD_NAX | entry);
    bool halves_alone = b->total <= half_bytes;         /* the file fits into one half */
    /* The first look at a later channel of a VPK is enough for the original to believe that it plays. */
    bool plays = b->played || (b->watched && b->file->interleaved && b != b->file->buffers);
    int half;

    b->seen_incomplete |= !b->last_in_chip;
    if (!b->watched) {
        b->watched = true;
        if (!(halves_alone && b->file->loop && !b->file->interleaved)) {
            set_loop_address(voice_of_buffer(b), b->halves[1].chip);
            if (s->twin)
                set_loop_address(twin_voice(s), b->halves[1].chip);
        }
    }
    /* Ticks that are made up for at once leave the voice no time to begin: it would seem to have ended. */
    if (b->last_in_chip && (s32)(tick_first_owed - s->file_begun_at) >= 2 && !sceSdGetParam(SD_ENVX | entry))
        return false;
    /* At the end of the second half the voice can be seen just behind it, before it goes to the loop address.
     * What lies between the two are first halves of other buffers. A voice that runs through them, as no jump
     * was at the end of its own, counts as in its first half. */
    half = place >= b->halves[1].chip;
    if (place < b->halves[0].chip || place > b->halves[1].chip + half_bytes) {
        if (plays && b->seen_incomplete) {
            report_error_with(ERR_STREAM_OUTSIDE, s->sound.handle, 0, 0, 0);
            return false;
        }
        /* The original goes by the right voice of a pair alone. */
        if (b == b->file->buffers || ++b->outside <= MOST_DOUBTS)
            return true;
        report_error_with(ERR_STREAM_OUTSIDE_AT_START, s->sound.handle, 0, 0, 0);
        s->sound.stopping = true;
        return false;
    }
    place = min_u32(place - b->halves[half].chip, half_bytes);
    if (half == b->playing_half) {
        b->played += place - b->last_place;
        b->last_place = place;
        return true;
    }
    if (b->changed_at && tick_count - b->changed_at <= CHANGE_TICKS)
        return true;
    b->changed_at = tick_count;
    /* A half counts in full, also where the piece of a loop was shorter. The original counts so. */
    b->played += half_bytes - b->last_place + place;
    b->last_place = place;
    b->playing_half = half;
    if (!file_refill(b, half ^ 1)) {
        report_error(ERR_STREAM_LATE);
        s->sound.stopping = true;
        return false;
    }
    return true;
}

static void watch_file(struct stream *s)
{
    struct stream_file *f = present_file(s);

    /* The key-on is written in the first tick after that at the latest, and the voice is at its place by the
     * second. */
    if (tick_count - s->file_begun_at < 2)
        return;
    for (struct stream_buffer *b = f->buffers; b; b = b->next)
        if (!watch_voice(s, b)) {
            f->state = FILE_ENDED;
            return;
        }
}

/* The files that wait */

static void queue_give_back(struct queued_file *q)
{
    q->next = unused_files;
    unused_files = q;
}

static struct queued_file *queue_take(struct stream *s)
{
    struct queued_file *q = s->queue;

    s->queue = q->next;
    queue_give_back(q);
    return q;           /* it is still what it was until another file is queued */
}

static void set_channel(struct stream_buffer *b, const struct queued_file *q)
{
    b->place = q->place;
    b->head = q->offset + FILE_HEAD;
}

static void set_file(struct stream_file *f, const struct queued_file *q, u8 medium)
{
    f->loop = q->flags & SND_STREAM_LOOP;
    f->reverb = q->flags & SND_STREAM_REVERB;
    f->ignore_errors = q->flags & SND_STREAM_IGNORE_ERRORS;
    f->medium = medium;
    f->channel_count = q->has_right ? 2 : 1;
    f->tag = q->tag;
    f->volume = q->volume;
    f->pan = q->pan;
    set_channel(f->buffers, q);
}

/* Loads the first file that waits, if there are buffers for it. */
static void load_queued(struct stream *s, struct stream_file *f)
{
    const struct queued_file *q = s->queue;

    if (!q || !buffers_take(f, q->has_right ? 2 : 1))
        return;
    set_file(f, queue_take(s), s->files[s->present].medium);
    if (f->channel_count == 2)
        set_channel(f->buffers->next, queue_take(s));
    file_load(f);
}

/* The step of a tick */

static void finish(struct stream *s)
{
    drop_voices(s, 0);
    file_give_back(present_file(s));
    if (file_is_quiet(next_file(s)))
        file_give_back(next_file(s));
    else
        s->sound.place_kept = true;     /* its buffers are still written to */
    while (s->queue)
        queue_take(s);
    sound_end(&s->sound);
    disc_notice_break();
}

void stream_work_ended(struct stream_file *f)
{
    struct stream *s = f->stream;

    if (!s->sound.place_kept || !file_is_quiet(f))
        return;
    file_give_back(f);
    s->sound.place_kept = false;
}

static void cancel_reads(struct stream *s)
{
    file_cancel_reads(&s->files[0]);
    file_cancel_reads(&s->files[1]);
}

static void cancel_transfers(struct stream *s)
{
    file_cancel_transfers(&s->files[0]);
    file_cancel_transfers(&s->files[1]);
}

static void end_stream(struct stream *s)
{
    bool quiet;

    s->sound.stopping = true;
    cancel_reads(s);
    /* What is under way for the next file does not hold up the end. */
    cancel_transfers(s);
    quiet = file_is_quiet(present_file(s));
    if (quiet)
        finish(s);
}

/* The present file has ended and nothing of it is under way: goes on to the next. */
static void change_files(struct stream *s)
{
    struct stream_file *f = present_file(s);

    /* A VAG goes round by itself. It only gets here when its voice has met a mark in the data or left the
     * buffer, for the blocks do not lie where they should. The original reads from a wrong place then. */
    if (f->loop && (f->interleaved || f->size != BLOCK)) {
        file_reload(f);
        return;
    }
    file_give_back(f);
    if (next_file(s)->state != FILE_NONE)
        s->present ^= 1;
    else
        load_queued(s, f);
}

static bool step(struct sound *sound)
{
    struct stream *s = stream_of(sound);

    if (stream_is_ending(s)) {
        end_stream(s);
        return false;
    }
    if (present_file(s)->state == FILE_PLAYING && !sound->paused) {
        watch_file(s);
        if (sound->stopping) {
            end_stream(s);
            return false;
        }
    }
    if (present_file(s)->state == FILE_ENDED && file_is_quiet(present_file(s))) {
        change_files(s);
        if (present_file(s)->state == FILE_NONE && !s->queue) {
            end_stream(s);
            return false;
        }
    }
    if (present_file(s)->state == FILE_NONE)
        load_queued(s, present_file(s));
    else if (next_file(s)->state == FILE_NONE && !s->not_ahead)
        load_queued(s, next_file(s));
    if (present_file(s)->state == FILE_LOADING && file_is_loaded(present_file(s)) && !start_file(s))
        end_stream(s);
    return false;
}

/* What is done to streams as to all sounds */

static bool plays(const struct stream *s) { return s->files[s->present].state == FILE_PLAYING; }

static void set_volume_pan(struct sound *sound, s32 volume, s32 pan)
{
    struct stream *s = stream_of(sound);

    if (present_file(s)->state == FILE_NONE)
        report_error(ERR_STREAM_WITHOUT_BUFFERS);
    voices_lock();
    sound->volume = sound_new_volume(sound, volume, FULL_VOLUME);
    if (pan == SND_PAN_OF_BANK)
        sound->pan = 0;
    else if (pan != SND_PAN_KEEP)
        sound->pan = wrap_angle(pan);
    write_volumes(s);
    voices_unlock();
}

static void pause(struct sound *sound)
{
    struct stream *s = stream_of(sound);

    if (sound->paused)
        return;
    voices_lock();
    sound->paused = true;
    for (int i = 0; i < s->voice_count; i++)
        voice_write_silence(stream_voice(s, i));
    voices_unlock();
}

static void resume(struct sound *sound)
{
    struct stream *s = stream_of(sound);

    if (!sound->paused)
        return;
    voices_lock();
    sound->paused = false;
    if (plays(s)) {
        write_pitch(s);
        for (int i = 0; i < s->voice_count; i++)
            voice_write_volume(stream_voice(s, i));
    }
    voices_unlock();
}

/* It is silent at once, and ends in a tick in which the disc and the transfers have done with it. */
static void stop(struct sound *sound, bool silence)
{
    (void)silence;
    set_volume_pan(sound, 0, 0);
    sound->stopping = true;
    cancel_reads(stream_of(sound));
    cancel_transfers(stream_of(sound));
}

static void set_modifier(struct sound *sound, s16 modifier)
{
    struct stream *s = stream_of(sound);

    sound->modifier = modifier;
    if (sound->paused)
        return;
    voices_lock();
    write_pitch(s);
    voices_unlock();
}

const struct sound_class stream_class = {
    .step = step, .stop = stop, .pause = pause, .resume = resume, .set_volume_pan = set_volume_pan,
    .set_modifier = set_modifier,
};

/* Setting up and closing */

static void free_memory(void)
{
    void **const parts[] = {(void **)&stream_memory.streams, (void **)&stream_memory.buffers,
                            (void **)&stream_memory.data, &data_buffer};

    for (size_t i = 0; i < COUNT_OF(parts); i++) {
        if (*parts[i])
            memory_free(*parts[i]);
        *parts[i] = NULL;
    }
    if (stream_memory.chip)
        snd_spu_free(stream_memory.chip, stream_memory.count * HALVES * stream_memory.half_bytes);
    stream_memory.chip = 0;
    stream_memory.count = 0;
}

static bool get_memory(s32 count, u32 buffer_bytes, bool with_data_buffer)
{
    struct stream_memory *m = &stream_memory;

    m->count = count;
    m->half_bytes = buffer_bytes / HALVES;
    m->streams = memory_alloc(count * sizeof *m->streams, MEMORY_STREAM_RECORDS, NULL);
    if (!m->streams) {
        report_error_with(ERR_NO_STREAM_MEMORY, count, sizeof *m->streams, 0, 0);
        return false;
    }
    m->buffers = memory_alloc(count * sizeof *m->buffers, MEMORY_STREAM_RECORDS, NULL);
    if (!m->buffers) {
        report_error(ERR_NO_BUFFER_RECORD);
        return false;
    }
    m->data = memory_alloc(count * buffer_bytes, MEMORY_STREAM_BUFFERS, NULL);
    if (!m->data) {
        report_error_with(ERR_NO_STREAM_BUFFERS, buffer_bytes, count, 0, 0);
        return false;
    }
    m->chip = snd_spu_alloc(count * buffer_bytes);
    if (!m->chip) {
        report_error(ERR_NO_STREAM_SPU_MEMORY);
        return false;
    }
    data_buffer = with_data_buffer ? memory_alloc(m->half_bytes, MEMORY_STREAM_BUFFERS, NULL) : NULL;
    if (with_data_buffer && !data_buffer) {
        report_error(ERR_NO_DATA_BUFFER);
        return false;
    }
    memset(m->streams, 0, count * sizeof *m->streams);
    memset(m->buffers, 0, count * sizeof *m->buffers);
    for (s32 i = 0; i < count; i++) {
        struct stream_buffer *b = &m->buffers[i];
        for (int half = 0; half < HALVES; half++) {
            /* The first halves of all buffers, then the second ones: one read can fill those of several
             * neighbors. */
            u32 place = (half * count + i) * m->half_bytes;
            b->halves[half].buffer = b;
            b->halves[half].data = m->data + place;
            b->halves[half].chip = m->chip + place;
        }
    }
    return true;
}

s32 snd_start_streaming(s32 count, s32 buffer_bytes, s32 spin, s32 with_data_buffer)
{
    s32 priority = module_options.stream_priority;
    bool ready;

    if (stream_memory.count) {
        report_error(ERR_STREAMING_ALREADY);
        return 0;
    }
    if (count < 1) {
        report_error_with(ERR_NO_STREAM_MEMORY, count, sizeof(struct stream), 0, 0);
        return 0;
    }
    count = min_s32(count, HANDLE_PLACE_MASK + 1);
    buffer_bytes = max_s32(buffer_bytes & ~(HALVES * HALF_UNIT - 1), HALVES * SMALLEST_HALF);
    sceCdSync(CD_SYNC_WAIT);
    if (!get_memory(count, buffer_bytes, with_data_buffer)) {
        free_memory();
        return 0;
    }
    ready = transfer_thread_start(priority);
    if (!ready)
        report_error(ERR_NO_TRANSFER_THREAD);
    if (ready && !disc_start(priority + 2, stream_memory.half_bytes / SECTOR_BYTES, spin, data_buffer)) {
        transfer_thread_end();
        ready = false;
    }
    if (!ready) {
        free_memory();
        return 0;
    }
    unused_files = NULL;
    for (int i = 0; i < QUEUED_FILES; i++)
        queue_give_back(&queued_files[i]);
    for (int i = 0; i <= NO_CHANNEL; i++)
        snd_set_buffer_range(i, 0, count - 1);
    tick_hold();
    sound_pool_set(SOUND_STREAM, stream_memory.streams, count, sizeof(struct stream));
    tick_release();
    return 1;
}

static bool any_stream_plays(void)
{
    for (s32 i = 0; i < stream_memory.count; i++)
        if (sound_plays(&stream_memory.streams[i].sound))
            return true;
    return false;
}

/* False if the driver was shut down while a call waited for the voice lock. */
static bool stop_streams(void)
{
    enum { ROUNDS = 5, ROUND_TICKS = 2 * TICKS_PER_SECOND };

    for (int round = 1; round <= ROUNDS && any_stream_plays(); round++) {
        enum voice_call call;
        tick_hold();
        call = voices_wait_for_lock();
        for (s32 i = 0; call != CALL_REFUSED && i < stream_memory.count; i++)
            if (sound_plays(&stream_memory.streams[i].sound))
                stop(&stream_memory.streams[i].sound, true);
        voices_end_call(call);
        tick_release();
        if (call == CALL_REFUSED)
            return false;
        for (int ticks = 0; ticks < ROUND_TICKS && any_stream_plays(); ticks++)
            tick_wait();
        if (round == ROUNDS - 1)
            disc_break_off();
    }
    return true;
}

void snd_stop_streams(void) { stop_streams(); }

void snd_end_streaming(void)
{
    if (!stream_memory.count)
        return;
    disc_end_data();
    if (!stop_streams() || !stream_memory.count)    /* another thread has done it meanwhile */
        return;
    disc_end();
    transfer_thread_end();
    tick_hold();
    /* While the voices are locked there is no tick that would end them. */
    for (s32 i = 0; i < stream_memory.count; i++)
        if (sound_plays(&stream_memory.streams[i].sound))
            finish(&stream_memory.streams[i]);
    sound_pool_set(SOUND_STREAM, NULL, 0, 0);
    tick_release();
    free_memory();
}

/* Commands */

static struct queued_file *new_queued(const struct queued_file *values)
{
    struct queued_file *q = unused_files;

    if (q) {
        unused_files = q->next;
        *q = *values;
        q->next = NULL;
    }
    return q;
}

/* Puts a file behind all others of a stream. */
static bool queue_file(struct stream *s, struct queued_file left, struct queued_file right)
{
    struct queued_file **end = &s->queue, *first, *second = NULL;

    left.has_right = left.has_right && s->channel_count > 1;
    first = new_queued(&left);
    if (first && left.has_right) {
        second = new_queued(&right);
        if (!second) {
            queue_give_back(first);
            first = NULL;
        }
    }
    if (!first)
        return false;
    first->next = second;
    while (*end)
        end = &(*end)->next;
    *end = first;
    return true;
}

static u8 medium_of_flags(u32 flags)
{
    return flags & SND_STREAM_IN_IOP ? MEDIUM_IOP : flags & SND_STREAM_IN_MAIN ? MEDIUM_MAIN : MEDIUM_DISC;
}

static u32 start_stream(const struct queued_file *left, const struct queued_file *right, s32 volume, s32 pan,
                        s32 channel)
{
    struct stream *s = stream_of(sound_take_place(SOUND_STREAM));
    struct stream_file *f;
    size_t head = sizeof s->sound;

    if (!s)
        return 0;
    memset((u8 *)s + head, 0, sizeof *s - head);
    memset(s->parts, FULL_VOLUME, sizeof s->parts);
    s->sound.channel = channel;
    s->files[0].stream = s->files[1].stream = s;
    f = present_file(s);
    s->channel_count = left->has_right ? 2 : 1;
    if (!buffers_take(f, s->channel_count))
        return 0;
    if (!fit_voices(s, s->channel_count)) {
        while (s->voice_count > 0)
            voice_free(stream_voice(s, --s->voice_count));
        file_give_back(f);
        return 0;
    }
    s->twin = left->flags & SND_STREAM_TWO_VOICES && !left->has_right && add_voice(s);
    s->not_ahead = left->flags & SND_STREAM_NOT_AHEAD;
    s->own_volumes = left->flags & SND_STREAM_OWN_VOLUME;
    s->sound.volume = s->sound.ramp_base = volume * FULL_VOLUME >> 10;
    s->sound.pan = pan == SND_PAN_OF_BANK || pan == SND_PAN_KEEP ? 0 : pan;
    s->sound.paused = left->flags & SND_STREAM_CUED;
    set_file(f, left, medium_of_flags(left->flags));
    if (left->has_right)
        set_channel(f->buffers->next, right);
    sound_new_handle(&s->sound);
    sound_enter(&s->sound);
    file_load(f);
    return s->sound.handle;
}

static u32 start_stream_of_call(const struct queued_file *left, const struct queued_file *right, s32 volume,
                                s32 pan, s32 channel)
{
    enum voice_call call = voices_wait_for_lock();
    u32 handle = call == CALL_REFUSED ? 0 : start_stream(left, right, volume, pan, channel);

    voices_end_call(call);
    return handle;
}

static u32 play_stream(const struct queued_file *left, const struct queued_file *right, s32 volume, s32 pan,
                       s32 channel, u32 behind)
{
    struct stream *s = behind ? find_stream(behind) : NULL;
    struct queued_file file = *left;

    if (!s)
        return behind && left->flags & SND_STREAM_ONLY_QUEUE
                   ? 0 : start_stream_of_call(left, right, volume, pan, channel);
    s->not_ahead |= !!(left->flags & SND_STREAM_NOT_AHEAD);
    s->own_volumes |= !!(left->flags & SND_STREAM_OWN_VOLUME);
    if (!(left->flags & SND_STREAM_OWN_VOLUME))
        file.volume = file.pan = -1;
    return queue_file(s, file, *right);
}

u32 snd_play_stream(u32 place_1, u32 place_2, s32 offset_1, s32 offset_2, s32 volume, s32 pan, s32 channel,
                    u32 behind, s32 tag, u32 flags)
{
    const struct queued_file right = {.place = place_2, .offset = offset_2};
    struct queued_file left = {.place = place_1,
                               .offset = offset_1,
                               .has_right = place_2 != 0,
                               .volume = volume,
                               .pan = pan,
                               .flags = flags};
    u32 result;

    left.tag = tag;
    if (!stream_memory.count) {
        report_error(ERR_NOT_STREAMING);
        return 0;
    }
    tick_hold();
    result = play_stream(&left, &right, volume, pan, channel, behind);
    tick_release();
    return result;
}

static struct sound_change begin_change(u32 handle)
{
    if (find_stream(handle))
        return sound_begin_change(handle);
    tick_hold();
    return (struct sound_change){.sound = NULL};
}

void snd_pause_stream(u32 handle)
{
    struct sound_change change = begin_change(handle);

    if (change.sound)
        pause(change.sound);
    sound_end_change(change);
}

void snd_continue_stream(u32 handle)
{
    struct sound_change change = begin_change(handle);

    if (change.sound)
        resume(change.sound);
    sound_end_change(change);
}

void snd_stop_stream(u32 handle)
{
    struct sound_change change = begin_change(handle);

    if (change.sound)
        stop(change.sound, true);
    sound_end_change(change);
}

void snd_pause_streams(void)
{
    enum voice_call call;

    tick_hold();
    call = any_stream_plays() ? voices_wait_for_lock() : CALL_GOES_ON;
    for (s32 i = 0; call != CALL_REFUSED && i < stream_memory.count; i++)
        if (sound_plays(&stream_memory.streams[i].sound))
            pause(&stream_memory.streams[i].sound);
    voices_end_call(call);
    tick_release();
}

void snd_set_stream_volume_pan(u32 handle, s32 volume, s32 pan)
{
    struct sound_change change = begin_change(handle);

    if (change.sound)
        set_volume_pan(change.sound, volume, pan);
    sound_end_change(change);
}

s32 snd_stream_files_left(u32 handle)
{
    struct stream *s;
    s32 count = 0;

    tick_hold();
    s = find_stream(handle);
    if (s) {
        /* A file counts as playing from the tick after the one it was started in. */
        count = !plays(s) || s->sound.paused || s->file_begun_at == tick_count;
        count += next_file(s)->state != FILE_NONE;
        for (const struct queued_file *q = s->queue; q; q = q->next)
            count++;
    }
    tick_release();
    return count;
}

s32 snd_has_stream_begun(u32 handle)
{
    const struct stream *s = find_stream(handle);
    return s ? s->has_begun : -1;
}

/* Times in 1/1024ths of a second */

static u32 time_of_samples(u32 samples, u32 rate)
{
    return rate ? samples / rate * 1024 + samples % rate * 1024 / rate : 0;
}

static u32 length_of(struct stream *s)
{
    const struct stream_file *f = present_file(s);
    return time_of_samples(f->size / BLOCK * BLOCK_SAMPLES, f->rate);
}

static u32 position_of(struct stream *s)
{
    enum { BLOCK_HEAD = 4 };            /* as many samples as bytes, in the original's count */
    const struct stream_file *f = present_file(s);
    u32 bytes = f->state == FILE_PLAYING ? f->buffers->played : 0;
    u32 samples = bytes / BLOCK * BLOCK_SAMPLES + max_s32(bytes % BLOCK - BLOCK_HEAD, 0) * 2;

    return time_of_samples(samples, f->rate);
}

u32 snd_stream_length(u32 handle)
{
    struct stream *s = find_stream(handle);
    return s ? length_of(s) : 0;
}

u32 snd_stream_position(u32 handle)
{
    struct stream *s;
    u32 position;

    tick_hold();
    s = find_stream(handle);
    position = s ? position_of(s) : 0;
    tick_release();
    return position;
}

u32 snd_stream_time_left(u32 handle)
{
    struct stream *s;
    u32 left = 0;

    tick_hold();
    s = find_stream(handle);
    if (s && !present_file(s)->loop)
        left = length_of(s) - position_of(s);
    tick_release();
    return left;
}

static void set_for_later(s16 *own_volume, s16 *own_pan, s32 volume, s32 pan)
{
    if (volume != SND_VOLUME_KEEP)
        *own_volume = volume;
    if (pan != SND_PAN_KEEP)
        *own_pan = pan;
}

void snd_set_stream_part(u32 handle, s32 tag, s32 volume, s32 pan)
{
    struct sound_change change = begin_change(handle);
    struct stream *s = change.sound ? stream_of(change.sound) : NULL;

    if (!s) {
        /* nothing */
    } else if (present_file(s)->interleaved) {
        if (tag < 0 || tag >= STREAM_PARTS) {
            sound_end_change(change);
            return;
        }
        s->parts[tag] = volume * FULL_VOLUME >> 10;
        voices_lock();
        write_volumes(s);
        voices_unlock();
    } else if (s->own_volumes) {
        struct stream_file *next = next_file(s);
        if (tag == present_file(s)->tag || tag == -1)
            set_volume_pan(&s->sound, volume, pan);
        if (next->state != FILE_NONE && (tag == next->tag || tag == -1))
            set_for_later(&next->volume, &next->pan, volume, pan);
        for (struct queued_file *q = s->queue; q; q = q->next)
            if (tag == q->tag || tag == -1)
                set_for_later(&q->volume, &q->pan, volume, pan);
    }
    sound_end_change(change);
}
