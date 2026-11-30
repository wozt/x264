/* wupbench — standalone WUP encoder benchmark for x264.
 *
 * Reproduces the exact encoder configuration used by libwupstream
 * (wozt/wup-stream host/wupstream.c + host/x264-drh-mode.patch) so encoder
 * changes can be measured without ThinServer, EGL capture or UDP.
 *
 * Build (from an x264 build tree):
 *   cc -O2 -I. tools/wupbench.c libx264.a -lm -lpthread -o wupbench
 *
 * Usage:
 *   ./wupbench [scene] [frames] [threads] [crf] [kbps] [extra x264 opts]
 *
 *   scene    still|desktop|scroll|motion|noise|video|all   (default all)
 *   frames   frames per scene                          (default 300)
 *   threads  x264 threads                               (default 4)
 *   crf      x264 CRF                                   (default 23)
 *   kbps     VBV cap                                    (default 6000)
 *   extra    extra "key=value:key=value" x264 options   (default none)
 *   pace     real-time submission lock in fps (0 = unthrottled, default)
 *
 * Metrics per scene: frames, wall fps, encode ms
 * (avg/p50/p95/p99/min/max), output Mbit/s, process CPU%.
 * Encode ms measures the wall time inside x264_encoder_encode for each
 * submitted frame — includes frame-thread pipeline drain at the tail.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <sys/resource.h>

#include "x264.h"

#define W 854
#define H 480
#define FW (W * H)
#define CW (W / 2 * H / 2)
#define FSZ (FW + 2 * CW)

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static double cpu_s(void) {
    struct rusage ru;
    getrusage(RUSAGE_SELF, &ru);
    return ru.ru_utime.tv_sec + ru.ru_utime.tv_usec * 1e-6 +
           ru.ru_stime.tv_sec + ru.ru_stime.tv_usec * 1e-6;
}

/* ------------------------------------------------------------------ */
/* Scene generators: fill an I420 buffer for frame `f`.                */
/* Deterministic, cheap, representative of desktop streaming content.  */
/* ------------------------------------------------------------------ */

static uint32_t rng_state = 0x12345678u;
static uint32_t rnd(void) {
    rng_state ^= rng_state << 13; rng_state ^= rng_state >> 17; rng_state ^= rng_state << 5;
    return rng_state;
}

static void put_px(uint8_t *y, uint8_t *u, uint8_t *v, int x, int y_,
                   int yy, int uu, int vv) {
    if (x < 0 || x >= W || y_ < 0 || y_ >= H) return;
    y[y_ * W + x] = (uint8_t)yy;
    if ((x & 1) == 0 && (y_ & 1) == 0) {
        int i = (y_ / 2) * (W / 2) + x / 2;
        u[i] = (uint8_t)uu; v[i] = (uint8_t)vv;
    }
}

static void rect(uint8_t *Y, uint8_t *U, uint8_t *V, int x0, int y0,
                 int w, int h, int yy, int uu, int vv) {
    for (int y = y0; y < y0 + h; y++)
        for (int x = x0; x < x0 + w; x++)
            put_px(Y, U, V, x, y, yy, uu, vv);
}

static void scene_still(uint8_t *buf, int f) {
    (void)f;
    memset(buf, 96, FSZ);
    uint8_t *u = buf + FW, *v = u + CW;
    memset(u, 128, CW); memset(v, 128, CW);
}

/* Desktop: wallpaper gradient + a moving "window" + text strip. */
static void scene_desktop(uint8_t *buf, int f) {
    uint8_t *Y = buf, *U = buf + FW, *V = U + CW;
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++)
            Y[y * W + x] = (uint8_t)(40 + (x * 30 / W) + (y * 20 / H));
    memset(U, 110, CW); memset(V, 130, CW);
    /* window moving in a slow Lissajous */
    int wx = 80 + (int)(60 * sin(f * 0.021));
    int wy = 60 + (int)(40 * cos(f * 0.017));
    rect(Y, U, V, wx, wy, 300, 180, 210, 128, 128);
    rect(Y, U, V, wx, wy, 300, 24, 60, 140, 120);           /* title bar */
    /* text strip inside the window */
    for (int ty = wy + 40; ty < wy + 160; ty += 14)
        for (int tx = wx + 12; tx < wx + 280; tx += 8) {
            int bit = (int)((tx * 7 + ty * 13 + f / 8) % 5);
            if (bit) rect(Y, U, V, tx, ty, 5, 9, 30, 128, 128);
        }
    /* taskbar */
    rect(Y, U, V, 0, H - 40, W, 40, 50, 128, 128);
}

/* Scroll: horizontally scrolling high-contrast pattern (web page). */
static void scene_scroll(uint8_t *buf, int f) {
    uint8_t *Y = buf, *U = buf + FW, *V = U + CW;
    int off = (f * 3) % 64;
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++) {
            int p = (x + off) & 63;
            int lum = (p < 32) ? 200 - p * 4 : 72 + (p - 32) * 4;
            if ((y / 24) & 1) lum = 255 - lum;
            Y[y * W + x] = (uint8_t)lum;
        }
    memset(U, 128, CW); memset(V, 128, CW);
}

/* Motion: bouncing boxes + moving gradient blobs (game-like). */
static void scene_motion(uint8_t *buf, int f) {
    uint8_t *Y = buf, *U = buf + FW, *V = U + CW;
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++) {
            int lum = 60 + (int)(30 * sin((x + f * 5) * 0.02) * cos((y - f * 3) * 0.02));
            Y[y * W + x] = (uint8_t)lum;
        }
    memset(U, 128, CW); memset(V, 128, CW);
    int bx = (f * 7) % (W - 80), by = (f * 5) % (H - 80);
    rect(Y, U, V, bx, by, 80, 80, 230, 60, 200);
    int cx = W - bx - 60, cy = H - by - 60;
    rect(Y, U, V, cx, cy, 60, 60, 40, 220, 60);
    rect(Y, U, V, W / 2 - 25, (f * 11) % (H - 50), 50, 50, 250, 128, 40);
}

/* Noise: full random each frame — pathological worst case. */
static void scene_noise(uint8_t *buf, int f) {
    (void)f;
    uint8_t *Y = buf, *U = buf + FW, *V = U + CW;
    for (int i = 0; i < FSZ; i++) buf[i] = (uint8_t)rnd();
    /* keep chroma near-neutral so only luma stress is measured */
    for (int i = 0; i < CW; i++) { U[i] = 128; V[i] = 128; }
    (void)Y;
}

/* Video: panning textured pattern with film grain. */
static void scene_video(uint8_t *buf, int f) {
    uint8_t *Y = buf;
    int px = (f * 4) % 256, py = (f * 2) % 256;
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++) {
            int sx = (x + px) & 255, sy = (y + py) & 255;
            int lum = 90 + (int)(50 * sin(sx * 0.11) * cos(sy * 0.13))
                        + ((sx * sx + sy * sy) % 37);
            Y[y * W + x] = (uint8_t)lum;
        }
    uint8_t *U = buf + FW, *V = U + CW;
    for (int i = 0; i < CW; i++) {
        int g = (int)(20 * sin((i % (W / 2)) * 0.05 + f * 0.1));
        U[i] = (uint8_t)(128 + g); V[i] = (uint8_t)(128 - g);
    }
}

typedef void (*scene_fn)(uint8_t *, int);
typedef struct { const char *name; scene_fn fn; } scene_t;
static const scene_t scenes[] = {
    { "still",   scene_still   },
    { "desktop", scene_desktop },
    { "scroll",  scene_scroll  },
    { "motion",  scene_motion  },
    { "noise",   scene_noise   },
    { "video",   scene_video   },
};
#define NSCENES (sizeof scenes / sizeof scenes[0])

/* ------------------------------------------------------------------ */
/* Encoder setup — mirrors libwupstream's wupstream_open().            */
/* ------------------------------------------------------------------ */

static int cmp_dbl(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static int run_scene(const scene_t *sc, int frames, int threads, float crf,
                     int kbps, const char *extra, int pace_fps) {
    x264_param_t p;
    x264_param_default_preset(&p, "veryfast", "zerolatency");
    static const char *drc[][2] = {
        { "drh-mode", "1" }, { "ref", "1" }, { "bframes", "0" }, { "cabac", "1" },
        { "constrained-intra", "1" }, { "intra-refresh", "0" }, { "weightp", "0" },
        { "8x8dct", "0" }, { "chroma-qp-offset", "0" }, { "mvrange", "64" },
        { "partitions", "i4x4" }, { "scenecut", "0" }, { "keyint", "infinite" },
        { "slices", "1" }, { "sliced-threads", "0" }, { "aud", "0" },
        { "ipratio", "1.0" } };
    for (unsigned i = 0; i < sizeof drc / sizeof *drc; i++) x264_param_parse(&p, drc[i][0], drc[i][1]);
    char tb[16]; snprintf(tb, sizeof tb, "%d", threads);
    x264_param_parse(&p, "threads", tb);
    /* low-latency session params (Pi profile: frame threading) */
    x264_param_parse(&p, "rc-lookahead", "0");
    x264_param_parse(&p, "sync-lookahead", "0");
    x264_param_parse(&p, "sliced-threads", "0");
    if (extra && *extra) {
        char buf[512]; snprintf(buf, sizeof buf, "%s", extra);
        for (char *t = strtok(buf, ":"); t; t = strtok(NULL, ":")) {
            char *eq = strchr(t, '=');
            if (eq) *eq++ = 0;
            x264_param_parse(&p, t, eq ? eq : "1");
        }
    }
    p.i_width = W; p.i_height = H; p.i_csp = X264_CSP_I420;
    p.i_fps_num = pace_fps > 0 ? pace_fps : 60; p.i_fps_den = 1;
    p.rc.i_rc_method = X264_RC_CRF; p.rc.f_rf_constant = crf;
    p.rc.i_vbv_max_bitrate = kbps;
    p.rc.i_vbv_buffer_size = kbps / p.i_fps_num;
    p.i_log_level = X264_LOG_ERROR;
    x264_param_apply_profile(&p, "high");
    if (getenv("WUPBENCH_DEBUG"))
        fprintf(stderr, "params: bframe=%d scenecut=%d mbtree=%d weightp=%d "
                "lookahead=%d sync_la=%d aq=%d partitions=0x%x me=%d subme=%d "
                "lowres? i_bframe_adaptive=%d\n",
                p.i_bframe, p.i_scenecut_threshold, p.rc.b_mb_tree,
                p.analyse.i_weighted_pred, p.rc.i_lookahead,
                p.i_sync_lookahead, p.rc.i_aq_mode, p.analyse.inter,
                p.analyse.i_me_method, p.analyse.i_subpel_refine,
                p.i_bframe_adaptive);

    x264_t *enc = x264_encoder_open(&p);
    if (!enc) { fprintf(stderr, "encoder open failed\n"); return 1; }
    /* Frame-threaded x264 references input pictures until encoded: keep a
     * ring deep enough to cover the pipeline delay. */
    enum { RING = 16 };
    x264_picture_t *pics = calloc(RING, sizeof *pics);
    for (int i = 0; i < RING; i++) {
        x264_picture_init(&pics[i]);
        x264_picture_alloc(&pics[i], X264_CSP_I420, W, H);
    }
    x264_picture_t out;
    x264_picture_init(&out);
    uint8_t *raw = NULL;
    size_t raw_frames = 0;
    int raw_is_mmap = 0;
    const char *dump = getenv("WUPBENCH_DUMP");
    const char *load = getenv("WUPBENCH_LOAD");
    if (load) {
        /* mmap the dump and loop it — zero-copy, and perf sees only
         * encoder work once pages are resident. */
        int fd = open(load, O_RDONLY);
        struct stat st;
        if (fd < 0 || fstat(fd, &st) < 0 || st.st_size < FSZ) {
            fprintf(stderr, "cannot load %s\n", load); return 1;
        }
        raw_frames = (size_t)st.st_size / FSZ;
        void *mp = mmap(NULL, raw_frames * FSZ, PROT_READ, MAP_PRIVATE, fd, 0);
        if (mp == MAP_FAILED) { fprintf(stderr, "mmap %s failed\n", load); return 1; }
        raw = mp; raw_is_mmap = 1;
        close(fd);
    } else {
        raw = malloc((size_t)frames * FSZ);
        if (!raw) { fprintf(stderr, "frame buffer alloc failed\n"); return 1; }
        raw_frames = frames;
        for (int f = 0; f < frames; f++) sc->fn(raw + (size_t)f * FSZ, f);
        if (dump) {
            FILE *fp = fopen(dump, "wb");
            if (fp) { fwrite(raw, FSZ, frames, fp); fclose(fp); }
        }
    }
    uint8_t *frame = malloc(FSZ);   /* staging copy for the encoder */
    /* Per-output-frame latency: time between submitting pts N and the
     * encoder returning its bitstream. With frame threading the encode
     * call itself returns early, so call-duration is meaningless. */
    double *submitted = calloc(frames + RING + 16, sizeof(double));
    double *lat = malloc(sizeof(double) * (frames + RING + 16));
    size_t nlat = 0, outbytes = 0;
    uint64_t nal_hash = 1469598103934665603ULL;
    int debug = getenv("WUPBENCH_DEBUG") != NULL;

    double t_wall0 = now_s(), t_cpu0 = cpu_s();
    for (int f = 0; f < frames; f++) {
        /* real-time pacing: submit frame f at t0 + f/pace_fps. If the
         * encoder cannot keep up the submission slips and achieved fps
         * plus latency expose it. */
        if (pace_fps > 0) {
            double target = t_wall0 + (double)f / pace_fps;
            double wait = target - now_s();
            if (wait > 0) {
                struct timespec ts = { (time_t)wait, (long)((wait - (time_t)wait) * 1e9) };
                nanosleep(&ts, NULL);
            }
        }
        memcpy(frame, raw + ((size_t)(f % (int)raw_frames)) * FSZ, FSZ);
        x264_picture_t *pic = &pics[f % RING];
        memcpy(pic->img.plane[0], frame, FW);
        memcpy(pic->img.plane[1], frame + FW, CW);
        memcpy(pic->img.plane[2], frame + FW + CW, CW);
        pic->i_pts = f;
        submitted[f] = now_s();
        x264_nal_t *nal; int nnal = 0;
        x264_encoder_encode(enc, &nal, &nnal, pic, &out);
        if (out.i_pts >= 0 && (size_t)out.i_pts < frames + RING + 16)
            lat[nlat++] = now_s() - submitted[out.i_pts];
        for (int i = 0; i < nnal; i++) {
            outbytes += nal[i].i_payload;
            if (debug) for (int j = 0; j < nal[i].i_payload; j++) {
                nal_hash ^= nal[i].p_payload[j]; nal_hash *= 1099511628211ULL;
            }
        }
    }
    /* drain the pipeline: keep submitting NULL until the encoder has
     * emitted every queued frame (several consecutive empty returns) */
    int idle = 0;
    while (idle < threads + 4) {
        x264_nal_t *nal; int nnal = 0;
        x264_picture_t *op = &out;
        memset(op, 0, sizeof *op); op->i_pts = -1;
        x264_encoder_encode(enc, &nal, &nnal, NULL, op);
        int got = 0;
        if (op->i_pts >= 0 && (size_t)op->i_pts < frames + RING + 16) {
            lat[nlat++] = now_s() - submitted[op->i_pts];
            got = 1;
        }
        for (int j = 0; j < nnal; j++) {
            outbytes += nal[j].i_payload;
            if (debug) for (int q = 0; q < nal[j].i_payload; q++) {
                nal_hash ^= nal[j].p_payload[q]; nal_hash *= 1099511628211ULL;
            }
            got = 1;
        }
        idle = got ? 0 : idle + 1;
        if (nlat >= (size_t)frames && idle >= threads + 2) break;
        if (nlat >= (size_t)frames + RING + 8) break;
    }
    /* encoder_close flushes and joins the frame-thread workers — that
     * tail latency is part of the real encode cost */
    x264_encoder_close(enc);
    double wall = now_s() - t_wall0, cpu = cpu_s() - t_cpu0;

    qsort(lat, nlat, sizeof(double), cmp_dbl);
    double sum = 0; for (size_t i = 0; i < nlat; i++) sum += lat[i];
    double np = (double)nlat;
    printf("%-7s n=%4zu  fps=%5.1f  enc_ms avg=%5.2f p50=%5.2f p95=%5.2f p99=%5.2f max=%6.2f  %6.2f Mbit/s  cpu=%4.0f%%\n",
           sc->name, nlat, nlat / wall,
           sum / np, lat[(size_t)(np * 0.50)], lat[(size_t)(np * 0.95)],
           lat[(size_t)(np * 0.99)], lat[nlat - 1],
           outbytes * 8.0 / wall / 1e6, 100.0 * cpu / wall);
    if (debug) fprintf(stderr, "  nal_hash=%016llx\n",
                       (unsigned long long)nal_hash);

    for (int i = 0; i < RING; i++) x264_picture_clean(&pics[i]);
    free(pics);
    free(submitted);
    if (!raw_is_mmap) free(raw);
    free(frame); free(lat);
    return 0;
}

int main(int argc, char **argv) {
    const char *scene = argc > 1 ? argv[1] : "all";
    int frames = argc > 2 ? atoi(argv[2]) : 300;
    int threads = argc > 3 ? atoi(argv[3]) : 4;
    float crf = argc > 4 ? (float)atof(argv[4]) : 23.f;
    int kbps = argc > 5 ? atoi(argv[5]) : 6000;
    const char *extra = argc > 6 ? argv[6] : "";
    int pace = argc > 7 ? atoi(argv[7]) : 0;

    int rc = 0;
    for (size_t i = 0; i < NSCENES; i++) {
        if (strcmp(scene, "all") && strcmp(scene, scenes[i].name)) continue;
        rc |= run_scene(&scenes[i], frames, threads, crf, kbps, extra, pace);
    }
    return rc;
}
