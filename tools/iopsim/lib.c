/* SPDX-License-Identifier: MIT
 * stdio, sysclib and ioman. */
#include "iopsim.h"
#include <ctype.h>

/* ---- printf ---- */

typedef struct { Sim *s; const u32 *regs; u32 list; int next; } Args;

static u32 arg_next(Args *p)
{
    int i = p->next++;
    return p->regs ? host_arg(p->s, p->regs, i) : mem_read32(p->s, p->list + 4 * (u32)i);
}

static int format_guest(Sim *s, char *out, int room, u32 format, Args *args)
{
    static char f[8192], text[8192];
    int n = 0;
    if (mem_string(s, format, f, sizeof f) < 0) return 0;
#define PUT(c) do { if (n < room - 1) out[n++] = (char)(c); } while (0)
    for (const char *p = f; *p; p++) {
        if (*p != '%') { PUT(*p); continue; }
        int left = 0, zero = 0, plus = 0, space = 0, alternate = 0, width = 0, precision = -1;
        for (p++;; p++) {
            if (*p == '-') left = 1;
            else if (*p == '0') zero = 1;
            else if (*p == '+') plus = 1;
            else if (*p == ' ') space = 1;
            else if (*p == '#') alternate = 1;
            else break;
        }
        if (*p == '*') { width = S(arg_next(args)); p++; if (width < 0) { left = 1; width = -width; } }
        else while (isdigit((unsigned char)*p)) width = width * 10 + *p++ - '0';
        if (*p == '.') {
            precision = 0;
            p++;
            if (*p == '*') { precision = S(arg_next(args)); p++; }
            else while (isdigit((unsigned char)*p)) precision = precision * 10 + *p++ - '0';
        }
        int half = 0;
        for (; *p == 'l' || *p == 'h'; p++) half |= *p == 'h';
        char digits[40];
        const char *body = digits, *sign = "";
        int length = 0, leading = 0;
        switch (*p) {
        case 0: p--; continue;
        case '%': digits[0] = '%'; length = 1; break;
        case 'c': digits[0] = (char)arg_next(args); length = 1; break;
        case 's': {
            u32 a = arg_next(args);
            if (a) { if (mem_string(s, a, text, sizeof text) < 0) return 0; } else strcpy(text, "(null)");
            body = text;
            length = (int)strlen(text);
            if (precision >= 0 && length > precision) length = precision;
            break;
        }
        case 'd': case 'i': {
            s32 v = S(arg_next(args));
            if (half) v = (s16)v;
            sign = v < 0 ? "-" : plus ? "+" : space ? " " : "";
            length = snprintf(digits, sizeof digits, "%u", v < 0 ? 0u - (u32)v : (u32)v);
            break;
        }
        case 'u': case 'x': case 'X': case 'o': case 'p': {
            u32 v = arg_next(args);
            if (half) v = (u16)v;
            length = snprintf(digits, sizeof digits,
                              *p == 'u'   ? "%u"
                              : *p == 'X' ? "%X"
                              : *p == 'o' ? "%o"
                                          : "%x",
                              v);
            if (alternate && v && (*p == 'x' || *p == 'X')) sign = *p == 'x' ? "0x" : "0X";
            break;
        }
        default:
            sim_fault(s, "printf conversion %%%c is not simulated", *p);
            return 0;
        }
        if (body == digits && *p != 'c' && *p != '%') {
            if (precision > length) leading = precision - length;
            else if (zero && !left && precision < 0 && width > length + (int)strlen(sign))
                leading = width - length - (int)strlen(sign);
        }
        int pad = width - length - leading - (int)strlen(sign);
        if (!left) while (pad-- > 0) PUT(' ');
        while (*sign) PUT(*sign++);
        while (leading-- > 0) PUT('0');
        for (int i = 0; i < length; i++) PUT(body[i]);
        if (left) while (pad-- > 0) PUT(' ');
    }
#undef PUT
    out[n] = 0;
    return n;
}

static void print(Sim *s, const char *text, int n) { trace_data(s, trace_add(s, T_PRINTF, 0), text, (u32)n); }

static u32 print_from(Sim *s, u32 *a, int first)
{
    static char out[16384];
    Args args = {s, a, 0, first + 1};
    int n = format_guest(s, out, sizeof out, a[first], &args);
    if (!s->fault) print(s, out, n);
    return (u32)n;
}
static u32 k_printf(Sim *s, u32 *a) { return print_from(s, a, 0); }
static u32 k_fdprintf(Sim *s, u32 *a) { return print_from(s, a, 1); }
static u32 k_putchar(Sim *s, u32 *a) { char c = (char)a[0]; print(s, &c, 1); return a[0]; }

static u32 k_puts(Sim *s, u32 *a)
{
    char text[4096];
    int n = mem_string(s, a[0], text, sizeof text - 1);
    if (n < 0) return 0;
    strcat(text, "\n");
    print(s, text, (int)strlen(text));
    return 0;
}

static u32 to_guest(Sim *s, u32 at, const char *text, int n)
{
    u8 *p = mem_range(s, at, (u32)n + 1, 1);
    if (p) memcpy(p, text, (size_t)n + 1);
    return (u32)n;
}

static u32 k_sprintf(Sim *s, u32 *a)
{
    static char out[16384];
    Args args = {s, a, 0, 2};
    int n = format_guest(s, out, sizeof out, a[1], &args);
    return to_guest(s, a[0], out, n);
}

static u32 k_vsprintf(Sim *s, u32 *a)
{
    static char out[16384];
    Args args = {s, NULL, a[2], 0};
    int n = format_guest(s, out, sizeof out, a[1], &args);
    return to_guest(s, a[0], out, n);
}

/* ---- sysclib ---- */

static u32 k_memmove(Sim *s, u32 *a)
{
    const u8 *from = mem_range(s, a[1], a[2], 0);
    u8 *to = from ? mem_range(s, a[0], a[2], 1) : NULL;
    if (to) memmove(to, from, a[2]);
    return a[0];
}

/* A copy of overlapping blocks goes up, as the console's does. */
static u32 k_memcpy(Sim *s, u32 *a)
{
    const u8 *from = mem_range(s, a[1], a[2], 0);
    u8 *to = from ? mem_range(s, a[0], a[2], 1) : NULL;
    if (to && to > from && to < from + a[2]) for (u32 i = 0; i < a[2]; i++) to[i] = from[i];
    else if (to) memmove(to, from, a[2]);
    return a[0];
}

static u32 k_memset(Sim *s, u32 *a)
{
    u8 *to = mem_range(s, a[0], a[2], 1);
    if (to) memset(to, (int)(a[1] & 255), a[2]);
    return a[0];
}

static u32 k_bcopy(Sim *s, u32 *a) { u32 b[3] = {a[1], a[0], a[2]}; return k_memmove(s, b); }
static u32 k_bzero(Sim *s, u32 *a) { u32 b[3] = {a[0], 0, a[1]}; return k_memset(s, b); }

static u32 k_memcmp(Sim *s, u32 *a)
{
    const u8 *p = mem_range(s, a[0], a[2], 0), *q = p ? mem_range(s, a[1], a[2], 0) : NULL;
    if (!q) return 0;
    for (u32 i = 0; i < a[2]; i++) if (p[i] != q[i]) return (u32)(p[i] - q[i]);
    return 0;
}

static u32 k_memchr(Sim *s, u32 *a)
{
    const u8 *p = mem_range(s, a[0], a[2], 0), *q = p ? memchr(p, (int)(a[1] & 255), a[2]) : NULL;
    return q ? a[0] + (u32)(q - p) : 0;
}

#define TEXT(n, at) char n[4096]; if (mem_string(s, at, n, sizeof n) < 0) return 0
static u32 found(u32 base, const char *text, const char *p) { return p ? base + (u32)(p - text) : 0; }

static u32 k_strlen(Sim *s, u32 *a) { TEXT(p, a[0]); return (u32)strlen(p); }
static u32 k_strcmp(Sim *s, u32 *a) { TEXT(p, a[0]); TEXT(q, a[1]); return (u32)strcmp(p, q); }
static u32 k_strncmp(Sim *s, u32 *a) { TEXT(p, a[0]); TEXT(q, a[1]); return (u32)strncmp(p, q, a[2]); }
static u32 k_strcpy(Sim *s, u32 *a) { TEXT(p, a[1]); to_guest(s, a[0], p, (int)strlen(p)); return a[0]; }
static u32 k_strcat(Sim *s, u32 *a)
{
    TEXT(p, a[0]);
    TEXT(q, a[1]);
    to_guest(s, a[0] + (u32)strlen(p), q, (int)strlen(q));
    return a[0];
}
static u32 k_strchr(Sim *s, u32 *a) { TEXT(p, a[0]); return found(a[0], p, strchr(p, (int)(a[1] & 255))); }
static u32 k_strrchr(Sim *s, u32 *a) { TEXT(p, a[0]); return found(a[0], p, strrchr(p, (int)(a[1] & 255))); }
static u32 k_strstr(Sim *s, u32 *a) { TEXT(p, a[0]); TEXT(q, a[1]); return found(a[0], p, strstr(p, q)); }
static u32 k_strpbrk(Sim *s, u32 *a) { TEXT(p, a[0]); TEXT(q, a[1]); return found(a[0], p, strpbrk(p, q)); }
static u32 k_strspn(Sim *s, u32 *a) { TEXT(p, a[0]); TEXT(q, a[1]); return (u32)strspn(p, q); }
static u32 k_strcspn(Sim *s, u32 *a) { TEXT(p, a[0]); TEXT(q, a[1]); return (u32)strcspn(p, q); }

static u32 k_strncpy(Sim *s, u32 *a)
{
    TEXT(p, a[1]);
    u8 *to = mem_range(s, a[0], a[2], 1);
    size_t n = strlen(p);
    if (to) for (u32 i = 0; i < a[2]; i++) to[i] = i < n ? (u8)p[i] : 0;
    return a[0];
}

static u32 k_strncat(Sim *s, u32 *a)
{
    TEXT(p, a[0]);
    TEXT(q, a[1]);
    if (a[2] < strlen(q)) q[a[2]] = 0;
    to_guest(s, a[0] + (u32)strlen(p), q, (int)strlen(q));
    return a[0];
}

static u32 k_strtoul(Sim *s, u32 *a)
{
    TEXT(p, a[0]);
    char *end;
    s64 v = strtoll(p, &end, S(a[2]));
    if (a[1]) mem_write32(s, a[1], a[0] + (u32)(end - p));
    return (u32)v;
}

static u32 k_toupper(Sim *s, u32 *a) { (void)s; return a[0] - 'a' < 26 ? a[0] - 32 : a[0]; }
static u32 k_tolower(Sim *s, u32 *a) { (void)s; return a[0] - 'A' < 26 ? a[0] + 32 : a[0]; }

/* ---- files: the disc's for cdrom0:, else those of the folder given ---- */

static u32 io_open(Sim *s, u32 *a)
{
    TEXT(name, a[0]);
    int fd = -1;
    for (int i = 3; i < MAX_FILES && fd < 0; i++) if (!s->files[i].used) fd = i;
    char *colon = strchr(name, ':');
    File f = {.used = 1};
    if (fd >= 0 && s->iso && !strncmp(name, "cdrom", 5)) {
        u32 lbn;
        if (cd_find_file(s, colon ? colon + 1 : name, &lbn, &f.size)) {
            f.f = s->iso;
            f.base = (u64)lbn * 2048;
        }
    } else if (fd >= 0 && s->root[0]) {
        char path[8192];
        char *rest = colon ? colon + 1 : name, *version = strchr(rest, ';');
        if (version) *version = 0;
        for (char *p = rest; *p; p++) if (*p == '\\') *p = '/';
        snprintf(path, sizeof path, "%s/%s", s->root, rest);
        if (!strstr(path, "..") && (a[1] & 3) == 1) f.f = fopen(path, "rb");
        if (f.f) { fseeko(f.f, 0, SEEK_END); f.size = (u32)ftello(f.f); }
    }
    if (!f.f) fd = -2;
    else s->files[fd] = f;
    trace_data(s, trace_add(s, T_FILE, 3, 1u, a[1], (u32)fd), name, (u32)strlen(name));
    return (u32)fd;
}

static File *file_of(Sim *s, u32 fd) { return fd < MAX_FILES && s->files[fd].used ? &s->files[fd] : NULL; }

static u32 io_close(Sim *s, u32 *a)
{
    File *f = file_of(s, a[0]);
    if (!f) return (u32)-9;
    if (f->f != s->iso) fclose(f->f);
    f->used = 0;
    trace_add(s, T_FILE, 3, 0u, 0u, a[0]);
    return 0;
}

static u32 io_read(Sim *s, u32 *a)
{
    File *f = file_of(s, a[0]);
    if (!f) return (u32)-9;
    u32 n = f->size > f->pos ? f->size - f->pos : 0;
    if (n > a[2]) n = a[2];
    u8 *to = mem_range(s, a[1], n, 1);
    if (!to) return 0;
    fseeko(f->f, (off_t)(f->base + f->pos), SEEK_SET);
    n = (u32)fread(to, 1, n, f->f);
    f->pos += n;
    trace_add(s, T_FILE, 4, 2u, a[2], a[0], n);
    return n;
}

static u32 io_lseek(Sim *s, u32 *a)
{
    File *f = file_of(s, a[0]);
    if (!f) return (u32)-9;
    s64 pos = (s64)S(a[1]) + (a[2] == 1 ? f->pos : a[2] == 2 ? f->size : 0);
    if (pos < 0) return (u32)-22;
    f->pos = (u32)pos;
    trace_add(s, T_FILE, 4, 3u, a[1], a[0], a[2]);
    return f->pos;
}

static u32 io_write(Sim *s, u32 *a)
{
    const u8 *p = mem_range(s, a[1], a[2], 0);
    if (!p) return 0;
    if (a[0] != 1 && a[0] != 2) return (u32)-9;
    print(s, (const char *)p, (int)a[2]);
    return a[2];
}

void lib_init(Sim *s)
{
    static const HostEntry table[] = {
#define E(ordinal, name) {"sysclib", ordinal, #name, k_##name}
        {"stdio", 4, "printf", k_printf},
        {"stdio", 6, "putchar", k_putchar},
        {"stdio", 7, "puts", k_puts},
        {"stdio", 9, "fdprintf", k_fdprintf},
        {"sysmem", 14, "Kprintf", k_printf},
        E(6, toupper),
        E(7, tolower),
        E(10, memchr),
        E(11, memcmp),
        E(12, memcpy),
        E(13, memmove),
        E(14, memset),
        {"sysclib", 15, "bcmp", k_memcmp},
        E(16, bcopy),
        E(17, bzero),
        E(19, sprintf),
        E(20, strcat),
        E(21, strchr),
        E(22, strcmp),
        E(23, strcpy),
        E(24, strcspn),
        {"sysclib", 25, "index", k_strchr},
        {"sysclib", 26, "rindex", k_strrchr},
        E(27, strlen),
        E(28, strncat),
        E(29, strncmp),
        E(30, strncpy),
        E(31, strpbrk),
        E(32, strrchr),
        E(33, strspn),
        E(34, strstr),
        {"sysclib", 36, "strtol", k_strtoul},
        E(38, strtoul),
        {"sysclib", 40, "wmemcopy", k_memmove},
        E(42, vsprintf),
#undef E
#define E(ordinal, name) {"ioman", ordinal, #name, io_##name}
        E(4, open),
        E(5, close),
        E(6, read),
        E(7, write),
        E(8, lseek),
#undef E
    };
    for (size_t i = 0; i < sizeof table / sizeof *table; i++)
        host_add(s, table[i].lib, table[i].ordinal, table[i].name, table[i].fn);
}
