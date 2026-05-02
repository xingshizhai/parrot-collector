/* ffmpeg_capture.c
 * Fork FFmpeg to capture V4L2 + ALSA → MPEG-TS on stdout,
 * then read 4096-byte chunks and enqueue as PARROT MEDIA frames.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <fcntl.h>
#include <time.h>
#include <sys/wait.h>
#include "config.h"
#include "protocol.h"
#include "ws_queue.h"
#include "ffmpeg_capture.h"

extern volatile int g_running;
extern volatile int g_capture_enabled;

volatile int g_ffmpeg_pid = 0;

static ws_queue_t *g_media_queue = NULL;

void ffmpeg_set_queue(ws_queue_t *q) {
    g_media_queue = q;
}

/* Current wall-clock time in milliseconds */
static uint32_t now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (uint32_t)(ts.tv_sec * 1000ULL + ts.tv_nsec / 1000000ULL);
}

/* Build and fork the FFmpeg command. Returns read-end fd of pipe, or -1. */
static int fork_ffmpeg(const collector_config_t *cfg, pid_t *out_pid) {
    int pipefd[2];
    if (pipe(pipefd) < 0) {
        perror("ffmpeg_capture: pipe failed");
        return -1;
    }

    pid_t pid = fork();
    if (pid < 0) {
        perror("ffmpeg_capture: fork failed");
        close(pipefd[0]);
        close(pipefd[1]);
        return -1;
    }

    if (pid == 0) {
        /* Child: redirect stdout to write-end of pipe */
        close(pipefd[0]);
        dup2(pipefd[1], STDOUT_FILENO);
        close(pipefd[1]);

        /* Silence FFmpeg stderr */
        int devnull = open("/dev/null", O_WRONLY);
        if (devnull >= 0) {
            dup2(devnull, STDERR_FILENO);
            close(devnull);
        }

        char fps_str[16], size_str[32], vbr_str[32];
        snprintf(fps_str,  sizeof(fps_str),  "%d",    cfg->video_fps);
        snprintf(size_str, sizeof(size_str), "%dx%d", cfg->video_width, cfg->video_height);
        snprintf(vbr_str,  sizeof(vbr_str),  "%dk",   cfg->video_bitrate / 1000);

        execlp("ffmpeg", "ffmpeg",
               "-f", "v4l2",
               "-framerate", fps_str,
               "-video_size", size_str,
               "-i", cfg->video_device,
               "-f", "alsa",
               "-ar", "32000",
               "-ac", "2",
               "-i", cfg->audio_device,
               "-c:v", "h264_v4l2m2m",
               "-b:v", vbr_str,
               "-g", "50",
               "-c:a", "aac",
               "-b:a", "128k",
               "-f", "mpegts",
               "pipe:1",
               NULL);

        /* execlp failed */
        _exit(1);
    }

    /* Parent */
    close(pipefd[1]);
    *out_pid = pid;
    g_ffmpeg_pid = (int)pid;
    fprintf(stderr, "ffmpeg_capture: FFmpeg PID %d started\n", (int)pid);
    return pipefd[0];  /* read end */
}

void *ffmpeg_capture_thread(void *arg) {
    const collector_config_t *cfg = (const collector_config_t *)arg;
    static uint16_t media_seq = 0;

    while (g_running) {
        /* Wait until capture is enabled */
        if (!g_capture_enabled) {
            sleep(1);
            continue;
        }

        fprintf(stderr, "ffmpeg_capture: starting FFmpeg capture\n");
        pid_t ffpid = 0;
        int rfd = fork_ffmpeg(cfg, &ffpid);
        if (rfd < 0) {
            fprintf(stderr, "ffmpeg_capture: fork_ffmpeg failed, retrying in 3s\n");
            sleep(3);
            continue;
        }

        uint8_t chunk[PARROT_HDR_SIZE + 4096];
        ssize_t n;

        while (g_running && g_capture_enabled) {
            n = read(rfd, chunk + PARROT_HDR_SIZE, 4096);
            if (n <= 0) {
                fprintf(stderr, "ffmpeg_capture: FFmpeg pipe closed (n=%zd)\n", n);
                break;
            }

            if (!g_media_queue) continue;

            ws_queue_item_t item;
            memset(&item, 0, sizeof(item));
            item.type         = WS_QUEUE_TYPE_VIDEO;  /* reuse video slot */
            item.timestamp_ms = now_ms();
            item.len          = (size_t)n + PARROT_HDR_SIZE;

            parrot_encode_header(item.data,
                                 PARROT_TYPE_MEDIA,
                                 media_seq++,
                                 item.timestamp_ms,
                                 (uint32_t)n,
                                 chunk + PARROT_HDR_SIZE,
                                 (size_t)n);
            memcpy(item.data + PARROT_HDR_SIZE, chunk + PARROT_HDR_SIZE, (size_t)n);

            if (ws_queue_enqueue(g_media_queue, &item) < 0) {
                /* Queue shut down — exit */
                break;
            }
        }

        /* Clean up FFmpeg */
        close(rfd);
        if (ffpid > 0) {
            kill(ffpid, SIGTERM);
            waitpid(ffpid, NULL, 0);
            g_ffmpeg_pid = 0;
            fprintf(stderr, "ffmpeg_capture: FFmpeg PID %d stopped\n", (int)ffpid);
        }

        if (g_running && !g_capture_enabled) {
            fprintf(stderr, "ffmpeg_capture: capture paused, waiting\n");
        }
    }

    fprintf(stderr, "ffmpeg_capture: thread exited\n");
    return NULL;
}
