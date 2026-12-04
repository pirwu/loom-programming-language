#include <io.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

/* =========================================================================
 * Console & System I/O
 * ========================================================================= */

int64_t loom_print_int_rt(int64_t value, int64_t fd)
{
    char buf[32];
    int i = 0;

    uint64_t u;
    int neg = 0;
    if (value < 0) {
        neg = 1;
        u = (uint64_t)(-(value + 1)) + 1u;
    } else {
        u = (uint64_t)value;
    }

    char tmp[24];
    int j = 0;
    if (u == 0) {
        tmp[j++] = '0';
    } else {
        while (u > 0) {
            tmp[j++] = (char)('0' + (u % 10));
            u /= 10;
        }
    }

    if (neg) {
        buf[i++] = '-';
    }
    while (j > 0) {
        buf[i++] = tmp[--j];
    }
    buf[i++] = '\n';

    return (int64_t)_write((int)fd, buf, (unsigned)i);
}

int64_t main_loom_print_int_rt(int64_t value, int64_t fd) {
    return loom_print_int_rt(value, fd);
}

int64_t _loom_sys_write(int64_t fd, const void *buf, int64_t count) {
    return (int64_t)_write((int)fd, buf, (unsigned)count);
}

int64_t loom_strlen(const char *s) {
    if (!s) return 0;
    return (int64_t)strlen(s);
}

void console_print_float(double f) {
    printf("%f\n", f);
}

void print_float(double f) {
    printf("%f", f);
}

/* =========================================================================
 * File I/O wrappers (compat with io.loom)
 * ========================================================================= */

void* io_fopen(const char* path, const char* mode) { return fopen(path, mode); }
int io_fclose(void* f) { return fclose((FILE*)f); }
unsigned long long io_fread(void* buf, unsigned long long sz, unsigned long long n, void* f) { return fread(buf, (size_t)sz, (size_t)n, (FILE*)f); }
unsigned long long io_fwrite(void* buf, unsigned long long sz, unsigned long long n, void* f) { return fwrite(buf, (size_t)sz, (size_t)n, (FILE*)f); }
int io_fseek(void* f, long long off, int whence) { return fseek((FILE*)f, (long)off, whence); }
long long io_ftell(void* f) { return ftell((FILE*)f); }
int io_fflush(void* f) { return fflush((FILE*)f); }
int io_feof(void* f) { return feof((FILE*)f); }
int io_ferror(void* f) { return ferror((FILE*)f); }
int io_remove(const char* path) { return remove(path); }
int io_rename(const char* old_path, const char* new_path) { return rename(old_path, new_path); }
unsigned long long io_strlen(const char* s) { return strlen(s); }

/* =========================================================================
 * Fast Memory (for mem.loom & string.loom)
 * ========================================================================= */

void* _loom_memcpy(void* dst, const void* src, int64_t n) {
    if (n <= 0 || !dst || !src) return dst;
    return memcpy(dst, src, (size_t)n);
}

void* _loom_memmove(void* dst, const void* src, int64_t n) {
    if (n <= 0 || !dst || !src) return dst;
    return memmove(dst, src, (size_t)n);
}

void* _loom_memset(void* dst, int32_t val, int64_t n) {
    if (n <= 0 || !dst) return dst;
    return memset(dst, val, (size_t)n);
}

int64_t _loom_memcmp(const void* a, const void* b, int64_t n) {
    if (n <= 0 || a == b) return 0;
    int r = memcmp(a, b, (size_t)n);
    return (r < 0) ? -1 : (r > 0 ? 1 : 0);
}

const void* _loom_memchr(const void* ptr, int32_t val, int64_t n) {
    if (n <= 0 || !ptr) return NULL;
    return memchr(ptr, val, (size_t)n);
}

/* =========================================================================
 * Math (for math.loom)
 * ========================================================================= */

double _loom_sin(double x) { return sin(x); }
double _loom_cos(double x) { return cos(x); }
double _loom_tan(double x) { return tan(x); }
double _loom_asin(double x) { return asin(x); }
double _loom_acos(double x) { return acos(x); }
double _loom_atan(double x) { return atan(x); }
double _loom_atan2(double y, double x) { return atan2(y, x); }

double _loom_sqrt(double x) { return sqrt(x); }
double _loom_cbrt(double x) { return cbrt(x); }
double _loom_pow(double base, double exp) { return pow(base, exp); }
double _loom_exp(double x) { return exp(x); }
double _loom_log(double x) { return log(x); }
double _loom_log2(double x) { return log2(x); }
double _loom_log10(double x) { return log10(x); }

double _loom_floor(double x) { return floor(x); }
double _loom_ceil(double x) { return ceil(x); }
double _loom_round(double x) { return round(x); }
double _loom_trunc(double x) { return trunc(x); }
double _loom_fmod(double x, double y) { return fmod(x, y); }
double _loom_fabs(double x) { return fabs(x); }
double _loom_hypot(double x, double y) { return hypot(x, y); }
