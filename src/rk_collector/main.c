#include <stdio.h>
#include <stdlib.h>
#include <signal.h>
#include <pthread.h>
#include <unistd.h>
#include "config.h"
#include "protocol.h"
#include "ws_queue.h"

/* Forward declarations for threads (implemented in other files) */
extern void *video_capture_thread(void *arg);
extern void *audio_capture_thread(void *arg);
extern void *ws_send_thread(void *arg);
extern void video_set_queue(ws_queue_t *q);
extern void audio_set_queue(ws_queue_t *q);

/* Thread context for the WebSocket send thread */
typedef struct {
    ws_queue_t         *video_queue;
    ws_queue_t         *audio_queue;
    collector_config_t *config;
} ws_thread_ctx_t;

/* Global capture enable flag (default: capturing on boot) */
volatile int g_capture_enabled = 1;
volatile int g_running = 1;

static void signal_handler(int sig) {
    (void)sig;
    g_running = 0;
}

int main(int argc, char *argv[]) {
    collector_config_t cfg = {0};
    config_parse(argc, argv, &cfg);
    config_print(&cfg);

    signal(SIGINT,  signal_handler);
    signal(SIGTERM, signal_handler);

    fprintf(stderr, "[%s] starting parrot collector\n", LOG_TAG);

    /* Separate queues for video and audio — prevents one starving the other */
    ws_queue_t *video_queue = calloc(1, sizeof(ws_queue_t));
    ws_queue_t *audio_queue = calloc(1, sizeof(ws_queue_t));
    if (!video_queue || !audio_queue) {
        fprintf(stderr, "[%s] failed to allocate queues\n", LOG_TAG);
        return EXIT_FAILURE;
    }
    ws_queue_init(video_queue);
    ws_queue_init(audio_queue);

    video_set_queue(video_queue);
    audio_set_queue(audio_queue);

    pthread_t video_tid, audio_tid, ws_tid;

    ws_thread_ctx_t ws_ctx = {
        .video_queue = video_queue,
        .audio_queue = audio_queue,
        .config      = &cfg,
    };

    pthread_create(&video_tid, NULL, video_capture_thread, &cfg);
    pthread_create(&audio_tid, NULL, audio_capture_thread, &cfg);
    pthread_create(&ws_tid,    NULL, ws_send_thread,        &ws_ctx);

    /* Wait for SIGINT/SIGTERM */
    while (g_running)
        sleep(1);

    fprintf(stderr, "[%s] shutting down\n", LOG_TAG);

    /* Unblock any threads waiting on queues */
    ws_queue_shutdown(video_queue);
    ws_queue_shutdown(audio_queue);

    pthread_join(audio_tid, NULL);
    pthread_join(ws_tid,    NULL);
    pthread_join(video_tid, NULL);  /* video select() returns within 2 s */

    ws_queue_destroy(video_queue);
    ws_queue_destroy(audio_queue);
    free(video_queue);
    free(audio_queue);

    fprintf(stderr, "[%s] parrot collector stopped\n", LOG_TAG);
    return 0;
}
