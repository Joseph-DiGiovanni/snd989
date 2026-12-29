/* SPDX-License-Identifier: MIT
 *
 * Streams as sounds: starting and ending them, their voices, and the commands. */
#include "stream.h"

#include "error.h"
#include "interrupts.h"
#include "iop.h"
#include "memory.h"
#include "module.h"
#include "ramp.h"
#include "thread.h"
#include "tick.h"

enum { FILE_HEAD = 48, BLOCK = 16, BLOCK_SAMPLES = 28 };
enum { STREAM_ADSR1 = 0x080F };         /* an attack of a few samples, not to click */
enum { FIRST_LOOP_ADDRESS = 0x5000 };   /* below all of the driver's samples, while there is no other */
enum { SMALLEST_HALF = 4096, HALF_UNIT = 2048 };
enum { QUEUED_FILES = 64 };
enum { CHANGE_TICKS = 10 };             /* a voice that changes halves sooner is not believed */
enum { MOST_EARLY_TICKS = 8 };
/* The envelope of a voice tells of its end once so many bytes have been played. One that does not get so far
 * is waited for until all has been in the chip for so many ticks. */
enum { PLAYED_BYTES = 32, MOST_IDLE_TICKS = 120 };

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

/* The same for a command that changes how the stream sounds: when another thread has the voices locked, that
 * has to wait. */
static struct stream *find_stream_to_change(u32 handle)
{
    struct stream *s = find_stream(handle);

    if (s && voices_wait_for_lock())
        s = voices_closing() ? NULL : find_stream(handle);
    return s;
}

/* Voices */

static struct voice *file_voice(const struct stream_file *f, int i) { return &voices[f->voices[i]]; }

/* The second voice of a file of one channel comes after the first. */
static struct voice *twin_voice(const struct stream_file *f) { return file_voice(f, 1); }

struct voice *voice_of_buffer(const struct stream_buffer *b)
{
    int i = 0;

    for (const struct stream_buffer *other = b->file->buffers; other != b; other = other->next)
        i++;
    return file_voice(b->file, i);
}

static void write_loop_address(const struct voice *v, u32 chip)
{
    sceSdSetAddr(SD_LSAX | voice_entry(v), chip);
}

void stream_set_loop_address(const struct stream_buffer *b, u32 chip)
{
    const struct stream_file *f = b->file;

    if (f->stream->twin)
        write_loop_address(twin_voice(f), chip);
    write_loop_address(voice_of_buffer(b), chip);
}

static bool add_voice(struct stream_file *f)
{
    struct voice *v;

    if (f->voice_count == VOICES)
        return false;
    voices_lock();
    v = voice_allocate(f->stream->sound.channel, PRIORITY_KEPT);
    if (v) {
        v->state = VOICE_STREAM;
        v->owner = &f->stream->sound;
        f->voices[f->voice_count++] = voice_number(v);
    }
    voices_unlock();
    return v;
}

static void drop_voices(struct stream_file *f, int rest)
{
    voices_lock();
    while (f->voice_count > rest)
        voice_let_go(file_voice(f, --f->voice_count));
    voices_unlock();
}

/* For those that have never sounded */
static void free_voices(struct stream_file *f)
{
    voices_lock();
    while (f->voice_count > 0)
        voice_free(file_voice(f, --f->voice_count));
    voices_unlock();
}

/* The next file of a queue plays on with the voices of the one before it. */
static void hand_voices_over(struct stream_file *from, struct stream_file *to)
{
    memcpy(to->voices, from->voices, from->voice_count);
    to->voice_count = from->voice_count;
    from->voice_count = 0;
}

/* A file may have more channels or fewer than the one before it. */
static bool fit_voices(struct stream_file *f, int count)
{
    drop_voices(f, count);
    while (f->voice_count < count)
        if (!add_voice(f))
            return false;
    return true;
}

/* Volume and pitch */

static void compute_pair(const struct stream_file *f, const struct stream_buffer *b, struct voice *v)
{
    const struct stream *s = f->stream;
    const struct stream_part *part = &s->parts[b->part];
    s32 level = LEVEL_UNIT * volume_square(s->sound.volume) * volume_square(b->volume) / FULL_VOLUME;

    level = level * volume_square(part->volume) / FULL_VOLUME;
    volume_set_pair(&v->pair, level, s->sound.pan + b->pan + part->pan);
    if (s->twin) {
        struct voice *twin = twin_voice(f);
        twin->pair.left = v->pair.right;
        twin->pair.right = v->pair.left;
    }
}

static void write_volumes(struct stream *s)
{
    const struct stream_file *f = present_file(s);
    int i = 0;

    if (f->state != FILE_PLAYING)
        return;                         /* its voices are silent as they are */
    for (struct stream_buffer *b = f->buffers; b && i < f->voice_count; b = b->next, i++) {
        struct voice *v = file_voice(f, i);
        compute_pair(f, b, v);
        if (s->sound.paused)
            continue;
        voice_write_volume(v);
        if (s->twin) {
            /* The same two values, in the same order, for the other sides */
            const struct voice *twin = twin_voice(f);
            sceSdSetParam(SD_VOLR | voice_entry(twin), volume_register(twin->pair.right, twin->channel));
            sceSdSetParam(SD_VOLL | voice_entry(twin), volume_register(twin->pair.left, twin->channel));
        }
    }
}

/* The rate of the file, moved by the pitch modifier in 1/128ths of a semitone */
static u16 file_pitch(const struct stream_file *f)
{
    enum { UP = 69432, ONE = 0x10000 };         /* a semitone */
    u32 pitch = pitch_of_rate(f->rate);
    s32 modifier = f->stream->sound.modifier;

    if (!modifier)
        return pitch;
    for (s32 i = abs_s32(modifier) / 128; i > 0; i--)
        pitch = modifier > 0 ? pitch * UP / ONE : pitch * ONE / UP;
    if (modifier > 0)
        return pitch + (pitch * UP / ONE - pitch) * (modifier % 128) / 128;
    return pitch - (pitch - pitch * ONE / UP) * (-modifier % 128) / 128;
}

static void write_pitch(const struct stream_file *f)
{
    u16 pitch = file_pitch(f);

    for (int i = 0; i < f->voice_count; i++)
        voice_write_pitch_value(file_voice(f, i), pitch);
}

/* After a pause, or a wait of voices that have begun already */
static void let_sound(const struct stream_file *f)
{
    write_pitch(f);
    for (int i = 0; i < f->voice_count; i++)
        voice_write_volume(file_voice(f, i));
}

/* Playing a file */

static void start_voice(const struct stream_buffer *b, struct voice *v, bool silent)
{
    u16 entry = voice_entry(v);

    if (silent)
        voice_write_volume_pair(v, 0, 0);
    else
        voice_write_volume(v);
    voice_join_dry_mix(v);
    voice_write_pitch_value(v, silent ? 0 : file_pitch(b->file));
    write_loop_address(v, FIRST_LOOP_ADDRESS);
    sceSdSetAddr(SD_SSA | entry, b->halves[0].chip + b->head);
    sceSdSetParam(SD_ADSR1 | entry, STREAM_ADSR1);
    sceSdSetParam(SD_ADSR2 | entry, STEADY_ADSR2);
    voice_queue_key_on(v, b->file->reverb);
}

/* Starts all voices of a file. How much of it has been played is not changed. */
static void start_voices(struct stream_file *f, bool silent)
{
    const struct stream *s = f->stream;
    int i = 0;

    for (struct stream_buffer *b = f->buffers; b; b = b->next, i++) {
        struct voice *v = file_voice(f, i);
        /* The signs of a voice's volumes go by those it had before, and here there is no before. */
        v->pair = (struct volume_pair){0, 0};
        compute_pair(f, b, v);
        if (s->twin)
            start_voice(b, twin_voice(f), silent);
        start_voice(b, v, silent);
        b->watched = false;
    }
}

void stream_give_up_twin(struct stream *s)
{
    struct stream_file *f = present_file(s);

    if (s->twin) {
        report_error(ERR_TWO_VOICES_OF_MANY);
        s->twin = false;
        voices_lock();
        if (f->state == FILE_PLAYING)
            drop_voices(f, 1);
        else
            voice_free(file_voice(f, --f->voice_count));        /* it does not sound, or not any more */
        voices_unlock();
    }
}

/* For a thread that holds the tick. A stop ends it: what gives the voices free may come only after that. */
static void wait_for_unlock(const struct stream *s)
{
    tick_release();
    while (voices_are_locked() && !stream_is_ending(s))
        wait_a_little();
    tick_hold_inside();
}

bool stream_take_voices(struct stream_file *f)
{
    struct stream *s = f->stream;

    if (f->voice_count < f->channel_count && voices_are_locked())
        wait_for_unlock(s);
    /* One that has been loaded while the file before it plays has none yet, and ends the stream. */
    if (f->voice_count && fit_voices(f, f->channel_count + s->twin))
        return true;
    report_error_with(ERR_FILE_VOICES, f->channel_count, 0, 0, 0);
    free_voices(f);
    return false;
}

static void note_start(struct stream_file *f)
{
    for (struct stream_buffer *b = f->buffers; b; b = b->next) {
        b->playing_half = 0;
        b->last_address = b->last_seen = b->halves[0].chip + b->head;
        b->played = 0;
        b->changed_at = 0;
        b->early_ticks = 0;
        b->seen_incomplete = false;
    }
    f->stream->has_begun = true;
    f->stream->settled = false;
}

static void set_own_volume(struct stream *s, const struct stream_file *f)
{
    if (!s->own_volumes)
        return;
    s->sound.volume = f->buffers->file_volume;
    s->sound.pan = wrap_angle(f->buffers->file_pan);
}

/* False when there are not enough voices for the file. */
static bool start_file(struct stream_file *f)
{
    struct stream *s = f->stream;

    if (!stream_take_voices(f))
        return false;
    set_own_volume(s, f);
    voices_lock();
    f->state = FILE_PLAYING;
    if (s->twin)
        f->buffers->pan = LEFT_PAN;
    start_voices(f, s->sound.paused);
    note_start(f);
    voices_unlock();
    return true;
}

/* A file behind a VPK has voices of its own, that begin without a sound as soon as they can. How loud they
 * are to be is settled here, and what the game sets until their turn does not reach them. A volume of the
 * file's own is the stream's from here on, although the registers of the present file do not show it until
 * something else writes them. The original does so. */
static void prepare_file(struct stream_file *f)
{
    set_own_volume(f->stream, f);
    voices_lock();
    f->state = FILE_READY;
    start_voices(f, true);
    voices_unlock();
}

static void let_file_play(struct stream_file *f)
{
    voices_lock();
    f->state = FILE_PLAYING;
    let_sound(f);
    note_start(f);
    voices_unlock();
}

/* The original takes the last piece of a pair that fits into one half for the sign to start, without a look
 * at whose turn it is. One that waits behind another pair so starts the voices of that a second time, from
 * the beginning of what is in the chip by then, and does not start in its own turn, unless one more of its
 * kind comes behind it. */
static bool spoils_present_pair(const struct stream_file *f)
{
    return f->channel_count == 2 && f->buffers->total <= stream_memory.half_bytes;
}

/* A stream that waits for a file need not wait for the tick as well. */
void stream_piece_arrived(struct stream_file *f)
{
    struct stream *s = f->stream;
    struct stream_file *present = present_file(s);

    if (f->state != FILE_LOADING || stream_is_ending(s) || !file_is_loaded(f))
        return;
    if (f == present) {
        if (!start_file(f))
            s->sound.stopping = true;
        return;
    }
    /* So the original says of a short file that is no pair, though it is not the present one that has begun. */
    s->has_begun |= (f->channel_count == 1 || f->interleaved) && f->buffers->total <= stream_memory.half_bytes;
    if (f->voice_count) {
        prepare_file(f);
    } else if (spoils_present_pair(f)) {
        f->state = FILE_SPENT;
        if (present->state == FILE_SPENT) {
            start_file(present);        /* it has its voices, and gets to play after all */
        } else if (present->state == FILE_PLAYING || (present->state == FILE_LOADING && present->voice_count)) {
            set_own_volume(s, present);
            voices_lock();
            start_voices(present, s->sound.paused);
            /* The original forgets the other side, and that the first may have been in its second half. */
            present->buffers->last_address = present->buffers->halves[0].chip + present->buffers->head;
            voices_unlock();
        }
    }
}

enum voice_news { VOICE_GOES_ON, VOICE_HAS_ENDED, VOICE_IS_LOST };

/* The voice is not where it can be, or its data does not come: the whole stream ends. */
static enum voice_news lost_voice(enum snd_error error, u32 handle, u32 place)
{
    report_error_with(error, handle, place, 0, 0);
    return VOICE_IS_LOST;
}

/* The channels of a VPK after the first one, which alone tells when the file ends and
 * a piece is to be sent */
static bool is_follower(const struct stream_buffer *b)
{
    return b->file->interleaved && b != b->file->buffers;
}

/* One that has been started again counts as ended, too, if its old sound is over before the key-on. */
static bool is_silent(const struct stream_buffer *b)
{
    return !sceSdGetParam(SD_ENVX | voice_entry(voice_of_buffer(b)));
}

/* Whether a voice has come to the end of the file */
static enum voice_news watch_end(const struct stream_buffer *b)
{
    bool has_ended = b->last_in_chip && b->played > PLAYED_BYTES && !is_follower(b) && is_silent(b);
    return has_ended ? VOICE_HAS_ENDED : VOICE_GOES_ON;
}

/* Counts the way since the last look. The original goes by the half that the voice was believed to be in, so
 * that the distance between two halves gets into it while a change is not believed yet. */
static void count_way(struct stream_buffer *b, u32 address)
{
    u32 half_bytes = stream_memory.half_bytes;
    int last_half = b->last_address < b->halves[0].chip || b->last_address >= b->halves[0].chip + half_bytes;

    if (last_half == b->playing_half)
        b->played += address - b->last_address;
    else
        b->played += b->halves[last_half].chip + half_bytes - b->last_address + address
                     - b->halves[b->playing_half].chip;
    b->last_address = b->last_seen = address;
}

/* A voice that has been started leads to the first half until it is known to play. */
static void lead_on(const struct stream *s, struct stream_buffer *b)
{
    if (!b->watched && b->total > stream_memory.half_bytes) {
        write_loop_address(voice_of_buffer(b), b->halves[1].chip);
        if (s->twin)
            write_loop_address(twin_voice(b->file), b->halves[1].chip);     /* here it comes second */
    }
    b->watched = true;
}

/* Notes how far the voice of a buffer is, and has the half it has left filled again. */
static enum voice_news watch_place(struct stream *s, struct stream_buffer *b)
{
    u16 entry = voice_entry(voice_of_buffer(b));
    u32 address = sceSdGetAddr(SD_NAX | entry), end = b->halves[1].chip + stream_memory.half_bytes;
    /* What lies between the two halves are first halves of other buffers. A voice that runs through them, as
     * no jump was at the end of its own, counts as in its first half. */
    int half = address >= b->halves[1].chip;
    bool looks_at_end = b->last_in_chip && !is_follower(b);
    bool was_incomplete = b->seen_incomplete;

    /* The original only notes the end of a VPK for its first channel. */
    b->seen_incomplete |= !b->last_in_chip || is_follower(b);
    if (address < b->halves[0].chip || address >= end) {
        if (b->played && was_incomplete)
            return lost_voice(ERR_STREAM_OUTSIDE, s->sound.handle, address);
        if (b != b->file->buffers && ++b->early_ticks > MOST_EARLY_TICKS)
            return lost_voice(ERR_STREAM_OUTSIDE_AT_START, s->sound.handle, 0);
        b->playing_half = 0;
        count_way(b, b->last_in_chip && b->played > PLAYED_BYTES ? min_u32(address, end) : b->halves[0].chip);
        lead_on(s, b);
        return VOICE_GOES_ON;
    }
    lead_on(s, b);
    if (half != b->playing_half) {
        if (looks_at_end || !b->changed_at || tick_count - b->changed_at > CHANGE_TICKS) {
            b->changed_at = tick_count;
            b->playing_half = half;
            count_way(b, address);
            return file_refill(b, half ^ 1) ? VOICE_GOES_ON : lost_voice(ERR_STREAM_LATE, 0, 0);
        }
        /* The original forgets these ticks for the first channel. */
        if (b != b->file->buffers && ++b->early_ticks > MOST_EARLY_TICKS)
            return lost_voice(ERR_STREAM_TOO_FAST, s->sound.handle, 0);
    } else if (address < b->last_seen && !looks_at_end) {
        /* A voice goes back within its half where a file goes round in it, and when it has ended. The original
         * does not allow the latter to a follower. Unless the first one has ended since it was looked at. */
        if (b->last_in_chip && b->file->buffers->played > PLAYED_BYTES && is_silent(b->file->buffers))
            return VOICE_HAS_ENDED;
        return lost_voice(ERR_STREAM_BACKWARDS, s->sound.handle, 0);
    }
    count_way(b, address);
    return VOICE_GOES_ON;
}

/* Whether a voice does not get on although all is there */
static enum voice_news watch_idle(const struct stream *s, struct stream_buffer *b, bool has_played)
{
    if (!b->last_in_chip || is_follower(b) || has_played || ++b->idle_ticks <= MOST_IDLE_TICKS)
        return VOICE_GOES_ON;
    printf("989snd: a voice of stream %08x does not play\n", s->sound.handle);
    return VOICE_IS_LOST;
}

/* A VAG that loops goes round by itself. It only ends when it is all in one half and has an end mark in its
 * data that silences the voice, and then plays again from its beginning, up to that mark. The original does
 * not find the beginning again and reads behind the file. */
static void play_again(struct stream_file *f)
{
    voices_lock();
    start_voices(f, f->stream->sound.paused);
    note_start(f);
    voices_unlock();
}

static void watch_file(struct stream *s)
{
    struct stream_file *f = present_file(s);

    /* The key-on is written in the first tick after that at the latest, and the voice is at its place by the
     * second. */
    if (!s->settled) {
        s->settled = true;
        return;
    }
    /* The ends come first: no piece is sent any more for a pair of which one file has ended. */
    enum voice_news news = VOICE_GOES_ON;
    for (struct stream_buffer *b = f->buffers; b && news == VOICE_GOES_ON; b = b->next)
        news = watch_end(b);
    if (news == VOICE_HAS_ENDED)
        lead_on(s, f->buffers);         /* as the original does; it matters only to voices just started again */
    for (struct stream_buffer *b = f->buffers; b && news == VOICE_GOES_ON; b = b->next) {
        bool has_played = b->played > PLAYED_BYTES;
        news = watch_place(s, b);
        if (news == VOICE_GOES_ON)
            news = watch_idle(s, b, has_played);
    }
    if (news == VOICE_GOES_ON)
        return;
    if (news == VOICE_HAS_ENDED && f->loop && !f->interleaved) {
        play_again(f);
        return;
    }
    /* One that is given up counts as playing until nothing of it is under way: a ramp goes on so long. */
    if (news == VOICE_IS_LOST)
        s->sound.stopping = true;
    else
        f->state = FILE_ENDED;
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

/* What a file of the scale of games has as its own volume; one above the full volume turns over. */
static s8 own_volume(s32 volume) { return volume * FULL_VOLUME >> 10; }

static void set_file(struct stream_file *f, const struct queued_file *q, u8 medium)
{
    const struct stream *s = f->stream;

    f->loop = q->flags & SND_STREAM_LOOP;
    f->reverb = q->flags & SND_STREAM_REVERB;
    f->ignore_errors = q->flags & (SND_STREAM_IGNORE_ERRORS | SND_STREAM_IGNORE_ERRORS_2);
    f->endless = false;
    f->medium = medium;
    f->channel_count = q->has_right ? 2 : 1;
    f->tag = q->tag;
    if (s->own_volumes) {
        f->buffers->file_volume = own_volume(q->volume);
        f->buffers->file_pan = q->pan;
    } else {
        /* A file that gets the flag may still come to the queue before the turn of this one. */
        f->buffers->file_volume = s->sound.volume;
        f->buffers->file_pan = s->sound.pan;
    }
    set_channel(f->buffers, q);
}

/* Loads the first file that waits, if there are buffers for it. Where there are no voices that it could take
 * over it needs one of its own. If there is none it is not loaded, and the result is false. */
static bool load_queued(struct stream *s, struct stream_file *f, bool own_voice)
{
    const struct queued_file *q = s->queue;

    if (!q || !buffers_take(f, q->has_right ? 2 : 1))
        return true;
    if (own_voice && !add_voice(f)) {
        file_give_back(f);
        return false;
    }
    set_file(f, queue_take(s), s->files[s->present].medium);
    if (f->channel_count == 2)
        set_channel(f->buffers->next, queue_take(s));
    file_load(f);
    return true;
}

/* The step of a tick */

static void end_voices(struct stream_file *f, bool silence)
{
    if (silence && f->stream->twin && f->voice_count == 2)
        voice_write_silence(twin_voice(f));     /* before the other one, as at the start */
    if (silence)
        for (int i = 0; i < f->voice_count - f->stream->twin; i++)
            voice_write_silence(file_voice(f, i));
    drop_voices(f, 0);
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

/* One that has not come to its end by itself is silenced before the key-off. */
static void finish(struct stream *s, bool silence)
{
    end_voices(present_file(s), silence);
    end_voices(next_file(s), silence);
    file_give_back(present_file(s));
    file_give_back(next_file(s));
    while (s->queue)
        queue_take(s);
    sound_end(&s->sound);
}

/* What is under way for the next file does not hold up the end. */
static void end_stream(struct stream *s)
{
    s->sound.stopping = true;
    cancel_reads(s);
    cancel_transfers(s);
    if (file_is_quiet(present_file(s)))
        finish(s, true);
}

/* The present file has ended and nothing of it is under way: goes on to the next. */
static void change_files(struct stream *s)
{
    struct stream_file *f = present_file(s), *next = next_file(s);
    bool own_voices = f->interleaved;

    if (f->loop && f->interleaved && f->size) {
        file_reload(f);
        return;
    }
    file_give_back(f);
    if (next->state == FILE_NONE) {
        if (!s->queue) {
            finish(s, false);
            return;
        }
        /* They die away from here on, and the next file's voice is looked for among the others. */
        if (own_voices)
            drop_voices(f, 0);
        if (!load_queued(s, next, own_voices)) {
            s->sound.stopping = true;
            finish(s, false);
            return;
        }
    }
    s->present ^= 1;
    if (own_voices)
        s->channel_count = 1;           /* until it turns out to be a VPK */
    else
        hand_voices_over(f, next);
    if (next->state == FILE_READY)
        let_file_play(next);
    drop_voices(f, 0);
}

static bool step(struct sound *sound)
{
    struct stream *s = stream_of(sound);
    struct stream_file *f = present_file(s), *next = next_file(s);
    bool has_voice = true;

    if (stream_is_ending(s)) {
        end_stream(s);
        return false;
    }
    if (f->state == FILE_PLAYING && !sound->paused) {
        watch_file(s);
        if (sound->stopping) {
            end_stream(s);
            return false;
        }
    }
    if (f->state == FILE_ENDED && file_is_quiet(f)) {
        change_files(s);
        if (!sound_plays(sound) || stream_is_ending(s))
            return false;
        f = present_file(s);
        next = next_file(s);
    }
    if (f->state == FILE_NONE)
        has_voice = load_queued(s, f, !f->voice_count);
    else if (next->state == FILE_NONE && !s->not_ahead && !f->reads_header)
        load_queued(s, next, f->interleaved);
    if (!has_voice || (f->state == FILE_LOADING && file_is_loaded(f) && !start_file(f)))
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
    const struct stream_file *f = present_file(stream_of(sound));

    if (sound->paused)
        return;
    voices_lock();
    sound->paused = true;
    for (int i = 0; i < f->voice_count; i++)
        voice_write_silence(file_voice(f, i));
    voices_unlock();
}

static void resume(struct sound *sound)
{
    struct stream *s = stream_of(sound);

    if (!sound->paused)
        return;
    voices_lock();
    sound->paused = false;
    if (plays(s))
        let_sound(present_file(s));
    voices_unlock();
}

/* It is silent at once, and ends in a tick in which the disc and the transfers have done with it. */
static void stop(struct sound *sound, bool silence)
{
    (void)silence;
    ramp_end_volume(sound);
    set_volume_pan(sound, 0, 0);
    sound->stopping = true;
    cancel_reads(stream_of(sound));
    cancel_transfers(stream_of(sound));
}

static void set_modifier(struct sound *sound, s16 modifier)
{
    const struct stream *s = stream_of(sound);

    sound->modifier = modifier;
    if (sound->paused || !plays(s))
        return;
    voices_lock();
    write_pitch(&s->files[s->present]);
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
    tick_hold_inside();
    sound_pool_set(SOUND_STREAM, stream_memory.streams, count, sizeof(struct stream));
    voices_forget_paused();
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

void snd_stop_streams(void)
{
    enum { ROUNDS = 5, ROUND_TICKS = 2 * TICKS_PER_SECOND };

    for (int round = 1; round <= ROUNDS && any_stream_plays(); round++) {
        tick_hold_inside();
        if (!voices_get_ready()) {
            tick_release();
            return;
        }
        for (s32 i = 0; i < stream_memory.count; i++)
            if (sound_plays(&stream_memory.streams[i].sound))
                stop(&stream_memory.streams[i].sound, true);
        tick_release();
        for (int ticks = 0; ticks < ROUND_TICKS && any_stream_plays(); ticks++)
            tick_wait();
        if (round == ROUNDS - 1)
            disc_break_off();
    }
    if (any_stream_plays())
        printf("989snd: some streams do not come to an end\n");
}

void snd_end_streaming(void)
{
    if (!stream_memory.count)
        return;
    disc_end_data();
    snd_stop_streams();
    disc_end();
    transfer_thread_end();
    tick_hold_inside();
    /* While the voices are locked there is no tick that would end them. */
    for (s32 i = 0; i < stream_memory.count; i++)
        if (sound_plays(&stream_memory.streams[i].sound))
            finish(&stream_memory.streams[i], true);
    voices_forget_streams();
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

    const bool with_right = left.has_right && s->channel_count > 1;

    /* The files of a pair behind a VPK, whose voices they can not have, play one after the other. */
    left.has_right = with_right && !present_file(s)->interleaved;
    if (with_right && !left.has_right) {
        u32 place = right.place;
        u16 offset = right.offset;
        right = left;
        right.place = place;
        right.offset = offset;
    }
    first = new_queued(&left);
    if (first && with_right) {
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
    if (flags & SND_STREAM_RING_IN_IOP)
        return MEDIUM_FEED;
    if (flags & SND_STREAM_RING_MAIN_CONTROL)
        return MEDIUM_FEED_TOLD_BY_MAIN;
    if (flags & SND_STREAM_RING_IN_MAIN)
        return MEDIUM_FEED_IN_MAIN;
    return flags & SND_STREAM_IN_IOP ? MEDIUM_IOP : flags & SND_STREAM_IN_MAIN ? MEDIUM_MAIN : MEDIUM_DISC;
}

static u32 start_stream(const struct queued_file *left, const struct queued_file *right, s32 volume, s32 pan,
                        s32 channel)
{
    struct stream *s = stream_of(sound_find_place(SOUND_STREAM));
    struct stream_file *f;
    size_t head = sizeof s->sound;

    if (!s)
        return 0;
    memset((u8 *)s + head, 0, sizeof *s - head);
    for (int i = 0; i < STREAM_PARTS; i++)
        s->parts[i].volume = FULL_VOLUME;
    s->sound.channel = channel;
    s->files[0].stream = s->files[1].stream = s;
    f = present_file(s);
    s->channel_count = left->has_right ? 2 : 1;
    if (!buffers_take(f, s->channel_count))
        return 0;
    if (!fit_voices(f, s->channel_count)) {
        free_voices(f);
        file_give_back(f);
        return 0;
    }
    /* Until here voices of the stream before, which may still die away, go by its pause. */
    sound_clear(&s->sound);
    s->sound.channel = channel;
    s->twin = left->flags & SND_STREAM_TWO_VOICES && !left->has_right && add_voice(f);
    s->not_ahead = left->flags & SND_STREAM_NOT_AHEAD;
    s->own_volumes = left->flags & SND_STREAM_OWN_VOLUME;
    s->sound.volume = volume * FULL_VOLUME >> 10;
    s->sound.pan = pan == SND_PAN_OF_BANK || pan == SND_PAN_KEEP ? 0 : pan;
    s->sound.paused = left->flags & SND_STREAM_CUED;
    set_file(f, left, medium_of_flags(left->flags));
    f->buffers->file_pan = s->sound.pan;
    f->endless = left->flags & SND_STREAM_ENDLESS;      /* which only the first file can be */
    if (left->has_right)
        set_channel(f->buffers->next, right);
    sound_new_handle(&s->sound);
    sound_enter(&s->sound);
    file_load(f);
    return s->sound.handle;
}

static u32 play_stream(const struct queued_file *left, const struct queued_file *right, s32 volume, s32 pan,
                       s32 channel, u32 behind)
{
    struct stream *s = behind ? find_stream(behind) : NULL;
    struct queued_file file = *left;

    if (!s)
        return behind && left->flags & SND_STREAM_ONLY_QUEUE
                   ? 0 : start_stream(left, right, volume, pan, channel);
    s->not_ahead |= !!(left->flags & SND_STREAM_NOT_AHEAD);
    s->own_volumes |= !!(left->flags & SND_STREAM_OWN_VOLUME);
    if (!(left->flags & SND_STREAM_OWN_VOLUME)) {
        file.volume = file.pan = -1;
    } else {
        if (volume == SND_VOLUME_KEEP)
            file.volume = s->sound.volume * SND_VOLUME_FULL / FULL_VOLUME;
        if (pan == SND_PAN_OF_BANK || pan == SND_PAN_KEEP)
            file.pan = s->sound.pan;
    }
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
    if (!tick_hold())
        return 0;
    if (!voices_get_ready()) {
        tick_release();
        return 0;
    }
    result = play_stream(&left, &right, volume, pan, channel, behind);
    tick_release();
    return result;
}

void snd_pause_stream(u32 handle)
{
    struct stream *s;

    if (!tick_hold())
        return;
    s = find_stream(handle);
    if (s)
        pause(&s->sound);
    tick_release();
}

void snd_continue_stream(u32 handle)
{
    struct stream *s;

    if (!tick_hold())
        return;
    s = find_stream(handle);
    if (s)
        resume(&s->sound);
    tick_release();
}

void snd_stop_stream(u32 handle)
{
    struct stream *s;

    if (!tick_hold())
        return;
    s = find_stream_to_change(handle);
    if (s)
        stop(&s->sound, true);
    tick_release();
}

void snd_pause_streams(void)
{
    if (!tick_hold())
        return;
    for (s32 i = 0; i < stream_memory.count; i++)
        if (sound_plays(&stream_memory.streams[i].sound))
            pause(&stream_memory.streams[i].sound);
    tick_release();
}

void snd_set_stream_volume_pan(u32 handle, s32 volume, s32 pan)
{
    struct stream *s;

    if (!tick_hold())
        return;
    s = find_stream_to_change(handle);
    if (s)
        sound_set_volume_pan(&s->sound, volume, pan);
    tick_release();
}

/* One that has come to its end counts until its last read or transfer is over. */
static bool has_played(const struct stream_file *f)
{
    return f->state == FILE_PLAYING || f->state == FILE_ENDED;
}

s32 snd_stream_files_left(u32 handle)
{
    struct stream *s;
    s32 count = 0;

    if (!tick_hold())
        return 0;
    s = find_stream(handle);
    if (s) {
        count = !has_played(present_file(s)) || s->sound.paused || !s->settled;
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

enum { NO_TIME = 0xFFFFFFFF };          /* for what does not come to an end */

static u32 length_of(struct stream *s)
{
    const struct stream_file *f = present_file(s);

    if (f->endless && f->state != FILE_NONE && f->rate)     /* its header is known */
        return NO_TIME;
    return time_of_samples(f->size / BLOCK * BLOCK_SAMPLES, f->rate);
}

static u32 position_of(struct stream *s)
{
    enum { BLOCK_HEAD = 4 };            /* as many samples as bytes, in the original's count */
    const struct stream_file *f = present_file(s);
    u32 bytes = has_played(f) ? f->buffers->played : 0;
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

    if (!tick_hold())
        return 0;
    s = find_stream(handle);
    position = s ? position_of(s) : 0;
    tick_release();
    return position;
}

u32 snd_stream_time_left(u32 handle)
{
    struct stream *s;
    u32 left = 0;

    if (!tick_hold())
        return 0;
    s = find_stream(handle);
    if (s) {
        left = present_file(s)->loop ? NO_TIME : length_of(s);
        if (left != NO_TIME)
            left -= position_of(s);
    }
    tick_release();
    return left;
}

void snd_set_stream_part(u32 handle, s32 tag, s32 volume, s32 pan)
{
    struct stream *s;

    if (!tick_hold())
        return;
    s = find_stream(handle);
    if (!s) {
        /* nothing */
    } else if (present_file(s)->interleaved) {
        if (tag < 0 || tag >= STREAM_PARTS) {
            tick_release();
            return;
        }
        s->parts[tag] = (struct stream_part){volume * FULL_VOLUME >> 10, pan};
        sound_set_volume_pan(&s->sound, SND_VOLUME_KEEP, SND_PAN_KEEP);
    } else if (s->own_volumes) {
        struct stream_file *next = next_file(s);
        if (tag == present_file(s)->tag || tag == -1)
            sound_set_volume_pan(&s->sound, volume, pan);
        if (next->state != FILE_NONE && (tag == next->tag || tag == -1)) {
            struct stream_buffer *b = next->buffers;
            b->file_volume = volume == SND_VOLUME_KEEP ? b->file_volume : own_volume(volume);
            b->file_pan = pan == SND_PAN_KEEP ? b->file_pan : pan;
        }
        for (struct queued_file *q = s->queue; q; q = q->next)
            if (tag == q->tag || tag == -1) {
                q->volume = volume == SND_VOLUME_KEEP ? q->volume : volume;
                q->pan = pan == SND_PAN_KEEP ? q->pan : pan;
            }
    }
    tick_release();
}
