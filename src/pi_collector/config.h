#ifndef CONFIG_H
#define CONFIG_H

/* Default WebSocket server URL */
#define DEFAULT_WS_URL "ws://192.168.1.100:8765"

/* Video configuration */
#define DEFAULT_VIDEO_DEVICE "/dev/video0"
#define DEFAULT_VIDEO_WIDTH 1920
#define DEFAULT_VIDEO_HEIGHT 1080
#define DEFAULT_VIDEO_FPS 30

/* Audio configuration */
#define DEFAULT_AUDIO_DEVICE "hw:2,0"  /* C920 USB audio (card 2) */
#define DEFAULT_AUDIO_SAMPLE_RATE 32000
#define DEFAULT_AUDIO_CHANNELS 2
#define DEFAULT_AUDIO_BITS_PER_SAMPLE 16
#define DEFAULT_AUDIO_FRAMES_PER_READ 1024  /* ~21ms at 48kHz */

/* WebSocket configuration */
#define WS_RECONNECT_INTERVAL_MS 5000
#define WS_HEARTBEAT_INTERVAL_MS 30000
#define WS_HEARTBEAT_TIMEOUT_MS 60000

/* Queue configuration */
#define WS_QUEUE_CAPACITY 64

/* Logging */
#define LOG_TAG "parrot-collector"

typedef struct {
    const char *ws_url;
    const char *video_device;
    int video_width;
    int video_height;
    int video_fps;
    const char *audio_device;
    int audio_sample_rate;
    int audio_channels;
    int audio_bits;
    int audio_frames_per_read;
} collector_config_t;

/* Parse command-line arguments into config */
void config_parse(int argc, char *argv[], collector_config_t *cfg);

/* Print configuration */
void config_print(const collector_config_t *cfg);

#endif
