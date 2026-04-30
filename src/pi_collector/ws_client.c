#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>
#include <netdb.h>
#include <sys/ioctl.h>
#include <arpa/inet.h>
#include <libwebsockets.h>
#include <time.h>
#include "config.h"
#include "protocol.h"
#include "ws_queue.h"

/* ------------------------------------------------------------------ */
/* Thread context: passed to ws_send_thread                           */
/* ------------------------------------------------------------------ */

typedef struct {
    ws_queue_t         *queue;
    collector_config_t *config;
} ws_thread_ctx_t;

/* ------------------------------------------------------------------ */
/* Global state                                                       */
/* ------------------------------------------------------------------ */

static ws_queue_t         *g_ws_queue   = NULL;
static struct lws         *g_wsi        = NULL;
static volatile int        g_connected   = 0;
static volatile int        g_running     = 1;
static volatile uint16_t   g_ctrl_seq    = 0;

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
        lws_callback_on_writable(wsi);
        break;

    case LWS_CALLBACK_CLIENT_RECEIVE:
        /* Server-to-client messages are not expected; ignore. */
        break;

    case LWS_CALLBACK_CLIENT_WRITEABLE:
        if (g_ws_queue && g_connected) {
            ws_queue_item_t item;
            if (ws_queue_try_dequeue(g_ws_queue, &item) == 0) {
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
        "parrot-collector",
        ws_callback,
        0,
        0,
    },
    { NULL, NULL, 0, 0 }
};

/* ------------------------------------------------------------------ */
/* Internal helpers: send a PARROT-encoded control frame              */
/* ------------------------------------------------------------------ */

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

/* ------------------------------------------------------------------ */
/* Thread entry point                                                 */
/* ------------------------------------------------------------------ */

void *ws_send_thread(void *arg)
{
    ws_thread_ctx_t *ctx = (ws_thread_ctx_t *)arg;
    g_ws_queue = ctx->queue;

    char host[NI_MAXHOST] = {0};
    int  port = 8765;
    char path[NI_MAXHOST] = {0};

    if (ctx->config && ctx->config->ws_url)
        parse_ws_url(ctx->config->ws_url, host, &port, path);
    else {
        strcpy(host, "127.0.0.1");
        strcpy(path, "/");
    }

    /* LWS context */
    struct lws_context_creation_info info;
    memset(&info, 0, sizeof(info));
    info.port        = CONTEXT_PORT_NO_LISTEN;
    info.protocols   = protocols;
    info.gid         = -1;
    info.uid         = -1;
    info.options     = LWS_SERVER_OPTION_DO_SSL_GLOBAL_INIT;

    struct lws_context *context = lws_create_context(&info);
    if (!context) {
        fprintf(stderr, "ws: failed to create lws context\n");
        return NULL;
    }

    uint32_t last_heartbeat = 0;

    while (g_running) {

        /* ---- (re)connect ----------------------------------------- */
        if (!g_connected) {
            struct lws_client_connect_info ccinfo;
            memset(&ccinfo, 0, sizeof(ccinfo));
            ccinfo.context  = context;
            ccinfo.address  = host;
            ccinfo.port     = port;
            ccinfo.path     = path;
            ccinfo.host     = host;          /* Host: header */
            ccinfo.origin   = host;
            ccinfo.protocol = protocols[0].name;
            ccinfo.ssl_connection = 0;       /* ws:// (non-SSL) */

            fprintf(stderr, "ws: connecting to %s:%d%s ...\n", host, port, path);

            struct lws *wsi = lws_client_connect_via_info(&ccinfo);
            if (!wsi) {
                fprintf(stderr, "ws: connect failed, retrying in %dms\n",
                        WS_RECONNECT_INTERVAL_MS);
                lws_service(context, WS_RECONNECT_INTERVAL_MS);
                continue;
            }

            /* Wait up to WS_RECONNECT_INTERVAL_MS for establishment. */
            uint32_t deadline = uptime_ms() + WS_RECONNECT_INTERVAL_MS;
            while (!g_connected && g_running && uptime_ms() < deadline)
                lws_service(context, 50);

            if (!g_connected) {
                fprintf(stderr, "ws: connect timed out, retrying\n");
                continue;
            }

            /* Send start_session control frame */
            const char *start_msg =
                "{\"cmd\":\"start_session\",\"config\":{"
                "\"resolution\":\"1080p\","
                "\"audio_rate\":48000}}";
            send_control_frame(wsi, start_msg, strlen(start_msg));
            fprintf(stderr, "ws: sent start_session\n");
            continue;
        }

        /* ---- connected: service LWS + dequeue + heartbeat -------- */
        lws_service(context, 10);   /* 10 ms non-blocking poll */

        /* Request a writable callback so queued frames get sent. */
        if (g_wsi)
            lws_callback_on_writable(g_wsi);

        /* Heartbeat every WS_HEARTBEAT_INTERVAL_MS */
        uint32_t now = uptime_ms();
        if (now - last_heartbeat >= WS_HEARTBEAT_INTERVAL_MS) {
            char hb[96];
            int n = snprintf(hb, sizeof(hb),
                             "{\"cmd\":\"heartbeat\",\"uptime_ms\":%u}", now);
            if (n > 0 && g_wsi)
                send_control_frame(g_wsi, hb, (size_t)n);
            last_heartbeat = now;
        }
    }

    fprintf(stderr, "ws: shutting down\n");
    lws_context_destroy(context);
    return NULL;
}
