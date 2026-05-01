#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "mpp_encoder.h"

#include "rk_mpi.h"
#include "mpp_frame.h"
#include "mpp_buffer.h"
#include "mpp_packet.h"

/* Internal context */
struct mpp_encoder_ctx {
    MppCtx          mpp_ctx;
    MppApi          *mpi;
    MppBufferGroup  frm_group;   /* input frame buffers */
    MppBufferGroup  pkt_group;   /* output packet buffers */
    MppBuffer       frm_buf;     /* current input buffer */
    MppPacket       packet;      /* current output packet */
    MppFrame        frame;       /* reusable MppFrame */
    uint8_t        *pkt_buf;     /* internal packet buffer for caller */
    size_t          pkt_buf_sz;
    int             width;
    int             height;
    int             fps;
    int             bitrate_bps;
    int             gop;
    int             codec;
    uint32_t        fmt;         /* V4L2 pixel format */
};

/* Map V4L2 pixel format to MPP frame format */
static MppFrameFormat v4l2_to_mpp_fmt(uint32_t v4l2_fmt)
{
    switch (v4l2_fmt) {
    case 0x3231564E: /* V4L2_PIX_FMT_NV12 ('NV12') */
        return MPP_FMT_YUV420SP;
    case 0x56595559: /* V4L2_PIX_FMT_YUYV ('YUYV') */
        return MPP_FMT_YUV422_YUYV;
    default:
        return MPP_FMT_YUV420SP; /* default to NV12 */
    }
}

/* Calculate bytes per frame from format and dimensions */
static size_t calc_frame_size(uint32_t fmt, int w, int h)
{
    switch (fmt) {
    case 0x3231564E: /* NV12: Y + UV (4:2:0) = 1.5 bytes/pixel */
        return (size_t)w * h * 3 / 2;
    case 0x56595559: /* YUYV: 2 bytes/pixel */
        return (size_t)w * h * 2;
    default:
        return (size_t)w * h * 3 / 2;
    }
}

/* Map V4L2 format to RK format for MPP frame config */
static MppFrameFormat get_mpp_format(uint32_t fmt)
{
    switch (fmt) {
    case 0x3231564E: /* NV12 */
        return MPP_FMT_YUV420SP;
    case 0x56595559: /* YUYV */
        return MPP_FMT_YUV422_YUYV;
    default:
        return MPP_FMT_YUV420SP;
    }
}

/* Check if format is YUV420 family (needs 1.5x size) */
static int is_yuv420(uint32_t fmt)
{
    return fmt == 0x3231564E; /* NV12 */
}

mpp_encoder_ctx_t *mpp_encoder_create(int width, int height, int fps,
                                       int bitrate_bps, int gop,
                                       int codec, uint32_t fmt)
{
    MPP_RET ret;
    mpp_encoder_ctx_t *ctx = calloc(1, sizeof(mpp_encoder_ctx_t));
    if (!ctx) {
        fprintf(stderr, "mpp_encoder: malloc failed\n");
        return NULL;
    }

    ctx->width       = width;
    ctx->height      = height;
    ctx->fps         = fps;
    ctx->bitrate_bps = bitrate_bps;
    ctx->gop         = gop > 0 ? gop : fps * 2;
    ctx->codec       = codec;
    ctx->fmt         = fmt;
    ctx->pkt_buf_sz  = (size_t)width * height * 3 / 2; /* generous output buffer */

    /* Allocate output packet buffer */
    ctx->pkt_buf = malloc(ctx->pkt_buf_sz);
    if (!ctx->pkt_buf) {
        fprintf(stderr, "mpp_encoder: malloc failed for pkt_buf\n");
        goto fail;
    }

    /* Create MPP context */
    ret = mpp_create(&ctx->mpp_ctx, &ctx->mpi);
    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: mpp_create failed (%d)\n", ret);
        goto fail;
    }

    /* Initialize as encoder */
    MppCodingType mpp_codec = (codec == MPP_ENCODER_H265)
                              ? MPP_VIDEO_CodingHEVC
                              : MPP_VIDEO_CodingAVC;
    ret = mpp_init(ctx->mpp_ctx, MPP_CTX_ENC, mpp_codec);
    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: mpp_init failed (%d)\n", ret);
        goto fail;
    }

    /* Configure encoder */
    MppEncCfg cfg;
    ret = mpp_enc_cfg_init(&cfg);
    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: mpp_enc_cfg_init failed (%d)\n", ret);
        goto fail;
    }

    /* Read default config from encoder */
    ret = ctx->mpi->control(ctx->mpp_ctx, MPP_ENC_GET_CFG, cfg);
    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: MPP_ENC_GET_CFG failed (%d)\n", ret);
        mpp_enc_cfg_deinit(cfg);
        goto fail;
    }

    /* Set resolution */
    ret = mpp_enc_cfg_set_s32(cfg, "prep:width", width);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "prep:height", height);
    /* For YUV420SP: hor_stride = width, ver_stride = height */
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "prep:hor_stride", is_yuv420(fmt) ? width : width * 2);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "prep:ver_stride", height);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:quality", MPP_ENC_RC_QUALITY_BETTER);

    /* Rate control: CBR */
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:mode", MPP_ENC_RC_MODE_CBR);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:bps_target", bitrate_bps);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:bps_max", bitrate_bps * 11 / 10);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:bps_min", bitrate_bps * 9 / 10);

    /* Frame rate */
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:fps_in_flex", 0);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:fps_in_num", fps);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:fps_in_denom", 1);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:fps_out_num", fps);
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:fps_out_denom", 1);

    /* GOP size */
    if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "rc:gop", ctx->gop);

    /* H.264 profile */
    if (codec == MPP_ENCODER_H264) {
        if (ret == MPP_OK) ret = mpp_enc_cfg_set_s32(cfg, "h264:profile", MPP_VIDEO_PROFILE_AVC_HIGH);
    }

    /* Apply configuration */
    if (ret == MPP_OK) {
        ret = ctx->mpi->control(ctx->mpp_ctx, MPP_ENC_SET_CFG, cfg);
    }
    mpp_enc_cfg_deinit(cfg);

    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: failed to set encoder config (%d)\n", ret);
        goto fail;
    }

    /* Set additional encoder options via control commands */
    MppEncSliceSplit split_cfg;
    memset(&split_cfg, 0, sizeof(split_cfg));
    split_cfg.split_mode = MPP_ENC_SPLIT_BY_BYTE;
    split_cfg.split_size = 1500; /* MTU-sized NALU fragments for network streaming */
    ctx->mpi->control(ctx->mpp_ctx, MPP_ENC_SET_SPLIT, &split_cfg);

    /* Create reusable MppFrame */
    ret = mpp_frame_init(&ctx->frame);
    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: mpp_frame_init failed (%d)\n", ret);
        goto fail;
    }
    mpp_frame_set_width(ctx->frame, width);
    mpp_frame_set_height(ctx->frame, height);
    mpp_frame_set_hor_stride(ctx->frame, is_yuv420(fmt) ? width : width * 2);
    mpp_frame_set_ver_stride(ctx->frame, height);
    mpp_frame_set_fmt(ctx->frame, get_mpp_format(fmt));

    /* Create reusable MppPacket for output */
    ret = mpp_packet_init(&ctx->packet, ctx->pkt_buf, ctx->pkt_buf_sz);
    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: mpp_packet_init failed (%d)\n", ret);
        goto fail;
    }

    fprintf(stderr, "mpp: encoder created %dx%d %s @%dbps fps=%d\n",
            width, height,
            codec == MPP_ENCODER_H265 ? "H.265" : "H.264",
            bitrate_bps, fps);
    return ctx;

fail:
    mpp_encoder_destroy(ctx);
    return NULL;
}

void mpp_encoder_destroy(mpp_encoder_ctx_t *ctx)
{
    if (!ctx) return;

    if (ctx->mpp_ctx) {
        ctx->mpi->reset(ctx->mpp_ctx);
        mpp_destroy(ctx->mpp_ctx);
    }
    if (ctx->frame) mpp_frame_deinit(&ctx->frame);
    if (ctx->packet) mpp_packet_deinit(&ctx->packet);
    if (ctx->frm_buf) mpp_buffer_put(ctx->frm_buf);
    free(ctx->pkt_buf);
    free(ctx);
}

int mpp_encoder_encode(mpp_encoder_ctx_t *ctx,
                       const uint8_t *data, size_t len,
                       const uint8_t **out, size_t *out_len)
{
    MPP_RET ret;
    size_t expected = calc_frame_size(ctx->fmt, ctx->width, ctx->height);

    if (len != expected) {
        fprintf(stderr, "mpp_encoder: frame size mismatch: expected %zu, got %zu\n",
                expected, len);
        return -1;
    }

    /* Allocate or re-use input buffer */
    if (!ctx->frm_buf) {
        ret = mpp_buffer_get(NULL, &ctx->frm_buf, len);
        if (ret != MPP_OK) {
            fprintf(stderr, "mpp_encoder: failed to allocate input buffer (%d)\n", ret);
            return -1;
        }
    }

    /* Copy raw YUV data into MPP buffer */
    memcpy(mpp_buffer_get_ptr(ctx->frm_buf), data, len);
    mpp_frame_set_buffer(ctx->frame, ctx->frm_buf);

    /* Feed frame to encoder */
    ret = ctx->mpi->encode_put_frame(ctx->mpp_ctx, ctx->frame);
    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: encode_put_frame failed (%d)\n", ret);
        return -1;
    }

    /* Get encoded packet */
    ret = ctx->mpi->encode_get_packet(ctx->mpp_ctx, &ctx->packet);
    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: encode_get_packet failed (%d)\n", ret);
        return -1;
    }

    /* Extract NALU data */
    const uint8_t *ptr = (const uint8_t *)mpp_packet_get_pos(ctx->packet);
    size_t pkt_len = mpp_packet_get_length(ctx->packet);

    /* Copy to internal buffer (packet buffer may be overwritten next call) */
    if (pkt_len > ctx->pkt_buf_sz) {
        fprintf(stderr, "mpp_encoder: encoded frame too large (%zu > %zu)\n",
                pkt_len, ctx->pkt_buf_sz);
        return -1;
    }
    memcpy(ctx->pkt_buf, ptr, pkt_len);

    *out = ctx->pkt_buf;
    *out_len = pkt_len;

    /* Release the packet so encoder can re-use it */
    mpp_packet_deinit(ctx->packet);
    ret = mpp_packet_init(&ctx->packet, ctx->pkt_buf, ctx->pkt_buf_sz);
    if (ret != MPP_OK) {
        fprintf(stderr, "mpp_encoder: failed to re-init packet (%d)\n", ret);
        return -1;
    }

    return 0;
}

size_t mpp_encoder_frame_size(mpp_encoder_ctx_t *ctx)
{
    return calc_frame_size(ctx->fmt, ctx->width, ctx->height);
}
