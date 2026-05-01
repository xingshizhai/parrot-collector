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

#include "config.h"
#include "protocol.h"
#include "ws_queue.h"
#include "mpp_encoder.h"

extern volatile int g_running;
extern volatile int g_capture_enabled;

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

/* Set V4L2 format: NV12 or YUYV depending on config */
static int video_set_format(int fd, int width, int height, const char *fmt_str) {
    struct v4l2_format fmt;
    uint32_t pixfmt;

    /* Choose pixel format: NV12 is preferred for MPP encoder */
    if (strcmp(fmt_str, "yuyv") == 0) {
        pixfmt = V4L2_PIX_FMT_YUYV;
    } else {
        pixfmt = V4L2_PIX_FMT_NV12;
    }

    memset(&fmt, 0, sizeof(fmt));
    fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    fmt.fmt.pix.width       = width;
    fmt.fmt.pix.height      = height;
    fmt.fmt.pix.pixelformat = pixfmt;
    fmt.fmt.pix.field       = V4L2_FIELD_NONE;

    if (ioctl(fd, VIDIOC_S_FMT, &fmt) < 0) {
        perror("video: failed to set format");
        return -1;
    }

    fprintf(stderr, "video: format set to %dx%d %.4s (got %dx%d)\n",
            width, height, (char *)&pixfmt,
            fmt.fmt.pix.width, fmt.fmt.pix.height);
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

/* Helper: V4L2 pixfmt to 32-bit magic for comparison */
static uint32_t pixfmt_magic(const char *fmt_str) {
    if (strcmp(fmt_str, "yuyv") == 0) return V4L2_PIX_FMT_YUYV;
    return V4L2_PIX_FMT_NV12;
}

/* Helper: bytes per frame for a given pixfmt */
static size_t frame_bytes(uint32_t pixfmt, int w, int h) {
    if (pixfmt == V4L2_PIX_FMT_YUYV) return (size_t)w * h * 2;
    return (size_t)w * h * 3 / 2;  /* NV12: 1.5 bytes/pixel */
}

/* ------------------------------------------------------------------ */
/* Thread entry point                                                 */
/* ------------------------------------------------------------------ */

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

    /* Determine pixel format from config string */
    uint32_t pixfmt = pixfmt_magic(cfg->video_fmt);

    if (video_set_format(fd, cfg->video_width, cfg->video_height, cfg->video_fmt) < 0)
        goto cleanup;
    if (video_set_fps(fd, cfg->video_fps) < 0)
        goto cleanup;

    /* Initialize MPP hardware encoder */
    int codec = (strcmp(cfg->video_codec, "h265") == 0)
                ? MPP_ENCODER_H265 : MPP_ENCODER_H264;
    mpp_encoder_ctx_t *enc = mpp_encoder_create(
        cfg->video_width, cfg->video_height,
        cfg->video_fps, cfg->video_bitrate,
        cfg->video_gop, codec, pixfmt);
    if (!enc) {
        fprintf(stderr, "video: failed to create MPP encoder\n");
        goto cleanup;
    }

    size_t raw_frame_size = frame_bytes(pixfmt, cfg->video_width, cfg->video_height);

    /* Allocate input buffer for raw YUV frames */
    uint8_t *raw_frame = malloc(raw_frame_size);
    if (!raw_frame) {
        fprintf(stderr, "video: failed to allocate frame buffer\n");
        goto cleanup_enc;
    }

    video_buf_t bufs[NUM_BUFFERS];
    unsigned int buf_count = 0;

    /* Request V4L2 buffers */
    struct v4l2_requestbuffers req;
    memset(&req, 0, sizeof(req));
    req.count  = NUM_BUFFERS;
    req.type   = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    req.memory = V4L2_MEMORY_MMAP;

    if (ioctl(fd, VIDIOC_REQBUFS, &req) < 0) {
        perror("video: failed to request buffers");
        goto cleanup_frame;
    }
    if (req.count < 2) {
        fprintf(stderr, "video: not enough buffers (%u)\n", req.count);
        goto cleanup_frame;
    }

    buf_count = req.count;
    for (unsigned int i = 0; i < buf_count; i++) {
        memset(&bufs[i].buf, 0, sizeof(struct v4l2_buffer));
        bufs[i].buf.type   = V4L2_BUF_TYPE_VIDEO_CAPTURE;
        bufs[i].buf.memory = V4L2_MEMORY_MMAP;
        bufs[i].buf.index  = i;

        if (ioctl(fd, VIDIOC_QUERYBUF, &bufs[i].buf) < 0) {
            perror("video: failed to query buffer");
            goto cleanup_frame;
        }

        bufs[i].start = mmap(NULL, bufs[i].buf.length,
                             PROT_READ | PROT_WRITE, MAP_SHARED,
                             fd, bufs[i].buf.m.offset);
        if (bufs[i].start == MAP_FAILED) {
            perror("video: mmap failed");
            goto cleanup_frame;
        }
        bufs[i].length = bufs[i].buf.length;

        if (ioctl(fd, VIDIOC_QBUF, &bufs[i].buf) < 0) {
            perror("video: failed to queue buffer");
            goto cleanup_frame;
        }
    }

    if (video_streamon(fd) < 0)
        goto cleanup_frame;

    /* Main capture loop */
    fprintf(stderr, "video: entering capture loop (MPP encoder active)\n");

    static uint16_t video_seq = 0;

    while (g_running) {
        if (!g_capture_enabled) {
            sleep(1);
            continue;
        }

        fd_set fds;
        FD_ZERO(&fds);
        FD_SET(fd, &fds);

        struct timeval tv;
        tv.tv_sec  = 2;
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

        /* Bounds-check the buffer index */
        if (buf.index >= buf_count) {
            fprintf(stderr, "video: bad buffer index %u (count=%u)\n",
                    buf.index, buf_count);
            ioctl(fd, VIDIOC_QBUF, &buf);
            continue;
        }

        /* Copy raw V4L2 frame to input buffer */
        size_t copy_len = buf.bytesused;
        if (copy_len > raw_frame_size) copy_len = raw_frame_size;
        memcpy(raw_frame, bufs[buf.index].start, copy_len);

        /* Encode via MPP hardware encoder */
        const uint8_t *encoded_data = NULL;
        size_t encoded_len = 0;

        if (mpp_encoder_encode(enc, raw_frame, raw_frame_size,
                               &encoded_data, &encoded_len) < 0) {
            fprintf(stderr, "video: MPP encode failed, skipping frame\n");
            /* Re-queue buffer and continue */
            ioctl(fd, VIDIOC_QBUF, &buf);
            continue;
        }

        /* PARROT-encode and enqueue the H.264/H.265 NALU */
        if (g_video_queue) {
            size_t total_len = PARROT_HDR_SIZE + encoded_len;
            if (total_len > WS_FRAME_MAX_SIZE) {
                fprintf(stderr, "video: frame too large (%zu), dropping\n", total_len);
            } else {
                ws_queue_item_t item = {0};
                item.type = WS_QUEUE_TYPE_VIDEO;
                item.timestamp_ms = current_time_ms();
                item.len = total_len;

                parrot_encode_header(item.data, PARROT_TYPE_VIDEO,
                                     video_seq++, item.timestamp_ms,
                                     (uint32_t)encoded_len,
                                     encoded_data, encoded_len);
                memcpy(item.data + PARROT_HDR_SIZE, encoded_data, encoded_len);

                if (ws_queue_enqueue(g_video_queue, &item) < 0) {
                    /* Queue shut down */
                }
            }
        }

        /* Re-queue the V4L2 buffer */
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

cleanup_frame:
    free(raw_frame);
cleanup_enc:
    mpp_encoder_destroy(enc);
cleanup:
    /* Unmap and release V4L2 buffers */
    for (unsigned int i = 0; i < buf_count; i++) {
        if (bufs[i].start && bufs[i].start != MAP_FAILED)
            munmap(bufs[i].start, bufs[i].length);
    }
    close(fd);
    fprintf(stderr, "video: thread exited\n");
    return NULL;
}
