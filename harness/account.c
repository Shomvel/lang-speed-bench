// Measure one native command, or four concurrent shards in input order.
// Fork here rather than from Python: ru_maxrss includes the pre-exec image.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int64_t now_ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
    return t.tv_sec * INT64_C(1000000000) + t.tv_nsec;
}

static long micros(struct timeval tv) {
    return tv.tv_sec * 1000000L + tv.tv_usec;
}

static void launch(char **args, int lane, int lanes, int parallel, int output, pid_t parent,
                   const int cpus[4]) {
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent) _exit(125);
    cpu_set_t mask;
    CPU_ZERO(&mask);
    if (lanes == 4) CPU_SET(cpus[lane], &mask);
    else if (parallel) {
        for (int i = 0; i < 4; ++i) CPU_SET(cpus[i], &mask);
    } else CPU_SET(cpus[2], &mask);
    if (sched_setaffinity(0, sizeof(mask), &mask)) _exit(125);
    if (dup2(output, STDOUT_FILENO) < 0) _exit(125);
    if (lanes == 4) {
        args[3] = args[3 + lane];
        args[4] = NULL;
    }
    execv(args[0], args);
    _exit(126);
}

// Speed sentinel. Run as a separate command pinned to each worker core,
// never inside a measured interval. The dependent integer chain has fixed
// work; CPU time excludes ordinary descheduling. This is not a MHz reading.
static int probe(void) {
    struct timespec before, after;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &before)) return 1;
    uint64_t x = 1;
    for (int i = 0; i < 1000000; ++i) {
        x ^= x >> 31;
        x *= UINT64_C(0x9e3779b97f4a7c15);
    }
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &after)) return 1;
    long long ns = (after.tv_sec - before.tv_sec) * 1000000000LL + after.tv_nsec - before.tv_nsec;
    printf("%lld %llu\n", ns, (unsigned long long)x);
    return fflush(stdout) != 0 || ns <= 0;
}

// Usage: account [--dev-cpus a,b,c,d] serial|threads|shards /abs/path/to/binary slug mode file ...
int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "probe")) return probe();
    // The launcher inherits the client mask, not the available worker CPUs.
    // Use the same mapping as the oracle, including small or sparse cpusets.
    int cpus[4] = {0, 1, 2, 3};
    if (argc > 2 && !strcmp(argv[1], "--dev-cpus")) {
        char extra;
        if (sscanf(argv[2], "%d,%d,%d,%d%c", &cpus[0], &cpus[1], &cpus[2], &cpus[3], &extra) != 4)
            return 2;
        for (int i = 0; i < 4; ++i)
            if (cpus[i] < 0 || cpus[i] >= CPU_SETSIZE) return 2;
        argc -= 2;
        argv += 2;
    }
    if (argc < 6) return 2;
    int lanes = !strcmp(argv[1], "shards") ? 4 : 1;
    int parallel = !strcmp(argv[1], "threads");
    if (lanes == 4 ? argc != 9 : (!parallel && strcmp(argv[1], "serial"))) return 2;
    int output = open("/dev/null", O_WRONLY | O_CLOEXEC);
    if (output < 0) return 1;
    if (setenv("BLOOD_THREADS", parallel ? "4" : "1", 1)) return 1;
    struct rusage stats[4];
    pid_t children[4], parent = getpid();
    int64_t start = now_ns();
    if (start < 0) return 1;
    for (int i = 0; i < lanes; ++i) {
        children[i] = fork();
        if (children[i] < 0) return 1;
        if (!children[i]) launch(argv + 2, i, lanes, parallel, output, parent, cpus);
    }
    for (int i = 0; i < lanes; ++i) {
        int status;
        pid_t pid;
        do {
            pid = wait4(children[i], &status, 0, &stats[i]);
        } while (pid < 0 && errno == EINTR);
        if (pid < 0 || !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
            if (pid < 0) perror("wait4");
            else fprintf(stderr, "worker %d: wait status %d\n", i, status);
            return 1;
        }
    }
    int64_t end = now_ns();
    if (end <= start) return 1;
    printf("%lld\n", (long long)(end - start));
    for (int i = 0; i < lanes; ++i) {
        const struct rusage *r = &stats[i];
        printf("%ld %ld %ld %ld %ld %ld %ld\n",
               micros(r->ru_utime), micros(r->ru_stime), r->ru_maxrss,
               r->ru_minflt, r->ru_majflt, r->ru_nvcsw, r->ru_nivcsw);
    }
    return fflush(stdout) == 0 ? 0 : 1;
}
