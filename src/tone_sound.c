/* SPDX-License-Identifier: MIT
 *
 * Tone sounds: a program of a music bank played at one note. */
#include "tone_sound.h"

#include "error.h"
#include "sound.h"

struct tone_sound {
    struct sound sound;
    u32 voices[CORES];          /* those not keyed off */
    bool starting;
    s8 note, fine;
    s16 bend;
};
/* Each has at least one voice. */
static struct tone_sound tone_sounds[VOICES];

void tones_reset(void) { sound_pool_set(SOUND_TONE, tone_sounds, VOICES, sizeof tone_sounds[0]); }

static struct tone_sound *tone_of(struct sound *s) { return (struct tone_sound *)s; }

static void set_level(const struct tone_sound *t, struct voice *v)
{
    s32 level = LEVEL_UNIT * t->sound.volume * v->tone_volume / FULL_VOLUME * v->program_volume / FULL_VOLUME;
    volume_set_pair(&v->pair, level, t->sound.pan + v->tone_pan);
}

static void set_pitch(const struct tone_sound *t, struct voice *v)
{
    v->bend = t->bend;
    v->modifier = t->sound.modifier;
}

static void start_tone(struct tone_sound *t, const struct program *program, const struct tone *tone,
                       struct voice *v)
{
    voice_set_tone(v, tone);
    v->program_volume = program->volume;
    v->tone_pan += program->pan;
    v->note = t->note;
    v->fine = t->fine;
    set_level(t, v);
    set_pitch(t, v);
    voice_start(v, &t->sound, tone, tone->sample);
    mask_add(t->voices, v);
}

u32 tone_sound_play(const struct music_bank *bank, const struct music_record *record, s32 volume, s32 pan,
                    s16 modifier, s16 bend)
{
    const struct program *program = bank_program(bank, record->program);
    const struct tone *tone;
    struct tone_sound *t = NULL;

    if (record->kind == RECORD_TONE_EXCLUSIVE)
        sounds_stop_of_record(record, false);
    if (!program)
        return 0;
    voices_lock();
    for (tone = NULL; (tone = program_next_tone(program, record->note, tone));) {
        struct voice *v = voice_allocate(record->channel, tone->priority);
        if (!v)
            continue;
        if (!t) {
            /* Only now is it certain that there is a place: that of the voice's last owner, if no other. */
            t = tone_of(sound_take_place(SOUND_TONE));
            t->sound.record = record;
            t->sound.channel = record->channel;
            t->sound.volume = volume_of_game(volume, record->volume);
            t->sound.pan = pan == SND_PAN_OF_BANK || pan == SND_PAN_KEEP ? record->pan : pan;
            t->sound.modifier = modifier;
            t->sound.ramp_base = record->volume;
            t->voices[0] = t->voices[1] = 0;
            t->note = record->note;
            t->fine = record->fine;
            t->bend = bend;
            t->starting = true;
            sound_new_handle(&t->sound);
        }
        start_tone(t, program, tone, v);
    }
    if (t) {
        t->starting = false;
        sound_enter(&t->sound);
    }
    voices_unlock();
    return t ? t->sound.handle : 0;
}

static void stop(struct sound *s, bool silence)
{
    struct tone_sound *t = tone_of(s);
    const u32 voices_of_sound[CORES] = {t->voices[0], t->voices[1]};

    /* It has no voices from here on, so that losing the last one does not end it a second time. */
    t->voices[0] = t->voices[1] = 0;
    voices_lock();
    voices_end(voices_of_sound, silence || s->paused);
    voices_unlock();
    sound_end(s);
}

static void voice_lost(struct sound *s, struct voice *v)
{
    struct tone_sound *t = tone_of(s);

    if (!mask_has(t->voices, v))
        return;
    mask_remove(t->voices, v);
    /* A tone can take the voice of an earlier one of the same sound. */
    if (mask_is_empty(t->voices) && !t->starting)
        sound_end(s);
}

static void set_volume_pan(struct sound *s, s32 volume, s32 pan)
{
    const struct music_record *record = s->record;
    struct tone_sound *t = tone_of(s);

    s->volume = sound_new_volume(s, volume, record->volume);
    if (pan == SND_PAN_OF_BANK)
        s->pan = record->pan;
    else if (pan != SND_PAN_KEEP)
        s->pan = pan;
    voices_lock();
    FOR_EACH_VOICE (v, t->voices) {
        set_level(t, v);
        if (!s->paused)
            voice_write_volume(v);
    }
    voices_unlock();
}

/* The voices do not get to know a new note, only the registers do: after a pause they have the first one
 * again. */
static void write_pitch(struct tone_sound *t)
{
    voices_lock();
    FOR_EACH_VOICE (v, t->voices) {
        set_pitch(t, v);
        if (!t->sound.paused)
            voice_write_pitch_at(v, t->note, t->fine);
    }
    voices_unlock();
}

static void set_modifier(struct sound *s, s16 modifier)
{
    s->modifier = modifier;
    write_pitch(tone_of(s));
}

static void set_bend(struct sound *s, s16 bend)
{
    tone_of(s)->bend = bend;
    write_pitch(tone_of(s));
}

static void set_note(struct sound *s, s32 note)
{
    struct tone_sound *t = tone_of(s);

    t->note = note_of(note);
    t->fine = fine_of(note);
    write_pitch(t);
}

static s32 get_note(const struct sound *s)
{
    const struct tone_sound *t = (const struct tone_sound *)s;
    return t->note * 128 + t->fine;
}

static s32 get_bend(const struct sound *s) { return ((const struct tone_sound *)s)->bend; }

const struct sound_class tone_class = {
    .stop = stop, .pause = sound_pause_voices, .resume = sound_resume_voices,
    .set_volume_pan = set_volume_pan, .set_modifier = set_modifier, .set_bend = set_bend,
    .set_note = set_note, .get_note = get_note, .get_bend = get_bend, .voice_lost = voice_lost};
