#include <io.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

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
    int64_t n = 0;
    while (s[n]) n++;
    return n;
}

void console_print_float(double f) {
    printf("%f\n", f);
}

void* io_fopen(const char* path, const char* mode) { return fopen(path, mode); }
int io_fclose(void* f) { return fclose(f); }
unsigned long long io_fread(void* buf, unsigned long long sz, unsigned long long n, void* f) { return fread(buf, sz, n, f); }
unsigned long long io_fwrite(void* buf, unsigned long long sz, unsigned long long n, void* f) { return fwrite(buf, sz, n, f); }
int io_fseek(void* f, long long off, int whence) { return fseek(f, off, whence); }
long long io_ftell(void* f) { return ftell(f); }
int io_fflush(void* f) { return fflush(f); }
int io_feof(void* f) { return feof(f); }
int io_ferror(void* f) { return ferror(f); }
int io_remove(const char* path) { return remove(path); }
int io_rename(const char* old_path, const char* new_path) { return rename(old_path, new_path); }
unsigned long long io_strlen(const char* s) { return strlen(s); }
