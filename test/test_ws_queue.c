#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <pthread.h>
#include <time.h>
#include "ws_queue.h"

static int tests_run = 0;
static int tests_passed = 0;

#define TEST(name) do { \
    tests_run++; \
    printf("  %-50s", name); \
} while(0)

#define PASS() do { tests_passed++; printf("[PASS]\n"); } while(0)

/* Helper: create a test frame */
static void make_item(ws_queue_item_t *item, uint8_t type, int id, size_t len) {
    memset(item, 0, sizeof(*item));
    item->type = type;
    item->len = len;
    item->timestamp_ms = id;  /* use id as timestamp for ordering checks */
    /* Fill data with id pattern for verification */
    if (len > 0 && len <= sizeof(item->data)) {
        memset(item->data, id & 0xFF, len);
    }
}

/* Helper: allocate queue on heap to avoid stack overflow
 * (ws_queue_t is ~64MB with default 1MB frame size) */
static ws_queue_t *alloc_queue(void) {
    ws_queue_t *q = malloc(sizeof(ws_queue_t));
    assert(q != NULL);
    ws_queue_init(q);
    return q;
}

/* --- Test: basic enqueue/dequeue roundtrip --- */
static void test_basic_roundtrip(void) {
    TEST("basic enqueue/dequeue roundtrip");
    ws_queue_t *q = alloc_queue();

    ws_queue_item_t out;
    memset(&out, 0, sizeof(out));

    ws_queue_item_t in;
    make_item(&in, WS_QUEUE_TYPE_VIDEO, 42, 100);

    int ret = ws_queue_enqueue(q, &in);
    assert(ret == 0);
    assert(q->total_enqueued == 1);

    ret = ws_queue_dequeue(q, &out);
    assert(ret == 0);
    assert(out.type == WS_QUEUE_TYPE_VIDEO);
    assert(out.timestamp_ms == 42);
    assert(out.len == 100);
    assert(q->total_dequeued == 1);

    ws_queue_destroy(q);
    free(q);
    PASS();
}

/* --- Test: FIFO ordering --- */
static void test_fifo_ordering(void) {
    TEST("FIFO ordering");
    ws_queue_t *q = alloc_queue();

    const int N = 10;
    ws_queue_item_t item;

    for (int i = 0; i < N; i++) {
        make_item(&item, WS_QUEUE_TYPE_VIDEO, i, 16);
        int ret = ws_queue_enqueue(q, &item);
        assert(ret == 0);
    }

    for (int i = 0; i < N; i++) {
        ws_queue_item_t out;
        int ret = ws_queue_dequeue(q, &out);
        assert(ret == 0);
        assert(out.timestamp_ms == (uint32_t)i);
        assert(out.data[0] == (i & 0xFF));
    }

    ws_queue_destroy(q);
    free(q);
    PASS();
}

/* --- Test: VIDEO drop policy --- */
static void test_video_drop_policy(void) {
    TEST("VIDEO drop policy (fill queue, enqueue video drops oldest)");
    ws_queue_t *q = alloc_queue();

    ws_queue_item_t item;

    /* Fill the queue completely */
    for (int i = 0; i < WS_QUEUE_CAPACITY; i++) {
        make_item(&item, WS_QUEUE_TYPE_VIDEO, i, 16);
        int ret = ws_queue_enqueue(q, &item);
        assert(ret == 0);
    }
    assert(q->count == WS_QUEUE_CAPACITY);

    /* Now enqueue one more VIDEO frame; it should drop oldest (id=0) */
    make_item(&item, WS_QUEUE_TYPE_VIDEO, WS_QUEUE_CAPACITY, 16);
    int ret = ws_queue_enqueue(q, &item);
    assert(ret == 0);
    assert(q->total_dropped == 1);
    assert(q->count == WS_QUEUE_CAPACITY);

    /* Dequeue first item: should be id=1 (oldest=0 was dropped) */
    ws_queue_item_t out;
    ret = ws_queue_dequeue(q, &out);
    assert(ret == 0);
    assert(out.timestamp_ms == 1);

    /* Continue dequeuing to verify ordering */
    for (int i = 2; i <= WS_QUEUE_CAPACITY; i++) {
        ret = ws_queue_dequeue(q, &out);
        assert(ret == 0);
        assert(out.timestamp_ms == (uint32_t)i);
    }

    ws_queue_destroy(q);
    free(q);
    PASS();
}

/* --- Test: multiple VIDEO drops --- */
static void test_multiple_video_drops(void) {
    TEST("multiple VIDEO drops");
    ws_queue_t *q = alloc_queue();

    ws_queue_item_t item;

    /* Fill the queue */
    for (int i = 0; i < WS_QUEUE_CAPACITY; i++) {
        make_item(&item, WS_QUEUE_TYPE_VIDEO, i, 16);
        ws_queue_enqueue(q, &item);
    }

    /* Enqueue 5 more VIDEO frames: should drop 5 oldest */
    for (int i = 0; i < 5; i++) {
        make_item(&item, WS_QUEUE_TYPE_VIDEO, WS_QUEUE_CAPACITY + i, 16);
        ws_queue_enqueue(q, &item);
    }
    assert(q->total_dropped == 5);

    /* First dequeued should be id=5 */
    ws_queue_item_t out;
    ws_queue_dequeue(q, &out);
    assert(out.timestamp_ms == 5);

    ws_queue_destroy(q);
    free(q);
    PASS();
}

/* --- Test: shutdown wakes blocked dequeue --- */
typedef struct {
    ws_queue_t *q;
    int result;
} dequeue_thread_args_t;

static void *dequeue_thread_func(void *arg) {
    dequeue_thread_args_t *a = (dequeue_thread_args_t *)arg;
    ws_queue_item_t item;
    a->result = ws_queue_dequeue(a->q, &item);
    return NULL;
}

static void test_shutdown_wakes_dequeue(void) {
    TEST("shutdown wakes blocked dequeue");
    ws_queue_t *q = alloc_queue();

    /* Queue is empty; dequeue will block */
    dequeue_thread_args_t args = { .q = q, .result = 0 };
    pthread_t tid;
    int ret = pthread_create(&tid, NULL, dequeue_thread_func, &args);
    assert(ret == 0);

    /* Give the thread time to block */
    struct timespec ts = { .tv_sec = 0, .tv_nsec = 100000000 }; /* 100ms */
    nanosleep(&ts, NULL);

    /* Shutdown should wake the blocked dequeue */
    ws_queue_shutdown(q);

    ret = pthread_join(tid, NULL);
    assert(ret == 0);
    assert(args.result == -1);  /* dequeue should return -1 on shutdown */

    ws_queue_destroy(q);
    free(q);
    PASS();
}

/* --- Test: shutdown blocks enqueue --- */
static void test_shutdown_blocks_enqueue(void) {
    TEST("shutdown rejects enqueue");
    ws_queue_t *q = alloc_queue();

    ws_queue_shutdown(q);

    ws_queue_item_t item;
    make_item(&item, WS_QUEUE_TYPE_VIDEO, 1, 16);
    int ret = ws_queue_enqueue(q, &item);
    assert(ret == -1);

    ws_queue_destroy(q);
    free(q);
    PASS();
}

/* --- Test: AUDIO blocking when full (with timeout) --- */
typedef struct {
    ws_queue_t *q;
    int result;
    int started;
    int finished;
} audio_thread_args_t;

static void *audio_enqueue_thread_func(void *arg) {
    audio_thread_args_t *a = (audio_thread_args_t *)arg;
    ws_queue_item_t item;
    make_item(&item, WS_QUEUE_TYPE_AUDIO, 999, 32);
    a->started = 1;
    a->result = ws_queue_enqueue(a->q, &item);
    a->finished = 1;
    return NULL;
}

static void test_audio_blocking_when_full(void) {
    TEST("AUDIO blocks when queue is full");
    ws_queue_t *q = alloc_queue();

    ws_queue_item_t item;

    /* Fill the queue */
    for (int i = 0; i < WS_QUEUE_CAPACITY; i++) {
        make_item(&item, WS_QUEUE_TYPE_VIDEO, i, 16);
        ws_queue_enqueue(q, &item);
    }

    /* Start a thread that tries to enqueue AUDIO (will block) */
    audio_thread_args_t args = { .q = q, .result = 0, .started = 0, .finished = 0 };
    pthread_t tid;
    int ret = pthread_create(&tid, NULL, audio_enqueue_thread_func, &args);
    assert(ret == 0);

    /* Wait briefly: the thread should be blocked (not finished) */
    struct timespec ts = { .tv_sec = 0, .tv_nsec = 200000000 }; /* 200ms */
    nanosleep(&ts, NULL);

    /* Thread should have started but NOT finished (still blocked) */
    assert(args.started == 1);
    /* If it finished, it means it didn't block, which is a failure */
    assert(args.finished == 0);

    /* Dequeue one item to make room, allowing audio thread to proceed */
    ws_queue_item_t out;
    ws_queue_dequeue(q, &out);

    /* Now the audio thread should complete */
    ret = pthread_join(tid, NULL);
    assert(ret == 0);
    assert(args.result == 0);
    assert(args.finished == 1);

    ws_queue_destroy(q);
    free(q);
    PASS();
}

/* --- Test: ring buffer wraparound --- */
static void test_wraparound(void) {
    TEST("ring buffer wraparound");
    ws_queue_t *q = alloc_queue();

    ws_queue_item_t item;

    /* Fill, drain, repeat to exercise wraparound */
    for (int round = 0; round < 3; round++) {
        for (int i = 0; i < WS_QUEUE_CAPACITY; i++) {
            make_item(&item, WS_QUEUE_TYPE_VIDEO, round * 1000 + i, 8);
            ws_queue_enqueue(q, &item);
        }
        for (int i = 0; i < WS_QUEUE_CAPACITY; i++) {
            ws_queue_item_t out;
            ws_queue_dequeue(q, &out);
            assert(out.timestamp_ms == (uint32_t)(round * 1000 + i));
        }
    }

    assert(q->head == 0);
    assert(q->tail == 0);
    assert(q->count == 0);

    ws_queue_destroy(q);
    free(q);
    PASS();
}

/* --- Test: statistics tracking --- */
static void test_statistics(void) {
    TEST("statistics tracking");
    ws_queue_t *q = alloc_queue();

    ws_queue_item_t item;

    /* Fill the queue (64 items), then enqueue 36 more (each drops one oldest) */
    for (int i = 0; i < 100; i++) {
        make_item(&item, WS_QUEUE_TYPE_VIDEO, i, 8);
        ws_queue_enqueue(q, &item);
    }
    /* After 100 enqueues: 36 dropped (items 0-35), 64 in queue (items 36-99) */
    assert(q->total_enqueued == 100);
    assert(q->total_dropped == 36);
    assert(q->count == WS_QUEUE_CAPACITY);

    /* Drain all remaining items */
    ws_queue_item_t out;
    for (int i = 0; i < WS_QUEUE_CAPACITY; i++) {
        ws_queue_dequeue(q, &out);
    }
    assert(q->count == 0);

    /* Now queue is empty. Enqueue 5 more VIDEO items (no drops) */
    for (int i = 100; i < 105; i++) {
        make_item(&item, WS_QUEUE_TYPE_VIDEO, i, 8);
        ws_queue_enqueue(q, &item);
    }

    assert(q->total_enqueued == 105);
    assert(q->total_dequeued == 64);
    assert(q->total_dropped == 36);

    ws_queue_destroy(q);
    free(q);
    PASS();
}

int main(void) {
    setbuf(stdout, NULL);

    printf("Running ws_queue tests...\n\n");

    test_basic_roundtrip();
    test_fifo_ordering();
    test_video_drop_policy();
    test_multiple_video_drops();
    test_shutdown_wakes_dequeue();
    test_shutdown_blocks_enqueue();
    test_audio_blocking_when_full();
    test_wraparound();
    test_statistics();

    printf("\n%d/%d tests passed\n", tests_passed, tests_run);
    return (tests_passed == tests_run) ? 0 : 1;
}
