#!/usr/bin/env python3
"""Reproducible Wasm 1.0 MVP 100-module corpus factory for mini-wasm.

Builds three offline, zero-import Wasm 1.0 MVP bundles (100 real C kernels total)
and captures their independent Node 22 / V8 reference oracle outputs:
  - polybench-30   (30 kernels): MatthiasJReisinger/PolyBenchC-4.2.1
                                 commit 3e872547cef7e5c9909422ef1e6af03cf4e56072
  - algorithms-45  (45 kernels): llvm/llvm-test-suite
                                 commit 3459fcc92182642b087a0c224654e4094fe8cc31
  - systems-25     (25 kernels): bytecodealliance/sightglass
                                 commit f0d2040f4b1c521be5b763241f5c3b1146efff97
                                 + llvm/llvm-test-suite (SingleSource + permissive MiBench)
                                 commit 3459fcc92182642b087a0c224654e4094fe8cc31

Every module is compiled with clang --target=wasm32 -mcpu=mvp -O2 -nostdlib against
a pure-C deterministic runtime shim, linked with wasm-ld (zero undefined symbols,
zero imports), validated strictly with WABT wasm-validate (all post-MVP features
disabled), and executed on Node 22 / V8 to lock its exact 32-bit FNV-1a checksum.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zlib

HERE = Path(__file__).resolve().parent

# Pinned upstream revisions
POLYBENCH_REPO = "MatthiasJReisinger/PolyBenchC-4.2.1"
POLYBENCH_COMMIT = "3e872547cef7e5c9909422ef1e6af03cf4e56072"

SIGHTGLASS_REPO = "bytecodealliance/sightglass"
SIGHTGLASS_COMMIT = "f0d2040f4b1c521be5b763241f5c3b1146efff97"

LLVM_TEST_SUITE_REPO = "https://github.com/llvm/llvm-test-suite.git"
LLVM_TEST_SUITE_COMMIT = "3459fcc92182642b087a0c224654e4094fe8cc31"

DEFAULT_CLANG = "/opt/homebrew/opt/llvm@21/bin/clang"
DEFAULT_WASI_SDK_BIN = "/Users/shom/Downloads/lang-speed-bench-evidence/suite-v3-cache/wasi-sdk/bin"
DEFAULT_SRC_CACHE = "/Users/shom/Downloads/lang-speed-bench-evidence/suite-v3-cache/mini-wasm-src"

MVP_VALIDATE_FLAGS = [
    "--disable-simd",
    "--disable-multi-value",
    "--disable-reference-types",
    "--disable-saturating-float-to-int",
    "--disable-sign-extension",
    "--disable-bulk-memory",
]

CLANG_MVP_FLAGS = [
    "--target=wasm32",
    "-mcpu=mvp",
    "-O2",
    "-nostdlib",
    "-fno-builtin",
    "-ffunction-sections",
    "-fdata-sections",
    "-mno-bulk-memory",
    "-mno-sign-ext",
    "-mno-nontrapping-fptoint",
    "-mno-mutable-globals",
    "-mno-simd128",
    "-mno-reference-types",
    "-mno-multivalue",
    "-ffp-contract=off",
    "-Wno-implicit-function-declaration",
    "-Wno-implicit-int",
    "-Wno-int-conversion",
    "-Wno-incompatible-pointer-types",
    "-Wno-deprecated-non-prototype",
    "-Wno-return-type",
]

LINK_MVP_FLAGS = [
    "-Wl,--no-entry",
    "-Wl,--export=run",
    "-Wl,--gc-sections",
    "-Wl,--initial-memory=1048576",
    "-Wl,--max-memory=16777216",
    "-Wl,--stack-first",
    "-Wl,-z,stack-size=131072",
]

# ---------------------------------------------------------------------------
# Nostdlib Wasm 1.0 MVP C runtime shim (zero imports, deterministic FNV-1a)
# ---------------------------------------------------------------------------
SHIM_HEADERS: dict[str, str] = {
    "mw_runtime.h": r"""
#ifndef MW_RUNTIME_H
#define MW_RUNTIME_H
#include <stddef.h>
#include <stdint.h>
#include <stdarg.h>

extern uint32_t mw_hash_state;
extern uint32_t mw_hash_events;

void mw_hash_u8(uint8_t v);
void mw_hash_u32(uint32_t v);
void mw_hash_u64(uint64_t v);
void mw_hash_f64(double v);
void mw_hash_bytes(const void *p, size_t n);
void mw_hash_str(const char *s);
void mw_black_box(const void *p, size_t n);
#endif
""",
    "stdlib.h": r"""
#ifndef _MW_STDLIB_H
#define _MW_STDLIB_H
#include <stddef.h>
#include <stdint.h>

#define EXIT_SUCCESS 0
#define EXIT_FAILURE 1
#define RAND_MAX 0x7fffffff

void *malloc(size_t size);
void *calloc(size_t nmemb, size_t size);
void *realloc(void *ptr, size_t size);
void free(void *ptr);
int posix_memalign(void **memptr, size_t alignment, size_t size);
void *aligned_alloc(size_t alignment, size_t size);
void *memalign(size_t alignment, size_t size);

int atoi(const char *s);
long atol(const char *s);
long long atoll(const char *s);
double atof(const char *s);
long strtol(const char *nptr, char **endptr, int base);
unsigned long strtoul(const char *nptr, char **endptr, int base);
long long strtoll(const char *nptr, char **endptr, int base);
double strtod(const char *nptr, char **endptr);

int abs(int x);
long labs(long x);
long long llabs(long long x);

int rand(void);
void srand(unsigned int seed);
long random(void);
void srandom(unsigned int seed);
double drand48(void);
void srand48(long seedval);
unsigned short *seed48(unsigned short seed16v[3]);
long lrand48(void);

void qsort(void *base, size_t nmemb, size_t size, int (*compar)(const void *, const void *));
void *bsearch(const void *key, const void *base, size_t nmemb, size_t size,
              int (*compar)(const void *, const void *));

void abort(void);
void exit(int status);
char *getenv(const char *name);
#endif
""",
    "malloc.h": "#include <stdlib.h>\n",
    "string.h": r"""
#ifndef _MW_STRING_H
#define _MW_STRING_H
#include <stddef.h>

void *memcpy(void *dst, const void *src, size_t n);
void *memmove(void *dst, const void *src, size_t n);
void *memset(void *s, int c, size_t n);
int memcmp(const void *a, const void *b, size_t n);
void *memchr(const void *s, int c, size_t n);

size_t strlen(const char *s);
size_t strnlen(const char *s, size_t maxlen);
char *strcpy(char *dst, const char *src);
char *strncpy(char *dst, const char *src, size_t n);
char *strcat(char *dst, const char *src);
char *strncat(char *dst, const char *src, size_t n);
int strcmp(const char *a, const char *b);
int strncmp(const char *a, const char *b, size_t n);
int strcasecmp(const char *a, const char *b);
int strncasecmp(const char *a, const char *b, size_t n);
char *strchr(const char *s, int c);
char *strrchr(const char *s, int c);
char *strstr(const char *haystack, const char *needle);
char *strdup(const char *s);
size_t strspn(const char *s, const char *accept);
size_t strcspn(const char *s, const char *reject);
char *strtok(char *str, const char *delim);
void bzero(void *s, size_t n);
void bcopy(const void *src, void *dst, size_t n);
#endif
""",
    "strings.h": "#include <string.h>\n",
    "memory.h": "#include <string.h>\n",
    "stdio.h": r"""
#ifndef _MW_STDIO_H
#define _MW_STDIO_H
#include <stddef.h>
#include <stdarg.h>

#define EOF (-1)
#define SEEK_SET 0
#define SEEK_CUR 1
#define SEEK_END 2
#define BUFSIZ 1024

typedef struct _MW_FILE {
    int id;
    const unsigned char *buf;
    size_t len;
    size_t pos;
    int eof;
} FILE;

extern FILE *stdin;
extern FILE *stdout;
extern FILE *stderr;

int printf(const char *fmt, ...);
int fprintf(FILE *stream, const char *fmt, ...);
int vprintf(const char *fmt, va_list ap);
int vfprintf(FILE *stream, const char *fmt, va_list ap);
int sprintf(char *buf, const char *fmt, ...);
int snprintf(char *buf, size_t n, const char *fmt, ...);
int vsnprintf(char *buf, size_t n, const char *fmt, va_list ap);

int putchar(int c);
int putc(int c, FILE *stream);
int fputc(int c, FILE *stream);
int puts(const char *s);
int fputs(const char *s, FILE *stream);
int fflush(FILE *stream);
size_t fwrite(const void *ptr, size_t size, size_t nmemb, FILE *stream);
size_t fread(void *ptr, size_t size, size_t nmemb, FILE *stream);
int fgetc(FILE *stream);
int getc(FILE *stream);
int getchar(void);
int ungetc(int c, FILE *stream);
char *fgets(char *s, int size, FILE *stream);
FILE *fopen(const char *path, const char *mode);
int fclose(FILE *stream);
int fseek(FILE *stream, long offset, int whence);
long ftell(FILE *stream);
void rewind(FILE *stream);
int feof(FILE *stream);
int ferror(FILE *stream);
void perror(const char *s);
int sscanf(const char *str, const char *fmt, ...);
#endif
""",
    "math.h": r"""
#ifndef _MW_MATH_H
#define _MW_MATH_H

#define M_E        2.71828182845904523536
#define M_LOG2E    1.44269504088896340736
#define M_LOG10E   0.434294481903251827651
#define M_LN2      0.693147180559945309417
#define M_LN10     2.30258509299404568402
#define M_PI       3.14159265358979323846
#define M_PI_2     1.57079632679489661923
#define M_PI_4     0.785398163397448309616
#define M_SQRT2    1.41421356237309504880
#define HUGE_VAL   (__builtin_huge_val())
#define INFINITY   (__builtin_inff())
#define NAN        (__builtin_nanf(""))

#define isnan(x)    __builtin_isnan(x)
#define isinf(x)    __builtin_isinf(x)
#define isfinite(x) __builtin_isfinite(x)

double sqrt(double x);
float sqrtf(float x);
double fabs(double x);
float fabsf(float x);
double floor(double x);
float floorf(float x);
double ceil(double x);
float ceilf(float x);
double trunc(double x);
float truncf(float x);
double rint(double x);
float rintf(float x);
double round(double x);
float roundf(float x);
double copysign(double x, double y);
float copysignf(float x, float y);
double fmod(double x, double y);
float fmodf(float x, float y);
double ldexp(double x, int exp);
double frexp(double x, int *exp);
double modf(double x, double *iptr);
double exp(double x);
float expf(float x);
double exp2(double x);
double log(double x);
float logf(float x);
double log2(double x);
double log10(double x);
double pow(double x, double y);
float powf(float x, float y);
double sin(double x);
float sinf(float x);
double cos(double x);
float cosf(float x);
double tan(double x);
float tanf(float x);
double atan(double x);
double atan2(double y, double x);
double asin(double x);
double acos(double x);
double sinh(double x);
double cosh(double x);
double tanh(double x);
double hypot(double x, double y);
#endif
""",
    "ctype.h": r"""
#ifndef _MW_CTYPE_H
#define _MW_CTYPE_H
static inline int isspace(int c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f'; }
static inline int isdigit(int c) { return c >= '0' && c <= '9'; }
static inline int isupper(int c) { return c >= 'A' && c <= 'Z'; }
static inline int islower(int c) { return c >= 'a' && c <= 'z'; }
static inline int isalpha(int c) { return isupper(c) || islower(c); }
static inline int isalnum(int c) { return isalpha(c) || isdigit(c); }
static inline int isxdigit(int c) { return isdigit(c) || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'); }
static inline int isprint(int c) { return c >= 0x20 && c <= 0x7e; }
static inline int isgraph(int c) { return c >= 0x21 && c <= 0x7e; }
static inline int iscntrl(int c) { return (c >= 0 && c < 0x20) || c == 0x7f; }
static inline int ispunct(int c) { return isgraph(c) && !isalnum(c); }
static inline int isascii(int c) { return (c & ~0x7f) == 0; }
static inline int toupper(int c) { return islower(c) ? (c - 'a' + 'A') : c; }
static inline int tolower(int c) { return isupper(c) ? (c - 'A' + 'a') : c; }
#endif
""",
    "unistd.h": r"""
#ifndef _MW_UNISTD_H
#define _MW_UNISTD_H
#include <stddef.h>
#include <stdint.h>
typedef intptr_t ssize_t;
typedef int32_t off_t;
static inline int open(const char *p, int f, ...) { (void)p; (void)f; return -1; }
static inline ssize_t read(int fd, void *buf, size_t n) { (void)fd; (void)buf; (void)n; return 0; }
static inline ssize_t write(int fd, const void *buf, size_t n) { (void)fd; (void)buf; return (ssize_t)n; }
static inline int close(int fd) { (void)fd; return 0; }
#endif
""",
    "fcntl.h": r"""
#ifndef _MW_FCNTL_H
#define _MW_FCNTL_H
#define O_RDONLY 0
#define O_WRONLY 1
#define O_RDWR   2
#endif
""",
    "errno.h": r"""
#ifndef _MW_ERRNO_H
#define _MW_ERRNO_H
extern int errno;
#define ENOMEM 12
#define EINVAL 22
#define ERANGE 34
#endif
""",
    "assert.h": r"""
#ifndef _MW_ASSERT_H
#define _MW_ASSERT_H
#define assert(expr) do { if (!(expr)) __builtin_trap(); } while (0)
#endif
""",
    "time.h": r"""
#ifndef _MW_TIME_H
#define _MW_TIME_H
#include <stddef.h>
#include <stdint.h>
typedef int64_t time_t;
typedef int64_t clock_t;
#define CLOCKS_PER_SEC 1000000
struct tm { int tm_sec, tm_min, tm_hour, tm_mday, tm_mon, tm_year, tm_wday, tm_yday, tm_isdst; };
struct timespec { time_t tv_sec; long tv_nsec; };
static inline clock_t clock(void) { return 0; }
static inline time_t time(time_t *t) { if (t) *t = 1700000000; return 1700000000; }
static inline double difftime(time_t a, time_t b) { return (double)(a - b); }
#endif
""",
    "sys/types.h": r"""
#ifndef _MW_SYS_TYPES_H
#define _MW_SYS_TYPES_H
#include <stddef.h>
#include <stdint.h>
typedef intptr_t ssize_t;
typedef int32_t off_t;
typedef uint32_t u_int;
typedef uint8_t u_char;
typedef uint16_t u_short;
typedef uint32_t u_long;
#endif
""",
    "sys/time.h": r"""
#ifndef _MW_SYS_TIME_H
#define _MW_SYS_TIME_H
#include <time.h>
struct timeval { int64_t tv_sec; int64_t tv_usec; };
struct timezone { int tz_minuteswest; int tz_dsttime; };
static inline int gettimeofday(struct timeval *tv, void *tz) {
    (void)tz;
    if (tv) { tv->tv_sec = 0; tv->tv_usec = 0; }
    return 0;
}
#endif
""",
    "sys/times.h": r"""
#ifndef _MW_SYS_TIMES_H
#define _MW_SYS_TIMES_H
#include <time.h>
struct tms { clock_t tms_utime, tms_stime, tms_cutime, tms_cstime; };
static inline clock_t times(struct tms *buf) {
    if (buf) { buf->tms_utime = 0; buf->tms_stime = 0; buf->tms_cutime = 0; buf->tms_cstime = 0; }
    return 0;
}
#endif
""",
    "sys/resource.h": r"""
#ifndef _MW_SYS_RESOURCE_H
#define _MW_SYS_RESOURCE_H
#include <sys/time.h>
#define RUSAGE_SELF 0
struct rusage { struct timeval ru_utime; struct timeval ru_stime; };
static inline int getrusage(int who, struct rusage *u) {
    (void)who;
    if (u) { u->ru_utime.tv_sec = 0; u->ru_utime.tv_usec = 0; u->ru_stime.tv_sec = 0; u->ru_stime.tv_usec = 0; }
    return 0;
}
#endif
""",
    "sys/stat.h": r"""
#ifndef _MW_SYS_STAT_H
#define _MW_SYS_STAT_H
#include <sys/types.h>
struct stat { off_t st_size; };
#endif
""",
    "inttypes.h": r"""
#ifndef _MW_INTTYPES_H
#define _MW_INTTYPES_H
#include <stdint.h>
#define PRId32 "d"
#define PRIu32 "u"
#define PRIx32 "x"
#define PRId64 "lld"
#define PRIu64 "llu"
#define PRIx64 "llx"
#define PRIX64 "llX"
#endif
""",
    "err.h": r"""
#ifndef _MW_ERR_H
#define _MW_ERR_H
#include <stdlib.h>
#define err(code, ...) abort()
#define errx(code, ...) abort()
#define warn(...) ((void)0)
#define warnx(...) ((void)0)
#endif
""",
    "complex.h": r"""
#ifndef _MW_COMPLEX_H
#define _MW_COMPLEX_H
#define complex _Complex
#define _Complex_I (__extension__ 1.0iF)
#define I _Complex_I
#define creal(z) __builtin_creal(z)
#define cimag(z) __builtin_cimag(z)
#define crealf(z) __builtin_crealf(z)
#define cimagf(z) __builtin_cimagf(z)
double cabs(double complex z);
float cabsf(float complex z);
#endif
""",
    "sightglass.h": r"""
#ifndef sightglass_h
#define sightglass_h 1
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <mw_runtime.h>

static inline void bench_start(void) {}
static inline void bench_end(void) {}

#define BLACK_BOX(X) mw_black_box((const void *)&(X), sizeof(X))

#ifndef SG_ITERATIONS_OVERRIDE
#define SG_ITERATIONS_OVERRIDE 0
#endif
#ifndef SG_LENGTH_OVERRIDE
#define SG_LENGTH_OVERRIDE 0
#endif
#ifndef SG_ARENA_OVERRIDE
#define SG_ARENA_OVERRIDE 0
#endif

static inline int mw_path_has(const char *path, const char *needle) {
    if (!path || !needle) return 0;
    for (const char *p = path; *p; p++) {
        const char *a = p, *b = needle;
        while (*a && *b && *a == *b) { a++; b++; }
        if (*b == 0) return 1;
    }
    return 0;
}

static inline long bench_read_long(const char *path, long default_value) {
    if (SG_LENGTH_OVERRIDE > 0 && mw_path_has(path, "length")) {
        return (long)(SG_LENGTH_OVERRIDE);
    }
    if (SG_ARENA_OVERRIDE > 0 && mw_path_has(path, "arena")) {
        return (long)(SG_ARENA_OVERRIDE);
    }
    if (SG_ITERATIONS_OVERRIDE > 0 &&
        (mw_path_has(path, "iterations") || mw_path_has(path, "default.input"))) {
        return (long)(SG_ITERATIONS_OVERRIDE);
    }
    return default_value;
}
#endif
""",
}

SHIM_C = r"""
#include <stddef.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#include <ctype.h>
#include <mw_runtime.h>

/* ---- Global state ---- */
int errno = 0;
uint32_t mw_hash_state = 2166136261u;
uint32_t mw_hash_events = 0u;

static FILE mw_stdin_obj  = {0, NULL, 0, 0, 1};
static FILE mw_stdout_obj = {1, NULL, 0, 0, 0};
static FILE mw_stderr_obj = {2, NULL, 0, 0, 0};
FILE *stdin  = &mw_stdin_obj;
FILE *stdout = &mw_stdout_obj;
FILE *stderr = &mw_stderr_obj;

/* ---- Deterministic FNV-1a checksum accumulator ---- */
void mw_hash_u8(uint8_t v) {
    mw_hash_state ^= (uint32_t)v;
    mw_hash_state *= 16777619u;
    mw_hash_events++;
}

void mw_hash_u32(uint32_t v) {
    mw_hash_u8((uint8_t)(v & 0xffu));
    mw_hash_u8((uint8_t)((v >> 8) & 0xffu));
    mw_hash_u8((uint8_t)((v >> 16) & 0xffu));
    mw_hash_u8((uint8_t)((v >> 24) & 0xffu));
}

void mw_hash_u64(uint64_t v) {
    mw_hash_u32((uint32_t)(v & 0xffffffffu));
    mw_hash_u32((uint32_t)(v >> 32));
}

void mw_hash_f64(double v) {
    if (v == 0.0) v = 0.0;
    uint64_t bits = 0;
    memcpy(&bits, &v, 8);
    if ((bits & 0x7ff0000000000000ULL) == 0x7ff0000000000000ULL &&
        (bits & 0x000fffffffffffffULL) != 0) {
        bits = 0x7ff8000000000000ULL;
    }
    mw_hash_u64(bits);
}

void mw_hash_bytes(const void *p, size_t n) {
    const uint8_t *b = (const uint8_t *)p;
    for (size_t i = 0; i < n; i++) {
        mw_hash_u8(b[i]);
    }
}

void mw_hash_str(const char *s) {
    if (!s) { mw_hash_u8(0); return; }
    while (*s) {
        mw_hash_u8((uint8_t)*s++);
    }
}

__attribute__((noinline))
void mw_black_box(const void *p, size_t n) {
    size_t k = n > 32 ? 32 : n;
    mw_hash_bytes(p, k);
}

/* ---- Compiler-rt 128-bit multiply helper (used by Ed25519) ---- */
typedef unsigned __int128 uint128_t;
uint128_t __multi3(uint128_t a, uint128_t b) {
    uint64_t al = (uint64_t)a, ah = (uint64_t)(a >> 64);
    uint64_t bl = (uint64_t)b, bh = (uint64_t)(b >> 64);
    uint64_t a0 = al & 0xffffffffULL, a1 = al >> 32;
    uint64_t b0 = bl & 0xffffffffULL, b1 = bl >> 32;
    uint64_t p00 = a0 * b0;
    uint64_t p01 = a0 * b1;
    uint64_t p10 = a1 * b0;
    uint64_t p11 = a1 * b1;
    uint64_t mid = (p00 >> 32) + (p01 & 0xffffffffULL) + (p10 & 0xffffffffULL);
    uint64_t lo = (p00 & 0xffffffffULL) | (mid << 32);
    uint64_t hi = p11 + (p01 >> 32) + (p10 >> 32) + (mid >> 32) + al * bh + ah * bl;
    return ((uint128_t)hi << 64) | (uint128_t)lo;
}

/* ---- Bump allocator with 16-byte header for exact realloc ---- */
extern unsigned char __heap_base;
static uintptr_t mw_heap_cur = 0;

static void *mw_alloc_raw(size_t size, size_t align) {
    if (align < 16) align = 16;
    if (mw_heap_cur == 0) {
        mw_heap_cur = ((uintptr_t)&__heap_base + 15u) & ~(uintptr_t)15u;
    }
    uintptr_t hdr_end = (mw_heap_cur + 16u + (align - 1u)) & ~(align - 1u);
    uintptr_t next = hdr_end + (size ? size : 16u);
    next = (next + 15u) & ~(uintptr_t)15u;
    uintptr_t mem_bytes = (uintptr_t)__builtin_wasm_memory_size(0) << 16;
    if (next > mem_bytes) {
        size_t need = (size_t)((next - mem_bytes + 65535u) >> 16);
        if (__builtin_wasm_memory_grow(0, need) == (size_t)-1) {
            __builtin_trap();
        }
    }
    mw_heap_cur = next;
    size_t *hdr = (size_t *)(hdr_end - 16u);
    hdr[0] = size;
    hdr[1] = 0;
    return (void *)hdr_end;
}

void *malloc(size_t size) { return mw_alloc_raw(size, 16); }

void *calloc(size_t nmemb, size_t size) {
    size_t total = nmemb * size;
    void *p = mw_alloc_raw(total, 16);
    memset(p, 0, total);
    return p;
}

void *realloc(void *ptr, size_t size) {
    if (!ptr) return malloc(size);
    size_t old_sz = ((size_t *)((uintptr_t)ptr - 16u))[0];
    if (size <= old_sz) return ptr;
    void *np = malloc(size);
    memcpy(np, ptr, old_sz);
    return np;
}

void free(void *ptr) { (void)ptr; }

int posix_memalign(void **memptr, size_t alignment, size_t size) {
    *memptr = mw_alloc_raw(size, alignment);
    return 0;
}

void *aligned_alloc(size_t alignment, size_t size) { return mw_alloc_raw(size, alignment); }
void *memalign(size_t alignment, size_t size) { return mw_alloc_raw(size, alignment); }

void *polybench_alloc_data(unsigned long long int n, int elt_size) {
    size_t total = (size_t)n * (size_t)elt_size;
    void *p = mw_alloc_raw(total, 32);
    memset(p, 0, total);
    return p;
}

void polybench_free_data(void *ptr) { (void)ptr; }

/* ---- Pure-C memory & string ops (no bulk-memory intrinsics) ---- */
void *memcpy(void *dst, const void *src, size_t n) {
    unsigned char *d = (unsigned char *)dst;
    const unsigned char *s = (const unsigned char *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
    return dst;
}

void *memmove(void *dst, const void *src, size_t n) {
    unsigned char *d = (unsigned char *)dst;
    const unsigned char *s = (const unsigned char *)src;
    if (d < s) {
        for (size_t i = 0; i < n; i++) d[i] = s[i];
    } else if (d > s) {
        for (size_t i = n; i > 0; i--) d[i - 1] = s[i - 1];
    }
    return dst;
}

void *memset(void *s, int c, size_t n) {
    unsigned char *p = (unsigned char *)s;
    unsigned char v = (unsigned char)c;
    for (size_t i = 0; i < n; i++) p[i] = v;
    return s;
}

int memcmp(const void *a, const void *b, size_t n) {
    const unsigned char *pa = (const unsigned char *)a;
    const unsigned char *pb = (const unsigned char *)b;
    for (size_t i = 0; i < n; i++) {
        if (pa[i] != pb[i]) return (int)pa[i] - (int)pb[i];
    }
    return 0;
}

void *memchr(const void *s, int c, size_t n) {
    const unsigned char *p = (const unsigned char *)s;
    unsigned char v = (unsigned char)c;
    for (size_t i = 0; i < n; i++) {
        if (p[i] == v) return (void *)(p + i);
    }
    return NULL;
}

size_t strlen(const char *s) { size_t n = 0; while (s[n]) n++; return n; }
size_t strnlen(const char *s, size_t maxlen) { size_t n = 0; while (n < maxlen && s[n]) n++; return n; }
char *strcpy(char *dst, const char *src) { char *d = dst; while ((*d++ = *src++) != 0) {} return dst; }
char *strncpy(char *dst, const char *src, size_t n) {
    size_t i = 0;
    for (; i < n && src[i]; i++) dst[i] = src[i];
    for (; i < n; i++) dst[i] = 0;
    return dst;
}
char *strcat(char *dst, const char *src) {
    char *d = dst; while (*d) d++; while ((*d++ = *src++) != 0) {} return dst;
}
char *strncat(char *dst, const char *src, size_t n) {
    char *d = dst; while (*d) d++;
    size_t i = 0; for (; i < n && src[i]; i++) d[i] = src[i];
    d[i] = 0; return dst;
}
int strcmp(const char *a, const char *b) {
    while (*a && (*a == *b)) { a++; b++; }
    return (int)(unsigned char)*a - (int)(unsigned char)*b;
}
int strncmp(const char *a, const char *b, size_t n) {
    for (size_t i = 0; i < n; i++) {
        if (a[i] != b[i] || a[i] == 0) return (int)(unsigned char)a[i] - (int)(unsigned char)b[i];
    }
    return 0;
}
int strcasecmp(const char *a, const char *b) {
    while (*a && tolower((unsigned char)*a) == tolower((unsigned char)*b)) { a++; b++; }
    return tolower((unsigned char)*a) - tolower((unsigned char)*b);
}
int strncasecmp(const char *a, const char *b, size_t n) {
    for (size_t i = 0; i < n; i++) {
        int ca = tolower((unsigned char)a[i]), cb = tolower((unsigned char)b[i]);
        if (ca != cb || ca == 0) return ca - cb;
    }
    return 0;
}
char *strchr(const char *s, int c) {
    char ch = (char)c;
    for (;;) { if (*s == ch) return (char *)s; if (*s == 0) return NULL; s++; }
}
char *strrchr(const char *s, int c) {
    char ch = (char)c; const char *last = NULL;
    for (;;) { if (*s == ch) last = s; if (*s == 0) return (char *)last; s++; }
}
char *strstr(const char *haystack, const char *needle) {
    if (!*needle) return (char *)haystack;
    size_t nlen = strlen(needle);
    for (; *haystack; haystack++) {
        if (*haystack == *needle && strncmp(haystack, needle, nlen) == 0) return (char *)haystack;
    }
    return NULL;
}
char *strdup(const char *s) { size_t n = strlen(s) + 1; char *p = (char *)malloc(n); memcpy(p, s, n); return p; }
size_t strspn(const char *s, const char *accept) { size_t n = 0; while (s[n] && strchr(accept, s[n])) n++; return n; }
size_t strcspn(const char *s, const char *reject) { size_t n = 0; while (s[n] && !strchr(reject, s[n])) n++; return n; }
char *strtok(char *str, const char *delim) {
    static char *saved = NULL;
    if (str) saved = str;
    if (!saved) return NULL;
    saved += strspn(saved, delim);
    if (!*saved) { saved = NULL; return NULL; }
    char *tok = saved;
    saved += strcspn(saved, delim);
    if (*saved) *saved++ = 0; else saved = NULL;
    return tok;
}
void bzero(void *s, size_t n) { memset(s, 0, n); }
void bcopy(const void *src, void *dst, size_t n) { memmove(dst, src, n); }

/* ---- Stdlib helpers ---- */
int abs(int x) { return x < 0 ? -x : x; }
long labs(long x) { return x < 0 ? -x : x; }
long long llabs(long long x) { return x < 0 ? -x : x; }

long strtol(const char *s, char **endptr, int base) {
    while (isspace((unsigned char)*s)) s++;
    int neg = 0;
    if (*s == '-') { neg = 1; s++; } else if (*s == '+') { s++; }
    if (base == 0) {
        if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) { base = 16; s += 2; }
        else if (s[0] == '0') base = 8; else base = 10;
    } else if (base == 16 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
        s += 2;
    }
    long val = 0;
    while (*s) {
        int d = -1;
        if (*s >= '0' && *s <= '9') d = *s - '0';
        else if (*s >= 'a' && *s <= 'z') d = *s - 'a' + 10;
        else if (*s >= 'A' && *s <= 'Z') d = *s - 'A' + 10;
        if (d < 0 || d >= base) break;
        val = val * base + d; s++;
    }
    if (endptr) *endptr = (char *)s;
    return neg ? -val : val;
}
unsigned long strtoul(const char *s, char **endptr, int base) { return (unsigned long)strtol(s, endptr, base); }
long long strtoll(const char *s, char **endptr, int base) { return (long long)strtol(s, endptr, base); }
int atoi(const char *s) { return (int)strtol(s, NULL, 10); }
long atol(const char *s) { return strtol(s, NULL, 10); }
long long atoll(const char *s) { return strtoll(s, NULL, 10); }

double strtod(const char *s, char **endptr) {
    while (isspace((unsigned char)*s)) s++;
    int neg = 0;
    if (*s == '-') { neg = 1; s++; } else if (*s == '+') { s++; }
    double val = 0.0;
    while (*s >= '0' && *s <= '9') { val = val * 10.0 + (*s - '0'); s++; }
    if (*s == '.') {
        s++; double scale = 0.1;
        while (*s >= '0' && *s <= '9') { val += (*s - '0') * scale; scale *= 0.1; s++; }
    }
    if (*s == 'e' || *s == 'E') {
        s++; int eneg = 0;
        if (*s == '-') { eneg = 1; s++; } else if (*s == '+') { s++; }
        int exp = 0;
        while (*s >= '0' && *s <= '9') { exp = exp * 10 + (*s - '0'); s++; }
        double p = 1.0, b = 10.0;
        while (exp > 0) { if (exp & 1) p *= b; b *= b; exp >>= 1; }
        val = eneg ? (val / p) : (val * p);
    }
    if (endptr) *endptr = (char *)s;
    return neg ? -val : val;
}
double atof(const char *s) { return strtod(s, NULL); }

static uint32_t mw_rng_state = 1u;
__attribute__((weak)) void srand(unsigned int seed) { mw_rng_state = seed ? seed : 1u; }
__attribute__((weak)) int rand(void) {
    mw_rng_state = mw_rng_state * 1103515245u + 12345u;
    return (int)((mw_rng_state >> 1) & 0x7fffffffu);
}
void srandom(unsigned int seed) { srand(seed); }
long random(void) { return (long)rand(); }

static uint64_t mw_drand48_x = 0x1234ABCD330EULL;
static unsigned short mw_seed48_prev[3] = {0x330E, 0xABCD, 0x1234};
void srand48(long seedval) { mw_drand48_x = (((uint64_t)(uint32_t)seedval) << 16) | 0x330EULL; }
unsigned short *seed48(unsigned short seed16v[3]) {
    mw_seed48_prev[0] = (unsigned short)(mw_drand48_x & 0xffffu);
    mw_seed48_prev[1] = (unsigned short)((mw_drand48_x >> 16) & 0xffffu);
    mw_seed48_prev[2] = (unsigned short)((mw_drand48_x >> 32) & 0xffffu);
    mw_drand48_x = (uint64_t)seed16v[0] | ((uint64_t)seed16v[1] << 16) | ((uint64_t)seed16v[2] << 32);
    return mw_seed48_prev;
}
long lrand48(void) {
    mw_drand48_x = (mw_drand48_x * 0x5DEECE66DULL + 0xBULL) & ((1ULL << 48) - 1ULL);
    return (long)((mw_drand48_x >> 17) & 0x7fffffffULL);
}
double drand48(void) {
    mw_drand48_x = (mw_drand48_x * 0x5DEECE66DULL + 0xBULL) & ((1ULL << 48) - 1ULL);
    return (double)mw_drand48_x / (double)(1ULL << 48);
}

static void mw_swap_bytes(unsigned char *a, unsigned char *b, size_t sz) {
    for (size_t i = 0; i < sz; i++) { unsigned char t = a[i]; a[i] = b[i]; b[i] = t; }
}
void qsort(void *base, size_t nmemb, size_t size, int (*compar)(const void *, const void *)) {
    if (nmemb < 2 || size == 0) return;
    unsigned char *arr = (unsigned char *)base;
    for (size_t start = nmemb / 2; start > 0; ) {
        start--;
        size_t root = start;
        while (root * 2 + 1 < nmemb) {
            size_t child = root * 2 + 1;
            if (child + 1 < nmemb && compar(arr + child * size, arr + (child + 1) * size) < 0) child++;
            if (compar(arr + root * size, arr + child * size) < 0) {
                mw_swap_bytes(arr + root * size, arr + child * size, size); root = child;
            } else break;
        }
    }
    for (size_t end = nmemb - 1; end > 0; end--) {
        mw_swap_bytes(arr, arr + end * size, size);
        size_t root = 0;
        while (root * 2 + 1 < end) {
            size_t child = root * 2 + 1;
            if (child + 1 < end && compar(arr + child * size, arr + (child + 1) * size) < 0) child++;
            if (compar(arr + root * size, arr + child * size) < 0) {
                mw_swap_bytes(arr + root * size, arr + child * size, size); root = child;
            } else break;
        }
    }
}
void *bsearch(const void *key, const void *base, size_t nmemb, size_t size,
              int (*compar)(const void *, const void *)) {
    const unsigned char *arr = (const unsigned char *)base;
    size_t lo = 0, hi = nmemb;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        int cmp = compar(key, arr + mid * size);
        if (cmp == 0) return (void *)(arr + mid * size);
        if (cmp < 0) hi = mid; else lo = mid + 1;
    }
    return NULL;
}
void abort(void) { __builtin_trap(); }
void exit(int status) { if (status != 0) __builtin_trap(); }
char *getenv(const char *name) { (void)name; return NULL; }

/* ---- Deterministic IEEE-754 pure-C math library ---- */
double sqrt(double x) { return __builtin_sqrt(x); }
float sqrtf(float x) { return __builtin_sqrtf(x); }
double fabs(double x) { return __builtin_fabs(x); }
float fabsf(float x) { return __builtin_fabsf(x); }
double floor(double x) { return __builtin_floor(x); }
float floorf(float x) { return __builtin_floorf(x); }
double ceil(double x) { return __builtin_ceil(x); }
float ceilf(float x) { return __builtin_ceilf(x); }
double trunc(double x) { return __builtin_trunc(x); }
float truncf(float x) { return __builtin_truncf(x); }
double rint(double x) { return __builtin_rint(x); }
float rintf(float x) { return __builtin_rintf(x); }
double round(double x) { return x >= 0.0 ? floor(x + 0.5) : ceil(x - 0.5); }
float roundf(float x) { return x >= 0.0f ? floorf(x + 0.5f) : ceilf(x - 0.5f); }
double copysign(double x, double y) { return __builtin_copysign(x, y); }
float copysignf(float x, float y) { return __builtin_copysignf(x, y); }

double fmod(double x, double y) {
    if (y == 0.0 || isnan(x) || isnan(y) || isinf(x)) return NAN;
    return x - trunc(x / y) * y;
}
float fmodf(float x, float y) { return (float)fmod((double)x, (double)y); }

double ldexp(double x, int e) {
    if (x == 0.0 || !isfinite(x)) return x;
    while (e > 512) { x *= 1.3407807929942597e154; e -= 512; }
    while (e < -512) { x *= 7.458340731200207e-155; e += 512; }
    uint64_t scale_bits = (uint64_t)(e + 1023) << 52;
    double scale = 0.0; memcpy(&scale, &scale_bits, 8);
    return x * scale;
}
double frexp(double x, int *exp_out) {
    if (x == 0.0) { *exp_out = 0; return 0.0; }
    uint64_t bits = 0; memcpy(&bits, &x, 8);
    *exp_out = (int)((bits >> 52) & 0x7ffu) - 1022;
    bits = (bits & 0x800fffffffffffffULL) | (1022ULL << 52);
    double r = 0.0; memcpy(&r, &bits, 8);
    return r;
}
double modf(double x, double *iptr) { double ip = trunc(x); *iptr = ip; return x - ip; }

double exp(double x) {
    if (x > 709.782712893384) return INFINITY;
    if (x < -745.1332191019412) return 0.0;
    const double INV_LN2 = 1.44269504088896340736;
    const double LN2_HI  = 0.69314718036912381649;
    const double LN2_LO  = 1.90821492927058770002e-10;
    double kf = floor(x * INV_LN2 + 0.5);
    int k = (int)kf;
    double r = (x - kf * LN2_HI) - kf * LN2_LO;
    double term = 1.0, sum = 1.0;
    for (int i = 1; i <= 14; i++) { term *= r / (double)i; sum += term; }
    return ldexp(sum, k);
}
float expf(float x) { return (float)exp((double)x); }
double exp2(double x) { return exp(x * M_LN2); }

double log(double x) {
    if (x <= 0.0) return x == 0.0 ? -INFINITY : NAN;
    if (!isfinite(x)) return x;
    int e = 0; double m = frexp(x, &e);
    if (m < 0.7071067811865476) { m *= 2.0; e -= 1; }
    double f = (m - 1.0) / (m + 1.0), f2 = f * f, term = f, sum = f;
    for (int i = 3; i <= 25; i += 2) { term *= f2; sum += term / (double)i; }
    return 2.0 * sum + (double)e * M_LN2;
}
float logf(float x) { return (float)log((double)x); }
double log2(double x) { return log(x) * M_LOG2E; }
double log10(double x) { return log(x) * M_LOG10E; }

double pow(double x, double y) {
    if (y == 0.0 || x == 1.0) return 1.0;
    if (x == 0.0) return y > 0.0 ? 0.0 : INFINITY;
    double yi = trunc(y);
    if (y == yi && fabs(yi) < 1e9) {
        long long n = (long long)yi;
        int neg = n < 0;
        unsigned long long u = neg ? (unsigned long long)(-n) : (unsigned long long)n;
        double acc = 1.0, base = x;
        while (u > 0) { if (u & 1ULL) acc *= base; u >>= 1; if (u) base *= base; }
        return neg ? (1.0 / acc) : acc;
    }
    if (x < 0.0) return NAN;
    return exp(y * log(x));
}
float powf(float x, float y) { return (float)pow((double)x, (double)y); }

static void mw_sincos_reduce(double x, double *r, int *quad) {
    const double TWO_OVER_PI = 0.6366197723675813430755;
    const double PI2_HI = 1.57079632673412561417;
    const double PI2_LO = 6.07710050650619224932e-11;
    double kf = floor(x * TWO_OVER_PI + 0.5);
    *r = (x - kf * PI2_HI) - kf * PI2_LO;
    *quad = (int)((long long)kf & 3);
}
static double mw_sin_poly(double r) {
    double r2 = r * r;
    return r * (1.0 + r2 * (-1.0/6.0 + r2 * (1.0/120.0 + r2 * (-1.0/5040.0 +
           r2 * (1.0/362880.0 + r2 * (-1.0/39916800.0 + r2 * (1.0/6227020800.0)))))));
}
static double mw_cos_poly(double r) {
    double r2 = r * r;
    return 1.0 + r2 * (-0.5 + r2 * (1.0/24.0 + r2 * (-1.0/720.0 +
           r2 * (1.0/40320.0 + r2 * (-1.0/3628800.0 + r2 * (1.0/479001600.0))))));
}
double sin(double x) {
    double r; int q; mw_sincos_reduce(x, &r, &q);
    if (q == 0) return mw_sin_poly(r);
    if (q == 1) return mw_cos_poly(r);
    if (q == 2) return -mw_sin_poly(r);
    return -mw_cos_poly(r);
}
float sinf(float x) { return (float)sin((double)x); }
double cos(double x) {
    double r; int q; mw_sincos_reduce(x, &r, &q);
    if (q == 0) return mw_cos_poly(r);
    if (q == 1) return -mw_sin_poly(r);
    if (q == 2) return -mw_cos_poly(r);
    return mw_sin_poly(r);
}
float cosf(float x) { return (float)cos((double)x); }
double tan(double x) { return sin(x) / cos(x); }
float tanf(float x) { return (float)tan((double)x); }

double atan(double x) {
    int neg = 0, recip = 0, shifted = 0;
    if (x < 0.0) { neg = 1; x = -x; }
    if (x > 1.0) { recip = 1; x = 1.0 / x; }
    const double TAN_PI_12 = 0.26794919243112270647, SQRT3 = 1.73205080756887729353;
    if (x > TAN_PI_12) { shifted = 1; x = (SQRT3 * x - 1.0) / (SQRT3 + x); }
    double x2 = x * x, term = x, sum = x;
    for (int i = 3; i <= 23; i += 2) { term = -term * x2; sum += term / (double)i; }
    if (shifted) sum += M_PI / 6.0;
    if (recip) sum = M_PI_2 - sum;
    return neg ? -sum : sum;
}
double atan2(double y, double x) {
    if (x > 0.0) return atan(y / x);
    if (x < 0.0) return y >= 0.0 ? atan(y / x) + M_PI : atan(y / x) - M_PI;
    if (y > 0.0) return M_PI_2;
    if (y < 0.0) return -M_PI_2;
    return 0.0;
}
double asin(double x) { return x >= 1.0 ? M_PI_2 : (x <= -1.0 ? -M_PI_2 : atan2(x, sqrt(1.0 - x * x))); }
double acos(double x) { return x >= 1.0 ? 0.0 : (x <= -1.0 ? M_PI : atan2(sqrt(1.0 - x * x), x)); }
double sinh(double x) { return 0.5 * (exp(x) - exp(-x)); }
double cosh(double x) { return 0.5 * (exp(x) + exp(-x)); }
double tanh(double x) {
    if (x > 20.0) return 1.0; if (x < -20.0) return -1.0;
    double e2 = exp(2.0 * x); return (e2 - 1.0) / (e2 + 1.0);
}
double hypot(double x, double y) { return sqrt(x * x + y * y); }

double _Complex __muldc3(double a, double b, double c, double d) {
    return (a * c - b * d) + (a * d + b * c) * (__extension__ 1.0i);
}
double cabs(double _Complex z) {
    double r = __builtin_creal(z), i = __builtin_cimag(z);
    return sqrt(r * r + i * i);
}
float cabsf(float _Complex z) {
    float r = __builtin_crealf(z), i = __builtin_cimagf(z);
    return sqrtf(r * r + i * i);
}

/* ---- Fast deterministic stdio hashing + real vsnprintf ---- */
static int mw_vhashf(const char *fmt, va_list ap) {
    int count = 0, saw_spec = 0;
    const char *p = fmt;
    while (*p) {
        if (*p != '%') { p++; count++; continue; }
        p++;
        if (*p == '%') { p++; count++; continue; }
        saw_spec = 1;
        while (*p == '-' || *p == '+' || *p == ' ' || *p == '#' || *p == '0') p++;
        if (*p == '*') { (void)va_arg(ap, int); p++; } else { while (*p >= '0' && *p <= '9') p++; }
        if (*p == '.') {
            p++;
            if (*p == '*') { (void)va_arg(ap, int); p++; } else { while (*p >= '0' && *p <= '9') p++; }
        }
        int is_long = 0;
        if (*p == 'l') { is_long = 1; p++; if (*p == 'l') { is_long = 2; p++; } }
        else if (*p == 'h') { p++; if (*p == 'h') p++; }
        else if (*p == 'z' || *p == 't') { is_long = 1; p++; }
        else if (*p == 'j') { is_long = 2; p++; }
        else if (*p == 'L') { p++; }

        char conv = *p++;
        switch (conv) {
        case 'd': case 'i': case 'u': case 'o': case 'x': case 'X':
            if (is_long == 2) mw_hash_u64((uint64_t)va_arg(ap, unsigned long long));
            else if (is_long == 1) mw_hash_u64((uint64_t)va_arg(ap, unsigned long));
            else mw_hash_u32((uint32_t)va_arg(ap, unsigned int));
            count++; break;
        case 'f': case 'F': case 'e': case 'E': case 'g': case 'G': case 'a': case 'A':
            mw_hash_f64(va_arg(ap, double)); count++; break;
        case 'c': mw_hash_u8((uint8_t)va_arg(ap, int)); count++; break;
        case 's': mw_hash_str(va_arg(ap, const char *)); count++; break;
        case 'p': mw_hash_u32((uint32_t)(uintptr_t)va_arg(ap, void *)); count++; break;
        default: break;
        }
    }
    if (!saw_spec) mw_hash_str(fmt);
    return count;
}

int vprintf(const char *fmt, va_list ap) { return mw_vhashf(fmt, ap); }
int vfprintf(FILE *stream, const char *fmt, va_list ap) { (void)stream; return mw_vhashf(fmt, ap); }
int printf(const char *fmt, ...) { va_list ap; va_start(ap, fmt); int r = mw_vhashf(fmt, ap); va_end(ap); return r; }
int fprintf(FILE *stream, const char *fmt, ...) { (void)stream; va_list ap; va_start(ap, fmt); int r = mw_vhashf(fmt, ap); va_end(ap); return r; }
int putchar(int c) { mw_hash_u8((uint8_t)c); return c; }
int putc(int c, FILE *stream) { (void)stream; mw_hash_u8((uint8_t)c); return c; }
int fputc(int c, FILE *stream) { (void)stream; mw_hash_u8((uint8_t)c); return c; }
int puts(const char *s) { mw_hash_str(s); mw_hash_u8('\n'); return 1; }
int fputs(const char *s, FILE *stream) { (void)stream; mw_hash_str(s); return 1; }
int fflush(FILE *stream) { (void)stream; return 0; }
size_t fwrite(const void *ptr, size_t size, size_t nmemb, FILE *stream) { (void)stream; mw_hash_bytes(ptr, size * nmemb); return nmemb; }
size_t fread(void *ptr, size_t size, size_t nmemb, FILE *stream) {
    if (!stream || !stream->buf || size == 0) return 0;
    size_t avail = stream->len - stream->pos, items = avail / size;
    if (items > nmemb) items = nmemb;
    if (items == 0) { stream->eof = 1; return 0; }
    size_t bytes = items * size; memcpy(ptr, stream->buf + stream->pos, bytes); stream->pos += bytes;
    return items;
}
int fgetc(FILE *stream) {
    if (!stream || !stream->buf || stream->pos >= stream->len) { if (stream) stream->eof = 1; return EOF; }
    return (int)stream->buf[stream->pos++];
}
int getc(FILE *stream) { return fgetc(stream); }
int getchar(void) { return fgetc(stdin); }
int ungetc(int c, FILE *stream) { if (stream && stream->pos > 0) { stream->pos--; stream->eof = 0; return c; } return EOF; }
char *fgets(char *s, int size, FILE *stream) {
    if (size <= 0) return NULL;
    int i = 0;
    while (i + 1 < size) { int c = fgetc(stream); if (c == EOF) break; s[i++] = (char)c; if (c == '\n') break; }
    if (i == 0) return NULL; s[i] = 0; return s;
}
FILE *fopen(const char *path, const char *mode) { (void)path; (void)mode; return NULL; }
int fclose(FILE *stream) { (void)stream; return 0; }
int fseek(FILE *stream, long offset, int whence) {
    if (!stream) return -1;
    size_t np = (whence == SEEK_SET) ? (size_t)offset : (whence == SEEK_CUR ? (size_t)((long)stream->pos + offset) : (size_t)((long)stream->len + offset));
    if (np > stream->len) np = stream->len;
    stream->pos = np; stream->eof = 0; return 0;
}
long ftell(FILE *stream) { return stream ? (long)stream->pos : -1; }
void rewind(FILE *stream) { if (stream) { stream->pos = 0; stream->eof = 0; } }
int feof(FILE *stream) { return stream ? stream->eof : 1; }
int ferror(FILE *stream) { (void)stream; return 0; }
void perror(const char *s) { if (s) mw_hash_str(s); }

static void mw_buf_put(char *buf, size_t n, size_t *pos, char c) {
    if (*pos + 1 < n) buf[*pos] = c;
    (*pos)++;
}
int vsnprintf(char *buf, size_t n, const char *fmt, va_list ap) {
    size_t pos = 0; const char *p = fmt;
    while (*p) {
        if (*p != '%') { mw_buf_put(buf, n, &pos, *p++); continue; }
        p++;
        if (*p == '%') { mw_buf_put(buf, n, &pos, '%'); p++; continue; }
        int zero_pad = 0, width = 0, prec = -1;
        while (*p == '-' || *p == '+' || *p == ' ' || *p == '#' || *p == '0') { if (*p == '0') zero_pad = 1; p++; }
        if (*p == '*') { width = va_arg(ap, int); p++; } else { while (*p >= '0' && *p <= '9') { width = width * 10 + (*p - '0'); p++; } }
        if (*p == '.') { p++; prec = 0; if (*p == '*') { prec = va_arg(ap, int); p++; } else { while (*p >= '0' && *p <= '9') { prec = prec * 10 + (*p - '0'); p++; } } }
        int is_long = 0;
        if (*p == 'l') { is_long = 1; p++; if (*p == 'l') { is_long = 2; p++; } }
        else if (*p == 'h') { p++; if (*p == 'h') p++; }
        else if (*p == 'z') { is_long = 1; p++; }
        char conv = *p++;
        if (conv == 's') {
            const char *s = va_arg(ap, const char *); if (!s) s = "(null)";
            int len = (int)strlen(s); if (prec >= 0 && prec < len) len = prec;
            for (int i = len; i < width; i++) mw_buf_put(buf, n, &pos, ' ');
            for (int i = 0; i < len; i++) mw_buf_put(buf, n, &pos, s[i]);
        } else if (conv == 'c') {
            mw_buf_put(buf, n, &pos, (char)va_arg(ap, int));
        } else if (conv == 'd' || conv == 'i' || conv == 'u' || conv == 'x' || conv == 'X' || conv == 'o') {
            unsigned long long uv = 0; int neg = 0;
            if (conv == 'd' || conv == 'i') {
                long long sv = (is_long == 2) ? va_arg(ap, long long) : (is_long == 1 ? (long long)va_arg(ap, long) : (long long)va_arg(ap, int));
                if (sv < 0) { neg = 1; uv = (unsigned long long)(-(sv + 1)) + 1ULL; } else uv = (unsigned long long)sv;
            } else {
                uv = (is_long == 2) ? va_arg(ap, unsigned long long) : (is_long == 1 ? (unsigned long long)va_arg(ap, unsigned long) : (unsigned long long)va_arg(ap, unsigned int));
            }
            unsigned base = (conv == 'x' || conv == 'X') ? 16u : (conv == 'o' ? 8u : 10u);
            const char *digs = (conv == 'X') ? "0123456789ABCDEF" : "0123456789abcdef";
            char tmp[32]; int len = 0;
            if (uv == 0) tmp[len++] = '0'; else { while (uv > 0) { tmp[len++] = digs[uv % base]; uv /= base; } }
            int total = len + neg;
            if (neg && zero_pad) mw_buf_put(buf, n, &pos, '-');
            for (int i = total; i < width; i++) mw_buf_put(buf, n, &pos, zero_pad ? '0' : ' ');
            if (neg && !zero_pad) mw_buf_put(buf, n, &pos, '-');
            for (int i = len - 1; i >= 0; i--) mw_buf_put(buf, n, &pos, tmp[i]);
        } else if (conv == 'f' || conv == 'F' || conv == 'g' || conv == 'G' || conv == 'e' || conv == 'E') {
            double v = va_arg(ap, double);
            if (v < 0.0) { mw_buf_put(buf, n, &pos, '-'); v = -v; }
            int p_dig = (prec < 0) ? 6 : (prec > 9 ? 9 : prec);
            unsigned long long ip = (unsigned long long)v; double frac = v - (double)ip;
            char tmp[32]; int len = 0;
            if (ip == 0) tmp[len++] = '0'; else { while (ip > 0) { tmp[len++] = (char)('0' + (ip % 10)); ip /= 10; } }
            for (int i = len - 1; i >= 0; i--) mw_buf_put(buf, n, &pos, tmp[i]);
            if (p_dig > 0) {
                mw_buf_put(buf, n, &pos, '.');
                for (int i = 0; i < p_dig; i++) {
                    frac *= 10.0; int d = (int)frac; if (d > 9) d = 9;
                    mw_buf_put(buf, n, &pos, (char)('0' + d)); frac -= (double)d;
                }
            }
        }
    }
    if (n > 0) buf[pos < n ? pos : n - 1] = 0;
    return (int)pos;
}
int snprintf(char *buf, size_t n, const char *fmt, ...) { va_list ap; va_start(ap, fmt); int r = vsnprintf(buf, n, fmt, ap); va_end(ap); return r; }
int sprintf(char *buf, const char *fmt, ...) { va_list ap; va_start(ap, fmt); int r = vsnprintf(buf, 65536, fmt, ap); va_end(ap); return r; }
int sscanf(const char *str, const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); int matched = 0;
    const char *s = str, *f = fmt;
    while (*f) {
        if (isspace((unsigned char)*f)) { while (isspace((unsigned char)*s)) s++; f++; continue; }
        if (*f != '%') { if (*s != *f) break; s++; f++; continue; }
        f++; while (isspace((unsigned char)*s)) s++;
        if (*f == 'd' || *f == 'i') {
            char *end = NULL; long v = strtol(s, &end, 10); if (end == s) break;
            *va_arg(ap, int *) = (int)v; s = end; matched++; f++;
        } else if (*f == 'l' && (f[1] == 'f' || f[1] == 'g')) {
            char *end = NULL; double v = strtod(s, &end); if (end == s) break;
            *va_arg(ap, double *) = v; s = end; matched++; f += 2;
        } else if (*f == 'f' || *f == 'g') {
            char *end = NULL; double v = strtod(s, &end); if (end == s) break;
            *va_arg(ap, float *) = (float)v; s = end; matched++; f++;
        } else break;
    }
    va_end(ap); return matched;
}

/* ---- Exported Wasm 1.0 MVP entry point ---- */
#ifdef MW_MAIN_VOID
extern int bench_main(void);
#else
extern int bench_main(int argc, char **argv);
#endif

#ifndef MW_ARG1
#define MW_HAS_ARG1 0
#define MW_ARG1 ""
#else
#define MW_HAS_ARG1 1
#endif

#ifndef MW_ARG2
#define MW_HAS_ARG2 0
#define MW_ARG2 ""
#else
#define MW_HAS_ARG2 1
#endif

__attribute__((export_name("run")))
int32_t run(void) {
    mw_hash_state = 2166136261u;
    mw_hash_events = 0u;
    mw_heap_cur = 0;
#ifdef MW_MAIN_VOID
    int rc = bench_main();
#else
    static char arg0[] = "bench";
    static char arg1[] = MW_ARG1;
    static char arg2[] = MW_ARG2;
    char *argv[4] = { arg0, arg1, arg2, NULL };
    int argc = 1 + MW_HAS_ARG1 + MW_HAS_ARG2;
    int rc = bench_main(argc, argv);
#endif
    if (mw_hash_events == 0u) __builtin_trap();
    mw_hash_u32((uint32_t)rc);
    mw_hash_u32(mw_hash_events);
    return (int32_t)mw_hash_state;
}
"""

# ---------------------------------------------------------------------------
# Tiny deterministic in-memory drivers for permissive MiBench library kernels
# ---------------------------------------------------------------------------
MIBENCH_DRIVERS: dict[str, str] = {
    "mibench_sha": r"""
#include <stdint.h>
#include <stdio.h>
#include "sha.h"
#include <mw_runtime.h>
int main(void) {
    static BYTE buf[4096];
    for (int i = 0; i < 4096; i++) buf[i] = (BYTE)((i * 131 + 17) & 0xff);
    SHA_INFO info;
    for (int iter = 0; iter < 12; iter++) {
        buf[(iter * 173) & 4095] ^= (BYTE)(iter * 37 + 1);
        sha_init(&info);
        sha_update(&info, buf, 4096);
        sha_final(&info);
        for (int k = 0; k < 5; k++) mw_hash_u32(info.digest[k]);
    }
    return 0;
}
""",
    "mibench_rijndael": r"""
#include <stdint.h>
#include "aes.h"
#include <mw_runtime.h>
int main(void) {
    byte key[32];
    for (int i = 0; i < 32; i++) key[i] = (byte)(i * 19 + 3);
    aes enc_ctx, dec_ctx;
    set_key(key, 16, both, &enc_ctx);
    set_key(key, 16, both, &dec_ctx);
    byte pt[16], ct[16], rt[16];
    for (int i = 0; i < 16; i++) pt[i] = (byte)(i * 7 + 11);
    for (int iter = 0; iter < 1800; iter++) {
        encrypt(pt, ct, &enc_ctx);
        decrypt(ct, rt, &dec_ctx);
        for (int j = 0; j < 16; j++) pt[j] = ct[j] ^ rt[j] ^ (byte)(iter + j);
    }
    mw_hash_bytes(pt, 16);
    mw_hash_bytes(ct, 16);
    return 0;
}
""",
    "mibench_blowfish": r"""
#include <stdint.h>
#include "blowfish.h"
#include <mw_runtime.h>
int main(void) {
    unsigned char key[16];
    for (int i = 0; i < 16; i++) key[i] = (unsigned char)(i * 23 + 5);
    BF_KEY ks;
    BF_set_key(&ks, 16, key);
    unsigned char inbuf[256], encbuf[256], decbuf[256], iv[8];
    for (int i = 0; i < 256; i++) inbuf[i] = (unsigned char)((i * 53 + 7) & 0xff);
    for (int iter = 0; iter < 90; iter++) {
        for (int j = 0; j < 8; j++) iv[j] = (unsigned char)(iter + j * 13);
        BF_cbc_encrypt(inbuf, encbuf, 256, &ks, iv, BF_ENCRYPT);
        for (int j = 0; j < 8; j++) iv[j] = (unsigned char)(iter + j * 13);
        BF_cbc_encrypt(encbuf, decbuf, 256, &ks, iv, BF_DECRYPT);
        for (int i = 0; i < 256; i++) inbuf[i] ^= encbuf[i] ^ decbuf[i];
    }
    mw_hash_bytes(encbuf, 256);
    mw_hash_bytes(decbuf, 256);
    return 0;
}
""",
    "mibench_crc32": r"""
#include <stdint.h>
#include "crc.h"
#include <mw_runtime.h>
int main(void) {
    static char buf[8192];
    for (int i = 0; i < 8192; i++) buf[i] = (char)((i * 73 + 29) & 0xff);
    DWORD acc = 0;
    for (int iter = 0; iter < 30; iter++) {
        buf[(iter * 97) & 8191] ^= (char)(acc & 0xff);
        acc ^= crc32buf(buf, 8192);
    }
    mw_hash_u32((uint32_t)acc);
    return 0;
}
""",
    "mibench_adpcm": r"""
#include <stdint.h>
#include "adpcm.h"
#include <mw_runtime.h>
int main(void) {
    static short pcm[2048], dec[2048];
    static char enc[1024];
    for (int i = 0; i < 2048; i++) pcm[i] = (short)(((i * 317) & 0x3fff) - 8192);
    struct adpcm_state st_enc = {0, 0}, st_dec = {0, 0};
    for (int iter = 0; iter < 12; iter++) {
        adpcm_coder(pcm, enc, 2048, &st_enc);
        adpcm_decoder(enc, dec, 2048, &st_dec);
        for (int i = 0; i < 2048; i++) pcm[i] = (short)((pcm[i] + dec[i]) >> 1);
    }
    mw_hash_bytes(enc, 1024);
    mw_hash_bytes(dec, sizeof(dec));
    return 0;
}
""",
}


# ---------------------------------------------------------------------------
# Bundle 1: polybench-30 (all 30 PolyBench/C 4.2.1 numeric kernels)
# ---------------------------------------------------------------------------
def polybench_30_specs(src_root: Path) -> list[dict]:
    pb = src_root / "polybench"
    util = pb / "utilities"
    table = [
        ("correlation",    "datamining/correlation/correlation.c",             ["M=64", "N=80"]),
        ("covariance",     "datamining/covariance/covariance.c",               ["M=64", "N=80"]),
        ("gemm",           "linear-algebra/blas/gemm/gemm.c",                  ["NI=50", "NJ=60", "NK=65"]),
        ("gemver",         "linear-algebra/blas/gemver/gemver.c",              ["N=250"]),
        ("gesummv",        "linear-algebra/blas/gesummv/gesummv.c",            ["N=250"]),
        ("symm",           "linear-algebra/blas/symm/symm.c",                  ["M=50", "N=70"]),
        ("syr2k",          "linear-algebra/blas/syr2k/syr2k.c",                ["M=48", "N=64"]),
        ("syrk",           "linear-algebra/blas/syrk/syrk.c",                  ["M=52", "N=70"]),
        ("trmm",           "linear-algebra/blas/trmm/trmm.c",                  ["M=60", "N=80"]),
        ("2mm",            "linear-algebra/kernels/2mm/2mm.c",                 ["NI=36", "NJ=44", "NK=56", "NL=64"]),
        ("3mm",            "linear-algebra/kernels/3mm/3mm.c",                 ["NI=32", "NJ=40", "NK=48", "NL=56", "NM=64"]),
        ("atax",           "linear-algebra/kernels/atax/atax.c",               ["M=280", "N=300"]),
        ("bicg",           "linear-algebra/kernels/bicg/bicg.c",               ["M=280", "N=300"]),
        ("doitgen",        "linear-algebra/kernels/doitgen/doitgen.c",         ["NQ=16", "NR=18", "NP=22"]),
        ("mvt",            "linear-algebra/kernels/mvt/mvt.c",                 ["N=280"]),
        ("cholesky",       "linear-algebra/solvers/cholesky/cholesky.c",       ["N=64"]),
        ("durbin",         "linear-algebra/solvers/durbin/durbin.c",           ["N=400"]),
        ("gramschmidt",    "linear-algebra/solvers/gramschmidt/gramschmidt.c", ["M=48", "N=64"]),
        ("lu",             "linear-algebra/solvers/lu/lu.c",                   ["N=64"]),
        ("ludcmp",         "linear-algebra/solvers/ludcmp/ludcmp.c",           ["N=64"]),
        ("trisolv",        "linear-algebra/solvers/trisolv/trisolv.c",         ["N=400"]),
        ("deriche",        "medley/deriche/deriche.c",                         ["W=128", "H=96"]),
        ("floyd-warshall", "medley/floyd-warshall/floyd-warshall.c",           ["N=60"]),
        ("nussinov",       "medley/nussinov/nussinov.c",                       ["N=85"]),
        ("adi",            "stencils/adi/adi.c",                               ["TSTEPS=16", "N=44"]),
        ("fdtd-2d",        "stencils/fdtd-2d/fdtd-2d.c",                       ["TMAX=20", "NX=44", "NY=56"]),
        ("heat-3d",        "stencils/heat-3d/heat-3d.c",                       ["TSTEPS=16", "N=14"]),
        ("jacobi-1d",      "stencils/jacobi-1d/jacobi-1d.c",                   ["TSTEPS=160", "N=500"]),
        ("jacobi-2d",      "stencils/jacobi-2d/jacobi-2d.c",                   ["TSTEPS=18", "N=64"]),
        ("seidel-2d",      "stencils/seidel-2d/seidel-2d.c",                   ["TSTEPS=16", "N=68"]),
    ]
    assert len(table) == 30
    return [
        {
            "name": f"pb_{name}",
            "sources": [pb / rel],
            "includes": [util, (pb / rel).parent],
            "defines": ["POLYBENCH_DUMP_ARRAYS", *defs],
            "subs": [],
        }
        for name, rel, defs in table
    ]


# ---------------------------------------------------------------------------
# Bundle 2: algorithms-45 (45 real C algorithm kernels from llvm-test-suite)
# ---------------------------------------------------------------------------
def algorithms_45_specs(src_root: Path) -> list[dict]:
    ss = src_root / "llvm-test-suite" / "SingleSource" / "Benchmarks"
    table = [
        # Stanford (11)
        ("stanford_bubblesort", "Stanford/Bubblesort.c", ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*100;\s*i\+\+\)", "for (i = 0; i < 2; i++)")]),
        ("stanford_floatmm",    "Stanford/FloatMM.c",    ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*5000;\s*i\+\+\)", "for (i = 0; i < 4; i++)")]),
        ("stanford_intmm",      "Stanford/IntMM.c",      ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*10;\s*i\+\+\)", "for (i = 0; i < 4; i++)")]),
        ("stanford_oscar",      "Stanford/Oscar.c",      ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*10;\s*i\+\+\)", "for (i = 0; i < 2; i++)")]),
        ("stanford_perm",       "Stanford/Perm.c",       ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*100;\s*i\+\+\)", "for (i = 0; i < 2; i++)")]),
        ("stanford_puzzle",     "Stanford/Puzzle.c",     ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*100;\s*i\+\+\)", "for (i = 0; i < 1; i++)")]),
        ("stanford_queens",     "Stanford/Queens.c",     ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*100;\s*i\+\+\)", "for (i = 0; i < 2; i++)")]),
        ("stanford_quicksort",  "Stanford/Quicksort.c",  ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*100;\s*i\+\+\)", "for (i = 0; i < 2; i++)")]),
        ("stanford_realmm",     "Stanford/RealMM.c",     ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*10;\s*i\+\+\)", "for (i = 0; i < 3; i++)")]),
        ("stanford_towers",     "Stanford/Towers.c",     ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*100;\s*i\+\+\)", "for (i = 0; i < 2; i++)")]),
        ("stanford_treesort",   "Stanford/Treesort.c",   ["MW_MAIN_VOID"], [(r"for\s*\(\s*i\s*=\s*0;\s*i\s*<\s*100;\s*i\+\+\)", "for (i = 0; i < 2; i++)")]),
        # BenchmarkGame (8)
        ("bg_fasta",            "BenchmarkGame/Large/fasta.c", [], [(r"size_t n = 5000000;", "size_t n = 8000;")]),
        ("bg_fannkuch",         "BenchmarkGame/fannkuch.c",    [], [(r"int\s+n\s*=\s*11;", "int n = 7;")]),
        ("bg_nbody",            "BenchmarkGame/n-body.c",      [], [(r"int n = 5000000;", "int n = 3500;")]),
        ("bg_nsieve_bits",      "BenchmarkGame/nsieve-bits.c", [], [(r"sz = 10000 << 12;", "sz = 10000 << 2;")]),
        ("bg_partialsums",      "BenchmarkGame/partialsums.c", [], [(r"n = 2500000;", "n = 8000;")]),
        ("bg_puzzle",           "BenchmarkGame/puzzle.c",      ["MW_MAIN_VOID"], [(r"#define ARRAY_SIZE 500000", "#define ARRAY_SIZE 16000"), (r"#define NLOOPS2 200", "#define NLOOPS2 15")]),
        ("bg_recursive",        "BenchmarkGame/recursive.c",   [], [(r"int n = 10;", "int n = 3;"), (r"28\.0\s*\+\s*n", "22.0+n")]),
        ("bg_spectral_norm",    "BenchmarkGame/spectral-norm.c", ['MW_ARG1="55"'], []),
        # Shootout (11 — excluding nestedloop which clang -O2 closed-forms to n^6)
        ("sh_ackermann",        "Shootout/ackermann.c",   ['MW_ARG1="7"'], []),
        ("sh_ary3",             "Shootout/ary3.c",        ['MW_ARG1="300"'], []),
        ("sh_fib2",             "Shootout/fib2.c",        ['MW_ARG1="25"'], []),
        ("sh_hash",             "Shootout/hash.c",        ['MW_ARG1="2500"'], []),
        ("sh_heapsort",         "Shootout/heapsort.c",    ['MW_ARG1="5000"'], []),
        ("sh_lists",            "Shootout/lists.c",       ['MW_ARG1="200"'], []),
        ("sh_matrix",           "Shootout/matrix.c",      ['MW_ARG1="250"'], []),
        ("sh_methcall",         "Shootout/methcall.c",    ['MW_ARG1="80000"'], []),
        ("sh_objinst",          "Shootout/objinst.c",     ['MW_ARG1="30000"'], []),
        ("sh_random",           "Shootout/random.c",      ['MW_ARG1="500000"'], []),
        ("sh_sieve",            "Shootout/sieve.c",       ['MW_ARG1="12"'], []),
        # McGill (2)
        ("mcgill_misr",         "McGill/misr.c",          ["SMALL_PROBLEM_SIZE"], [(r"num_times = 30000;", "num_times = 500;")]),
        ("mcgill_queens",       "McGill/queens.c",        ['MW_ARG1="9"'], []),
        # Dhrystone (2)
        ("dhrystone_dry",       "Dhrystone/dry.c",        ["SMALL_PROBLEM_SIZE", "MW_MAIN_VOID"], [
            (r"#define LOOPS\s+2000000", "#include <stdio.h>\n#define LOOPS 5000"),
            (r"\n\}\n\nProc1", '\n\tprintf("%d %d %d %d %s %s", IntLoc1, IntLoc2, IntLoc3, EnumLoc, String1Loc, String2Loc);\n}\n\nProc1'),
        ]),
        ("dhrystone_fldry",     "Dhrystone/fldry.c",      ["SMALL_PROBLEM_SIZE"], [(r"#define LOOPS\s+2000000", "#define LOOPS 5000")]),
        # CoyoteBench (2)
        ("coyote_almabench",    "CoyoteBench/almabench.c",["SMALL_PROBLEM_SIZE"], [(r"static const int TEST_LENGTH = 3652;", "static const int TEST_LENGTH = 55;")]),
        ("coyote_lpbench",      "CoyoteBench/lpbench.c",  ["SMALL_PROBLEM_SIZE"], [
            (r"static const int N\s*=\s*400;", "static const int N = 75;"),
            (r"static const int NM1\s*=\s*399;", "static const int NM1 = 74;"),
            (r"static const int NP1\s*=\s*401;", "static const int NP1 = 76;"),
            (r"free\(b\);", "for (i = 0; i < N; ++i) printf(\"%.12g \", b[i]); free(b);"),
        ]),
        # Linpack (1)
        ("linpack_pc",          "Linpack/linpack-pc.c",   ["SMALL_PROBLEM_SIZE", "MW_MAIN_VOID"], [
            (r"n = 100;", "n = 36;"),
            (r"#define NTIMES 100", "#define NTIMES 1"),
            (r"ntimes = 100;", "ntimes = 1;"),
        ]),
        # Misc (8 diverse scientific/numerical algorithms)
        ("misc_dt",             "Misc/dt.c",              [], [(r"ITERATIONS\s*=\s*131072", "ITERATIONS = 130")]),
        ("misc_fbench",         "Misc/fbench.c",          [], [(r"niter = 1000000;", "niter = 180;")]),
        ("misc_ffbench",        "Misc/ffbench.c",         ["MW_MAIN_VOID"], [(r"#define Asize\s+256", "#define Asize 64"), (r"#define Passes\s+63", "#define Passes 2")]),
        ("misc_mandel",         "Misc/mandel.c",          ["SMALL_PROBLEM_SIZE", "MW_MAIN_VOID"], [(r"#define IMAGE_SIZE 500", "#define IMAGE_SIZE 180")]),
        ("misc_oourafft",       "Misc/oourafft.c",        ["SMALL_PROBLEM_SIZE", "MW_MAIN_VOID"], [(r"#define TRIES 5000", "#define TRIES 14")]),
        ("misc_perlin",         "Misc/perlin.c",          ["SMALL_PROBLEM_SIZE", "MW_MAIN_VOID"], [(r"x \+= 1\.235", "x += 600.0")]),
        ("misc_pi",             "Misc/pi.c",              ["SMALL_PROBLEM_SIZE"], [(r"itot = 4000000;", "itot = 55000;")]),
        ("misc_whetstone",      "Misc/whetstone.c",       ["SMALL_PROBLEM_SIZE", 'MW_ARG1="25"'], []),
    ]
    assert len(table) == 45
    return [
        {
            "name": name,
            "sources": [ss / rel],
            "includes": [(ss / rel).parent],
            "defines": defs,
            "subs": subs,
        }
        for name, rel, defs, subs in table
    ]


# ---------------------------------------------------------------------------
# Bundle 3: systems-25 (25 real C systems/crypto/compression/parsing/VM kernels)
# ---------------------------------------------------------------------------
def systems_25_specs(src_root: Path, drv_dir: Path) -> list[dict]:
    sg = src_root / "sightglass" / "benchmarks"
    ss = src_root / "llvm-test-suite" / "SingleSource" / "Benchmarks"
    mb = src_root / "llvm-test-suite" / "MultiSource" / "Benchmarks" / "MiBench"

    specs: list[dict] = []
    # 12 Sightglass shootout kernels
    sg_shootout = [
        ("sg_keccak",    "keccak.c",    ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=400"], []),
        ("sg_gimli",     "gimli.c",     ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=900"], []),
        ("sg_ed25519",   "ed25519.c",   ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=1"], []),
        ("sg_xchacha20", "xchacha20.c", ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=100"], []),
        ("sg_xblabla20", "xblabla20.c", ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=120"], []),
        ("sg_base64",    "base64.c",    ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=12"], []),
        ("sg_minicsv",   "minicsv.c",   ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=380"], []),
        ("sg_ctype",     "ctype.c",     ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=1"], []),
        ("sg_switch",    "switch.c",    ["MW_MAIN_VOID", "SG_LENGTH_OVERRIDE=4000", "SG_ITERATIONS_OVERRIDE=30"], []),
        ("sg_seqhash",   "seqhash.c",   ["MW_MAIN_VOID"], [(r"#define LEVEL_LAST 5", "#define LEVEL_LAST 3")]),
        ("sg_ratelimit", "ratelimit.c", ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=5000"], []),
        ("sg_memmove",   "memmove.c",   ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=1"], [(r"#define STR_SIZE 10000", "#define STR_SIZE 900")]),
    ]
    for name, fn, defs, subs in sg_shootout:
        p = sg / "shootout" / "src" / fn
        specs.append({"name": name, "sources": [p], "includes": [p.parent], "defines": defs, "subs": subs})

    # Sightglass Richards OS scheduler (1)
    specs.append({
        "name": "sg_richards",
        "sources": [sg / "richards" / "richards.c"],
        "includes": [sg / "richards"],
        "defines": ["MW_MAIN_VOID", "SG_ITERATIONS_OVERRIDE=5500"],
        "subs": [(r"bench_end\(\);", "bench_end(); BLACK_BOX(qpktcount); BLACK_BOX(holdcount);")],
    })

    # 6 LLVM SingleSource systems kernels
    specs.extend([
        {
            "name": "llvm_salsa20",
            "sources": [ss / "Misc/salsa20.c"],
            "includes": [ss / "Misc"],
            "defines": ["SMALL_PROBLEM_SIZE", "MW_MAIN_VOID"],
            "subs": [(r"uint32_t count = 5379194;", "uint32_t count = 18000;")],
        },
        {
            "name": "llvm_huffbench",
            "sources": [ss / "CoyoteBench/huffbench.c"],
            "includes": [ss / "CoyoteBench"],
            "defines": ["SMALL_PROBLEM_SIZE"],
            "subs": [
                (r"static const int NUM_LOOPS\s*=\s*2;", "static const int NUM_LOOPS = 1;"),
                (r"static const int TEST_SIZE\s*=\s*5000000;", "static const int TEST_SIZE = 7000;"),
                (r"free\(test_data\);", "fwrite(test_data, 1, TEST_SIZE, stdout); free(test_data);"),
            ],
        },
        {
            "name": "llvm_reedsolomon",
            "sources": [ss / "Misc/ReedSolomon.c"],
            "includes": [ss / "Misc"],
            "defines": ["SMALL_PROBLEM_SIZE", "MW_MAIN_VOID"],
            "subs": [
                (r"#define LENGTH 15000", "#define LENGTH 15"),
                (r"rsdec_204\(rs_in, rs_out\);", "rsdec_204(rs_in, rs_out); fwrite(rs_in, 1, 204, stdout); fwrite(rs_out, 1, 204, stdout);"),
            ],
        },
        {
            "name": "llvm_evalloop",
            "sources": [ss / "Misc/evalloop.c"],
            "includes": [ss / "Misc"],
            "defines": ["MW_MAIN_VOID"],
            "subs": [(r"for\s*\(\s*int i = 0;\s*i < 100000;\s*\+\+i\)", "for (int i = 0; i < 100; ++i)")],
        },
        {
            "name": "llvm_lowercase",
            "sources": [ss / "Misc/lowercase.c"],
            "includes": [ss / "Misc"],
            "defines": ["SMALL_PROBLEM_SIZE"],
            "subs": [(r"for\s*\(\s*i = 0;\s*i < 100000;\s*i\+\+\)", "for (i = 0; i < 600; i++)")],
        },
        {
            "name": "llvm_revertbits",
            "sources": [ss / "Misc/revertBits.c"],
            "includes": [ss / "Misc"],
            "defines": ["MW_MAIN_VOID"],
            "subs": [(r"0x1000000", "0x6000")],
        },
    ])

    # 6 Permissive MiBench kernels
    drv_dir.mkdir(parents=True, exist_ok=True)
    for drv_name, drv_code in MIBENCH_DRIVERS.items():
        drv_path = drv_dir / f"{drv_name}_drv.c"
        drv_path.write_text(drv_code.lstrip("\n"))
        if drv_name == "mibench_sha":
            d = mb / "security-sha"
            srcs = [drv_path, d / "sha.c"]
        elif drv_name == "mibench_rijndael":
            d = mb / "security-rijndael"
            srcs = [drv_path, d / "aes.c"]
        elif drv_name == "mibench_blowfish":
            d = mb / "security-blowfish"
            srcs = [drv_path, d / "bf_skey.c", d / "bf_enc.c", d / "bf_cbc.c"]
        elif drv_name == "mibench_crc32":
            d = mb / "telecomm-CRC32"
            srcs = [drv_path, d / "crc_32.c"]
        elif drv_name == "mibench_adpcm":
            d = mb / "telecomm-adpcm"
            srcs = [drv_path, d / "adpcm.c"]
        else:
            raise AssertionError(drv_name)
        specs.append({"name": drv_name, "sources": srcs, "includes": [d], "defines": ["MW_MAIN_VOID"], "subs": []})

    bc = mb / "automotive-bitcount"
    specs.append({
        "name": "mibench_bitcount",
        "sources": [bc / "bitcnts.c", bc / "bitcnt_1.c", bc / "bitcnt_2.c", bc / "bitcnt_3.c",
                    bc / "bitcnt_4.c", bc / "bitstrng.c", bc / "bstr_i.c"],
        "includes": [bc],
        "defines": ['MW_ARG1="8000"'],
        "subs": [],
    })
    assert len(specs) == 25
    return specs


# ---------------------------------------------------------------------------
# Upstream fetch / cache helpers
# ---------------------------------------------------------------------------
def ensure_sources(src_root: Path) -> None:
    src_root.mkdir(parents=True, exist_ok=True)
    for subdir, repo, commit in [
        ("polybench", POLYBENCH_REPO, POLYBENCH_COMMIT),
        ("sightglass", SIGHTGLASS_REPO, SIGHTGLASS_COMMIT),
    ]:
        dest = src_root / subdir
        if not dest.exists():
            url = f"https://codeload.github.com/{repo}/tar.gz/{commit}"
            print(f"Fetching {url} ...", file=sys.stderr, flush=True)
            tgz = src_root / f"{subdir}.tar.gz"
            urllib.request.urlretrieve(url, tgz)
            dest.mkdir(parents=True, exist_ok=True)
            with tarfile.open(tgz) as tf:
                members = []
                for m in tf.getmembers():
                    parts = Path(m.name).parts
                    if len(parts) <= 1:
                        continue
                    m.name = str(Path(*parts[1:]))
                    members.append(m)
                tf.extractall(dest, members=members)

    llvm_dir = src_root / "llvm-test-suite"
    if not llvm_dir.exists():
        print(f"Cloning {LLVM_TEST_SUITE_REPO} @ {LLVM_TEST_SUITE_COMMIT} ...", file=sys.stderr, flush=True)
        subprocess.run(
            ["git", "clone", "--filter=blob:none", "--no-checkout", "--sparse",
             LLVM_TEST_SUITE_REPO, str(llvm_dir)],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(llvm_dir), "sparse-checkout", "set",
             "SingleSource/Benchmarks", "MultiSource/Benchmarks/MiBench", "LICENSE.TXT"],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(llvm_dir), "checkout", LLVM_TEST_SUITE_COMMIT],
            check=True,
        )


def write_shim(shim_dir: Path) -> tuple[Path, Path]:
    inc = shim_dir / "inc"
    for rel, text in SHIM_HEADERS.items():
        p = inc / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text.lstrip("\n"))
    shim_c = shim_dir / "mw_shim.c"
    shim_c.write_text(SHIM_C.lstrip("\n"))
    return inc, shim_c


def compile_one(spec: dict, inc_dir: Path, shim_c: Path, out_dir: Path,
                clang: str, wasi_sdk_bin: str) -> tuple[str, Path]:
    name = spec["name"]
    srcs = list(spec["sources"])
    if spec["subs"]:
        txt = srcs[0].read_text(errors="ignore")
        for pat, rep in spec["subs"]:
            new_txt, n = re.subn(pat, rep, txt)
            if n == 0:
                raise RuntimeError(f"{name}: tuning pattern did not match: {pat}")
            txt = new_txt
        patched = out_dir / f"{name}.patched.c"
        patched.write_text(txt)
        srcs[0] = patched

    out_wasm = out_dir / f"{name}.wasm"
    env = os.environ.copy()
    if wasi_sdk_bin:
        env["PATH"] = f"{wasi_sdk_bin}:{env['PATH']}"
    cmd = [
        clang,
        *CLANG_MVP_FLAGS,
        f"-I{inc_dir}",
        *(f"-I{d}" for d in spec["includes"]),
        "-Dmain=bench_main",
        *(f"-D{d}" for d in spec["defines"]),
        *(str(s) for s in srcs),
        str(shim_c),
        *LINK_MVP_FLAGS,
        "-o", str(out_wasm),
    ]
    res = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"compile {name} failed:\n{res.stderr}")

    val = subprocess.run(["wasm-validate", *MVP_VALIDATE_FLAGS, str(out_wasm)],
                         capture_output=True, text=True)
    if val.returncode != 0:
        raise RuntimeError(f"wasm-validate {name} failed:\n{val.stderr}")
    return name, out_wasm


def run_node_oracle(wasm_paths: list[Path]) -> list[int]:
    js = r"""
const fs = require("fs");
const out = [];
for (const p of process.argv.slice(1)) {
  const bytes = fs.readFileSync(p);
  const mod = new WebAssembly.Module(bytes);
  const imps = WebAssembly.Module.imports(mod);
  if (imps.length !== 0) {
    throw new Error(p + " has non-empty imports: " + JSON.stringify(imps));
  }
  const inst = new WebAssembly.Instance(mod, {});
  const res = inst.exports.run() >>> 0;
  if (res === 0 || res === 2166136261) {
    throw new Error(p + " produced trivial checksum: " + res);
  }
  out.push(res);
}
process.stdout.write(JSON.stringify(out));
"""
    raw = subprocess.check_output(["node", "-e", js, *(str(p) for p in wasm_paths)], text=True)
    return json.loads(raw)


def encode_mw_bundle(wasm_blobs: list[bytes], expected_u32s: list[int]) -> tuple[bytes, bytes]:
    script = bytearray(b"MW1\0")
    answer = bytearray()
    for idx, (wasm, val) in enumerate(zip(wasm_blobs, expected_u32s)):
        if idx > 0:
            script.append(0)  # Tag 0: reset_store(s) + serial = 0
        script.append(1)  # Tag 1: instantiate module 0
        script += struct.pack("<I", len(wasm))
        script += wasm
        answer += struct.pack("<BBQ", 0, 0, 0)
        script.append(3)  # Tag 3: invoke module 0 "run"()
        script += struct.pack("<II", 0, 3) + b"run" + struct.pack("<I", 0)
        answer += struct.pack("<BBQ", 0, 127, val)
    return bytes(script), bytes(answer)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_bundle(bundle_name: str, specs: list[dict], inc_dir: Path, shim_c: Path,
                 work_dir: Path, out_root: Path, clang: str, wasi_sdk_bin: str,
                 cpp_runner: Path | None) -> dict:
    bdir = work_dir / bundle_name
    bdir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as ex:
        compiled = list(ex.map(
            lambda sp: compile_one(sp, inc_dir, shim_c, bdir, clang, wasi_sdk_bin),
            specs,
        ))

    wasm_paths = [p for _, p in compiled]
    expected_u32s = run_node_oracle(wasm_paths)
    wasm_blobs = [p.read_bytes() for p in wasm_paths]

    if cpp_runner and cpp_runner.exists():
        print(f"=== {bundle_name} ({len(compiled)} modules) ===")
        for (name, p), wb, val in zip(compiled, wasm_blobs, expected_u32s):
            s_mw, s_exp = encode_mw_bundle([wb], [val])
            mp, op = bdir / f"{name}.mw", bdir / f"{name}.out"
            mp.write_bytes(s_mw)
            r = subprocess.run([str(cpp_runner), "run", str(mp), str(op)], capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(f"cpp_runner failed on {bundle_name}/{name}: {r.stderr}")
            if op.read_bytes() != s_exp:
                raise RuntimeError(f"cpp_runner mismatch on {bundle_name}/{name}")
            ms = float(r.stdout.strip().split()[0])
            print(f"  {name:22s}  {len(wb):6d} B  hash=0x{val:08x}  cpp={ms:6.2f} ms")

    mw_bytes, exp_bytes = encode_mw_bundle(wasm_blobs, expected_u32s)
    assert len(exp_bytes) == len(specs) * 20
    if len(set(expected_u32s)) != len(expected_u32s):
        raise RuntimeError(f"{bundle_name}: duplicate checksums detected!")

    mw_z = zlib.compress(mw_bytes, 9)
    exp_z = zlib.compress(exp_bytes, 9)
    (out_root / f"{bundle_name}.mw.z").write_bytes(mw_z)
    (out_root / f"{bundle_name}.expected.z").write_bytes(exp_z)

    return {
        "bundle": bundle_name,
        "modules": len(specs),
        "mw_bytes": len(mw_bytes),
        "mw_z_bytes": len(mw_z),
        "mw_sha256": sha256_hex(mw_bytes),
        "expected_bytes": len(exp_bytes),
        "expected_z_bytes": len(exp_z),
        "expected_sha256": sha256_hex(exp_bytes),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src-cache", type=Path, default=Path(DEFAULT_SRC_CACHE))
    ap.add_argument("--clang", default=DEFAULT_CLANG)
    ap.add_argument("--wasi-sdk-bin", default=DEFAULT_WASI_SDK_BIN)
    ap.add_argument("--out-dir", type=Path, default=HERE)
    ap.add_argument("--cpp-runner", type=Path, default=None,
                    help="Optional compiled C++ mini-wasm runner for per-module timing & bit-match")
    ap.add_argument("--only", nargs="*", choices=["polybench-30", "algorithms-45", "systems-25"])
    args = ap.parse_args()

    ensure_sources(args.src_cache)
    selected = args.only or ["polybench-30", "algorithms-45", "systems-25"]

    with tempfile.TemporaryDirectory(prefix="mini-wasm-corpus-") as tmp:
        work = Path(tmp)
        inc_dir, shim_c = write_shim(work / "shim")
        bundles = {
            "polybench-30": lambda: polybench_30_specs(args.src_cache),
            "algorithms-45": lambda: algorithms_45_specs(args.src_cache),
            "systems-25": lambda: systems_25_specs(args.src_cache, work / "mibench_drivers"),
        }
        summary = []
        for bname in selected:
            info = build_bundle(
                bname, bundles[bname](), inc_dir, shim_c, work,
                args.out_dir, args.clang, args.wasi_sdk_bin, args.cpp_runner,
            )
            summary.append(info)
        print("\n=== SUMMARY ===")
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
