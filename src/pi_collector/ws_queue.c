#include "ws_queue.h"
#include <string.h>

void ws_queue_init(ws_queue_t *q) {
    memset(q, 0, sizeof(*q));
    q->head = 0;
    q->tail = 0;
    q->count = 0;
    q->shutdown = false;
    pthread_mutex_init(&q->mutex, NULL);
    pthread_cond_init(&q->not_empty, NULL);
    pthread_cond_init(&q->not_full, NULL);
}

void ws_queue_destroy(ws_queue_t *q) {
    pthread_mutex_destroy(&q->mutex);
    pthread_cond_destroy(&q->not_empty);
    pthread_cond_destroy(&q->not_full);
}

void ws_queue_shutdown(ws_queue_t *q) {
    pthread_mutex_lock(&q->mutex);
    q->shutdown = true;
    pthread_cond_broadcast(&q->not_empty);
    pthread_cond_broadcast(&q->not_full);
    pthread_mutex_unlock(&q->mutex);
}

int ws_queue_enqueue(ws_queue_t *q, const ws_queue_item_t *item) {
    pthread_mutex_lock(&q->mutex);

    /* If shut down, reject */
    if (q->shutdown) {
        pthread_mutex_unlock(&q->mutex);
        return -1;
    }

    /* If queue is full and item is VIDEO, drop oldest frame */
    while (q->count == WS_QUEUE_CAPACITY) {
        if (q->shutdown) {
            pthread_mutex_unlock(&q->mutex);
            return -1;
        }

        if (item->type == WS_QUEUE_TYPE_VIDEO) {
            /* Drop oldest (tail) to make room */
            q->tail = (q->tail + 1) % WS_QUEUE_CAPACITY;
            q->count--;
            q->total_dropped++;
            /* Now there's space, break out of the while loop */
            break;
        } else {
            /* AUDIO: block until space available */
            pthread_cond_wait(&q->not_full, &q->mutex);
            if (q->shutdown) {
                pthread_mutex_unlock(&q->mutex);
                return -1;
            }
        }
    }

    /* Write item at head */
    memcpy(&q->items[q->head], item, sizeof(ws_queue_item_t));
    q->head = (q->head + 1) % WS_QUEUE_CAPACITY;
    q->count++;
    q->total_enqueued++;

    /* Signal that queue is not empty */
    pthread_cond_signal(&q->not_empty);
    pthread_mutex_unlock(&q->mutex);
    return 0;
}

int ws_queue_dequeue(ws_queue_t *q, ws_queue_item_t *item) {
    pthread_mutex_lock(&q->mutex);

    /* Wait until queue has items or shutdown */
    while (q->count == 0) {
        if (q->shutdown) {
            pthread_mutex_unlock(&q->mutex);
            return -1;
        }
        pthread_cond_wait(&q->not_empty, &q->mutex);
    }

    /* Read item from tail */
    memcpy(item, &q->items[q->tail], sizeof(ws_queue_item_t));
    q->tail = (q->tail + 1) % WS_QUEUE_CAPACITY;
    q->count--;
    q->total_dequeued++;

    /* Signal that queue is not full */
    pthread_cond_signal(&q->not_full);
    pthread_mutex_unlock(&q->mutex);
    return 0;
}

int ws_queue_try_dequeue(ws_queue_t *q, ws_queue_item_t *item) {
    pthread_mutex_lock(&q->mutex);

    if (q->shutdown || q->count == 0) {
        pthread_mutex_unlock(&q->mutex);
        return -1;
    }

    memcpy(item, &q->items[q->tail], sizeof(ws_queue_item_t));
    q->tail = (q->tail + 1) % WS_QUEUE_CAPACITY;
    q->count--;
    q->total_dequeued++;

    pthread_cond_signal(&q->not_full);
    pthread_mutex_unlock(&q->mutex);
    return 0;
}
