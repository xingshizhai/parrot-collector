#ifndef CONFIG_H
#define CONFIG_H

#define CONFIG_FILE_NAME "device.json"

/* Default WebSocket server host and port */
#define DEFAULT_WS_HOST "192.168.1.101"
#define DEFAULT_WS_PORT 8765

/* Video configuration */
#define DEFAULT_VIDEO_DEVICE "/dev/video0"
#define DEFAULT_VIDEO_WIDTH 1920
#define DEFAULT_VIDEO_HEIGHT 1080
#define DEFAULT_VIDEO_FPS 30
#define DEFAULT_VIDEO_BITRATE 2000000   /* 2 Mbps CBR */
#define DEFAULT_VIDEO_GOP 0             /* 0 = fps * 2 (auto) */
#define DEFAULT_VIDEO_CODEC "h264"      /* h264 or h265 */
#define DEFAULT_VIDEO_FMT "nv12"        /* nv12 or yuyv */

/* Audio configuration */
#define DEFAULT_AUDIO_DEVICE "hw:2,0"
#define DEFAULT_AUDIO_SAMPLE_RATE 32000
#define DEFAULT_AUDIO_CHANNELS 2
#define DEFAULT_AUDIO_BITS_PER_SAMPLE 16
#define DEFAULT_AUDIO_FRAMES_PER_READ 1024

/* WebSocket configuration */
#define WS_RECONNECT_INTERVAL_MS 5000
#define WS_HEARTBEAT_INTERVAL_MS 30000
#define WS_HEARTBEAT_TIMEOUT_MS 60000

/* Queue configuration */
#define WS_QUEUE_CAPACITY 64

/* Logging */
#define LOG_TAG "parrot-collector"

/* Max length for constructed ws_url string */
#define WS_URL_MAX 256

typedef struct {
    char ws_url[WS_URL_MAX];      /* constructed "ws://host:port" */
    const char *video_device;
    int video_width;
    int video_height;
    int video_fps;
    int video_bitrate;
    int video_gop;
    const char *video_codec;    /* "h264" or "h265" */
    const char *video_fmt;      /* "nv12" or "yuyv" */
    const char *audio_device;
    int audio_sample_rate;
    int audio_channels;
    int audio_bits;
    int audio_frames_per_read;
} collector_config_t;

/* Load configuration from a JSON file (applies on top of defaults) */
void config_load_file(collector_config_t *cfg, const char *path);

/* Parse command-line arguments into config (overrides file config) */
void config_parse(int argc, char *argv[], collector_config_t *cfg);

/* Print configuration */
void config_print(const collector_config_t *cfg);

/* Build ws_url from host + port */
void config_build_url(collector_config_t *cfg, const char *host, int port);

#endif
