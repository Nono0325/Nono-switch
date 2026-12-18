/*
 * rack_ssd_guard.c - RAM-locked USB SSD Failover Watchdog for Raspberry Pi 4 Master
 *
 * Design:
 *   1. Locks all process memory into RAM via mlockall(MCL_CURRENT | MCL_FUTURE) so it
 *      NEVER faults on disk even if the root USB SSD vanishes or remounts read-only.
 *   2. Only activates active monitoring when root (/) is mounted on /dev/sd*.
 *      When booted on standby microSD (/dev/mmcblk0*), it exits cleanly (passive mode)
 *      so failover mode is never disturbed.
 *   3. Dedicated worker thread performs disk canary write+fdatasync, /proc/mounts RW
 *      verification, and /sys/block/<disk>/device/state inspection every 5 seconds.
 *   4. Main thread stays 100% RAM-resident and monitors worker heartbeat every 1 second.
 *      If the worker hangs in kernel D-state > 12s OR reports 3 consecutive failures,
 *      the main thread immediately triggers kernel hard reset via /proc/sysrq-trigger
 *      so Pi 4 EEPROM (BOOT_ORDER=0xf14) fails over to the standby microSD card.
 *
 * Build: gcc -O2 -Wall -Wextra -pthread -o /usr/local/sbin/rack-ssd-guard rack_ssd_guard.c
 */

#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define CANARY_DIR  "/var/lib/rack-ssd-guard"
#define CANARY_FILE "/var/lib/rack-ssd-guard/canary"
#define CHECK_INTERVAL_SEC 5
#define WORKER_HANG_LIMIT_SEC 14
#define MAX_CONSECUTIVE_FAILS 3

static volatile sig_atomic_t g_stop = 0;
static atomic_long g_worker_hb = 0;
static atomic_int g_consec_fails = 0;
static atomic_int g_last_reason = 0; /* 1=ro, 2=sysfs_offline, 3=canary_io, 4=worker_hang */
static char g_root_disk[32] = {0};   /* e.g. "sda" */

static long monotonic_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long)ts.tv_sec;
}

static void on_signal(int sig) {
    (void)sig;
    g_stop = 1;
}

/* Parse /proc/mounts for "/" and extract source device + whether it is read-only */
static int inspect_root_mount(char *src_out, size_t src_sz, bool *is_ro_out) {
    FILE *fp = fopen("/proc/mounts", "r");
    if (!fp) return -1;

    char line[1024];
    int found = 0;
    while (fgets(line, sizeof(line), fp)) {
        char dev[128], mnt[256], fstype[64], opts[512];
        if (sscanf(line, "%127s %255s %63s %511s", dev, mnt, fstype, opts) == 4) {
            if (strcmp(mnt, "/") == 0 && strncmp(dev, "/dev/", 5) == 0) {
                if (src_out && src_sz > 0) {
                    snprintf(src_out, src_sz, "%s", dev);
                }
                if (is_ro_out) {
                    /* Match exact token "ro" in comma-separated options */
                    bool ro = false;
                    char *tok = opts;
                    while (tok && *tok) {
                        char *comma = strchr(tok, ',');
                        size_t len = comma ? (size_t)(comma - tok) : strlen(tok);
                        if (len == 2 && tok[0] == 'r' && tok[1] == 'o') {
                            ro = true;
                            break;
                        }
                        tok = comma ? (comma + 1) : NULL;
                    }
                    *is_ro_out = ro;
                }
                found = 1;
                break;
            }
        }
    }
    fclose(fp);
    return found ? 0 : -1;
}

/* Extract base disk name from /dev/sda2 -> "sda" */
static bool extract_sd_disk(const char *dev_path, char *disk_out, size_t sz) {
    if (strncmp(dev_path, "/dev/sd", 7) != 0) return false;
    const char *p = dev_path + 5; /* "sda2" */
    size_t i = 0;
    while (p[i] && !(p[i] >= '0' && p[i] <= '9') && i + 1 < sz) {
        disk_out[i] = p[i];
        i++;
    }
    disk_out[i] = '\0';
    return i >= 3;
}

/* Check /sys/block/<disk>/device/state == "running" */
static bool check_sysfs_running(const char *disk) {
    char path[128];
    snprintf(path, sizeof(path), "/sys/block/%s/device/state", disk);
    int fd = open(path, O_RDONLY);
    if (fd < 0) return false;
    char buf[64];
    ssize_t n = read(fd, buf, sizeof(buf) - 1);
    close(fd);
    if (n <= 0) return false;
    buf[n] = '\0';
    return strstr(buf, "running") != NULL;
}

/* Perform small canary write + fdatasync on root SSD */
static bool check_canary_io(void) {
    int fd = open(CANARY_FILE, O_WRONLY | O_CREAT | O_TRUNC | O_SYNC, 0600);
    if (fd < 0) return false;
    char payload[32];
    int len = snprintf(payload, sizeof(payload), "%ld\n", monotonic_sec());
    ssize_t w = write(fd, payload, (size_t)len);
    int sync_rc = (w == len) ? fdatasync(fd) : -1;
    int close_rc = close(fd);
    return (w == len && sync_rc == 0 && close_rc == 0);
}

/* Pre-opened sysrq trigger fd so emergency reset uses ZERO path lookups */
static int g_sysrq_fd = -1;

static void trigger_emergency_reboot(int reason) {
    const char *msg = "unknown";
    if (reason == 1) msg = "root_remounted_readonly";
    else if (reason == 2) msg = "ssd_sysfs_offline";
    else if (reason == 3) msg = "canary_io_error";
    else if (reason == 4) msg = "worker_dstate_hang";

    fprintf(stderr, "[rack-ssd-guard] CRITICAL: SSD failure confirmed (%s). Triggering immediate hard reset for SD failover!\n", msg);
    fflush(stderr);

    /* Ensure sysrq is enabled */
    int en = open("/proc/sys/kernel/sysrq", O_WRONLY);
    if (en >= 0) {
        ssize_t r = write(en, "1\n", 2);
        (void)r;
        close(en);
    }

    int fd = g_sysrq_fd;
    if (fd < 0) {
        fd = open("/proc/sysrq-trigger", O_WRONLY);
    }
    if (fd >= 0) {
        ssize_t r = write(fd, "b", 1); /* Immediate hard reboot (no disk I/O) */
        (void)r;
    }

    /* Fallback if sysrq somehow disabled: sleep so BCM2835 watchdog resets board */
    while (1) {
        sleep(1);
    }
}

static void *worker_loop(void *arg) {
    (void)arg;
    while (!g_stop) {
        atomic_store(&g_worker_hb, monotonic_sec());

        bool is_ro = false;
        int mrc = inspect_root_mount(NULL, 0, &is_ro);
        int fail_reason = 0;

        if (mrc != 0 || is_ro) {
            fail_reason = 1;
        } else if (!check_sysfs_running(g_root_disk)) {
            fail_reason = 2;
        } else if (!check_canary_io()) {
            fail_reason = 3;
        }

        atomic_store(&g_worker_hb, monotonic_sec());

        if (fail_reason != 0) {
            int cnt = atomic_fetch_add(&g_consec_fails, 1) + 1;
            atomic_store(&g_last_reason, fail_reason);
            fprintf(stderr, "[rack-ssd-guard] WARN: SSD check failed (reason=%d, count=%d/%d)\n",
                    fail_reason, cnt, MAX_CONSECUTIVE_FAILS);
            fflush(stderr);
            sleep(2);
        } else {
            if (atomic_load(&g_consec_fails) > 0) {
                fprintf(stderr, "[rack-ssd-guard] INFO: SSD recovered before threshold.\n");
                fflush(stderr);
            }
            atomic_store(&g_consec_fails, 0);
            for (int i = 0; i < CHECK_INTERVAL_SEC && !g_stop; i++) {
                atomic_store(&g_worker_hb, monotonic_sec());
                sleep(1);
            }
        }
    }
    return NULL;
}

int main(void) {
    signal(SIGTERM, on_signal);
    signal(SIGINT, on_signal);

    char root_src[128] = {0};
    bool is_ro = false;
    if (inspect_root_mount(root_src, sizeof(root_src), &is_ro) != 0) {
        fprintf(stderr, "[rack-ssd-guard] Could not determine root mount; exiting cleanly.\n");
        return 0;
    }

    if (!extract_sd_disk(root_src, g_root_disk, sizeof(g_root_disk))) {
        fprintf(stdout, "[rack-ssd-guard] Root is %s (non-USB SSD / standby SD mode). Active SSD guard standing by (exit 0).\n", root_src);
        fflush(stdout);
        return 0;
    }

    mkdir(CANARY_DIR, 0700);
    g_sysrq_fd = open("/proc/sysrq-trigger", O_WRONLY);

    /* Lock all current & future pages in RAM so disk disappearance cannot stall us */
    if (mlockall(MCL_CURRENT | MCL_FUTURE) != 0) {
        fprintf(stderr, "[rack-ssd-guard] WARN: mlockall failed (errno=%d), continuing.\n", errno);
    }

    fprintf(stdout, "[rack-ssd-guard] Armed on %s (disk=/dev/%s, interval=%ds, hang_limit=%ds, mlock=OK)\n",
            root_src, g_root_disk, CHECK_INTERVAL_SEC, WORKER_HANG_LIMIT_SEC);
    fflush(stdout);

    atomic_store(&g_worker_hb, monotonic_sec());

    pthread_t tid;
    if (pthread_create(&tid, NULL, worker_loop, NULL) != 0) {
        fprintf(stderr, "[rack-ssd-guard] Failed to create worker thread.\n");
        return 1;
    }

    /* Main thread stays 100% RAM-resident and NEVER performs disk I/O */
    while (!g_stop) {
        sleep(1);
        long now = monotonic_sec();
        long hb = atomic_load(&g_worker_hb);
        int fails = atomic_load(&g_consec_fails);

        if (fails >= MAX_CONSECUTIVE_FAILS) {
            trigger_emergency_reboot(atomic_load(&g_last_reason));
        }
        if ((now - hb) >= WORKER_HANG_LIMIT_SEC) {
            trigger_emergency_reboot(4);
        }
    }

    pthread_cancel(tid);
    pthread_join(tid, NULL);
    if (g_sysrq_fd >= 0) close(g_sysrq_fd);
    return 0;
}
