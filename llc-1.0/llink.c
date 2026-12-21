#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <ctype.h>

#pragma pack(push, 1)

typedef struct {
    uint16_t Machine;
    uint16_t NumberOfSections;
    uint32_t TimeDateStamp;
    uint32_t PointerToSymbolTable;
    uint32_t NumberOfSymbols;
    uint16_t SizeOfOptionalHeader;
    uint16_t Characteristics;
} COFF_Header;

typedef struct {
    char     Name[8];
    uint32_t VirtualSize;
    uint32_t VirtualAddress;
    uint32_t SizeOfRawData;
    uint32_t PointerToRawData;
    uint32_t PointerToRelocations;
    uint32_t PointerToLinenumbers;
    uint16_t NumberOfRelocations;
    uint16_t NumberOfLinenumbers;
    uint32_t Characteristics;
} COFF_SectionHeader;

typedef struct {
    uint32_t VirtualAddress;
    uint32_t SymbolTableIndex;
    uint16_t Type;
} COFF_Relocation;

typedef struct {
    union {
        char ShortName[8];
        struct {
            uint32_t Zeroes;
            uint32_t Offset;
        } LongName;
    } N;
    uint32_t Value;
    int16_t  SectionNumber;
    uint16_t Type;
    uint8_t  StorageClass;
    uint8_t  NumberOfAuxSymbols;
} COFF_Symbol;

typedef struct {
    uint16_t e_magic;
    uint16_t e_cblp;
    uint16_t e_cp;
    uint16_t e_crlc;
    uint16_t e_cparhdr;
    uint16_t e_minalloc;
    uint16_t e_maxalloc;
    uint16_t e_ss;
    uint16_t e_sp;
    uint16_t e_csum;
    uint16_t e_ip;
    uint16_t e_cs;
    uint16_t e_lfarlc;
    uint16_t e_ovno;
    uint16_t e_res[4];
    uint16_t e_oemid;
    uint16_t e_oeminfo;
    uint16_t e_res2[10];
    uint32_t e_lfanew;
} DOS_Header;

typedef struct {
    uint16_t Magic;
    uint8_t  MajorLinkerVersion;
    uint8_t  MinorLinkerVersion;
    uint32_t SizeOfCode;
    uint32_t SizeOfInitializedData;
    uint32_t SizeOfUninitializedData;
    uint32_t AddressOfEntryPoint;
    uint32_t BaseOfCode;
    uint64_t ImageBase;
    uint32_t SectionAlignment;
    uint32_t FileAlignment;
    uint16_t MajorOperatingSystemVersion;
    uint16_t MinorOperatingSystemVersion;
    uint16_t MajorImageVersion;
    uint16_t MinorImageVersion;
    uint16_t MajorSubsystemVersion;
    uint16_t MinorSubsystemVersion;
    uint32_t Win32VersionValue;
    uint32_t SizeOfImage;
    uint32_t SizeOfHeaders;
    uint32_t CheckSum;
    uint16_t Subsystem;
    uint16_t DllCharacteristics;
    uint64_t SizeOfStackReserve;
    uint64_t SizeOfStackCommit;
    uint64_t SizeOfHeapReserve;
    uint64_t SizeOfHeapCommit;
    uint32_t LoaderFlags;
    uint32_t NumberOfRvaAndSizes;
    struct {
        uint32_t VirtualAddress;
        uint32_t Size;
    } DataDirectory[16];
} PE_OptionalHeader64;

typedef struct {
    uint32_t OriginalFirstThunk;
    uint32_t TimeDateStamp;
    uint32_t ForwarderChain;
    uint32_t Name;
    uint32_t FirstThunk;
} PE_ImportDescriptor;

#pragma pack(pop)

#define IMAGE_FILE_MACHINE_AMD64        0x8664
#define IMAGE_FILE_RELOCS_STRIPPED      0x0001
#define IMAGE_FILE_EXECUTABLE_IMAGE     0x0002
#define IMAGE_FILE_LARGE_ADDRESS_AWARE  0x0020

#define IMAGE_REL_AMD64_ADDR64          0x0001
#define IMAGE_REL_AMD64_ADDR32NB        0x0003
#define IMAGE_REL_AMD64_REL32           0x0004
#define IMAGE_REL_AMD64_REL32_1         0x0005
#define IMAGE_REL_AMD64_REL32_2         0x0006
#define IMAGE_REL_AMD64_REL32_3         0x0007
#define IMAGE_REL_AMD64_REL32_4         0x0008
#define IMAGE_REL_AMD64_REL32_5         0x0009

enum {
    SEC_NONE   = 0,
    SEC_TEXT   = 1,
    SEC_RDATA  = 2,
    SEC_DATA   = 3,
    SEC_BSS    = 4
};

typedef struct {
    uint8_t *data;
    uint64_t size;
    uint64_t cap;
} Buffer;

Buffer buf_text  = {0};
Buffer buf_rdata = {0};
Buffer buf_data  = {0};
uint64_t total_bss_size = 0;

void fatal(const char *msg) {
    fprintf(stderr, "LLINK Error: %s\n", msg);
    exit(1);
}

void fatal2(const char *msg, const char *arg) {
    fprintf(stderr, "LLINK Error: %s '%s'\n", msg, arg);
    exit(1);
}

uint64_t align_up64(uint64_t val, uint64_t align) {
    if (align == 0) return val;
    return (val + align - 1) & ~(align - 1);
}

uint32_t align_up(uint32_t val, uint32_t align) {
    if (align == 0) return val;
    return (val + align - 1) & ~(align - 1);
}

void buf_reserve(Buffer *b, uint64_t need) {
    if (need <= b->cap) return;
    uint64_t nc = b->cap ? b->cap : 4096;
    while (nc < need) {
        if (nc > (uint64_t)UINT64_MAX / 2) fatal("Section buffer too large");
        nc *= 2;
    }
    uint8_t *p = realloc(b->data, (size_t)nc);
    if (!p) fatal("Out of memory growing section buffer");
    b->data = p;
    b->cap  = nc;
}

void buf_append(Buffer *b, const void *src, uint64_t n) {
    if (n == 0) return;
    buf_reserve(b, b->size + n);
    memcpy(b->data + b->size, src, (size_t)n);
    b->size += n;
}

/* ===================== символы / релокации ===================== */

typedef struct {
    char    *name;
    int      section;
    uint64_t offset;
    bool     is_defined;
    bool     is_global;
    bool     is_import;
    char    *dll_name;
    uint64_t plt_offset;
    uint32_t iat_rva;
} GlobalSymbol;

typedef struct {
    int      section;
    uint64_t offset;
    char    *sym_name;
    uint16_t type;
} GlobalReloc;

GlobalSymbol *g_syms = NULL;
size_t        g_sym_count = 0;
size_t        g_sym_cap   = 0;

GlobalReloc  *g_relocs = NULL;
size_t        g_reloc_count = 0;
size_t        g_reloc_cap   = 0;

char **lib_paths = NULL;
size_t lib_path_count = 0;
size_t lib_path_cap   = 0;

char **user_libs = NULL;
size_t user_lib_count = 0;
size_t user_lib_cap   = 0;

bool g_allow_unknown_imports = false;

char *xstrdup(const char *s) {
    size_t n = strlen(s);
    char *p = malloc(n + 1);
    if (!p) fatal("Out of memory");
    memcpy(p, s, n + 1);
    return p;
}

int find_global_sym(const char *name) {
    for (size_t i = 0; i < g_sym_count; i++) {
        if (strcmp(g_syms[i].name, name) == 0) return (int)i;
    }
    return -1;
}

int add_global_sym(const char *name) {
    int idx = find_global_sym(name);
    if (idx != -1) return idx;
    if (g_sym_count == g_sym_cap) {
        g_sym_cap = g_sym_cap ? g_sym_cap * 2 : 256;
        GlobalSymbol *p = realloc(g_syms, g_sym_cap * sizeof(GlobalSymbol));
        if (!p) fatal("Out of memory growing symbol table");
        g_syms = p;
    }
    memset(&g_syms[g_sym_count], 0, sizeof(GlobalSymbol));
    g_syms[g_sym_count].name = xstrdup(name);
    return (int)g_sym_count++;
}

void add_global_reloc(int sec, uint64_t offset, const char *sym_name, uint16_t type) {
    if (g_reloc_count == g_reloc_cap) {
        g_reloc_cap = g_reloc_cap ? g_reloc_cap * 2 : 1024;
        GlobalReloc *p = realloc(g_relocs, g_reloc_cap * sizeof(GlobalReloc));
        if (!p) fatal("Out of memory growing relocation table");
        g_relocs = p;
    }
    GlobalReloc *r = &g_relocs[g_reloc_count++];
    r->section  = sec;
    r->offset   = offset;
    r->sym_name = xstrdup(sym_name);
    r->type     = type;
}

void add_lib_path(const char *p) {
    if (lib_path_count == lib_path_cap) {
        lib_path_cap = lib_path_cap ? lib_path_cap * 2 : 8;
        char **np = realloc(lib_paths, lib_path_cap * sizeof(char *));
        if (!np) fatal("Out of memory growing lib path list");
        lib_paths = np;
    }
    lib_paths[lib_path_count++] = xstrdup(p);
}

void add_user_lib(const char *p) {
    if (user_lib_count == user_lib_cap) {
        user_lib_cap = user_lib_cap ? user_lib_cap * 2 : 8;
        char **np = realloc(user_libs, user_lib_cap * sizeof(char *));
        if (!np) fatal("Out of memory growing user lib list");
        user_libs = np;
    }
    user_libs[user_lib_count++] = xstrdup(p);
}

/* ===================== загрузка COFF ===================== */

void load_coff_from_memory(const uint8_t *mem, size_t mem_size, const char *obj_tag) {
    if (mem_size < sizeof(COFF_Header)) fatal("Invalid COFF object (too small)");
    const COFF_Header *hdr = (const COFF_Header *)mem;
    if (hdr->Machine != IMAGE_FILE_MACHINE_AMD64) {
        fprintf(stderr, "LLINK Error: '%s' is not an x86-64 COFF file\n", obj_tag);
        exit(1);
    }

    const COFF_SectionHeader *secs = (const COFF_SectionHeader *)(mem + sizeof(COFF_Header) + hdr->SizeOfOptionalHeader);
    const COFF_Symbol *symtab = (const COFF_Symbol *)(mem + hdr->PointerToSymbolTable);
    const char *strtab = (const char *)(mem + hdr->PointerToSymbolTable + (size_t)hdr->NumberOfSymbols * sizeof(COFF_Symbol));

    int      *sec_target = calloc((size_t)hdr->NumberOfSections + 1, sizeof(int));
    uint64_t *sec_base   = calloc((size_t)hdr->NumberOfSections + 1, sizeof(uint64_t));
    if (!sec_target || !sec_base) fatal("Out of memory allocating section map");

    for (int i = 0; i < hdr->NumberOfSections; i++) {
        char sname[9] = {0};
        memcpy(sname, secs[i].Name, 8);
        uint32_t ch = secs[i].Characteristics;

        if (strncmp(sname, ".drectve", 8) == 0 || strncmp(sname, ".debug", 6) == 0 ||
            strncmp(sname, ".pdata", 6) == 0 || strncmp(sname, ".xdata", 6) == 0) {
            sec_target[i + 1] = SEC_NONE;
            continue;
        }

        if (ch & 0x00000020) {
            buf_text.size = align_up64(buf_text.size, 16);
            buf_reserve(&buf_text, buf_text.size + secs[i].SizeOfRawData + 16);
            sec_target[i + 1] = SEC_TEXT;
            sec_base[i + 1] = buf_text.size;
            if (secs[i].SizeOfRawData > 0 && secs[i].PointerToRawData > 0)
                buf_append(&buf_text, mem + secs[i].PointerToRawData, secs[i].SizeOfRawData);
            else
                buf_reserve(&buf_text, buf_text.size + secs[i].SizeOfRawData);
            buf_text.size += secs[i].SizeOfRawData;
        } else if (ch & 0x00000080) {
            total_bss_size = align_up64(total_bss_size, 8);
            sec_target[i + 1] = SEC_BSS;
            sec_base[i + 1] = total_bss_size;
            total_bss_size += secs[i].SizeOfRawData;
        } else if ((ch & 0x00000040) && !(ch & 0x80000000)) {
            buf_rdata.size = align_up64(buf_rdata.size, 8);
            buf_reserve(&buf_rdata, buf_rdata.size + secs[i].SizeOfRawData + 8);
            sec_target[i + 1] = SEC_RDATA;
            sec_base[i + 1] = buf_rdata.size;
            if (secs[i].SizeOfRawData > 0 && secs[i].PointerToRawData > 0)
                buf_append(&buf_rdata, mem + secs[i].PointerToRawData, secs[i].SizeOfRawData);
            else
                buf_reserve(&buf_rdata, buf_rdata.size + secs[i].SizeOfRawData);
            buf_rdata.size += secs[i].SizeOfRawData;
        } else if (ch & 0x00000040) {
            buf_data.size = align_up64(buf_data.size, 8);
            buf_reserve(&buf_data, buf_data.size + secs[i].SizeOfRawData + 8);
            sec_target[i + 1] = SEC_DATA;
            sec_base[i + 1] = buf_data.size;
            if (secs[i].SizeOfRawData > 0 && secs[i].PointerToRawData > 0)
                buf_append(&buf_data, mem + secs[i].PointerToRawData, secs[i].SizeOfRawData);
            else
                buf_reserve(&buf_data, buf_data.size + secs[i].SizeOfRawData);
            buf_data.size += secs[i].SizeOfRawData;
        }
    }

    char **local_names = calloc((size_t)hdr->NumberOfSymbols + 1, sizeof(char *));
    if (!local_names) fatal("Out of memory allocating local names");

    for (uint32_t i = 0; i < hdr->NumberOfSymbols; i++) {
        const COFF_Symbol *cs = &symtab[i];
        const char *raw_name = NULL;
        char short_buf[9] = {0};
        if (cs->N.LongName.Zeroes == 0) {
            raw_name = strtab + cs->N.LongName.Offset;
        } else {
            memcpy(short_buf, cs->N.ShortName, 8);
            raw_name = short_buf;
        }
        bool is_external = (cs->StorageClass == 2);
        char *final_name = NULL;
        if (is_external) {
            final_name = xstrdup(raw_name);
        } else {
            size_t need = strlen(obj_tag) + strlen(raw_name) + 32;
            final_name = malloc(need);
            if (!final_name) fatal("Out of memory");
            snprintf(final_name, need, "loc%s%u_%s", obj_tag, i, raw_name);
        }
        local_names[i] = final_name;
        if (cs->SectionNumber > 0 && cs->SectionNumber <= hdr->NumberOfSections) {
            int tsec = sec_target[cs->SectionNumber];
            if (tsec != SEC_NONE) {
                int gidx = add_global_sym(final_name);
                if (is_external && g_syms[gidx].is_defined) {
                    fprintf(stderr, "LLINK Error: Duplicate global symbol '%s' in '%s'\n",
                            final_name, obj_tag);
                    exit(1);
                }
                g_syms[gidx].section = tsec;
                g_syms[gidx].offset  = sec_base[cs->SectionNumber] + cs->Value;
                g_syms[gidx].is_defined = true;
                g_syms[gidx].is_global  = is_external;
            }
        } else if (cs->SectionNumber == 0 && is_external) {
            int gidx = add_global_sym(final_name);
            g_syms[gidx].is_global = true;
        }
        i += cs->NumberOfAuxSymbols;
    }

    for (int i = 0; i < hdr->NumberOfSections; i++) {
        int tsec = sec_target[i + 1];
        if (tsec == SEC_NONE || secs[i].NumberOfRelocations == 0) continue;
        const COFF_Relocation *rels = (const COFF_Relocation *)(mem + secs[i].PointerToRelocations);
        for (uint16_t r = 0; r < secs[i].NumberOfRelocations; r++) {
            uint32_t sidx = rels[r].SymbolTableIndex;
            if (sidx >= hdr->NumberOfSymbols || !local_names[sidx])
                fatal("Invalid relocation symbol index");
            add_global_reloc(tsec, sec_base[i + 1] + rels[r].VirtualAddress,
                             local_names[sidx], rels[r].Type);
        }
    }

    for (uint32_t i = 0; i < hdr->NumberOfSymbols; i++) free(local_names[i]);
    free(local_names);
    free(sec_target);
    free(sec_base);
}

void load_input_file(const char *path) {
    FILE *f = fopen(path, "rb");
    if (!f) fatal2("Cannot open input file", path);
    fseek(f, 0, SEEK_END);
    long fsize = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *mem = malloc((size_t)fsize);
    if (!mem) fatal("Out of memory reading input file");
    fread(mem, 1, (size_t)fsize, f);
    fclose(f);

    if (fsize >= 8 && memcmp(mem, "!<arch>\n", 8) == 0) {
        /* .lib архив */
        bool loaded_any = true;
        size_t member_cap = 4096;
        bool *member_loaded = calloc(member_cap, sizeof(bool));
        if (!member_loaded) fatal("Out of memory allocating member table");
        while (loaded_any) {
            loaded_any = false;
            size_t pos = 8;
            size_t member_idx = 0;
            while (pos + 60 <= (size_t)fsize) {
                char name[17] = {0};
                char size_str[11] = {0};
                memcpy(name, mem + pos, 16);
                memcpy(size_str, mem + pos + 48, 10);
                uint32_t msize = (uint32_t)strtoul(size_str, NULL, 10);
                size_t data_pos = pos + 60;
                if (data_pos + msize > (size_t)fsize) break;
                if (name[0] != '/') {
                    if (member_idx >= member_cap) {
                        size_t ncap = member_cap * 2;
                        bool *np = realloc(member_loaded, ncap * sizeof(bool));
                        if (!np) fatal("Out of memory growing member table");
                        memset(np + member_cap, 0, (ncap - member_cap) * sizeof(bool));
                        member_loaded = np;
                        member_cap = ncap;
                    }
                    if (!member_loaded[member_idx]) {
                        const uint8_t *mdata = mem + data_pos;
                        if (msize >= sizeof(COFF_Header)) {
                            const COFF_Header *ch = (const COFF_Header *)mdata;
                            if (ch->Machine == IMAGE_FILE_MACHINE_AMD64 && ch->PointerToSymbolTable > 0) {
                                const COFF_Symbol *st = (const COFF_Symbol *)(mdata + ch->PointerToSymbolTable);
                                const char *strt = (const char *)(mdata + ch->PointerToSymbolTable + (size_t)ch->NumberOfSymbols * sizeof(COFF_Symbol));
                                bool needed = false;
                                for (uint32_t s = 0; s < ch->NumberOfSymbols; s++) {
                                    if (st[s].StorageClass == 2 && st[s].SectionNumber > 0) {
                                        char short_buf[9] = {0};
                                        const char *sname;
                                        if (st[s].N.LongName.Zeroes == 0) {
                                            sname = strt + st[s].N.LongName.Offset;
                                        } else {
                                            memcpy(short_buf, st[s].N.ShortName, 8);
                                            sname = short_buf;
                                        }
                                        int gidx = find_global_sym(sname);
                                        if (gidx != -1 && !g_syms[gidx].is_defined) {
                                            needed = true;
                                            break;
                                        }
                                    }
                                    s += st[s].NumberOfAuxSymbols;
                                }
                                if (needed) {
                                    size_t tlen = strlen(path) + 32;
                                    char *tag = malloc(tlen);
                                    if (!tag) fatal("Out of memory");
                                    snprintf(tag, tlen, "%s_%zu", path, member_idx);
                                    load_coff_from_memory(mdata, msize, tag);
                                    free(tag);
                                    member_loaded[member_idx] = true;
                                    loaded_any = true;
                                }
                            }
                        }
                    }
                }
                member_idx++;
                pos = data_pos + align_up(msize, 2);
            }
        }
        free(member_loaded);
    } else {
        load_coff_from_memory(mem, (size_t)fsize, path);
    }
    free(mem);
}

/* ===================== импорты ===================== */

const char *guess_dll_for_symbol(const char *sym) {
    const char *msvcrt_funcs[] = {
        "printf", "fprintf", "sprintf", "snprintf", "vprintf", "vfprintf",
        "puts", "putchar", "getchar", "gets", "fgets", "fputs",
        "fopen", "fclose", "fread", "fwrite", "fseek", "ftell", "fflush", "remove", "rename",
        "malloc", "calloc", "realloc", "free",
        "memcpy", "memmove", "memset", "memcmp",
        "strlen", "strcpy", "strncpy", "strcat", "strcmp", "strncmp", "strchr", "strrchr", "strstr",
        "atoi", "atof", "strtol", "strtoll", "_strtoi64", "strtod",
        "exit", "abort", "atexit", "system", "getenv", "clock", "time", "__getmainargs",
        "sin", "cos", "tan", "asin", "acos", "atan", "atan2",
        "sqrt", "pow", "exp", "log", "log10", "floor", "ceil", "round", "fabs", "fmod",
        NULL
    };
    for (int i = 0; msvcrt_funcs[i]; i++) {
        if (strcmp(sym, msvcrt_funcs[i]) == 0) return "msvcrt.dll";
    }

    const char *kernel32_funcs[] = {
        "ExitProcess", "GetStdHandle", "WriteFile", "ReadFile", "CreateFileA", "CloseHandle",
        "SetFilePointerEx", "GetFileSizeEx", "DeleteFileA", "MoveFileA",
        "VirtualAlloc", "VirtualFree", "HeapAlloc", "HeapReAlloc", "HeapFree", "GetProcessHeap",
        "GetCommandLineA", "GetLastError", "Sleep", "QueryPerformanceCounter", "QueryPerformanceFrequency",
        NULL
    };
	
    const char *user32_funcs[] = {
        "RegisterClassExA", "CreateWindowExA", "DefWindowProcA",
        "PeekMessageA", "TranslateMessage", "DispatchMessageA",
        "GetDC", "ReleaseDC", "PostQuitMessage", "GetAsyncKeyState",
        "GetCursorPos", "ScreenToClient", NULL
    };
    for (int i = 0; user32_funcs[i]; i++) {
        if (strcmp(sym, user32_funcs[i]) == 0) return "user32.dll";
    }

    const char *gdi32_funcs[] = {
        "StretchDIBits", NULL
    };
    for (int i = 0; gdi32_funcs[i]; i++) {
        if (strcmp(sym, gdi32_funcs[i]) == 0) return "gdi32.dll";
    }
	
    for (int i = 0; kernel32_funcs[i]; i++) {
        if (strcmp(sym, kernel32_funcs[i]) == 0) return "kernel32.dll";
    }

    if (user_lib_count > 0) {
        static char fallback_dll[1024];
        snprintf(fallback_dll, sizeof(fallback_dll), "%s.dll", user_libs[0]);
        return fallback_dll;
    }

    return NULL;
}

void resolve_imports(void) {
    int ep_idx = add_global_sym("ExitProcess");
    g_syms[ep_idx].is_global = true;
    for (size_t i = 0; i < g_sym_count; i++) {
        if (!g_syms[i].is_defined) {
            const char *dll = guess_dll_for_symbol(g_syms[i].name);
            if (!dll) {
                if (g_allow_unknown_imports) {
                    dll = "kernel32.dll";
                } else {
                    fprintf(stderr, "LLINK Error: Unresolved external symbol '%s'\n", g_syms[i].name);
                    exit(1);
                }
            }
            g_syms[i].is_import = true;
            g_syms[i].dll_name = xstrdup(dll);
        }
    }
}

/* ===================== вывод merged COFF ===================== */

void write_merged_coff_obj(const char *out_path) {
    FILE *f = fopen(out_path, "wb");
    if (!f) fatal("Cannot create output .obj file");

    int sec_map[5] = {0};
    int num_secs = 0;
    if (buf_text.size > 0)  sec_map[SEC_TEXT]  = ++num_secs;
    if (buf_rdata.size > 0) sec_map[SEC_RDATA] = ++num_secs;
    if (buf_data.size > 0)  sec_map[SEC_DATA]  = ++num_secs;
    if (total_bss_size > 0) sec_map[SEC_BSS]   = ++num_secs;

    uint32_t rel_cnt[5] = {0};
    for (size_t i = 0; i < g_reloc_count; i++) rel_cnt[g_relocs[i].section]++;

    uint64_t offset = sizeof(COFF_Header) + (uint64_t)num_secs * sizeof(COFF_SectionHeader);
    uint32_t ptr_text  = (buf_text.size > 0)  ? (uint32_t)offset : 0; offset += buf_text.size;
    uint32_t ptr_rdata = (buf_rdata.size > 0) ? (uint32_t)offset : 0; offset += buf_rdata.size;
    uint32_t ptr_data  = (buf_data.size > 0)  ? (uint32_t)offset : 0; offset += buf_data.size;

    uint32_t ptr_rel_text  = (rel_cnt[SEC_TEXT] > 0)  ? (uint32_t)offset : 0; offset += (uint64_t)rel_cnt[SEC_TEXT]  * sizeof(COFF_Relocation);
    uint32_t ptr_rel_rdata = (rel_cnt[SEC_RDATA] > 0) ? (uint32_t)offset : 0; offset += (uint64_t)rel_cnt[SEC_RDATA] * sizeof(COFF_Relocation);
    uint32_t ptr_rel_data  = (rel_cnt[SEC_DATA] > 0)  ? (uint32_t)offset : 0; offset += (uint64_t)rel_cnt[SEC_DATA]  * sizeof(COFF_Relocation);

    uint32_t ptr_symtab = (uint32_t)offset;

    COFF_Header hdr = {0};
    hdr.Machine = IMAGE_FILE_MACHINE_AMD64;
    hdr.NumberOfSections = (uint16_t)num_secs;
    hdr.PointerToSymbolTable = ptr_symtab;
    hdr.NumberOfSymbols = (uint32_t)g_sym_count;
    fwrite(&hdr, sizeof(hdr), 1, f);

    if (buf_text.size > 0) {
        COFF_SectionHeader sh = {0};
        memcpy(sh.Name, ".text", 5);
        sh.SizeOfRawData = (uint32_t)buf_text.size;
        sh.PointerToRawData = ptr_text;
        sh.PointerToRelocations = ptr_rel_text;
        sh.NumberOfRelocations = rel_cnt[SEC_TEXT];
        sh.Characteristics = 0x60500020;
        fwrite(&sh, sizeof(sh), 1, f);
    }
    if (buf_rdata.size > 0) {
        COFF_SectionHeader sh = {0};
        memcpy(sh.Name, ".rdata", 6);
        sh.SizeOfRawData = (uint32_t)buf_rdata.size;
        sh.PointerToRawData = ptr_rdata;
        sh.PointerToRelocations = ptr_rel_rdata;
        sh.NumberOfRelocations = rel_cnt[SEC_RDATA];
        sh.Characteristics = 0x40400040;
        fwrite(&sh, sizeof(sh), 1, f);
    }
    if (buf_data.size > 0) {
        COFF_SectionHeader sh = {0};
        memcpy(sh.Name, ".data", 5);
        sh.SizeOfRawData = (uint32_t)buf_data.size;
        sh.PointerToRawData = ptr_data;
        sh.PointerToRelocations = ptr_rel_data;
        sh.NumberOfRelocations = rel_cnt[SEC_DATA];
        sh.Characteristics = 0xC0300040;
        fwrite(&sh, sizeof(sh), 1, f);
    }
    if (total_bss_size > 0) {
        COFF_SectionHeader sh = {0};
        memcpy(sh.Name, ".bss", 4);
        sh.SizeOfRawData = (uint32_t)total_bss_size;
        sh.Characteristics = 0xC0300080;
        fwrite(&sh, sizeof(sh), 1, f);
    }

    if (buf_text.size > 0)  fwrite(buf_text.data, 1, (size_t)buf_text.size, f);
    if (buf_rdata.size > 0) fwrite(buf_rdata.data, 1, (size_t)buf_rdata.size, f);
    if (buf_data.size > 0)  fwrite(buf_data.data, 1, (size_t)buf_data.size, f);

    int secs_order[] = { SEC_TEXT, SEC_RDATA, SEC_DATA };
    for (int s = 0; s < 3; s++) {
        for (size_t i = 0; i < g_reloc_count; i++) {
            if (g_relocs[i].section == secs_order[s]) {
                COFF_Relocation cr = {0};
                cr.VirtualAddress = (uint32_t)g_relocs[i].offset;
                cr.SymbolTableIndex = (uint32_t)find_global_sym(g_relocs[i].sym_name);
                cr.Type = g_relocs[i].type;
                fwrite(&cr, sizeof(cr), 1, f);
            }
        }
    }

    uint32_t strtab_cap = 4096;
    uint32_t strtab_size = 4;
    uint8_t *strtab = malloc(strtab_cap);
    if (!strtab) fatal("Out of memory allocating string table");

    for (size_t i = 0; i < g_sym_count; i++) {
        COFF_Symbol cs = {0};
        size_t len = strlen(g_syms[i].name);
        if (len <= 8) {
            memcpy(cs.N.ShortName, g_syms[i].name, len);
        } else {
            uint64_t need64 = (uint64_t)strtab_size + (uint64_t)len + 1;
            if (need64 > UINT32_MAX) fatal("String table too large for COFF");
            uint32_t need = (uint32_t)need64;
            if (need > strtab_cap) {
                while (strtab_cap < need) {
                    if (strtab_cap > UINT32_MAX / 2) fatal("String table too large");
                    strtab_cap *= 2;
                }
                uint8_t *np = realloc(strtab, strtab_cap);
                if (!np) fatal("Out of memory growing string table");
                strtab = np;
            }
            cs.N.LongName.Zeroes = 0;
            cs.N.LongName.Offset = strtab_size;
            memcpy(&strtab[strtab_size], g_syms[i].name, len + 1);
            strtab_size += (uint32_t)(len + 1);
        }
        cs.Value = (uint32_t)g_syms[i].offset;
        cs.SectionNumber = g_syms[i].is_defined ? (int16_t)sec_map[g_syms[i].section] : 0;
        cs.Type = (g_syms[i].section == SEC_TEXT) ? 0x20 : 0x00;
        cs.StorageClass = (g_syms[i].is_global || !g_syms[i].is_defined) ? 2 : 3;
        fwrite(&cs, sizeof(cs), 1, f);
    }

    memcpy(strtab, &strtab_size, 4);
    fwrite(strtab, 1, strtab_size, f);
    free(strtab);
    fclose(f);
}

/* ===================== вывод PE32+ ===================== */

void write_pe32plus_exe(const char *out_path, uint16_t subsystem) {
    int gma_idx = add_global_sym("__getmainargs");
    g_syms[gma_idx].is_global = true;

    resolve_imports();

    int main_idx = find_global_sym("main");
    if (main_idx == -1 || !g_syms[main_idx].is_defined)
        fatal("Entry point 'main' is not defined");

    buf_text.size = align_up64(buf_text.size, 16);
    buf_reserve(&buf_text, buf_text.size + 256);
    uint64_t entry_text_offset = buf_text.size;

    uint8_t stub[] = {
        0x48, 0x83, 0xEC, 0x58,
        0x48, 0xC7, 0x44, 0x24, 0x40, 0x00, 0x00, 0x00, 0x00,
        0x48, 0x8D, 0x44, 0x24, 0x40,
        0x48, 0x89, 0x44, 0x24, 0x20,
        0x48, 0x8D, 0x4C, 0x24, 0x28, 
        0x48, 0x8D, 0x54, 0x24, 0x30,
        0x4C, 0x8D, 0x44, 0x24, 0x38,
        0x45, 0x31, 0xC9,
        0xE8, 0x00, 0x00, 0x00, 0x00,
        0x8B, 0x4C, 0x24, 0x28,
        0x48, 0x8B, 0x54, 0x24, 0x30,
        0x48, 0x8B, 0x44, 0x24, 0x38,
        0x49, 0x89, 0xC0,
        0xE8, 0x00, 0x00, 0x00, 0x00,
        0x89, 0xC1,
        0xE8, 0x00, 0x00, 0x00, 0x00
    };
    buf_reserve(&buf_text, buf_text.size + sizeof(stub) + 16);
    memcpy(buf_text.data + buf_text.size, stub, sizeof(stub));
    add_global_reloc(SEC_TEXT, entry_text_offset + 42, "__getmainargs", IMAGE_REL_AMD64_REL32);
    add_global_reloc(SEC_TEXT, entry_text_offset + 64, "main", IMAGE_REL_AMD64_REL32);
    add_global_reloc(SEC_TEXT, entry_text_offset + 71, "ExitProcess", IMAGE_REL_AMD64_REL32);
    buf_text.size += sizeof(stub);

    for (size_t i = 0; i < g_sym_count; i++) {
        if (g_syms[i].is_import) {
            g_syms[i].plt_offset = buf_text.size;
            buf_reserve(&buf_text, buf_text.size + 6);
            buf_text.data[buf_text.size++] = 0xFF;
            buf_text.data[buf_text.size++] = 0x25;
            buf_text.size += 4;
        }
    }

    /* динамический список DLL */
    size_t dll_cap = 16;
    size_t dll_count = 0;
    char **dlls = malloc(dll_cap * sizeof(char *));
    if (!dlls) fatal("Out of memory allocating DLL list");
    for (size_t i = 0; i < g_sym_count; i++) {
        if (!g_syms[i].is_import) continue;
        bool found = false;
        for (size_t d = 0; d < dll_count; d++) {
            if (strcmp(dlls[d], g_syms[i].dll_name) == 0) { found = true; break; }
        }
        if (!found) {
            if (dll_count == dll_cap) {
                dll_cap *= 2;
                char **np = realloc(dlls, dll_cap * sizeof(char *));
                if (!np) fatal("Out of memory growing DLL list");
                dlls = np;
            }
            dlls[dll_count++] = xstrdup(g_syms[i].dll_name);
        }
    }

    const uint64_t IMAGE_BASE    = 0x140000000ULL;
    const uint32_t SEC_ALIGN     = 0x1000;
    const uint32_t FILE_ALIGN    = 0x200;
    const uint32_t SIZE_HEADERS  = 0x400;

    uint64_t rva_text  = 0x1000;
    uint64_t rva_rdata = align_up64(rva_text + buf_text.size, SEC_ALIGN);

    buf_rdata.size = align_up64(buf_rdata.size, 8);
    uint64_t idt_offset = buf_rdata.size;
    uint64_t idt_size   = (uint64_t)(dll_count + 1) * sizeof(PE_ImportDescriptor);
    buf_reserve(&buf_rdata, buf_rdata.size + idt_size);
    memset(buf_rdata.data + idt_offset, 0, (size_t)idt_size);
    buf_rdata.size += idt_size;

    size_t **dll_sym_lists  = calloc(dll_count + 1, sizeof(size_t *));
    size_t  *dll_sym_counts = calloc(dll_count + 1, sizeof(size_t));
    size_t  *dll_sym_caps   = calloc(dll_count + 1, sizeof(size_t));
    if (!dll_sym_lists || !dll_sym_counts || !dll_sym_caps)
        fatal("Out of memory allocating DLL symbol lists");

    for (size_t d = 0; d < dll_count; d++) {
        for (size_t i = 0; i < g_sym_count; i++) {
            if (g_syms[i].is_import && strcmp(g_syms[i].dll_name, dlls[d]) == 0) {
                if (dll_sym_counts[d] == dll_sym_caps[d]) {
                    dll_sym_caps[d] = dll_sym_caps[d] ? dll_sym_caps[d] * 2 : 32;
                    size_t *p = realloc(dll_sym_lists[d], dll_sym_caps[d] * sizeof(size_t));
                    if (!p) fatal("Out of memory growing DLL symbol list");
                    dll_sym_lists[d] = p;
                }
                dll_sym_lists[d][dll_sym_counts[d]++] = i;
            }
        }
    }

    uint64_t iat_offset = buf_rdata.size;
    uint64_t *dll_iat_offsets = calloc(dll_count + 1, sizeof(uint64_t));
    uint64_t *dll_ilt_offsets = calloc(dll_count + 1, sizeof(uint64_t));
    if (!dll_iat_offsets || !dll_ilt_offsets)
        fatal("Out of memory allocating IAT offsets");
	for (size_t d = 0; d < dll_count; d++) {
		dll_iat_offsets[d] = buf_rdata.size;
		for (size_t k = 0; k < dll_sym_counts[d]; k++) {
			size_t sidx = dll_sym_lists[d][k];
			g_syms[sidx].iat_rva = (uint32_t)(rva_rdata + buf_rdata.size);
			buf_reserve(&buf_rdata, buf_rdata.size + 8);
			memset(buf_rdata.data + buf_rdata.size, 0, 8);
			buf_rdata.size += 8;
		}
		buf_reserve(&buf_rdata, buf_rdata.size + 8);
		memset(buf_rdata.data + buf_rdata.size, 0, 8);
		buf_rdata.size += 8;
	}
    uint64_t iat_total_size = buf_rdata.size - iat_offset;

	for (size_t d = 0; d < dll_count; d++) {
		dll_ilt_offsets[d] = buf_rdata.size;
		uint64_t need = (dll_sym_counts[d] + 1) * 8;
		buf_reserve(&buf_rdata, buf_rdata.size + need);
		memset(buf_rdata.data + buf_rdata.size, 0, (size_t)need);
		buf_rdata.size += need;
	}

    for (size_t d = 0; d < dll_count; d++) {
        uint32_t dll_name_rva = (uint32_t)(rva_rdata + buf_rdata.size);
        size_t dlen = strlen(dlls[d]) + 1;
        buf_reserve(&buf_rdata, buf_rdata.size + dlen + 2);
        memcpy(buf_rdata.data + buf_rdata.size, dlls[d], dlen);
        buf_rdata.size = align_up64(buf_rdata.size + dlen, 2);

        PE_ImportDescriptor *desc = (PE_ImportDescriptor *)(buf_rdata.data + idt_offset + d * sizeof(PE_ImportDescriptor));
        desc->OriginalFirstThunk = (uint32_t)(rva_rdata + dll_ilt_offsets[d]);
        desc->Name               = dll_name_rva;
        desc->FirstThunk         = (uint32_t)(rva_rdata + dll_iat_offsets[d]);

        for (size_t k = 0; k < dll_sym_counts[d]; k++) {
            size_t sidx = dll_sym_lists[d][k];
            uint32_t hn_rva = (uint32_t)(rva_rdata + buf_rdata.size);
            uint16_t hint = 0;
            size_t slen = strlen(g_syms[sidx].name) + 1;
            buf_reserve(&buf_rdata, buf_rdata.size + 2 + slen + 2);
            memcpy(buf_rdata.data + buf_rdata.size, &hint, 2);
            buf_rdata.size += 2;
            memcpy(buf_rdata.data + buf_rdata.size, g_syms[sidx].name, slen);
            buf_rdata.size = align_up64(buf_rdata.size + slen, 2);

            uint64_t thunk_val = (uint64_t)hn_rva;
            memcpy(buf_rdata.data + dll_iat_offsets[d] + k * 8, &thunk_val, 8);
            memcpy(buf_rdata.data + dll_ilt_offsets[d] + k * 8, &thunk_val, 8);
        }
    }

    for (size_t i = 0; i < g_sym_count; i++) {
        if (g_syms[i].is_import) {
            uint32_t rip_after = (uint32_t)(rva_text + g_syms[i].plt_offset + 6);
            int32_t disp = (int32_t)g_syms[i].iat_rva - (int32_t)rip_after;
            memcpy(buf_text.data + g_syms[i].plt_offset + 2, &disp, 4);
        }
    }

    uint64_t rva_data = align_up64(rva_rdata + buf_rdata.size, SEC_ALIGN);
    uint64_t data_raw_size = buf_data.size;
    uint64_t data_virt_size = align_up64(data_raw_size, 8) + total_bss_size;
    uint64_t rva_bss_start = rva_data + align_up64(data_raw_size, 8);

    for (size_t i = 0; i < g_reloc_count; i++) {
        GlobalReloc *rel = &g_relocs[i];
        int sidx = find_global_sym(rel->sym_name);
        if (sidx == -1) fatal("Missing symbol during relocation");
        GlobalSymbol *sym = &g_syms[sidx];

        uint64_t target_rva = 0;
        if (sym->is_import) {
            target_rva = rva_text + sym->plt_offset;
        } else if (sym->section == SEC_TEXT) {
            target_rva = rva_text + sym->offset;
        } else if (sym->section == SEC_RDATA) {
            target_rva = rva_rdata + sym->offset;
        } else if (sym->section == SEC_DATA) {
            target_rva = rva_data + sym->offset;
        } else if (sym->section == SEC_BSS) {
            target_rva = rva_bss_start + sym->offset;
        }

        uint8_t *patch_ptr = NULL;
        uint64_t patch_rva = 0;
        if (rel->section == SEC_TEXT) {
            patch_ptr = buf_text.data + rel->offset;
            patch_rva = rva_text + rel->offset;
        } else if (rel->section == SEC_RDATA) {
            patch_ptr = buf_rdata.data + rel->offset;
            patch_rva = rva_rdata + rel->offset;
        } else if (rel->section == SEC_DATA) {
            patch_ptr = buf_data.data + rel->offset;
            patch_rva = rva_data + rel->offset;
        }

        if (rel->type == IMAGE_REL_AMD64_ADDR64) {
            uint64_t addend;
            memcpy(&addend, patch_ptr, 8);
            uint64_t val = IMAGE_BASE + target_rva + addend;
            memcpy(patch_ptr, &val, 8);
        } else if (rel->type >= IMAGE_REL_AMD64_REL32 && rel->type <= IMAGE_REL_AMD64_REL32_5) {
            int extra = rel->type - IMAGE_REL_AMD64_REL32;
            int32_t addend;
            memcpy(&addend, patch_ptr, 4);
            int64_t disp = (int64_t)target_rva - (int64_t)(patch_rva + 4 + extra) + addend;
            int32_t disp32 = (int32_t)disp;
            memcpy(patch_ptr, &disp32, 4);
        } else if (rel->type == IMAGE_REL_AMD64_ADDR32NB) {
            int32_t addend;
            memcpy(&addend, patch_ptr, 4);
            uint32_t val = (uint32_t)(target_rva + addend);
            memcpy(patch_ptr, &val, 4);
        }
    }

    uint64_t raw_text_size  = align_up64(buf_text.size, FILE_ALIGN);
    uint64_t raw_rdata_size = align_up64(buf_rdata.size, FILE_ALIGN);
    uint64_t raw_data_size  = align_up64(data_raw_size, FILE_ALIGN);
    if (raw_data_size == 0 && data_virt_size > 0) raw_data_size = 0;

    uint32_t ptr_text  = SIZE_HEADERS;
    uint32_t ptr_rdata = (uint32_t)(ptr_text + raw_text_size);
    uint32_t ptr_data  = (raw_data_size > 0) ? (uint32_t)((uint64_t)ptr_rdata + raw_rdata_size) : 0;

    uint64_t size_of_image = align_up64(rva_data + (data_virt_size ? data_virt_size : 1), SEC_ALIGN);

    uint8_t headers[SIZE_HEADERS];
    memset(headers, 0, sizeof(headers));

    DOS_Header *dos = (DOS_Header *)headers;
    dos->e_magic  = 0x5A4D;
    dos->e_lfanew = 0x80;

    uint32_t *pe_sig = (uint32_t *)(headers + 0x80);
    *pe_sig = 0x00004550;

    COFF_Header *coff = (COFF_Header *)(headers + 0x84);
    coff->Machine              = IMAGE_FILE_MACHINE_AMD64;
    coff->NumberOfSections     = 3;
    coff->SizeOfOptionalHeader = sizeof(PE_OptionalHeader64);
    coff->Characteristics      = IMAGE_FILE_RELOCS_STRIPPED | IMAGE_FILE_EXECUTABLE_IMAGE | IMAGE_FILE_LARGE_ADDRESS_AWARE;

    PE_OptionalHeader64 *opt = (PE_OptionalHeader64 *)(headers + 0x84 + sizeof(COFF_Header));
    opt->Magic                       = 0x020B;
    opt->MajorLinkerVersion          = 1;
    opt->SizeOfCode                  = (uint32_t)raw_text_size;
    opt->SizeOfInitializedData       = (uint32_t)(raw_rdata_size + raw_data_size);
    opt->SizeOfUninitializedData     = (uint32_t)total_bss_size;
    opt->AddressOfEntryPoint         = (uint32_t)(rva_text + entry_text_offset);
    opt->BaseOfCode                  = (uint32_t)rva_text;
    opt->ImageBase                   = IMAGE_BASE;
    opt->SectionAlignment            = SEC_ALIGN;
    opt->FileAlignment               = FILE_ALIGN;
    opt->MajorOperatingSystemVersion = 6;
    opt->MajorSubsystemVersion       = 6;
    opt->SizeOfImage                 = (uint32_t)size_of_image;
    opt->SizeOfHeaders               = SIZE_HEADERS;
    opt->Subsystem                   = subsystem;
    opt->DllCharacteristics          = 0x8120;
    opt->SizeOfStackReserve          = 0x100000;
    opt->SizeOfStackCommit           = 0x1000;
    opt->SizeOfHeapReserve           = 0x100000;
    opt->SizeOfHeapCommit            = 0x1000;
    opt->NumberOfRvaAndSizes         = 16;

    opt->DataDirectory[1].VirtualAddress  = (uint32_t)(rva_rdata + idt_offset);
    opt->DataDirectory[1].Size            = (uint32_t)idt_size;
    opt->DataDirectory[12].VirtualAddress = (uint32_t)(rva_rdata + iat_offset);
    opt->DataDirectory[12].Size           = (uint32_t)iat_total_size;

    COFF_SectionHeader *sec_hdrs = (COFF_SectionHeader *)((uint8_t *)opt + sizeof(PE_OptionalHeader64));

    memcpy(sec_hdrs[0].Name, ".text", 5);
    sec_hdrs[0].VirtualSize      = (uint32_t)buf_text.size;
    sec_hdrs[0].VirtualAddress   = (uint32_t)rva_text;
    sec_hdrs[0].SizeOfRawData    = (uint32_t)raw_text_size;
    sec_hdrs[0].PointerToRawData = ptr_text;
    sec_hdrs[0].Characteristics  = 0x60000020;

    memcpy(sec_hdrs[1].Name, ".rdata", 6);
    sec_hdrs[1].VirtualSize      = (uint32_t)buf_rdata.size;
    sec_hdrs[1].VirtualAddress   = (uint32_t)rva_rdata;
    sec_hdrs[1].SizeOfRawData    = (uint32_t)raw_rdata_size;
    sec_hdrs[1].PointerToRawData = ptr_rdata;
    sec_hdrs[1].Characteristics  = 0x40000040;

    memcpy(sec_hdrs[2].Name, ".data", 5);
    sec_hdrs[2].VirtualSize      = data_virt_size ? (uint32_t)data_virt_size : 16;
    sec_hdrs[2].VirtualAddress   = (uint32_t)rva_data;
    sec_hdrs[2].SizeOfRawData    = (uint32_t)raw_data_size;
    sec_hdrs[2].PointerToRawData = ptr_data;
    sec_hdrs[2].Characteristics  = (raw_data_size > 0) ? 0xC0000040 : 0xC00000C0;

    FILE *f = fopen(out_path, "wb");
    if (!f) fatal("Cannot create output .exe file");
    fwrite(headers, 1, SIZE_HEADERS, f);
    uint8_t *pad_buf = calloc(1, FILE_ALIGN);
    if (!pad_buf) fatal("Out of memory allocating padding buffer");
    fwrite(buf_text.data, 1, (size_t)buf_text.size, f);
    if (raw_text_size > buf_text.size) fwrite(pad_buf, 1, (size_t)(raw_text_size - buf_text.size), f);
    fwrite(buf_rdata.data, 1, (size_t)buf_rdata.size, f);
    if (raw_rdata_size > buf_rdata.size) fwrite(pad_buf, 1, (size_t)(raw_rdata_size - buf_rdata.size), f);
    if (raw_data_size > 0) {
        fwrite(buf_data.data, 1, (size_t)data_raw_size, f);
        if (raw_data_size > data_raw_size) fwrite(pad_buf, 1, (size_t)(raw_data_size - data_raw_size), f);
    }
    free(pad_buf);
    fclose(f);

    for (size_t d = 0; d < dll_count; d++) free(dll_sym_lists[d]);
    free(dll_sym_lists);
    free(dll_sym_counts);
    free(dll_sym_caps);
    free(dll_iat_offsets);
    free(dll_ilt_offsets);
    for (size_t d = 0; d < dll_count; d++) free(dlls[d]);
    free(dlls);
}

/* ===================== main ===================== */

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "Usage: llink <file1.obj> [file2.obj ...] [-c | -o output] [-L dir] [-l lib] [--subsystem console|windows] [--allow-unknown-imports]\n");
        return 1;
    }

    const char **inputs = NULL;
    size_t input_count = 0;
    size_t input_cap   = 0;

    char *out_file = NULL;
    bool mode_c = false;
    uint16_t subsystem = 3;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "-c") == 0) {
            mode_c = true;
        } else if (strcmp(argv[i], "-o") == 0 && i + 1 < argc) {
            out_file = argv[++i];
        } else if (strcmp(argv[i], "-L") == 0 && i + 1 < argc) {
            add_lib_path(argv[++i]);
        } else if (strncmp(argv[i], "-L", 2) == 0 && argv[i][2]) {
            add_lib_path(argv[i] + 2);
        } else if (strcmp(argv[i], "-l") == 0 && i + 1 < argc) {
            add_user_lib(argv[++i]);
        } else if (strncmp(argv[i], "-l", 2) == 0 && argv[i][2]) {
            add_user_lib(argv[i] + 2);
        } else if (strcmp(argv[i], "--subsystem") == 0 && i + 1 < argc) {
            i++;
            if (strcmp(argv[i], "windows") == 0 || strcmp(argv[i], "gui") == 0) subsystem = 2;
            else subsystem = 3;
        } else if (strcmp(argv[i], "--allow-unknown-imports") == 0) {
            g_allow_unknown_imports = true;
        } else {
            if (input_count == input_cap) {
                input_cap = input_cap ? input_cap * 2 : 16;
                const char **np = realloc(inputs, input_cap * sizeof(char *));
                if (!np) fatal("Out of memory growing input list");
                inputs = np;
            }
            inputs[input_count++] = argv[i];
        }
    }

    if (input_count == 0) fatal("No input files specified");

    char default_out[4096];
    const char *out_path = out_file;
    if (!out_path) {
        strncpy(default_out, mode_c ? "merged.obj" : "a.exe", sizeof(default_out) - 1);
        default_out[sizeof(default_out) - 1] = '\0';
        out_path = default_out;
    }

    for (size_t i = 0; i < input_count; i++) {
        load_input_file(inputs[i]);
    }

    if (mode_c) {
        write_merged_coff_obj(out_path);
        printf("LLINK: Merged %zu file(s) -> '%s'\n", input_count, out_path);
    } else {
        write_pe32plus_exe(out_path, subsystem);
        printf("LLINK: Linked %zu file(s) -> '%s' (.text: %llu B, .rdata: %llu B, .data: %llu B, .bss: %llu B)\n",
               input_count, out_path,
               (unsigned long long)buf_text.size,
               (unsigned long long)buf_rdata.size,
               (unsigned long long)buf_data.size,
               (unsigned long long)total_bss_size);
    }

    free(inputs);
    for (size_t i = 0; i < lib_path_count; i++) free(lib_paths[i]);
    free(lib_paths);
    for (size_t i = 0; i < user_lib_count; i++) free(user_libs[i]);
    free(user_libs);
    return 0;
}