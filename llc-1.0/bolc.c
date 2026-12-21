#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BOLC_VERSION "BasisX Open Loom-Lasm Compiler 1.0.0"
#define LOOM_VERSION "BasisX Open Loom Compiler v2.26.12"
#define LASM_VERSION "BasisX Open Lasm Compiler v1.3"

#define MAX_INPUTS 64
#define MAX_LIBS   32
#define CMD_BUF_SZ 16384

static void get_exe_dir(char *out_dir, size_t max_len) {
    DWORD len = GetModuleFileNameA(NULL, out_dir, (DWORD)max_len);
    if (len == 0 || len >= max_len) {
        strcpy(out_dir, ".\\");
        return;
    }
    for (int i = (int)len - 1; i >= 0; i--) {
        if (out_dir[i] == '\\' || out_dir[i] == '/') {
            out_dir[i + 1] = '\0';
            return;
        }
    }
    strcpy(out_dir, ".\\");
}

static const char *get_ext(const char *path) {
    const char *dot = strrchr(path, '.');
    const char *sep1 = strrchr(path, '\\');
    const char *sep2 = strrchr(path, '/');
    const char *sep = sep1 > sep2 ? sep1 : sep2;
    if (!dot || (sep && dot < sep)) return "";
    return dot;
}

static void strip_ext(const char *path, char *out, size_t max_len) {
    strncpy(out, path, max_len - 1);
    out[max_len - 1] = '\0';
    char *dot = strrchr(out, '.');
    char *sep1 = strrchr(out, '\\');
    char *sep2 = strrchr(out, '/');
    char *sep = sep1 > sep2 ? sep1 : sep2;
    if (dot && (!sep || dot > sep)) {
        *dot = '\0';
    }
}

static int run_cmd(const char *cmd, int verbose) {
    if (verbose) {
        printf("$ %s\n", cmd);
    }
    fflush(stdout);
    char wrapped[CMD_BUF_SZ + 8];
    snprintf(wrapped, sizeof(wrapped), "\"%s\"", cmd);
    return system(wrapped);
}

static void collect_std_objs(const char *exe_dir, char *buf, size_t buf_sz) {
    char pattern[MAX_PATH];
    snprintf(pattern, sizeof(pattern), "%sstd\\*.obj", exe_dir);

    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE) return;

    do {
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
            char item[MAX_PATH + 16];
            snprintf(item, sizeof(item), "\"%sstd\\%s\" ", exe_dir, fd.cFileName);
            if (strlen(buf) + strlen(item) + 1 < buf_sz) {
                strcat(buf, item);
            }
        }
    } while (FindNextFileA(h, &fd));

    FindClose(h);
}

static void print_help(void) {
    printf("bolc - Loom / LASM Compiler Toolchain Driver (%s)\n\n", BOLC_VERSION);
    printf("Usage:\n");
    printf("  bolc <file.loom|file.lasm|file.obj> [options]\n\n");
    printf("Options:\n");
    printf("  -c               Compile/assemble only, produce .obj without linking\n");
    printf("  --emit-lasm      Emit .lasm assembly file only (for .loom inputs)\n");
    printf("  -o <file>        Specify output file path\n");
    printf("  -l<lib>          Link additional system library (e.g. -luser32 -lgdi32)\n");
    printf("  --verbose        Print executed toolchain commands\n");
    printf("  --v-loom         Print Loom compiler version (%s)\n", LOOM_VERSION);
    printf("  --v-lasm         Print LASM assembler version (%s)\n", LASM_VERSION);
    printf("  --version, -v    Print all component versions\n");
    printf("  --help, -h       Show this help message\n\n");
    printf("Examples:\n");
    printf("  bolc life.loom -o life.exe\n");
    printf("  bolc main.lasm -c\n");
    printf("  bolc life_gui.loom -luser32 -lgdi32 -o life_gui.exe\n");
}

int main(int argc, char **argv) {
    if (argc < 2) {
        print_help();
        return 1;
    }

    const char *inputs[MAX_INPUTS];
    int input_count = 0;

    const char *libs[MAX_LIBS];
    int lib_count = 0;

    const char *out_path = NULL;
    int only_obj = 0;
    int emit_lasm = 0;
    int verbose = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
            print_help();
            return 0;
        }
        if (strcmp(argv[i], "--v-loom") == 0) {
            printf("%s\n", LOOM_VERSION);
            return 0;
        }
        if (strcmp(argv[i], "--v-lasm") == 0) {
            printf("%s\n", LASM_VERSION);
            return 0;
        }
        if (strcmp(argv[i], "--version") == 0 || strcmp(argv[i], "-v") == 0) {
            printf("bolc %s (loom %s, lasm %s)\n", BOLC_VERSION, LOOM_VERSION, LASM_VERSION);
            return 0;
        }
        if (strcmp(argv[i], "--verbose") == 0) {
            verbose = 1;
            continue;
        }
        if (strcmp(argv[i], "-c") == 0) {
            only_obj = 1;
            continue;
        }
        if (strcmp(argv[i], "--emit-lasm") == 0) {
            emit_lasm = 1;
            continue;
        }
        if (strcmp(argv[i], "-o") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "bolc: error: missing filename after '-o'\n");
                return 1;
            }
            out_path = argv[++i];
            continue;
        }
        if (strncmp(argv[i], "-l", 2) == 0 && argv[i][2] != '\0') {
            if (lib_count < MAX_LIBS) {
                libs[lib_count++] = argv[i];
            }
            continue;
        }
        if (argv[i][0] == '-') {
            fprintf(stderr, "bolc: error: unknown option '%s'\n", argv[i]);
            return 1;
        }
        if (input_count < MAX_INPUTS) {
            inputs[input_count++] = argv[i];
        } else {
            fprintf(stderr, "bolc: error: too many input files\n");
            return 1;
        }
    }

    if (input_count == 0) {
        fprintf(stderr, "bolc: error: no input files\n");
        return 1;
    }

    char exe_dir[MAX_PATH];
    get_exe_dir(exe_dir, sizeof(exe_dir));

    char obj_files[MAX_INPUTS][MAX_PATH];
    int obj_count = 0;

    char cmd[CMD_BUF_SZ];

    for (int i = 0; i < input_count; i++) {
        const char *in = inputs[i];
        const char *ext = get_ext(in);

        char base[MAX_PATH];
        if (out_path && (only_obj || emit_lasm) && input_count == 1) {
            strip_ext(out_path, base, sizeof(base));
        } else {
            strip_ext(in, base, sizeof(base));
        }

        if (_stricmp(ext, ".loom") == 0) {
            char full_in[MAX_PATH], full_base[MAX_PATH];
            _fullpath(full_in, in, sizeof(full_in));
            _fullpath(full_base, base, sizeof(full_base));

            char old_cwd[MAX_PATH];
            GetCurrentDirectoryA(sizeof(old_cwd), old_cwd);
            SetCurrentDirectoryA(exe_dir);

            int rc;
            if (emit_lasm) {
                snprintf(cmd, sizeof(cmd), "\"%sllc.exe\" \"%s\" --emit-lasm -o \"%s\"", exe_dir, full_in, full_base);
                rc = run_cmd(cmd, verbose);
            } else {
                snprintf(cmd, sizeof(cmd), "\"%sllc.exe\" \"%s\" -c -o \"%s\"", exe_dir, full_in, full_base);
                rc = run_cmd(cmd, verbose);
                if (rc == 0) {
                    snprintf(obj_files[obj_count++], MAX_PATH, "%s.obj", full_base);
                }
            }

            SetCurrentDirectoryA(old_cwd);
            if (rc != 0) return 1;
        } else if (_stricmp(ext, ".lasm") == 0) {
            if (emit_lasm) {
                fprintf(stderr, "bolc: warning: '%s' is already a .lasm file\n", in);
                continue;
            }
            char obj_out[MAX_PATH];
            if (out_path && only_obj && input_count == 1) {
                strncpy(obj_out, out_path, sizeof(obj_out) - 1);
                obj_out[sizeof(obj_out) - 1] = '\0';
            } else {
                snprintf(obj_out, sizeof(obj_out), "%s.obj", base);
            }
            snprintf(cmd, sizeof(cmd), "\"%slasm.exe\" \"%s\" -c -o \"%s\"", exe_dir, in, obj_out);
            if (run_cmd(cmd, verbose) != 0) return 1;
            strncpy(obj_files[obj_count++], obj_out, MAX_PATH - 1);
        } else if (_stricmp(ext, ".obj") == 0) {
            strncpy(obj_files[obj_count++], in, MAX_PATH - 1);
        } else {
            fprintf(stderr, "bolc: error: unsupported file extension '%s' (%s)\n", ext, in);
            return 1;
        }
    }

    if (only_obj || emit_lasm) {
        return 0;
    }

    char final_exe[MAX_PATH];
	
    if (out_path) {
        strncpy(final_exe, out_path, sizeof(final_exe) - 1);
        final_exe[sizeof(final_exe) - 1] = '\0';
    } else {
        char first_base[MAX_PATH];
        strip_ext(inputs[0], first_base, sizeof(first_base));
        snprintf(final_exe, sizeof(final_exe), "%s.exe", first_base);
    }

    char std_objs[8192] = {0};
    collect_std_objs(exe_dir, std_objs, sizeof(std_objs));

    snprintf(cmd, sizeof(cmd), "\"%sllink.exe\" \"%sruntime\\runtimel.obj\" %s", exe_dir, exe_dir, std_objs);

    for (int i = 0; i < obj_count; i++) {
        char item[MAX_PATH + 8];
        snprintf(item, sizeof(item), "\"%s\" ", obj_files[i]);
        strcat(cmd, item);
    }

    strcat(cmd, "-lmsvcrt -lkernel32 ");
    for (int i = 0; i < lib_count; i++) {
        strcat(cmd, libs[i]);
        strcat(cmd, " ");
    }

    char out_arg[MAX_PATH + 16];
    snprintf(out_arg, sizeof(out_arg), "-o \"%s\"", final_exe);
    strcat(cmd, out_arg);

    if (run_cmd(cmd, verbose) != 0) {
        return 1;
    }

    return 0;
}
