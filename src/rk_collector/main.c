#include <stdio.h>
#include <stdlib.h>
#include <signal.h>
#include <pthread.h>
#include <unistd.h>
#include "config.h"
#include "protocol.h"
#include "ws_queue.h"
#include "ffmpeg_capture.h"

/* Forward declaration: ws_send_thread is implemented in ws_client.c */
extern void *ws_send_thread(void *arg);

/* Thread context passed to ws_send_thread (same struct as before, but
 * now video_queue carries MEDIA frames; audio_queue is NULL) */
typedef struct {
    ws_queue_t         *video_queue;   /* reused for MEDIA frames */
    ws_queue_t         *audio_queue;   /* NULL — no separate audio */
    collector_config_t *config;
} ws_thread_ctx_t;

/* Global capture enable flag (default: on) */
volatile int g_capture_enabled = 1;
volatile int g_running = 1;

static void signal_handler(int sig) { (void)sig; g_running = 0; }

int main(int argc, char *argv[]) {
    collector_config_t cfg = {0};
    config_parse(argc, argv, &cfg);
    config_print(&cfg);

    signal(SIGINT,  signal_handler);
    signal(SIGTERM, signal_handler);

    fprintf(stderr, "[parrot-collector] starting parrot collector\n");

    ws_queue_t *media_queue = calloc(1, sizeof(ws_queue_t));
    if (!media_queue) {
        fprintf(stderr, "[parrot-collector] failed to allocate queue\n");
        return EXIT_FAILURE;
    }
    ws_queue_init(media_queue);
    ffmpeg_set_queue(media_queue);

    ws_thread_ctx_t ws_ctx = {
        .video_queue = media_queue,
        .audio_queue = NULL,
        .config      = &cfg,
    };

    pthread_t capture_tid, ws_tid;
    pthread_create(&capture_tid, NULL, ffmpeg_capture_thread, &cfg);
    pthread_create(&ws_tid,      NULL, ws_send_thread,        &ws_ctx);

    while (g_running) sleep(1);

    fprintf(stderr, "[parrot-collector] shutting down\n");
    ws_queue_shutdown(media_queue);
    pthread_join(ws_tid,      NULL);
    pthread_join(capture_tid, NULL);

    ws_queue_destroy(media_queue);
    free(media_queue);

    fprintf(stderr, "[parrot-collector] parrot collector stopped\n");
    return 0;
}
