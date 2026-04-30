#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <alsa/asoundlib.h>
#include <time.h>
#include <unistd.h>
#include "config.h"
#include "protocol.h"
#include "ws_queue.h"

static snd_pcm_t *pcm_handle = NULL;
static uint16_t audio_seq = 0;

/* Global queue pointer, set before thread starts */
static ws_queue_t *g_audio_queue = NULL;

/* Static buffer: 1024 frames * 2 channels * 2 bytes (16-bit) = 4096 bytes */
static int16_t audio_buffer[DEFAULT_AUDIO_FRAMES_PER_READ * DEFAULT_AUDIO_CHANNELS];

/* Helper: get current time in milliseconds */
static uint32_t current_time_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (uint32_t)(ts.tv_sec * 1000ULL + ts.tv_nsec / 1000000ULL);
}

/* Initialize ALSA device */
static int audio_init(const char *device, int sample_rate, int channels, int bits) {
    int err;

    err = snd_pcm_open(&pcm_handle, device, SND_PCM_STREAM_CAPTURE, 0);
    if (err < 0) {
        fprintf(stderr, "audio: cannot open PCM device '%s': %s\n",
                device, snd_strerror(err));
        return -1;
    }

    err = snd_pcm_set_params(pcm_handle,
                             bits == 16 ? SND_PCM_FORMAT_S16_LE : SND_PCM_FORMAT_S16_LE,
                             SND_PCM_ACCESS_RW_INTERLEAVED,
                             channels,
                             sample_rate,
                             1,        /* allow resampling */
                             500000);  /* 0.5s latency */
    if (err < 0) {
        fprintf(stderr, "audio: cannot set PCM params: %s\n", snd_strerror(err));
        snd_pcm_close(pcm_handle);
        pcm_handle = NULL;
        return -1;
    }

    printf("audio: initialized '%s' at %dHz/%dch/%dbit\n",
           device, sample_rate, channels, bits);
    return 0;
}

/* Read one chunk of audio and enqueue it */
static int audio_read_chunk(int frames_per_read) {
    snd_pcm_sframes_t frames_read;
    int bytes_per_frame = 2 * 2; /* 2 channels * 2 bytes (16-bit) = 4 bytes per frame */

    frames_read = snd_pcm_readi(pcm_handle, audio_buffer, frames_per_read);

    if (frames_read < 0) {
        /* Underrun or error -- recover */
        snd_pcm_recover(pcm_handle, frames_read, 1);
        return 0; /* Not fatal, just retry */
    }

    if (frames_read > 0) {
        size_t payload_len = (size_t)frames_read * (size_t)bytes_per_frame;
        size_t total_len = PARROT_HDR_SIZE + payload_len;

        if (total_len > WS_FRAME_MAX_SIZE) {
            fprintf(stderr, "audio: payload too large (%zu bytes)\n", total_len);
            return -1;
        }

        ws_queue_item_t item = {0};
        item.type = WS_QUEUE_TYPE_AUDIO;
        item.timestamp_ms = current_time_ms();

        /* Encode PARROT header (CRC covers header + payload) */
        parrot_encode_header(item.data, PARROT_TYPE_AUDIO,
                             audio_seq++, item.timestamp_ms,
                             (uint32_t)payload_len,
                             (const uint8_t *)audio_buffer, payload_len);
        /* Copy payload after header */
        memcpy(item.data + PARROT_HDR_SIZE, audio_buffer, payload_len);
        item.len = total_len;

        if (ws_queue_enqueue(g_audio_queue, &item) < 0) {
            fprintf(stderr, "audio: enqueue failed (queue shutdown)\n");
            return -1;
        }
    }

    return 0;
}

/* Thread entry point */
void *audio_capture_thread(void *arg) {
    const collector_config_t *cfg = (const collector_config_t *)arg;

    if (audio_init(cfg->audio_device, cfg->audio_sample_rate,
                   cfg->audio_channels, cfg->audio_bits) < 0) {
        fprintf(stderr, "audio: initialization failed, thread exiting\n");
        return NULL;
    }

    int frames_per_read = cfg->audio_frames_per_read > 0
                              ? cfg->audio_frames_per_read
                              : DEFAULT_AUDIO_FRAMES_PER_READ;

    while (1) {
        if (audio_read_chunk(frames_per_read) < 0) {
            /* Persistent error or queue shutdown -- backoff and retry */
            usleep(100000); /* 100ms */
        }
    }

    /* Cleanup (unreachable in current loop design, but present for completeness) */
    if (pcm_handle) {
        snd_pcm_drop(pcm_handle);
        snd_pcm_close(pcm_handle);
        pcm_handle = NULL;
    }
    return NULL;
}

/* Set queue pointer (called from main.c before thread creation) */
void audio_set_queue(ws_queue_t *q) {
    g_audio_queue = q;
}
