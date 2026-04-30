#include <stdio.h>
#include <stdlib.h>
#include <signal.h>
#include <pthread.h>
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
    ws_queue_t         *queue;
    collector_config_t *config;
} ws_thread_ctx_t;

static volatile int running = 1;

static void signal_handler(int sig) {
    (void)sig;
    running = 0;
}

int main(int argc, char *argv[]) {
    collector_config_t cfg = {0};
    config_parse(argc, argv, &cfg);
    config_print(&cfg);

    signal(SIGINT, signal_handler);
    signal(SIGTERM, signal_handler);

    printf("[%s] starting parrot collector\n", LOG_TAG);

    /* Initialize shared queue on heap (67MB, too large for stack) */
    ws_queue_t *queue = calloc(1, sizeof(ws_queue_t));
    if (!queue) {
        fprintf(stderr, "[%s] failed to allocate queue\n", LOG_TAG);
        return EXIT_FAILURE;
    }
    ws_queue_init(queue);

    /* Set queue pointers for capture threads */
    video_set_queue(queue);
    audio_set_queue(queue);

    /* Create threads */
    pthread_t video_tid, audio_tid, ws_tid;

    ws_thread_ctx_t ws_ctx = {
        .queue  = queue,
        .config = &cfg,
    };

    pthread_create(&video_tid, NULL, video_capture_thread, &cfg);
    pthread_create(&audio_tid, NULL, audio_capture_thread, &cfg);
    pthread_create(&ws_tid, NULL, ws_send_thread, &ws_ctx);

    /* Wait for threads to finish */
    pthread_join(video_tid, NULL);
    pthread_join(audio_tid, NULL);

    /* Signal queue shutdown */
    ws_queue_shutdown(queue);
    pthread_join(ws_tid, NULL);

    ws_queue_destroy(queue);
    free(queue);

    printf("[%s] parrot collector stopped\n", LOG_TAG);
    return 0;
}
