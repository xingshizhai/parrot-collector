#ifndef MPP_ENCODER_H
#define MPP_ENCODER_H

#include <stdint.h>
#include <stddef.h>

typedef struct mpp_encoder_ctx mpp_encoder_ctx_t;

/* Encoder codec selection */
#define MPP_ENCODER_H264  0
#define MPP_ENCODER_H265  1

/* Create and configure an MPP hardware encoder.
 *
 * Parameters:
 *   width, height  — frame resolution
 *   fps            — target framerate
 *   bitrate_bps    — target bitrate in bits per second (CBR)
 *   gop            — keyframe interval in frames (0 = fps * 2)
 *   codec          — MPP_ENCODER_H264 or MPP_ENCODER_H265
 *   fmt            — input pixel format: V4L2_PIX_FMT_NV12 or V4L2_PIX_FMT_YUYV
 *
 * Returns a context pointer on success, NULL on failure.
 */
mpp_encoder_ctx_t *mpp_encoder_create(int width, int height, int fps,
                                       int bitrate_bps, int gop,
                                       int codec, uint32_t fmt);

/* Release all MPP resources. */
void mpp_encoder_destroy(mpp_encoder_ctx_t *ctx);

/* Encode one YUV frame to H.264/H.265 NAL unit(s).
 *
 * The caller provides a raw YUV frame (NV12 or YUYV) via @data/@len.
 * On success, @out points to the encoded NALU data and @out_len is set.
 * The returned buffer is owned by the encoder and is valid until the next
 * call to mpp_encoder_encode or mpp_encoder_destroy.
 *
 * Returns 0 on success, -1 on failure.
 */
int mpp_encoder_encode(mpp_encoder_ctx_t *ctx,
                       const uint8_t *data, size_t len,
                       const uint8_t **out, size_t *out_len);

/* Return the expected input frame size in bytes (for validation). */
size_t mpp_encoder_frame_size(mpp_encoder_ctx_t *ctx);

#endif /* MPP_ENCODER_H */
