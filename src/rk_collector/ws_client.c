#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>
#include <netdb.h>
#include <sys/ioctl.h>
#include <arpa/inet.h>
#include <libwebsockets.h>

/* LWS_NI_MAX_NAME was added in libwebsockets > 4.3; define fallback for 4.3.x */
#ifndef LWS_NI_MAX_NAME
#define LWS_NI_MAX_NAME 256
#endif
#include <time.h>
#include "config.h"
#include "protocol.h"
#include "ws_queue.h"
#include "ffmpeg_capture.h"

/* Forward: control command handler */
static void handle_control_cmd(const char *json, size_t len);
static void send_json_response(struct lws *wsi, const char *json, size_t len);

/* ------------------------------------------------------------------ */
/* Thread context: passed to ws_send_thread                           */
/* ------------------------------------------------------------------ */

typedef struct {
    ws_queue_t         *video_queue;
    ws_queue_t         *audio_queue;
    collector_config_t *config;
} ws_thread_ctx_t;

/* ------------------------------------------------------------------ */
/* Global state                                                       */
/* ------------------------------------------------------------------ */

static ws_queue_t         *g_video_queue      = NULL;
static ws_queue_t         *g_audio_queue      = NULL;
static volatile int        g_send_audio_next  = 0;     /* alternation flag: 0=video, 1=audio */
static struct lws         *g_wsi             = NULL;
static volatile int        g_connected        = 0;
extern volatile int        g_running;
extern volatile int        g_capture_enabled;
static volatile uint16_t   g_ctrl_seq         = 0;
static volatile int        g_send_start_sess  = 0;     /* send start_session from writable cb */
static volatile int        g_send_heartbeat   = 0;     /* send heartbeat from writable cb */
static volatile int        g_send_response    = 0;     /* send JSON response to PC */
static char                g_heartbeat_buf[128];       /* heartbeat JSON payload */
static volatile size_t     g_heartbeat_len    = 0;
static char                g_response_buf[512];        /* buffered JSON response to PC */
static volatile size_t     g_response_len     = 0;
/* Device capture config (points at main()'s collector_config_t for start_session) */
static collector_config_t *g_device_config     = NULL;

/* Pending config from PC command (applied by ws thread, read by capture threads) */
typedef struct {
    volatile int pending;
    int width;
    int height;
    int fps;
    int bitrate;
    char codec[16];
    char fmt[16];
    char errors[256];
} pending_config_t;

static pending_config_t g_pending_config = {0};

/* ------------------------------------------------------------------ */
/* Helpers                                                            */
/* ------------------------------------------------------------------ */

/* Current wall-clock time in milliseconds */
static uint32_t current_time_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (uint32_t)(ts.tv_sec * 1000ULL + ts.tv_nsec / 1000000ULL);
}

/* Monotonic uptime in milliseconds (for heartbeat) */
static uint32_t uptime_ms(void)
{
    static struct timespec boot_ts = {0, 0};
    if (boot_ts.tv_sec == 0) {
        clock_gettime(CLOCK_MONOTONIC, &boot_ts);
    }
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint32_t)((now.tv_sec  - boot_ts.tv_sec)  * 1000ULL +
                      (now.tv_nsec - boot_ts.tv_nsec) / 1000000ULL);
}

/* Parse a ws:// or wss:// URL into host, port, and path. */
static void parse_ws_url(const char *url, char *host, int *port, char *path)
{
    const char *p = url;

    /* Skip scheme */
    if (strncmp(p, "wss://", 6) == 0)      p += 6;
    else if (strncmp(p, "ws://", 5) == 0)  p += 5;

    const char *slash = strchr(p, '/');
    const char *colon = NULL;

    if (slash)
        colon = memchr(p, ':', (size_t)(slash - p));
    else
        colon = strchr(p, ':');

    if (colon) {
        int hlen = (int)(colon - p);
        if (hlen >= NI_MAXHOST) hlen = NI_MAXHOST - 1;
        memcpy(host, p, (size_t)hlen);
        host[hlen] = '\0';
        *port = atoi(colon + 1);
    } else {
        int hlen = slash ? (int)(slash - p) : (int)strlen(p);
        if (hlen >= NI_MAXHOST) hlen = NI_MAXHOST - 1;
        memcpy(host, p, (size_t)hlen);
        host[hlen] = '\0';
        *port = 8765;
    }

    if (slash)
        strncpy(path, slash, NI_MAXHOST - 1);
    else
        strcpy(path, "/");

    path[NI_MAXHOST - 1] = '\0';
}

/* Forward declaration */
static void send_control_frame(struct lws *wsi, const char *json, size_t json_len);
static void send_start_session(struct lws *wsi);

/* ------------------------------------------------------------------ */
/* libwebsockets callback                                             */
/* ------------------------------------------------------------------ */

static int ws_callback(struct lws *wsi, enum lws_callback_reasons reason,
                       void *user, void *in, size_t len)
{
    (void)user;

    switch (reason) {

    case LWS_CALLBACK_CLIENT_ESTABLISHED:
        fprintf(stderr, "ws: connected to server\n");
        g_wsi = wsi;
        g_connected = 1;
        g_ctrl_seq = 0;
        g_send_start_sess = 1;  /* will be sent from WRITEABLE callback */
        lws_callback_on_writable(wsi);
        break;

    case LWS_CALLBACK_CLIENT_RECEIVE:
        /* JSON control command from PC server — parse and act on it */
        if (in && len > 0) {
            /* Ensure null-terminated */
            char buf[512];
            size_t copy_len = len < sizeof(buf) - 1 ? len : sizeof(buf) - 1;
            memcpy(buf, in, copy_len);
            buf[copy_len] = '\0';
            handle_control_cmd(buf, copy_len);
        }
        break;

    case LWS_CALLBACK_CLIENT_WRITEABLE:
        if (!g_connected) break;

        /* If LWS is still draining a previous partial write, wait. */
        if (lws_partial_buffered(wsi)) {
            lws_callback_on_writable(wsi);
            break;
        }

        /* Send start_session once per connection (must match FFmpeg / arecord) */
        if (g_send_start_sess) {
            g_send_start_sess = 0;
            send_start_session(wsi);
            fprintf(stderr, "ws: sent start_session\n");
            break;
        }

        /* Send pending heartbeat */
        if (g_send_heartbeat) {
            size_t hlen = g_heartbeat_len;
            g_send_heartbeat = 0;
            send_control_frame(wsi, g_heartbeat_buf, hlen);
            break;
        }

        /* Send pending JSON response to PC */
        if (g_send_response) {
            size_t rlen = g_response_len;
            g_send_response = 0;
            send_json_response(wsi, g_response_buf, rlen);
            break;
        }

        /* Dequeue and send one data frame — alternate between audio and video */
        {
            ws_queue_t *primary   = g_send_audio_next ? g_audio_queue : g_video_queue;
            ws_queue_t *secondary = g_send_audio_next ? g_video_queue : g_audio_queue;
            g_send_audio_next = !g_send_audio_next;

            ws_queue_item_t item;
            int got = 0;
            if (primary   && ws_queue_try_dequeue(primary,   &item) == 0) got = 1;
            else if (secondary && ws_queue_try_dequeue(secondary, &item) == 0) got = 1;

            if (got) {
                size_t total = item.len + LWS_PRE;
                unsigned char *buf = (unsigned char *)malloc(total);
                if (buf) {
                    memcpy(buf + LWS_PRE, item.data, item.len);
                    int n = lws_write(wsi, buf + LWS_PRE, item.len,
                                      LWS_WRITE_BINARY);
                    free(buf);
                    if (n < (int)item.len)
                        fprintf(stderr, "ws: write failed (%d/%zu)\n", n, item.len);
                }
            }
        }
        break;

    case LWS_CALLBACK_CLIENT_CONNECTION_ERROR:
        fprintf(stderr, "ws: connection error\n");
        g_connected = 0;
        g_wsi = NULL;
        break;

    case LWS_CALLBACK_CLOSED:
    case LWS_CALLBACK_CLIENT_CLOSED:
        fprintf(stderr, "ws: connection closed\n");
        g_connected = 0;
        g_wsi = NULL;
        break;

    default:
        break;
    }

    return 0;
}

static const struct lws_protocols protocols[] = {
    {
        .name                  = "parrot-collector",
        .callback              = ws_callback,
        .per_session_data_size = 0,
        .rx_buffer_size        = 0,
    },
    { NULL, NULL, 0, 0 }
};

/* ------------------------------------------------------------------ */
/* Internal helpers: send a PARROT-encoded control frame              */
/* ------------------------------------------------------------------ */

static void send_start_session(struct lws *wsi)
{
    char buf[384];
    if (!g_device_config) {
        const char *fallback =
            "{\"cmd\":\"start_session\",\"config\":{"
            "\"resolution\":\"1280x720\","
            "\"audio_format\":\"32000Hz/16bit/stereo\"}}";
        send_control_frame(wsi, fallback, strlen(fallback));
        return;
    }
    collector_config_t *c = g_device_config;
    const char *ch = (c->audio_channels == 2) ? "stereo" : "mono";
    snprintf(buf, sizeof(buf),
             "{\"cmd\":\"start_session\",\"config\":{"
             "\"resolution\":\"%dx%d\","
             "\"audio_format\":\"%dHz/%dbit/%s\"}}",
             c->video_width, c->video_height,
             c->audio_sample_rate, c->audio_bits, ch);
    send_control_frame(wsi, buf, strlen(buf));
}

static void send_control_frame(struct lws *wsi, const char *json,
                               size_t json_len)
{
    uint8_t hdr[PARROT_HDR_SIZE];
    uint16_t seq = __atomic_add_fetch(&g_ctrl_seq, 1, __ATOMIC_SEQ_CST);

    parrot_encode_header(hdr, PARROT_TYPE_CONTROL, seq, current_time_ms(),
                         (uint32_t)json_len, (const uint8_t *)json, json_len);

    size_t total = json_len + PARROT_HDR_SIZE + LWS_PRE;
    unsigned char *buf = (unsigned char *)malloc(total);
    if (!buf) {
        fprintf(stderr, "ws: malloc failed for control frame\n");
        return;
    }
    memcpy(buf + LWS_PRE, hdr, PARROT_HDR_SIZE);
    memcpy(buf + LWS_PRE + PARROT_HDR_SIZE, json, json_len);

    int n = lws_write(wsi, buf + LWS_PRE,
                      (size_t)(PARROT_HDR_SIZE + (int)json_len),
                      LWS_WRITE_BINARY);
    free(buf);

    if (n < 0)
        fprintf(stderr, "ws: control frame write failed\n");
}

/* Send a raw JSON text frame to the PC server (not PARROT-encoded) */
static void send_json_response(struct lws *wsi, const char *json, size_t len)
{
    size_t total = len + LWS_PRE;
    unsigned char *buf = (unsigned char *)malloc(total);
    if (!buf) {
        fprintf(stderr, "ws: malloc failed for JSON response\n");
        return;
    }
    memcpy(buf + LWS_PRE, json, len);
    int n = lws_write(wsi, buf + LWS_PRE, len, LWS_WRITE_TEXT);
    free(buf);
    if (n < 0)
        fprintf(stderr, "ws: JSON response write failed\n");
}

/* Buffer a JSON response for sending from WRITEABLE callback */
static void queue_response(const char *json)
{
    size_t len = strlen(json);
    if (len >= sizeof(g_response_buf)) len = sizeof(g_response_buf) - 1;
    memcpy((void *)g_response_buf, json, len);
    g_response_buf[len] = '\0';
    g_response_len = len;
    g_send_response = 1;
    if (g_wsi)
        lws_callback_on_writable(g_wsi);
}

/* ------------------------------------------------------------------ */
/* Control command handler: parse JSON from PC and act                */
/* ------------------------------------------------------------------ */

/* Minimal JSON string extraction (no external library dependency) */
static const char *json_str(const char *json, const char *key, char *out, size_t out_sz)
{
    char search[64];
    snprintf(search, sizeof(search), "\"%s\"", key);
    const char *p = strstr(json, search);
    if (!p) return NULL;
    p += strlen(search);
    /* skip optional whitespace and colon */
    while (*p == ' ' || *p == '\t') p++;
    if (*p != ':') return NULL;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    if (*p != '"') return NULL;
    p++;
    const char *end = strchr(p, '"');
    if (!end) return NULL;
    size_t len = (size_t)(end - p);
    if (len >= out_sz) len = out_sz - 1;
    memcpy(out, p, len);
    out[len] = '\0';
    return out;
}

static int json_int(const char *json, const char *key, int defval)
{
    char search[64];
    snprintf(search, sizeof(search), "\"%s\"", key);
    const char *p = strstr(json, search);
    if (!p) return defval;
    p += strlen(search);
    while (*p == ' ' || *p == '\t') p++;
    if (*p != ':') return defval;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    return atoi(p);
}

static void handle_control_cmd(const char *json, size_t len)
{
    (void)len;
    char cmd[32] = {0};
    json_str(json, "cmd", cmd, sizeof(cmd));

    fprintf(stderr, "ws: received command: %s\n", cmd);

    if (strcmp(cmd, "start_capture") == 0) {
        g_capture_enabled = 1;
        queue_response("{\"cmd\":\"capture_started\"}");
        fprintf(stderr, "ws: capture enabled\n");
    }
    else if (strcmp(cmd, "stop_capture") == 0) {
        g_capture_enabled = 0;
        queue_response("{\"cmd\":\"capture_stopped\"}");
        fprintf(stderr, "ws: capture disabled\n");
    }
    else if (strcmp(cmd, "close_camera") == 0) {
        g_capture_enabled = 0;
        if (g_ffmpeg_pid > 0) {
            kill((pid_t)g_ffmpeg_pid, SIGTERM);
        }
        queue_response("{\"cmd\":\"camera_closed\"}");
        fprintf(stderr, "ws: close_camera: killing FFmpeg PID %d\n", g_ffmpeg_pid);
    }
    else if (strcmp(cmd, "set_config") == 0) {
        /* Apply config from PC */
        g_pending_config.width = json_int(json, "width", 0);
        g_pending_config.height = json_int(json, "height", 0);
        g_pending_config.fps = json_int(json, "fps", 0);
        g_pending_config.bitrate = json_int(json, "bitrate", 0);
        json_str(json, "codec", (char *)g_pending_config.codec, sizeof(g_pending_config.codec));
        json_str(json, "fmt", (char *)g_pending_config.fmt, sizeof(g_pending_config.fmt));

        g_pending_config.pending = 1;
        queue_response("{\"cmd\":\"config_ack\",\"ok\":true,\"errors\":[]}");
        fprintf(stderr, "ws: config updated\n");
    }
    else if (strcmp(cmd, "get_status") == 0) {
        int n = snprintf((char *)g_response_buf, sizeof(g_response_buf),
                         "{\"cmd\":\"status_report\",\"capturing\":%s,\"camera_open\":%s}",
                         g_capture_enabled ? "true" : "false",
                         (g_ffmpeg_pid > 0) ? "true" : "false");
        g_response_len = (size_t)(n > 0 ? n : 0);
        g_send_response = 1;
        if (g_wsi) lws_callback_on_writable(g_wsi);
    }
    else if (strcmp(cmd, "heartbeat_req") == 0) {
        int n = snprintf((char *)g_response_buf, sizeof(g_response_buf),
                         "{\"cmd\":\"heartbeat_ack\",\"uptime_ms\":%u}", uptime_ms());
        g_response_len = (size_t)(n > 0 ? n : 0);
        g_send_response = 1;
        if (g_wsi) lws_callback_on_writable(g_wsi);
    }
    else {
        fprintf(stderr, "ws: unknown command: %s\n", cmd);
    }
}

/* ------------------------------------------------------------------ */
/* Thread entry point                                                 */
/* ------------------------------------------------------------------ */

void *ws_send_thread(void *arg)
{
    ws_thread_ctx_t *ctx = (ws_thread_ctx_t *)arg;
    g_video_queue = ctx->video_queue;
    g_audio_queue = ctx->audio_queue;
    g_device_config = ctx->config;

    char host[NI_MAXHOST] = {0};
    int  port = 8765;
    char path[NI_MAXHOST] = {0};

    if (ctx->config && ctx->config->ws_url[0] != '\0')
        parse_ws_url(ctx->config->ws_url, host, &port, path);
    else {
        strcpy(host, "127.0.0.1");
        strcpy(path, "/");
    }

    /* Build context creation info once; reused for each reconnect cycle. */
    struct lws_context_creation_info info;
    memset(&info, 0, sizeof(info));
    info.port        = CONTEXT_PORT_NO_LISTEN;
    info.protocols   = protocols;
    info.gid         = -1;
    info.uid         = -1;
    info.options     = LWS_SERVER_OPTION_DO_SSL_GLOBAL_INIT;
    /* TCP keepalive: detect dead connections within ~11 s even when WiFi
     * drops the FIN packet. */
    info.ka_time     = 5;
    info.ka_probes   = 3;
    info.ka_interval = 2;

    uint32_t last_heartbeat = 0;

    while (g_running) {

        /* Create a fresh lws context each connection attempt.
         * lws 3.x cannot reuse a context after a connection closes:
         * lws_client_connect_via_info returns NULL on every subsequent
         * call with the same context. */
        struct lws_context *context = lws_create_context(&info);
        if (!context) {
            fprintf(stderr, "ws: failed to create lws context, retrying\n");
            sleep(2);
            continue;
        }

        /* ---- connect -------------------------------------------- */
        {
            struct lws_client_connect_info ccinfo;
            memset(&ccinfo, 0, sizeof(ccinfo));
            ccinfo.context  = context;
            ccinfo.address  = host;
            ccinfo.port     = port;
            ccinfo.path     = path;
            ccinfo.host     = host;
            ccinfo.origin   = host;
            ccinfo.protocol = protocols[0].name;
            ccinfo.ssl_connection = 0;

            fprintf(stderr, "ws: connecting to %s:%d%s ...\n", host, port, path);

            struct lws *wsi = lws_client_connect_via_info(&ccinfo);
            if (!wsi) {
                fprintf(stderr, "ws: connect failed, retrying in %dms\n",
                        WS_RECONNECT_INTERVAL_MS);
                lws_context_destroy(context);
                usleep(WS_RECONNECT_INTERVAL_MS * 1000UL);
                continue;
            }

            /* Wait up to WS_RECONNECT_INTERVAL_MS for establishment. */
            uint32_t deadline = uptime_ms() + WS_RECONNECT_INTERVAL_MS;
            while (!g_connected && g_running && uptime_ms() < deadline)
                lws_service(context, 50);

            if (!g_connected) {
                fprintf(stderr, "ws: connect timed out, retrying\n");
                lws_context_destroy(context);
                continue;
            }
        }

        /* ---- connected: service LWS + dequeue + heartbeat -------- */
        while (g_running && g_connected) {
            lws_service(context, 10);

            if (!g_wsi || !g_connected)
                break;

            /* Schedule heartbeat */
            uint32_t now = uptime_ms();
            if (now - last_heartbeat >= WS_HEARTBEAT_INTERVAL_MS) {
                int n = snprintf(g_heartbeat_buf, sizeof(g_heartbeat_buf),
                                 "{\"cmd\":\"heartbeat\",\"uptime_ms\":%u}", now);
                if (n > 0) {
                    g_heartbeat_len = (size_t)n;
                    g_send_heartbeat = 1;
                }
                last_heartbeat = now;
            }

            /* Request WRITEABLE if there's work to do */
            if (g_send_start_sess || g_send_heartbeat || g_send_response ||
                (g_video_queue && g_video_queue->count > 0) ||
                (g_audio_queue && g_audio_queue->count > 0))
                lws_callback_on_writable(g_wsi);
        }

        /* Connection ended — destroy context before next cycle */
        lws_context_destroy(context);
        usleep(WS_RECONNECT_INTERVAL_MS * 1000UL);
    }

    fprintf(stderr, "ws: shutting down\n");
    return NULL;
}
