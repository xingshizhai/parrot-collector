#ifndef WS_QUEUE_H
#define WS_QUEUE_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <pthread.h>

#define WS_QUEUE_CAPACITY 64  /* max items in ring buffer */
#ifndef WS_FRAME_MAX_SIZE
#define WS_FRAME_MAX_SIZE (1024 * 1024)  /* 1MB max frame (H.264 I-frame) */
#endif

/* Frame types match protocol.h */
#define WS_QUEUE_TYPE_VIDEO   0x01
#define WS_QUEUE_TYPE_AUDIO   0x02
#define WS_QUEUE_TYPE_CONTROL 0xFF

typedef struct {
    uint8_t  type;
    uint8_t  data[WS_FRAME_MAX_SIZE];
    size_t   len;
    uint32_t timestamp_ms;
} ws_queue_item_t;

typedef struct {
    ws_queue_item_t items[WS_QUEUE_CAPACITY];
    size_t head;   /* write position */
    size_t tail;   /* read position */
    size_t count;
    pthread_mutex_t mutex;
    pthread_cond_t not_empty;
    pthread_cond_t not_full;
    /* Shutdown flag */
    bool shutdown;
    /* Statistics */
    size_t total_enqueued;
    size_t total_dequeued;
    size_t total_dropped;  /* video frames dropped when full */
} ws_queue_t;

/* Initialize the queue */
void ws_queue_init(ws_queue_t *q);

/* Enqueue a frame. If queue is full and item is VIDEO, drop oldest and retry.
 * If queue is full and item is AUDIO, block until space.
 * Returns 0 on success, -1 on error. */
int ws_queue_enqueue(ws_queue_t *q, const ws_queue_item_t *item);

/* Dequeue a frame. Blocks until item available.
 * Returns 0 on success, -1 if queue is shut down. */
int ws_queue_dequeue(ws_queue_t *q, ws_queue_item_t *item);

/* Try to dequeue a frame without blocking.
 * Returns 0 on success, -1 if queue is empty or shut down. */
int ws_queue_try_dequeue(ws_queue_t *q, ws_queue_item_t *item);

/* Signal shutdown (wake all waiting threads) */
void ws_queue_shutdown(ws_queue_t *q);

/* Destroy the queue */
void ws_queue_destroy(ws_queue_t *q);

#endif /* WS_QUEUE_H */
