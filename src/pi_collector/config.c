#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <getopt.h>
#include "config.h"

static void print_usage(const char *prog) {
    fprintf(stderr,
        "Usage: %s [OPTIONS]\n"
        "\n"
        "Options:\n"
        "  --ws-url <url>          WebSocket server URL (default: %s)\n"
        "  --video-device <path>   V4L2 device path (default: %s)\n"
        "  --audio-device <path>   ALSA device path (default: %s)\n"
        "  --width <N>             Video width (default: %d)\n"
        "  --height <N>            Video height (default: %d)\n"
        "  --help                  Show this help message\n",
        prog,
        DEFAULT_WS_URL,
        DEFAULT_VIDEO_DEVICE,
        DEFAULT_AUDIO_DEVICE,
        DEFAULT_VIDEO_WIDTH,
        DEFAULT_VIDEO_HEIGHT);
}

void config_parse(int argc, char *argv[], collector_config_t *cfg) {
    /* Set defaults */
    cfg->ws_url = DEFAULT_WS_URL;
    cfg->video_device = DEFAULT_VIDEO_DEVICE;
    cfg->video_width = DEFAULT_VIDEO_WIDTH;
    cfg->video_height = DEFAULT_VIDEO_HEIGHT;
    cfg->video_fps = DEFAULT_VIDEO_FPS;
    cfg->audio_device = DEFAULT_AUDIO_DEVICE;
    cfg->audio_sample_rate = DEFAULT_AUDIO_SAMPLE_RATE;
    cfg->audio_channels = DEFAULT_AUDIO_CHANNELS;
    cfg->audio_bits = DEFAULT_AUDIO_BITS_PER_SAMPLE;
    cfg->audio_frames_per_read = DEFAULT_AUDIO_FRAMES_PER_READ;

    static struct option long_options[] = {
        {"ws-url",        required_argument, 0, 'w'},
        {"video-device",  required_argument, 0, 'v'},
        {"audio-device",  required_argument, 0, 'a'},
        {"width",         required_argument, 0, 'W'},
        {"height",        required_argument, 0, 'H'},
        {"help",          no_argument,       0, 'h'},
        {0, 0, 0, 0}
    };

    int opt;
    int option_index = 0;
    optind = 1; /* reset getopt */

    while ((opt = getopt_long(argc, argv, "+", long_options, &option_index)) != -1) {
        switch (opt) {
        case 'w':
            cfg->ws_url = optarg;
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
        case 'H':
            cfg->video_height = atoi(optarg);
            if (cfg->video_height <= 0) {
                fprintf(stderr, "Invalid height: %s\n", optarg);
                exit(EXIT_FAILURE);
            }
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
    printf("  Video resolution: %dx%d @ %d fps\n",
           cfg->video_width, cfg->video_height, cfg->video_fps);
    printf("  Audio device:    %s\n", cfg->audio_device);
    printf("  Audio:           %d Hz, %d ch, %d-bit\n",
           cfg->audio_sample_rate, cfg->audio_channels, cfg->audio_bits);
}
