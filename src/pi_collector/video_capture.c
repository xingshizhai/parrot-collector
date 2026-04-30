#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <pthread.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/select.h>
#include <linux/videodev2.h>
#include <time.h>

#include "config.h"
#include "protocol.h"
#include "ws_queue.h"

extern volatile int g_running;

#define NUM_BUFFERS 4

/* Global queue pointer (set by main.c before thread start) */
static ws_queue_t *g_video_queue = NULL;

void video_set_queue(ws_queue_t *queue) {
    g_video_queue = queue;
}

/* Current wall-clock time in milliseconds */
static uint32_t current_time_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (uint32_t)(ts.tv_sec * 1000ULL + ts.tv_nsec / 1000000ULL);
}

/* Open the V4L2 device and return fd, or -1 on failure */
static int video_open_device(const char *device) {
    int fd = open(device, O_RDWR);
    if (fd < 0) {
        perror("video: failed to open device");
        return -1;
    }
    fprintf(stderr, "video: opened %s (fd=%d)\n", device, fd);
    return fd;
}

/* Set format to H264 at the requested resolution */
static int video_set_format(int fd, int width, int height) {
    struct v4l2_format fmt;
    memset(&fmt, 0, sizeof(fmt));
    fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    fmt.fmt.pix.width       = width;
    fmt.fmt.pix.height      = height;
    fmt.fmt.pix.pixelformat = V4L2_PIX_FMT_MJPEG;
    fmt.fmt.pix.field       = V4L2_FIELD_NONE;

    if (ioctl(fd, VIDIOC_S_FMT, &fmt) < 0) {
        perror("video: failed to set format");
        return -1;
    }

    /* Verify what the driver actually gave us */
    fprintf(stderr, "video: format set to %dx%d MJPEG (got %dx%d)\n",
            width, height, fmt.fmt.pix.width, fmt.fmt.pix.height);
    return 0;
}

/* Set frame interval (1/fps) */
static int video_set_fps(int fd, int fps) {
    struct v4l2_streamparm parm;
    memset(&parm, 0, sizeof(parm));
    parm.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;

    if (ioctl(fd, VIDIOC_G_PARM, &parm) < 0) {
        perror("video: failed to get streamparm");
        return -1;
    }

    parm.parm.capture.timeperframe.numerator   = 1;
    parm.parm.capture.timeperframe.denominator = fps;

    if (ioctl(fd, VIDIOC_S_PARM, &parm) < 0) {
        perror("video: failed to set fps");
        return -1;
    }

    fprintf(stderr, "video: fps set to %d\n", fps);
    return 0;
}

/* Start streaming */
static int video_streamon(int fd) {
    enum v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    if (ioctl(fd, VIDIOC_STREAMON, &type) < 0) {
        perror("video: failed to start streaming");
        return -1;
    }
    fprintf(stderr, "video: streaming started\n");
    return 0;
}

static uint16_t video_seq = 0;

/* Encode and enqueue a captured frame */
static void video_enqueue_frame(const uint8_t *data, size_t len) {
    if (!g_video_queue) return;

    ws_queue_item_t item;
    memset(&item, 0, sizeof(item));

    size_t total_len = PARROT_HDR_SIZE + len;
    if (total_len > WS_FRAME_MAX_SIZE) {
        fprintf(stderr, "video: frame too large (%zu), truncating\n", total_len);
        len = WS_FRAME_MAX_SIZE - PARROT_HDR_SIZE;
        total_len = WS_FRAME_MAX_SIZE;
    }

    item.type = WS_QUEUE_TYPE_VIDEO;
    item.timestamp_ms = current_time_ms();

    /* Encode PARROT header directly into item.data */
    parrot_encode_header(item.data, PARROT_TYPE_VIDEO,
                         video_seq++,
                         item.timestamp_ms, (uint32_t)len, data, len);

    /* Copy payload after header */
    memcpy(item.data + PARROT_HDR_SIZE, data, len);
    item.len = total_len;

    /* Enqueue — drops oldest VIDEO frame if queue full */
    if (ws_queue_enqueue(g_video_queue, &item) < 0) {
        /* Queue is shut down */
    }
}

/* ------------------------------------------------------------------ */
/* Thread entry point                                                 */
/* ------------------------------------------------------------------ */

/* We extend struct v4l2_buffer with a 'start' pointer via a wrapper. */
typedef struct {
    struct v4l2_buffer buf;
    void *start;
    size_t length;
} video_buf_t;

void *video_capture_thread(void *arg) {
    collector_config_t *cfg = (collector_config_t *)arg;
    if (!cfg) return NULL;

    int fd = video_open_device(cfg->video_device);
    if (fd < 0) return NULL;

    if (video_set_format(fd, cfg->video_width, cfg->video_height) < 0)
        goto cleanup;

    if (video_set_fps(fd, cfg->video_fps) < 0)
        goto cleanup;

    video_buf_t bufs[NUM_BUFFERS];
    unsigned int buf_count = 0;

    /* We need to set up mmap buffers manually since we can't extend v4l2_buffer */
    struct v4l2_requestbuffers req;
    memset(&req, 0, sizeof(req));
    req.count  = NUM_BUFFERS;
    req.type   = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    req.memory = V4L2_MEMORY_MMAP;

    if (ioctl(fd, VIDIOC_REQBUFS, &req) < 0) {
        perror("video: failed to request buffers");
        goto cleanup;
    }
    if (req.count < 2) {
        fprintf(stderr, "video: not enough buffers (%u)\n", req.count);
        goto cleanup;
    }

    buf_count = req.count;
    for (unsigned int i = 0; i < buf_count; i++) {
        memset(&bufs[i].buf, 0, sizeof(struct v4l2_buffer));
        bufs[i].buf.type   = V4L2_BUF_TYPE_VIDEO_CAPTURE;
        bufs[i].buf.memory = V4L2_MEMORY_MMAP;
        bufs[i].buf.index  = i;

        if (ioctl(fd, VIDIOC_QUERYBUF, &bufs[i].buf) < 0) {
            perror("video: failed to query buffer");
            goto cleanup;
        }

        bufs[i].start = mmap(NULL, bufs[i].buf.length,
                             PROT_READ | PROT_WRITE, MAP_SHARED,
                             fd, bufs[i].buf.m.offset);
        if (bufs[i].start == MAP_FAILED) {
            perror("video: mmap failed");
            goto cleanup;
        }
        bufs[i].length = bufs[i].buf.length;

        if (ioctl(fd, VIDIOC_QBUF, &bufs[i].buf) < 0) {
            perror("video: failed to queue buffer");
            goto cleanup;
        }
    }

    if (video_streamon(fd) < 0)
        goto cleanup;

    /* Main capture loop */
    fprintf(stderr, "video: entering capture loop\n");
    while (g_running) {
        fd_set fds;
        FD_ZERO(&fds);
        FD_SET(fd, &fds);

        struct timeval tv;
        tv.tv_sec  = 1;
        tv.tv_usec = 0;

        int ret = select(fd + 1, &fds, NULL, NULL, &tv);
        if (ret < 0) {
            if (errno == EINTR) continue;
            perror("video: select failed");
            break;
        }
        if (ret == 0) {
            fprintf(stderr, "video: select timeout\n");
            continue;
        }

        /* Dequeue a filled buffer */
        struct v4l2_buffer buf;
        memset(&buf, 0, sizeof(buf));
        buf.type   = V4L2_BUF_TYPE_VIDEO_CAPTURE;
        buf.memory = V4L2_MEMORY_MMAP;

        if (ioctl(fd, VIDIOC_DQBUF, &buf) < 0) {
            perror("video: dequeue failed");
            break;
        }

        /* Bounds-check the buffer index the driver gave us */
        if (buf.index >= buf_count) {
            fprintf(stderr, "video: bad buffer index %u (count=%u)\n",
                    buf.index, buf_count);
            /* Requeue and skip */
            ioctl(fd, VIDIOC_QBUF, &buf);
            continue;
        }

        /* Encode and enqueue the MJPEG frame */
        video_enqueue_frame((const uint8_t *)bufs[buf.index].start,
                            buf.bytesused);

        /* Re-queue the buffer */
        if (ioctl(fd, VIDIOC_QBUF, &buf) < 0) {
            perror("video: re-queue failed");
            break;
        }
    }

    /* Stop streaming */
    {
        enum v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
        ioctl(fd, VIDIOC_STREAMOFF, &type);
    }

cleanup:
    /* Unmap and release buffers */
    for (unsigned int i = 0; i < buf_count; i++) {
        if (bufs[i].start && bufs[i].start != MAP_FAILED)
            munmap(bufs[i].start, bufs[i].length);
    }
    close(fd);
    fprintf(stderr, "video: thread exited\n");
    return NULL;
}
