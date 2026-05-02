/* ffmpeg_capture.h — Fork FFmpeg for A/V capture, read MPEG-TS from stdout */
#ifndef FFMPEG_CAPTURE_H
#define FFMPEG_CAPTURE_H

#include "config.h"
#include "ws_queue.h"

/* Entry point for the ffmpeg capture thread.
 * arg: collector_config_t * */
void *ffmpeg_capture_thread(void *arg);

/* Set the queue that captured MPEG-TS frames are pushed to. */
void ffmpeg_set_queue(ws_queue_t *q);

/* Global: current FFmpeg child PID (0 if not running). */
extern volatile int g_ffmpeg_pid;

#endif /* FFMPEG_CAPTURE_H */
