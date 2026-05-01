#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <getopt.h>
#include "config.h"

/* ============================================================ */
/*  Minimal JSON helpers (no external library)                   */
/* ============================================================ */

/* Find a string value for "key" in a flat JSON object. Returns pointer to start of value, or NULL. */
static const char *json_find_string(const char *json, const char *key)
{
    char search[64];
    snprintf(search, sizeof(search), "\"%s\"", key);
    const char *p = strstr(json, search);
    if (!p) return NULL;
    p += strlen(search);
    /* Skip whitespace and colon */
    while (*p == ' ' || *p == '\t' || *p == '\n' || *p == ':') p++;
    if (*p != '"') return NULL;
    return p + 1;  /* point to first char of value */
}

/* Extract a string value into out buffer. Returns out on success, NULL on failure. */
static char *json_get_string(const char *json, const char *key, char *out, size_t out_sz)
{
    const char *p = json_find_string(json, key);
    if (!p) return NULL;
    const char *end = strchr(p, '"');
    if (!end) return NULL;
    size_t len = (size_t)(end - p);
    if (len >= out_sz) len = out_sz - 1;
    memcpy(out, p, len);
    out[len] = '\0';
    return out;
}

/* Find an integer value for "key" in a flat JSON object. Returns defval if not found. */
static int json_get_int(const char *json, const char *key, int defval)
{
    char search[64];
    snprintf(search, sizeof(search), "\"%s\"", key);
    const char *p = strstr(json, search);
    if (!p) return defval;
    p += strlen(search);
    while (*p == ' ' || *p == '\t' || *p == '\n' || *p == ':') p++;
    if (*p < '0' || *p > '9') {
        if (*p == '-') p++; else return defval;
    }
    return atoi(p);
}

/* ============================================================ */
/*  device.json loader                                           */
/* ============================================================ */

void config_load_file(collector_config_t *cfg, const char *path)
{
    FILE *f = fopen(path, "r");
    if (!f) return;

    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    if (sz <= 0 || sz > 65536) { fclose(f); return; }

    char *buf = malloc((size_t)sz + 1);
    if (!buf) { fclose(f); return; }

    fseek(f, 0, SEEK_SET);
    size_t nread = fread(buf, 1, (size_t)sz, f);
    fclose(f);
    buf[nread] = '\0';

    /* Apply values from JSON onto config (only fields that exist) */
    char tmp[256];

    if (json_get_string(buf, "ws_host", tmp, sizeof(tmp))) {
        strncpy(cfg->ws_url, tmp, sizeof(cfg->ws_url) - 1);
    }
    int ws_port = json_get_int(buf, "ws_port", -1);
    if (ws_port > 0) {
        /* Rebuild URL with new port — store port temporarily */
        char host[128];
        /* Parse existing URL to get host */
        const char *scheme = strstr(cfg->ws_url, "://");
        if (scheme) {
            size_t hlen = (size_t)(scheme - cfg->ws_url);
            memcpy(host, cfg->ws_url, hlen);
            host[hlen] = '\0';
            const char *colon = strchr(scheme + 3, ':');
            if (colon) {
                size_t hlen2 = (size_t)(colon - scheme - 3);
                memcpy(host, scheme + 3, hlen2);
                host[hlen2] = '\0';
            }
        } else {
            strncpy(host, cfg->ws_url, sizeof(host) - 1);
        }
        snprintf(cfg->ws_url, sizeof(cfg->ws_url), "ws://%s:%d", host, ws_port);
    }

    if (json_get_string(buf, "video_device", tmp, sizeof(tmp)))
        cfg->video_device = strdup(tmp);
    cfg->video_width  = json_get_int(buf, "video_width",  cfg->video_width);
    cfg->video_height = json_get_int(buf, "video_height", cfg->video_height);
    cfg->video_fps    = json_get_int(buf, "video_fps",    cfg->video_fps);
    cfg->video_bitrate = json_get_int(buf, "video_bitrate", cfg->video_bitrate);
    /* bitrates in device.json are in kbps for human readability */
    if (json_get_int(buf, "video_bitrate", -1) > 0 && cfg->video_bitrate < 100000)
        cfg->video_bitrate *= 1000;

    if (json_get_string(buf, "video_codec", tmp, sizeof(tmp))) {
        if (strcmp(tmp, "h264") == 0 || strcmp(tmp, "h265") == 0)
            cfg->video_codec = strdup(tmp);
    }
    if (json_get_string(buf, "video_fmt", tmp, sizeof(tmp))) {
        if (strcmp(tmp, "nv12") == 0 || strcmp(tmp, "yuyv") == 0)
            cfg->video_fmt = strdup(tmp);
    }
    if (json_get_string(buf, "audio_device", tmp, sizeof(tmp)))
        cfg->audio_device = strdup(tmp);
    cfg->audio_sample_rate    = json_get_int(buf, "audio_sample_rate", cfg->audio_sample_rate);
    cfg->audio_channels       = json_get_int(buf, "audio_channels",    cfg->audio_channels);
    cfg->audio_bits           = json_get_int(buf, "audio_bits",        cfg->audio_bits);
    cfg->audio_frames_per_read = json_get_int(buf, "audio_frames_per_read", cfg->audio_frames_per_read);

    fprintf(stderr, "[%s] loaded config from %s\n", LOG_TAG, path);
    free(buf);
}

/* ============================================================ */
/*  Build ws_url from host + port                                */
/* ============================================================ */

void config_build_url(collector_config_t *cfg, const char *host, int port)
{
    snprintf(cfg->ws_url, sizeof(cfg->ws_url), "ws://%s:%d", host, port);
}

/* ============================================================ */
/*  Usage                                                        */
/* ============================================================ */

static void print_usage(const char *prog) {
    fprintf(stderr,
        "Usage: %s [OPTIONS]\n"
        "\n"
        "Options:\n"
        "  --ws-host <host>        WebSocket server host (default: %s)\n"
        "  --ws-port <port>        WebSocket server port (default: %d)\n"
        "  --video-device <path>   V4L2 device path (default: %s)\n"
        "  --audio-device <path>   ALSA device path (default: %s)\n"
        "  --width <N>             Video width (default: %d)\n"
        "  --height <N>            Video height (default: %d)\n"
        "  --fps <N>               Video framerate (default: %d)\n"
        "  --bitrate <kbps>        Video bitrate in kbps, CBR (default: %d)\n"
        "  --codec <h264|h265>     Video codec (default: %s)\n"
        "  --fmt <nv12|yuyv>       V4L2 input format (default: %s)\n"
        "  --help                  Show this help message\n"
        "\n"
        "Config file: " CONFIG_FILE_NAME " in current dir or /opt/rk-collector/\n"
        "Priority: CLI args > " CONFIG_FILE_NAME " > built-in defaults\n",
        prog,
        DEFAULT_WS_HOST,
        DEFAULT_WS_PORT,
        DEFAULT_VIDEO_DEVICE,
        DEFAULT_AUDIO_DEVICE,
        DEFAULT_VIDEO_WIDTH,
        DEFAULT_VIDEO_HEIGHT,
        DEFAULT_VIDEO_FPS,
        DEFAULT_VIDEO_BITRATE / 1000,
        DEFAULT_VIDEO_CODEC,
        DEFAULT_VIDEO_FMT);
}

/* ============================================================ */
/*  Parse: defaults → device.json → CLI args                    */
/* ============================================================ */

void config_parse(int argc, char *argv[], collector_config_t *cfg) {
    /* Step 1: Built-in defaults */
    config_build_url(cfg, DEFAULT_WS_HOST, DEFAULT_WS_PORT);
    cfg->video_device = DEFAULT_VIDEO_DEVICE;
    cfg->video_width = DEFAULT_VIDEO_WIDTH;
    cfg->video_height = DEFAULT_VIDEO_HEIGHT;
    cfg->video_fps = DEFAULT_VIDEO_FPS;
    cfg->video_bitrate = DEFAULT_VIDEO_BITRATE;
    cfg->video_gop = DEFAULT_VIDEO_GOP;
    cfg->video_codec = DEFAULT_VIDEO_CODEC;
    cfg->video_fmt = DEFAULT_VIDEO_FMT;
    cfg->audio_device = DEFAULT_AUDIO_DEVICE;
    cfg->audio_sample_rate = DEFAULT_AUDIO_SAMPLE_RATE;
    cfg->audio_channels = DEFAULT_AUDIO_CHANNELS;
    cfg->audio_bits = DEFAULT_AUDIO_BITS_PER_SAMPLE;
    cfg->audio_frames_per_read = DEFAULT_AUDIO_FRAMES_PER_READ;

    /* Step 2: Load device.json (if present) */
    config_load_file(cfg, CONFIG_FILE_NAME);
    config_load_file(cfg, "/opt/rk-collector/" CONFIG_FILE_NAME);

    /* Step 3: CLI arguments override everything */
    static struct option long_options[] = {
        {"ws-host",       required_argument, 0, 'H'},
        {"ws-port",       required_argument, 0, 'P'},
        {"ws-url",        required_argument, 0, 'w'},  /* legacy compat */
        {"video-device",  required_argument, 0, 'v'},
        {"audio-device",  required_argument, 0, 'a'},
        {"width",         required_argument, 0, 'W'},
        {"height",        required_argument, 0, 'Ht'},
        {"fps",           required_argument, 0, 'f'},
        {"bitrate",       required_argument, 0, 'b'},
        {"codec",         required_argument, 0, 'c'},
        {"fmt",           required_argument, 0, 'm'},
        {"help",          no_argument,       0, 'h'},
        {0, 0, 0, 0}
    };

    int opt;
    int option_index = 0;
    optind = 1; /* reset getopt */

    while ((opt = getopt_long(argc, argv, "+", long_options, &option_index)) != -1) {
        switch (opt) {
        case 'H':
            config_build_url(cfg, optarg, DEFAULT_WS_PORT);
            break;
        case 'P': {
            int port = atoi(optarg);
            if (port > 0) {
                /* Parse host from existing URL, rebuild with new port */
                char host[128];
                const char *scheme = strstr(cfg->ws_url, "://");
                if (scheme) {
                    size_t hlen = (size_t)(scheme - cfg->ws_url);
                    memcpy(host, cfg->ws_url, hlen);
                    host[hlen] = '\0';
                    const char *colon = strchr(scheme + 3, ':');
                    if (colon) {
                        size_t hlen2 = (size_t)(colon - scheme - 3);
                        memcpy(host, scheme + 3, hlen2);
                        host[hlen2] = '\0';
                    }
                } else {
                    strncpy(host, cfg->ws_url, sizeof(host) - 1);
                }
                config_build_url(cfg, host, port);
            }
            break;
        }
        case 'w':
            /* Legacy --ws-url: parse and set */
            {
                const char *p = optarg;
                if (strncmp(p, "ws://", 5) == 0) p += 5;
                else if (strncmp(p, "wss://", 6) == 0) p += 6;
                char host[128];
                int port = DEFAULT_WS_PORT;
                const char *colon = strchr(p, ':');
                const char *slash = strchr(p, '/');
                if (colon) {
                    size_t hlen = (size_t)(colon - p);
                    if (hlen >= sizeof(host)) hlen = sizeof(host) - 1;
                    memcpy(host, p, hlen);
                    host[hlen] = '\0';
                    port = atoi(colon + 1);
                } else if (slash) {
                    size_t hlen = (size_t)(slash - p);
                    if (hlen >= sizeof(host)) hlen = sizeof(host) - 1;
                    memcpy(host, p, hlen);
                    host[hlen] = '\0';
                } else {
                    strncpy(host, p, sizeof(host) - 1);
                }
                config_build_url(cfg, host, port);
            }
            break;
        case 'v':
            cfg->video_device = optarg;
            break;
        case 'a':
            cfg->audio_device = optarg;
            break;
        case 'W':
            cfg->video_width = atoi(optarg);
            if (cfg->video_width <= 0) {
                fprintf(stderr, "Invalid width: %s\n", optarg);
                exit(EXIT_FAILURE);
            }
            break;
        case 'Ht':
            cfg->video_height = atoi(optarg);
            if (cfg->video_height <= 0) {
                fprintf(stderr, "Invalid height: %s\n", optarg);
                exit(EXIT_FAILURE);
            }
            break;
        case 'f':
            cfg->video_fps = atoi(optarg);
            if (cfg->video_fps <= 0) {
                fprintf(stderr, "Invalid fps: %s\n", optarg);
                exit(EXIT_FAILURE);
            }
            break;
        case 'b': {
            int kbps = atoi(optarg);
            if (kbps <= 0) {
                fprintf(stderr, "Invalid bitrate: %s\n", optarg);
                exit(EXIT_FAILURE);
            }
            cfg->video_bitrate = kbps * 1000;
            break;
        }
        case 'c':
            if (strcmp(optarg, "h264") != 0 && strcmp(optarg, "h265") != 0) {
                fprintf(stderr, "Invalid codec: %s (must be h264 or h265)\n", optarg);
                exit(EXIT_FAILURE);
            }
            cfg->video_codec = optarg;
            break;
        case 'm':
            if (strcmp(optarg, "nv12") != 0 && strcmp(optarg, "yuyv") != 0) {
                fprintf(stderr, "Invalid format: %s (must be nv12 or yuyv)\n", optarg);
                exit(EXIT_FAILURE);
            }
            cfg->video_fmt = optarg;
            break;
        case 'h':
            print_usage(argv[0]);
            exit(EXIT_SUCCESS);
        default:
            print_usage(argv[0]);
            exit(EXIT_FAILURE);
        }
    }
}

void config_print(const collector_config_t *cfg) {
    printf("[%s] configuration:\n", LOG_TAG);
    printf("  WebSocket URL:   %s\n", cfg->ws_url);
    printf("  Video device:    %s\n", cfg->video_device);
    printf("  Video:           %dx%d @ %d fps, %s, %d kbps CBR, fmt=%s\n",
           cfg->video_width, cfg->video_height, cfg->video_fps,
           cfg->video_codec, cfg->video_bitrate / 1000, cfg->video_fmt);
    printf("  Audio device:    %s\n", cfg->audio_device);
    printf("  Audio:           %d Hz, %d ch, %d-bit\n",
           cfg->audio_sample_rate, cfg->audio_channels, cfg->audio_bits);
}
