/*
 * _native_parse.c: optional CPython-API parser and built-in extractors for
 * conventiondrift (CON-59 Slice 2B).
 *
 * The extension parses a certified ASCII subset of Python into a compact
 * arena AST (tagged node kinds, 1-based lines and UTF-8 byte column offsets)
 * and runs the exact built-in checker extractors, main-guard span detection
 * and CPython AST node inventory directly over that arena. It has no file,
 * network or code-execution access. Any uncertified grammar, non-ASCII byte,
 * escape/encoding edge or allocation cap returns None so walk.py falls back to
 * ast.parse + the Python/native walker, preserving skip reasons, fault
 * isolation and MemoryError propagation. Real allocation failure raises
 * MemoryError.
 */
#define PY_SSIZE_T_CLEAN
#ifndef Py_LIMITED_API
#define Py_LIMITED_API 0x030B0000
#endif
#include <Python.h>

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef enum {
    NK_Module,
    NK_FunctionDef, NK_AsyncFunctionDef, NK_ClassDef,
    NK_Return, NK_Delete, NK_Assign, NK_AugAssign, NK_AnnAssign,
    NK_For, NK_AsyncFor, NK_While, NK_If, NK_With, NK_AsyncWith,
    NK_Try, NK_Assert, NK_Import, NK_ImportFrom, NK_Global, NK_Nonlocal,
    NK_Expr, NK_Pass, NK_Break, NK_Continue, NK_Raise,
    NK_BoolOp, NK_NamedExpr, NK_BinOp, NK_UnaryOp, NK_Lambda, NK_IfExp,
    NK_Dict, NK_Set, NK_ListComp, NK_SetComp, NK_DictComp, NK_GeneratorExp,
    NK_Await, NK_Yield, NK_YieldFrom, NK_Compare, NK_Call,
    NK_FormattedValue, NK_JoinedStr, NK_Constant, NK_Attribute,
    NK_Subscript, NK_Starred, NK_Name, NK_List, NK_Tuple, NK_Slice,
    NK_alias, NK_keyword, NK_arg, NK_arguments, NK_comprehension,
    NK_withitem, NK_ExceptHandler,
    NK_Load, NK_Store, NK_Del,
    NK_Add, NK_Sub, NK_Mult, NK_MatMult, NK_Div, NK_Mod, NK_Pow,
    NK_LShift, NK_RShift, NK_BitOr, NK_BitXor, NK_BitAnd, NK_FloorDiv,
    NK_Invert, NK_Not, NK_UAdd, NK_USub,
    NK_And, NK_Or,
    NK_Eq, NK_NotEq, NK_Lt, NK_LtE, NK_Gt, NK_GtE, NK_Is, NK_IsNot,
    NK_In, NK_NotIn
} NodeKind;

/* Constant value families; exact Python types matter to the money extractor. */
enum {
    CONST_NONE = 0, CONST_BOOL, CONST_INT, CONST_FLOAT, CONST_STR,
    CONST_BYTES, CONST_ELLIPSIS, CONST_OTHER
};
/* String/bytes token flags. */
enum { STR_BYTES = 1, STR_FSTRING = 2, STR_RAW = 4, STR_TRIPLE = 8 };

typedef struct Node Node;
typedef struct { Node **items; uint32_t len; } NodeList;
typedef struct {
    NodeList posonlyargs, args, kwonlyargs, kw_defaults, defaults;
    Node *vararg, *kwarg;
} ArgsPayload;
typedef struct { NodeList l1, l2, l3, l4; } FourLists;

struct Node {
    NodeKind kind;
    uint8_t flags;       /* constant family / string kind / small flags */
    uint16_t aux;        /* operator kind or small metadata */
    uint32_t line;       /* 1-based; 0 for nodes without a location */
    uint32_t col;        /* 0-based UTF-8 byte offset in the line */
    uint32_t end_line;   /* inclusive last source line */
    const char *text;    /* slice into the input bytes (name/attr/module) */
    uint32_t text_len;
    const char *text2;   /* second name/slice (alias asname) */
    uint32_t text2_len;
    union {
        struct {
            NodeList list;   /* primary variable child list */
            NodeList list2;  /* secondary list (defaults/decorators/keys/...) */
            Node *a, *b, *c, *d;
        } x;
        struct { NodeList l1, l2, l3, l4; } four;
        struct { ArgsPayload *args; } args;
        long long ival;
        double fval;
    } u;
};

#define NA(n) ((n)->u.x.a)
#define NB(n) ((n)->u.x.b)
#define NC(n) ((n)->u.x.c)
#define ND(n) ((n)->u.x.d)
#define NLIST(n) ((n)->u.x.list)
#define NLIST2(n) ((n)->u.x.list2)

#define NODE_LIMIT 1500000u
#define DEPTH_LIMIT 180

typedef struct ArenaBlock {
    struct ArenaBlock *next;
    size_t used, cap;
    Node nodes[];
} ArenaBlock;

typedef union {
    void *p;
    double d;
    long long ll;
    long double ld;
} ArenaAlign;

typedef struct BufBlock {
    struct BufBlock *next;
    size_t used, cap;
    unsigned char *data;
} BufBlock;

typedef struct {
    ArenaBlock *nodes_head;
    BufBlock *buf_head;
    uint32_t node_count;
    int status; /* 0 ok, 1 cap exceeded (fallback), 2 out of memory */
} Arena;

static Node *arena_node(Arena *a, NodeKind kind, uint32_t line, uint32_t col)
{
    ArenaBlock *block = a->nodes_head;
    Node *n;
    if (a->status == 2) {
        return NULL;
    }
    if (a->node_count >= NODE_LIMIT) {
        a->status = 1;
        return NULL;
    }
    if (block == NULL || block->used == block->cap) {
        size_t cap = 4096;
        ArenaBlock *fresh = (ArenaBlock *)malloc(sizeof(ArenaBlock) + cap * sizeof(Node));
        if (fresh == NULL) {
            a->status = 2;
            return NULL;
        }
        fresh->next = a->nodes_head;
        fresh->used = 0;
        fresh->cap = cap;
        a->nodes_head = fresh;
        block = fresh;
    }
    n = &block->nodes[block->used++];
    memset(n, 0, sizeof(*n));
    n->kind = kind;
    n->line = line;
    n->col = col;
    n->end_line = line;
    a->node_count++;
    return n;
}

static void *arena_bytes(Arena *a, size_t size)
{
    BufBlock *block = a->buf_head;
    const size_t align = sizeof(ArenaAlign);
    size_t start, pad;
    void *ptr;
    if (a->status == 2) {
        return NULL;
    }
    if (size == 0) {
        size = 1;
    }
    start = block != NULL ? block->used : 0;
    pad = (align - (start % align)) % align;
    if (block == NULL || block->cap < start + pad || block->cap - (start + pad) < size) {
        size_t cap = size > 65536 ? size : 65536;
        size_t mis;
        uintptr_t raw;
        BufBlock *fresh = (BufBlock *)malloc(sizeof(BufBlock) + align + cap);
        if (fresh == NULL) {
            a->status = 2;
            return NULL;
        }
        raw = (uintptr_t)(fresh + 1);
        mis = (size_t)(raw % align);
        if (mis != 0) {
            raw += align - mis;
        }
        fresh->next = a->buf_head;
        fresh->used = 0;
        fresh->cap = cap;
        fresh->data = (unsigned char *)raw;
        a->buf_head = fresh;
        block = fresh;
        start = 0;
        pad = 0;
    }
    ptr = block->data + start + pad;
    block->used = start + pad + size;
    return ptr;
}

static void arena_free(Arena *a)
{
    ArenaBlock *nb = a->nodes_head;
    BufBlock *bb = a->buf_head;
    while (nb != NULL) {
        ArenaBlock *next = nb->next;
        free(nb);
        nb = next;
    }
    while (bb != NULL) {
        BufBlock *next = bb->next;
        free(bb);
        bb = next;
    }
    memset(a, 0, sizeof(*a));
}

/* ---- temporary growable child vectors ---------------------------------- */
typedef struct { Node **items; uint32_t len, cap; } NodeVec;

static int vec_push(Arena *a, NodeVec *v, Node *n)
{
    if (v->len == v->cap) {
        uint32_t cap = v->cap ? v->cap * 2 : 4;
        Node **next;
        if (cap > 1000000u) {
            a->status = 1;
            return 0;
        }
        next = (Node **)realloc(v->items, (size_t)cap * sizeof(Node *));
        if (next == NULL) {
            a->status = 2;
            return 0;
        }
        v->items = next;
        v->cap = cap;
    }
    v->items[v->len++] = n;
    return 1;
}

static NodeList vec_finish(Arena *a, NodeVec *v)
{
    NodeList out = { NULL, 0 };
    out.len = v->len;
    if (v->len > 0) {
        out.items = (Node **)arena_bytes(a, (size_t)v->len * sizeof(Node *));
        if (out.items != NULL) {
            memcpy(out.items, v->items, (size_t)v->len * sizeof(Node *));
        }
    }
    free(v->items);
    v->items = NULL;
    v->len = v->cap = 0;
    return out;
}

static NodeList list_from(Arena *a, NodeVec *items)
{
    return vec_finish(a, items);
}


static void set_end(Node *n, uint32_t end_line)
{
    if (n != NULL) {
        n->end_line = end_line;
    }
}


/* ---- lexer -------------------------------------------------------------- */
enum { TK_EOF, TK_NEWLINE, TK_INDENT, TK_DEDENT, TK_NAME, TK_NUMBER,
       TK_STRING, TK_FSTRING, TK_OP };

/* Operator token ids. */
enum {
    OP_LPAR = 1, OP_RPAR, OP_LBRACK, OP_RBRACK, OP_LCURL, OP_RCURL,
    OP_COLON, OP_COMMA, OP_SEMI, OP_DOT, OP_ELLIPSIS, OP_ARROW,
    OP_PLUS, OP_MINUS, OP_STAR, OP_SLASH, OP_DSLASH, OP_PERCENT,
    OP_AT, OP_DSTAR, OP_TILDE, OP_AMP, OP_PIPE, OP_CARET, OP_LSHIFT,
    OP_RSHIFT, OP_EQ, OP_EQEQ, OP_NE, OP_LT, OP_LE, OP_GT, OP_GE,
    OP_ASSIGN, OP_WALRUS, OP_PLUSEQ, OP_MINUSEQ, OP_STAREQ, OP_SLASHEQ,
    OP_DSLASHEQ, OP_PERCENTEQ, OP_ATEQ, OP_AMPEQ, OP_PIPEEQ, OP_CARETEQ,
    OP_LSHIFTEQ, OP_RSHIFTEQ, OP_DSREQ, OP_NOT
};

typedef struct {
    uint8_t type;
    uint8_t flags;   /* string flags / number family */
    uint8_t prefix_len, quote_len;
    uint16_t op;
    uint32_t line, col, end_line;
    const char *start; /* for NAME/STRING/FSTRING: content start (STRING/FSTRING) or identifier */
    uint32_t len;
} Token;

typedef struct {
    const char *src;
    size_t len, pos;
    uint32_t line, col;
    int paren_depth;
    int at_line_start;
    int indent_stack[256];
    int indent_top;
    int logical_has_tokens;
    int status; /* 0 ok, 1 unsupported/lex error, 2 oom */
    Arena *arena;
    Token *tokens;
    size_t ntokens, cap;
} Lexer;

static int lex_feeds(Lexer *lx, Token t)
{
    if (lx->ntokens == lx->cap) {
        size_t cap = lx->cap ? lx->cap * 2 : 256;
        Token *next = (Token *)realloc(lx->tokens, cap * sizeof(Token));
        if (next == NULL) {
            lx->status = 2;
            return 0;
        }
        lx->tokens = next;
        lx->cap = cap;
    }
    lx->tokens[lx->ntokens++] = t;
    return 1;
}

static Token lex_tok(Lexer *lx, uint8_t type, uint32_t line, uint32_t col)
{
    Token t;
    memset(&t, 0, sizeof(t));
    t.type = type;
    t.line = line;
    t.col = col;
    t.end_line = line;
    t.start = lx->src + lx->pos;
    t.len = 0;
    return t;
}

static int lex_emit_simple(Lexer *lx, uint8_t type, uint16_t op, uint32_t line, uint32_t col)
{
    Token t = lex_tok(lx, type, line, col);
    t.op = op;
    if (!lex_feeds(lx, t)) {
        return 0;
    }
    if (type != TK_NEWLINE && type != TK_INDENT && type != TK_DEDENT) {
        lx->logical_has_tokens = 1;
    }
    return 1;
}

static int is_ident_start(unsigned char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

static int is_ident_char(unsigned char c)
{
    return is_ident_start(c) || (c >= '0' && c <= '9');
}

static int is_digit(unsigned char c) { return c >= '0' && c <= '9'; }

/* Match an operator at lx->pos; returns length or 0. */
static int lex_match_op(const char *s, size_t len, size_t pos, uint16_t *op)
{
    size_t rem = len - pos;
    const char *p = s + pos;
#define M(lit, code) do { if (rem >= sizeof(lit) - 1 && memcmp(p, lit, sizeof(lit) - 1) == 0) { *op = code; return (int)(sizeof(lit) - 1); } } while (0)
    M("**=", OP_DSREQ);
    M("//=", OP_DSLASHEQ);
    M("<<=", OP_LSHIFTEQ);
    M(">>=", OP_RSHIFTEQ);
    M("...", OP_ELLIPSIS);
    M("->", OP_ARROW);
    M(":=", OP_WALRUS);
    M("==", OP_EQEQ); M("!=", OP_NE); M("<=", OP_LE); M(">=", OP_GE);
    M("<<", OP_LSHIFT); M(">>", OP_RSHIFT); M("**", OP_DSTAR); M("//", OP_DSLASH);
    M("+=", OP_PLUSEQ); M("-=", OP_MINUSEQ); M("*=", OP_STAREQ); M("/=", OP_SLASHEQ);
    M("%=", OP_PERCENTEQ); M("@=", OP_ATEQ); M("&=", OP_AMPEQ); M("|=", OP_PIPEEQ);
    M("^=", OP_CARETEQ);
#undef M
    if (rem == 0) {
        return 0;
    }
    switch (p[0]) {
    case '(': *op = OP_LPAR; return 1;
    case ')': *op = OP_RPAR; return 1;
    case '[': *op = OP_LBRACK; return 1;
    case ']': *op = OP_RBRACK; return 1;
    case '{': *op = OP_LCURL; return 1;
    case '}': *op = OP_RCURL; return 1;
    case ':': *op = OP_COLON; return 1;
    case ',': *op = OP_COMMA; return 1;
    case ';': *op = OP_SEMI; return 1;
    case '.': *op = OP_DOT; return 1;
    case '+': *op = OP_PLUS; return 1;
    case '-': *op = OP_MINUS; return 1;
    case '*': *op = OP_STAR; return 1;
    case '/': *op = OP_SLASH; return 1;
    case '%': *op = OP_PERCENT; return 1;
    case '@': *op = OP_AT; return 1;
    case '~': *op = OP_TILDE; return 1;
    case '&': *op = OP_AMP; return 1;
    case '|': *op = OP_PIPE; return 1;
    case '^': *op = OP_CARET; return 1;
    case '<': *op = OP_LT; return 1;
    case '>': *op = OP_GT; return 1;
    case '=': *op = OP_ASSIGN; return 1;
    default: return 0;
    }
}

static int is_valid_string_prefix(const char *s, int n, int *flags)
{
    char buf[8];
    int i;
    if (n == 0) {
        *flags = 0;
        return 1;
    }
    if (n > 2) {
        return 0;
    }
    for (i = 0; i < n; i++) {
        char c = s[i];
        if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
        buf[i] = c;
    }
    buf[n] = 0;
    if (strcmp(buf, "r") == 0) { *flags = STR_RAW; return 1; }
    if (strcmp(buf, "u") == 0) { *flags = 0; return 1; }
    if (strcmp(buf, "b") == 0) { *flags = STR_BYTES | STR_RAW; return 1; }
    if (strcmp(buf, "f") == 0) { *flags = STR_FSTRING; return 1; }
    if (strcmp(buf, "rb") == 0 || strcmp(buf, "br") == 0) { *flags = STR_BYTES | STR_RAW; return 1; }
    if (strcmp(buf, "fr") == 0 || strcmp(buf, "rf") == 0) { *flags = STR_FSTRING | STR_RAW; return 1; }
    return 0;
}

static int lex_scan_string(Lexer *lx, const char *prefix_start, int prefix_len,
                           int flags, uint32_t start_line, uint32_t start_col)
{
    char quote;
    int triple = 0;
    size_t content_start, i;
    uint32_t line = start_line, col = start_col + (uint32_t)prefix_len;
    Token t;
    lx->pos = (size_t)(prefix_start - lx->src) + (size_t)prefix_len;
    if (lx->pos >= lx->len) {
        lx->status = 1;
        return 0;
    }
    quote = lx->src[lx->pos];
    if (quote != '\'' && quote != '"') {
        lx->status = 1;
        return 0;
    }
    if (lx->pos + 2 < lx->len && lx->src[lx->pos + 1] == quote &&
        lx->src[lx->pos + 2] == quote) {
        triple = 1;
        lx->pos += 3;
        col += 3;
        flags |= STR_TRIPLE;
    } else {
        lx->pos += 1;
        col += 1;
    }
    content_start = lx->pos;
    for (;;) {
        if (lx->pos >= lx->len) {
            lx->status = 1;
            return 0;
        }
        {
            char c = lx->src[lx->pos];
            if (c == '\\') {
                /* Escape/coding-cookie edge stays on the exact Python fallback. */
                lx->status = 1;
                return 0;
            }
            if (c == quote) {
                if (!triple) {
                    i = lx->pos;
                    break;
                }
                if (lx->pos + 2 < lx->len && lx->src[lx->pos + 1] == quote &&
                    lx->src[lx->pos + 2] == quote) {
                    i = lx->pos;
                    break;
                }
            }
            if (c == '\n') {
                if (!triple) {
                    lx->status = 1;
                    return 0;
                }
                if (flags & STR_FSTRING) {
                    /* Multiline f-string expressions are not certified. */
                    lx->status = 1;
                    return 0;
                }
                lx->pos++;
                line++;
                col = 0;
                continue;
            }
            if (c == '\r') {
                lx->status = 1;
                return 0;
            }
            lx->pos++;
            col++;
        }
    }
    memset(&t, 0, sizeof(t));
    t.type = (flags & STR_FSTRING) ? TK_FSTRING : TK_STRING;
    t.flags = (uint8_t)flags;
    t.line = start_line;
    t.col = start_col;
    t.end_line = line;
    t.prefix_len = (uint8_t)prefix_len;
    t.quote_len = (uint8_t)(triple ? 3 : 1);
    t.start = lx->src + content_start;
    t.len = (uint32_t)(i - content_start);
    lx->pos = i + (triple ? 3u : 1u);
    col += (uint32_t)(triple ? 3 : 1);
    lx->line = line;
    lx->col = col;
    if (!lex_feeds(lx, t)) {
        return 0;
    }
    lx->logical_has_tokens = 1;
    return 1;
}

static int lex_scan_number(Lexer *lx, uint32_t line, uint32_t col)
{
    const char *s = lx->src;
    size_t start = lx->pos, p = start;
    int is_float = 0;
    int base = 10;
    Token t;
    if (s[p] == '0' && p + 1 < lx->len && (s[p + 1] == 'x' || s[p + 1] == 'X' ||
        s[p + 1] == 'o' || s[p + 1] == 'O' || s[p + 1] == 'b' || s[p + 1] == 'B')) {
        char c = s[p + 1];
        base = (c == 'x' || c == 'X') ? 16 : (c == 'o' || c == 'O') ? 8 : 2;
        p += 2;
        {
            size_t digits = p;
            while (p < lx->len) {
                unsigned char d = (unsigned char)s[p];
                int ok = (base == 16 && ((d >= '0' && d <= '9') || (d >= 'a' && d <= 'f') || (d >= 'A' && d <= 'F'))) ||
                         (base == 8 && d >= '0' && d <= '7') ||
                         (base == 2 && (d == '0' || d == '1'));
                if (!ok) break;
                p++;
            }
            if (p == digits || (p < lx->len && (is_ident_char((unsigned char)s[p]) || s[p] == '_'))) {
                lx->status = 1;
                return 0;
            }
        }
    } else {
        size_t digits = p;
        if (s[p] == '.') {
            is_float = 1;
            p++;
            if (p >= lx->len || !is_digit((unsigned char)s[p])) {
                lx->status = 1;
                return 0;
            }
            while (p < lx->len && is_digit((unsigned char)s[p])) p++;
        } else {
            while (p < lx->len && is_digit((unsigned char)s[p])) p++;
            if (p < lx->len && s[p] == '.') {
                is_float = 1;
                p++;
                while (p < lx->len && is_digit((unsigned char)s[p])) p++;
            }
            if (p < lx->len && (s[p] == 'e' || s[p] == 'E')) {
                size_t exp = p + 1;
                is_float = 1;
                if (exp < lx->len && (s[exp] == '+' || s[exp] == '-')) exp++;
                if (exp >= lx->len || !is_digit((unsigned char)s[exp])) {
                    lx->status = 1;
                    return 0;
                }
                p = exp;
                while (p < lx->len && is_digit((unsigned char)s[p])) p++;
            }
            if (p < lx->len && (s[p] == '_' || is_ident_char((unsigned char)s[p]))) {
                /* Underscores / complex / invalid numeric suffix use Python fallback. */
                lx->status = 1;
                return 0;
            }
            if (!is_float && s[digits] == '0' && p - digits > 1) {
                lx->status = 1; /* leading-zero decimal: let Python reject or accept */
                return 0;
            }
        }
    }
    memset(&t, 0, sizeof(t));
    t.type = TK_NUMBER;
    t.flags = is_float ? CONST_FLOAT : CONST_INT;
    t.line = line;
    t.col = col;
    t.end_line = line;
    t.start = s + start;
    t.len = (uint32_t)(p - start);
    lx->pos = p;
    lx->col = col + (uint32_t)(p - start);
    if (!lex_feeds(lx, t)) return 0;
    lx->logical_has_tokens = 1;
    return 1;
}


static int tokenize(const char *src, size_t len, Arena *arena, Lexer *lx)
{
    memset(lx, 0, sizeof(*lx));
    lx->src = src;
    lx->len = len;
    lx->line = 1;
    lx->col = 0;
    lx->at_line_start = 1;
    lx->indent_stack[0] = 0;
    lx->indent_top = 0;
    lx->arena = arena;
    while (lx->pos < lx->len && lx->status == 0) {
        unsigned char c = (unsigned char)lx->src[lx->pos];
        if (lx->at_line_start && lx->paren_depth == 0) {
            size_t p = lx->pos;
            int indent = 0;
            uint32_t line = lx->line;
            while (p < lx->len && (lx->src[p] == ' ' || lx->src[p] == '\t' ||
                                   lx->src[p] == '\f')) {
                if (lx->src[p] == '\t') {
                    lx->status = 1; /* tab indentation uses Python fallback */
                    return 0;
                }
                if (lx->src[p] == ' ') indent++;
                p++;
            }
            if (p >= lx->len) {
                lx->pos = p;
                lx->col = (uint32_t)indent;
                break;
            }
            if (lx->src[p] == '\n' || lx->src[p] == '\r' || lx->src[p] == '#') {
                if (lx->src[p] == '#') {
                    while (p < lx->len && lx->src[p] != '\n' && lx->src[p] != '\r') p++;
                }
                if (p < lx->len && lx->src[p] == '\r') {
                    if (p + 1 >= lx->len || lx->src[p + 1] != '\n') {
                        lx->status = 1;
                        return 0;
                    }
                    p += 2;
                } else if (p < lx->len && lx->src[p] == '\n') {
                    p++;
                }
                lx->line++;
                lx->col = 0;
                lx->pos = p;
                continue;
            }
            lx->pos = p;
            lx->col = (uint32_t)indent;
            if (indent > lx->indent_stack[lx->indent_top]) {
                if (lx->indent_top >= 255) {
                    lx->status = 1;
                    return 0;
                }
                lx->indent_stack[++lx->indent_top] = indent;
                if (!lex_emit_simple(lx, TK_INDENT, 0, line, 0)) return 0;
            } else if (indent < lx->indent_stack[lx->indent_top]) {
                while (lx->indent_top > 0 && indent < lx->indent_stack[lx->indent_top]) {
                    lx->indent_top--;
                    if (!lex_emit_simple(lx, TK_DEDENT, 0, line, 0)) return 0;
                }
                if (indent != lx->indent_stack[lx->indent_top]) {
                    lx->status = 1;
                    return 0;
                }
            }
            lx->at_line_start = 0;
            lx->logical_has_tokens = 0;
            c = (unsigned char)lx->src[lx->pos];
        }
        if (c == ' ' || c == '\t' || c == '\f') {
            lx->pos++;
            lx->col++;
            continue;
        }
        if (c == '#') {
            while (lx->pos < lx->len && lx->src[lx->pos] != '\n' && lx->src[lx->pos] != '\r') {
                lx->pos++;
                lx->col++;
            }
            continue;
        }
        if (c == '\\') {
            /* Explicit continuations / escape edges keep the exact Python lexer path. */
            lx->status = 1;
            return 0;
        }
        if (c == '\n' || c == '\r') {
            uint32_t line = lx->line;
            if (c == '\r') {
                if (lx->pos + 1 >= lx->len || lx->src[lx->pos + 1] != '\n') {
                    lx->status = 1;
                    return 0;
                }
                lx->pos += 2;
            } else {
                lx->pos++;
            }
            lx->line++;
            lx->col = 0;
            if (lx->paren_depth == 0) {
                if (lx->logical_has_tokens) {
                    Token t = lex_tok(lx, TK_NEWLINE, line, 0);
                    t.end_line = line;
                    if (!lex_feeds(lx, t)) return 0;
                    lx->logical_has_tokens = 0;
                }
                lx->at_line_start = 1;
            }
            continue;
        }
        if (is_ident_start(c)) {
            size_t start = lx->pos;
            uint32_t line = lx->line, col = lx->col;
            size_t p = start + 1;
            int sflags = 0;
            while (p < lx->len && is_ident_char((unsigned char)lx->src[p])) p++;
            if (p < lx->len && (lx->src[p] == '\'' || lx->src[p] == '"') &&
                is_valid_string_prefix(lx->src + start, (int)(p - start), &sflags)) {
                if (!lex_scan_string(lx, lx->src + start, (int)(p - start), sflags, line, col)) {
                    return 0;
                }
                continue;
            }
            {
                Token t;
                memset(&t, 0, sizeof(t));
                t.type = TK_NAME;
                t.line = line;
                t.col = col;
                t.end_line = line;
                t.start = lx->src + start;
                t.len = (uint32_t)(p - start);
                lx->pos = p;
                lx->col = col + (uint32_t)(p - start);
                if (!lex_feeds(lx, t)) return 0;
                lx->logical_has_tokens = 1;
            }
            continue;
        }
        if (is_digit(c) || (c == '.' && lx->pos + 1 < lx->len &&
                            is_digit((unsigned char)lx->src[lx->pos + 1]))) {
            if (!lex_scan_number(lx, lx->line, lx->col)) return 0;
            continue;
        }
        if (c == '\'' || c == '"') {
            size_t start = lx->pos;
            uint32_t line = lx->line, col = lx->col;
            if (!lex_scan_string(lx, lx->src + start, 0, 0, line, col)) return 0;
            continue;
        }
        {
            uint16_t op = 0;
            int n = lex_match_op(lx->src, lx->len, lx->pos, &op);
            uint32_t line = lx->line, col = lx->col;
            if (n <= 0) {
                lx->status = 1;
                return 0;
            }
            if (op == OP_LPAR || op == OP_LBRACK || op == OP_LCURL) lx->paren_depth++;
            else if (op == OP_RPAR || op == OP_RBRACK || op == OP_RCURL) {
                if (lx->paren_depth == 0) {
                    lx->status = 1;
                    return 0;
                }
                lx->paren_depth--;
            }
            if (!lex_emit_simple(lx, TK_OP, op, line, col)) return 0;
            lx->pos += (size_t)n;
            lx->col = col + (uint32_t)n;
        }
    }
    if (lx->status != 0) return 0;
    if (lx->indent_top != 0) {
        uint32_t line = lx->line;
        while (lx->indent_top > 0) {
            lx->indent_top--;
            if (!lex_emit_simple(lx, TK_DEDENT, 0, line, 0)) return 0;
        }
    }
    {
        Token t;
        memset(&t, 0, sizeof(t));
        t.type = TK_EOF;
        t.line = lx->line;
        t.col = lx->col;
        t.end_line = lx->line;
        if (!lex_feeds(lx, t)) return 0;
    }
    return 1;
}

/* ---- parser ------------------------------------------------------------- */
typedef struct {
    Arena *arena;
    Token *tokens;
    size_t ntokens, pos;
    int failed;
    int depth;
    int func_depth;
    int in_async;
    int loop_depth;
    uint32_t last_end_line;
} Parser;

static Token *cur_tok(Parser *p) { return &p->tokens[p->pos]; }
static Token *peek_tok(Parser *p, size_t ahead)
{
    size_t i = p->pos + ahead;
    if (i >= p->ntokens) i = p->ntokens - 1;
    return &p->tokens[i];
}
static int tok_is_op(const Token *t, uint16_t op) { return t->type == TK_OP && t->op == op; }
static int tok_is_name(const Token *t, const char *lit)
{
    size_t n = strlen(lit);
    return t->type == TK_NAME && t->len == n && memcmp(t->start, lit, n) == 0;
}
static int at_op(Parser *p, uint16_t op) { return tok_is_op(cur_tok(p), op); }
static int at_kw(Parser *p, const char *kw) { return tok_is_name(cur_tok(p), kw); }
static int at_name(Parser *p) { return cur_tok(p)->type == TK_NAME; }
static Token *advance(Parser *p)
{
    Token *t = cur_tok(p);
    if (t->type != TK_EOF) p->pos++;
    p->last_end_line = t->end_line;
    return t;
}
static int match_op(Parser *p, uint16_t op)
{
    if (at_op(p, op)) { advance(p); return 1; }
    return 0;
}
static int expect_op(Parser *p, uint16_t op)
{
    if (!match_op(p, op)) { p->failed = 1; return 0; }
    return 1;
}
static int match_kw(Parser *p, const char *kw)
{
    if (at_kw(p, kw)) { advance(p); return 1; }
    return 0;
}
static int expect_kw(Parser *p, const char *kw)
{
    if (!match_kw(p, kw)) { p->failed = 1; return 0; }
    return 1;
}
static int is_keyword(const char *s, size_t n)
{
    static const char *kw[] = {
        "False","None","True","and","as","assert","async","await","break",
        "class","continue","def","del","elif","else","except","finally",
        "for","from","global","if","import","in","is","lambda","nonlocal",
        "not","or","pass","raise","return","try","while","with","yield"
    };
    size_t i;
    for (i = 0; i < sizeof(kw) / sizeof(kw[0]); i++) {
        if (strlen(kw[i]) == n && memcmp(s, kw[i], n) == 0) return 1;
    }
    return 0;
}
static Token *expect_ident(Parser *p)
{
    Token *t = cur_tok(p);
    if (t->type != TK_NAME || is_keyword(t->start, t->len)) {
        p->failed = 1;
        return NULL;
    }
    return advance(p);
}
static Node *pnode(Parser *p, NodeKind kind, uint32_t line, uint32_t col)
{
    Node *n = arena_node(p->arena, kind, line, col);
    if (n == NULL) p->failed = 1;
    return n;
}
static Node *pop_node(Parser *p, NodeKind kind, Token *t)
{
    Node *n = pnode(p, kind, t->line, t->col);
    if (n != NULL) n->end_line = p->last_end_line;
    return n;
}
static int p_enter(Parser *p)
{
    if (++p->depth > DEPTH_LIMIT) {
        p->failed = 1;
        return 0;
    }
    return 1;
}
static void p_leave(Parser *p) { p->depth--; }
static void p_fail(Parser *p) { p->failed = 1; }

static Node *op_leaf(Parser *p, NodeKind kind)
{
    return arena_node(p->arena, kind, 0, 0);
}
static Node *ctx_leaf(Parser *p, NodeKind kind)
{
    return arena_node(p->arena, kind, 0, 0);
}
static Node *const_node(Parser *p, uint32_t line, uint32_t col, uint8_t family,
                        const char *text, uint32_t text_len)
{
    Node *n = pnode(p, NK_Constant, line, col);
    if (n == NULL) return NULL;
    n->flags = family;
    n->text = text;
    n->text_len = text_len;
    return n;
}
static Node *name_node(Parser *p, Token *t, int store)
{
    Node *n = pnode(p, NK_Name, t->line, t->col);
    Node *ctx;
    if (n == NULL) return NULL;
    n->text = t->start;
    n->text_len = t->len;
    ctx = ctx_leaf(p, store ? NK_Store : NK_Load);
    if (ctx == NULL) return NULL;
    NA(n) = ctx;
    return n;
}
/* Text copies in the arena for dotted names assembled from several tokens. */
static Node *alias_node(Parser *p, Token *first, const char *name, size_t nlen,
                        const Token *asname)
{
    Node *n = pnode(p, NK_alias, first->line, first->col);
    if (n == NULL) return NULL;
    n->text = name;
    n->text_len = (uint32_t)nlen;
    if (asname != NULL) {
        n->text2 = asname->start;
        n->text2_len = asname->len;
    }
    return n;
}

/* Forward declarations. */
static int parse_item(Parser *p, NodeVec *out);
static int parse_suite(Parser *p, NodeList *out, uint32_t *end_line);
static int parse_simple_stmt_line(Parser *p, NodeVec *out);
static int parse_compound(Parser *p, NodeVec *out);
static Node *parse_exprlist(Parser *p);
static Node *parse_expr(Parser *p);
static Node *parse_star_expr(Parser *p);
static Node *parse_or(Parser *p);
static Node *parse_and(Parser *p);
static Node *parse_not(Parser *p);
static Node *parse_compare(Parser *p);
static Node *parse_factor(Parser *p);
static Node *parse_power(Parser *p);
static int set_context(Parser *p, Node *n, NodeKind ctx_kind);
static Node *parse_fstring(Parser *p, Token *t);

/* ---- f-strings (certified simple replacement fields, no spec/conversion) */
static Node *parse_fstring(Parser *p, Token *t)
{
    uint32_t base_col = t->col + t->prefix_len + t->quote_len;
    const char *s = t->start;
    uint32_t len = t->len, i = 0;
    NodeVec values = { NULL, 0, 0 };
    uint32_t lit_start = 0, lit_len = 0;
    Node *joined = pnode(p, NK_JoinedStr, t->line, t->col);
    if (joined == NULL) return NULL;
    while (i < len) {
        char c = s[i];
        if (c == '{' && i + 1 < len && s[i + 1] == '{') {
            if (lit_len == 0) lit_start = i;
            lit_len += 1;
            i += 2;
            continue;
        }
        if (c == '}' && i + 1 < len && s[i + 1] == '}') {
            if (lit_len == 0) lit_start = i;
            lit_len += 1;
            i += 2;
            continue;
        }
        if (c == '}') { p_fail(p); goto done; }
        if (c == '{') {
            uint32_t expr_start, j, expr_len;
            Node *fv;
            if (lit_len > 0) {
                Node *lit = const_node(p, t->line, t->col, CONST_STR, s + lit_start, lit_len);
                if (lit == NULL || !vec_push(p->arena, &values, lit)) goto done;
                lit_len = 0;
            }
            expr_start = i + 1;
            j = expr_start;
            while (j < len && s[j] != '}') {
                if (s[j] == '{' || s[j] == '\n' || s[j] == '\r' ||
                    s[j] == '\'' || s[j] == '"' || s[j] == '#' || s[j] == '\\' ||
                    s[j] == '!' || s[j] == ':') {
                    p_fail(p);
                    goto done;
                }
                j++;
            }
            if (j >= len) { p_fail(p); goto done; }
            expr_len = j - expr_start;
            if (expr_len == 0) { p_fail(p); goto done; }
            {
                Lexer sub_lx;
                Parser sub;
                Token *sub_toks;
                size_t sub_count;
                Node *val;
                if (!tokenize(s + expr_start, expr_len, p->arena, &sub_lx)) {
                    free(sub_lx.tokens);
                    if (p->arena->status == 2) p->failed = 1;
                    else p_fail(p);
                    goto done;
                }
                if (sub_lx.ntokens == 0 || sub_lx.tokens[sub_lx.ntokens - 1].type != TK_EOF) {
                    free(sub_lx.tokens);
                    p_fail(p);
                    goto done;
                }
                sub_toks = sub_lx.tokens;
                sub_count = sub_lx.ntokens;
                for (size_t k = 0; k < sub_count; k++) {
                    sub_toks[k].line = t->line;
                    sub_toks[k].col += base_col + expr_start;
                }
                memset(&sub, 0, sizeof(sub));
                sub.arena = p->arena;
                sub.tokens = sub_toks;
                sub.ntokens = sub_count;
                sub.pos = 0;
                sub.func_depth = p->func_depth;
                sub.in_async = p->in_async;
                sub.loop_depth = p->loop_depth;
                val = parse_expr(&sub);
                if (val == NULL || sub.failed || cur_tok(&sub)->type != TK_EOF) {
                    free(sub_toks);
                    p_fail(p);
                    goto done;
                }
                free(sub_toks);
                fv = pnode(p, NK_FormattedValue, t->line, t->col);
                if (fv == NULL) goto done;
                fv->aux = 0xFFFF;
                NA(fv) = val;
                if (!vec_push(p->arena, &values, fv)) goto done;
            }
            i = j + 1;
            continue;
        }
        if (lit_len == 0) lit_start = i;
        lit_len++;
        i++;
    }
    if (lit_len > 0) {
        Node *lit = const_node(p, t->line, t->col, CONST_STR, s + lit_start, lit_len);
        if (lit == NULL || !vec_push(p->arena, &values, lit)) goto done;
    }
    joined->u.x.list = list_from(p->arena, &values);
    set_end(joined, t->end_line);
    return joined;
done:
    free(values.items);
    return NULL;
}

/* ---- expression parser -------------------------------------------------- */
static Node *parse_primary(Parser *p);
static Node *parse_bitor(Parser *p);
static Node *parse_target_list(Parser *p);

static Node *binop(Parser *p, NodeKind kind, Node *left, Node *op, Node *right)
{
    Node *n = pnode(p, kind, left ? left->line : 0, left ? left->col : 0);
    if (n == NULL) return NULL;
    NA(n) = left; NB(n) = op; NC(n) = right;
    return n;
}

static int parse_comp_clauses(Parser *p, Node *owner, NodeList *out)
{
    NodeVec gens = { NULL, 0, 0 };
    NodeVec ifs = { NULL, 0, 0 };
    if (!(at_kw(p, "for") || (at_kw(p, "async") && tok_is_name(peek_tok(p, 1), "for")))) {
        p_fail(p);
        return 0;
    }
    while (at_kw(p, "for") || (at_kw(p, "async") && tok_is_name(peek_tok(p, 1), "for"))) {
        int is_async = 0;
        Token *start = cur_tok(p);
        Node *target, *iter, *gen;
        ifs.items = NULL;
        ifs.len = ifs.cap = 0;
        if (match_kw(p, "async")) {
            if (!p->in_async) { p_fail(p); goto fail; }
            is_async = 1;
        }
        if (!expect_kw(p, "for")) goto fail;
        target = parse_target_list(p);
        if (target == NULL || !set_context(p, target, NK_Store)) goto fail;
        if (!expect_kw(p, "in")) goto fail;
        /* Comprehension iterable and filters use disjunction precedence:
         * comparisons, ``in``/``is``, ``not``, ``and`` and ``or`` are valid
         * unparenthesized here; parenthesized conditionals go through primary. */
        iter = parse_or(p);
        if (iter == NULL) goto fail;
        while (match_kw(p, "if")) {
            Node *cond = parse_or(p);
            if (cond == NULL || !vec_push(p->arena, &ifs, cond)) goto fail;
        }
        gen = pnode(p, NK_comprehension, start->line, start->col);
        if (gen == NULL) goto fail;
        NA(gen) = target; NB(gen) = iter;
        gen->flags = (uint8_t)is_async;
        gen->u.x.list = list_from(p->arena, &ifs);
        if (!vec_push(p->arena, &gens, gen)) goto fail;
    }
    *out = list_from(p->arena, &gens);
    (void)owner;
    return 1;
fail:
    free(ifs.items);
    free(gens.items);
    return 0;
}

static Node *parse_call(Parser *p, Node *func)
{
    Token *open = cur_tok(p);
    Node *call;
    NodeVec args = { NULL, 0, 0 }, keywords = { NULL, 0, 0 };
    int seen_kw = 0, seen_dstar = 0;
    if (!expect_op(p, OP_LPAR)) return NULL;
    if (!at_op(p, OP_RPAR)) {
        for (;;) {
            if (at_op(p, OP_STAR)) {
                Token *st = advance(p);
                Node *val = parse_expr(p);
                Node *star = pnode(p, NK_Starred, st->line, st->col);
                Node *ctx = ctx_leaf(p, NK_Load);
                if (val == NULL || star == NULL || ctx == NULL) goto fail;
                NA(star) = val; NB(star) = ctx;
                if (!vec_push(p->arena, &args, star)) goto fail;
            } else if (at_op(p, OP_DSTAR)) {
                Token *st = advance(p);
                Node *val = parse_expr(p);
                Node *kw = pnode(p, NK_keyword, st->line, st->col);
                if (val == NULL || kw == NULL) goto fail;
                NA(kw) = val;
                seen_dstar = 1;
                if (!vec_push(p->arena, &keywords, kw)) goto fail;
            } else if (at_name(p) && tok_is_op(peek_tok(p, 1), OP_ASSIGN)) {
                Token *name = expect_ident(p);
                Node *val, *kw;
                size_t k;
                if (name == NULL) goto fail;
                advance(p); /* '=' */
                val = parse_expr(p);
                if (val == NULL) goto fail;
                for (k = 0; k < keywords.len; k++) {
                    Node *old = keywords.items[k];
                    if (old->text != NULL && old->text_len == name->len &&
                        memcmp(old->text, name->start, name->len) == 0) {
                        p_fail(p); goto fail;
                    }
                }
                kw = pnode(p, NK_keyword, name->line, name->col);
                if (kw == NULL) goto fail;
                kw->text = name->start; kw->text_len = name->len;
                NA(kw) = val;
                seen_kw = 1;
                if (!vec_push(p->arena, &keywords, kw)) goto fail;
            } else {
                Node *val;
                if (seen_kw || seen_dstar) { p_fail(p); goto fail; }
                val = parse_expr(p);
                if (val == NULL) goto fail;
                if (!vec_push(p->arena, &args, val)) goto fail;
            }
            if (match_op(p, OP_COMMA)) {
                if (at_op(p, OP_RPAR)) break;
                continue;
            }
            break;
        }
    }
    if (!expect_op(p, OP_RPAR)) goto fail;
    call = pnode(p, NK_Call, func->line, func->col);
    if (call == NULL) goto fail;
    NA(call) = func;
    call->u.x.list = list_from(p->arena, &args);
    call->u.x.list2 = list_from(p->arena, &keywords);
    set_end(call, p->last_end_line);
    (void)open;
    return call;
fail:
    free(args.items);
    free(keywords.items);
    return NULL;
}

static Node *parse_slice_item(Parser *p)
{
    Node *lower = NULL, *upper = NULL, *step = NULL;
    if (!at_op(p, OP_COLON)) {
        lower = parse_expr(p);
        if (lower == NULL) return NULL;
        if (!at_op(p, OP_COLON)) return lower;
    }
    if (!expect_op(p, OP_COLON)) return NULL;
    if (!at_op(p, OP_COLON) && !at_op(p, OP_COMMA) && !at_op(p, OP_RBRACK)) {
        upper = parse_expr(p);
        if (upper == NULL) return NULL;
    }
    if (match_op(p, OP_COLON)) {
        if (!at_op(p, OP_COMMA) && !at_op(p, OP_RBRACK)) {
            step = parse_expr(p);
            if (step == NULL) return NULL;
        }
    }
    {
        Token *t = cur_tok(p);
        Node *sl = pnode(p, NK_Slice, t->line, t->col);
        if (sl == NULL) return NULL;
        NA(sl) = lower; NB(sl) = upper; NC(sl) = step;
        return sl;
    }
}

static Node *parse_subscript(Parser *p, Node *value)
{
    Token *open = cur_tok(p);
    NodeVec items = { NULL, 0, 0 };
    Node *slice;
    if (!expect_op(p, OP_LBRACK)) return NULL;
    if (at_op(p, OP_RBRACK)) { p_fail(p); return NULL; }
    for (;;) {
        Node *item = parse_slice_item(p);
        if (item == NULL) goto fail;
        if (!vec_push(p->arena, &items, item)) goto fail;
        if (match_op(p, OP_COMMA)) {
            if (at_op(p, OP_RBRACK)) break;
            continue;
        }
        break;
    }
    if (!expect_op(p, OP_RBRACK)) goto fail;
    if (items.len == 1) {
        slice = items.items[0];
        free(items.items);
    } else {
        Node *tup = pnode(p, NK_Tuple, open->line, open->col);
        Node *ctx = ctx_leaf(p, NK_Load);
        if (tup == NULL || ctx == NULL) goto fail;
        NA(tup) = ctx;
        tup->u.x.list = list_from(p->arena, &items);
        slice = tup;
    }
    {
        Node *sub = pnode(p, NK_Subscript, value->line, value->col);
        Node *ctx = ctx_leaf(p, NK_Load);
        if (sub == NULL || ctx == NULL) return NULL;
        NA(sub) = value; NB(sub) = slice; NC(sub) = ctx;
        return sub;
    }
fail:
    free(items.items);
    return NULL;
}

static Node *parse_primary(Parser *p)
{
    Node *node;
    int trailers = 0;
    Token *start = cur_tok(p);
    if (!p_enter(p)) return NULL;
    if (at_kw(p, "await")) {
        Token *at = advance(p);
        Node *val;
        if (!p->in_async) { p_fail(p); p_leave(p); return NULL; }
        val = parse_primary(p);
        if (val == NULL) { p_leave(p); return NULL; }
        node = pnode(p, NK_Await, at->line, at->col);
        if (node == NULL) { p_leave(p); return NULL; }
        NA(node) = val;
    } else {
        node = NULL; /* atom is parsed below */
        {
            Token *t = cur_tok(p);
            if (t->type == TK_NAME) {
                if (tok_is_name(t, "True") || tok_is_name(t, "False")) {
                    advance(p);
                    node = const_node(p, t->line, t->col, CONST_BOOL, NULL, 0);
                } else if (tok_is_name(t, "None")) {
                    advance(p);
                    node = const_node(p, t->line, t->col, CONST_NONE, NULL, 0);
                } else if (is_keyword(t->start, t->len)) {
                    p_fail(p);
                } else {
                    advance(p);
                    node = name_node(p, t, 0);
                }
            } else if (t->type == TK_NUMBER) {
                advance(p);
                node = const_node(p, t->line, t->col, t->flags, NULL, 0);
            } else if (t->type == TK_STRING) {
                advance(p);
                if (cur_tok(p)->type == TK_STRING || cur_tok(p)->type == TK_FSTRING) {
                    p_fail(p); /* adjacent/implicit concatenation: Python fallback */
                } else {
                    node = const_node(p, t->line, t->col,
                                      (t->flags & STR_BYTES) ? CONST_BYTES : CONST_STR,
                                      t->start, t->len);
                    if (node != NULL) node->end_line = t->end_line;
                }
            } else if (t->type == TK_FSTRING) {
                advance(p);
                if (cur_tok(p)->type == TK_STRING || cur_tok(p)->type == TK_FSTRING) {
                    p_fail(p);
                } else {
                    node = parse_fstring(p, t);
                }
            } else if (at_op(p, OP_ELLIPSIS)) {
                advance(p);
                node = const_node(p, t->line, t->col, CONST_ELLIPSIS, NULL, 0);
            } else if (at_op(p, OP_LPAR)) {
                Token *lp = advance(p);
                if (match_op(p, OP_RPAR)) {
                    Node *tup = pnode(p, NK_Tuple, lp->line, lp->col);
                    Node *ctx = ctx_leaf(p, NK_Load);
                    if (tup == NULL || ctx == NULL) { p_leave(p); return NULL; }
                    NA(tup) = ctx;
                    node = tup;
                } else {
                    Node *first = parse_star_expr(p);
                    if (first == NULL) { p_leave(p); return NULL; }
                    if (at_kw(p, "for") || (at_kw(p, "async") && tok_is_name(peek_tok(p, 1), "for"))) {
                        NodeList gl;
                        if (!parse_comp_clauses(p, first, &gl)) { p_leave(p); return NULL; }
                        if (!expect_op(p, OP_RPAR)) { p_leave(p); return NULL; }
                        node = pnode(p, NK_GeneratorExp, lp->line, lp->col);
                        if (node == NULL) { p_leave(p); return NULL; }
                        NA(node) = first;
                        node->u.x.list = gl;
                        set_end(node, p->last_end_line);
                    } else if (match_op(p, OP_COMMA)) {
                        NodeVec elts = { NULL, 0, 0 };
                        Node *tup;
                        Node *ctx;
                        if (!vec_push(p->arena, &elts, first)) { free(elts.items); p_leave(p); return NULL; }
                        while (!at_op(p, OP_RPAR)) {
                            Node *item;
                            if (at_kw(p, "yield")) { p_fail(p); free(elts.items); p_leave(p); return NULL; }
                            item = parse_star_expr(p);
                            if (item == NULL || !vec_push(p->arena, &elts, item)) {
                                free(elts.items); p_leave(p); return NULL;
                            }
                            if (!match_op(p, OP_COMMA)) break;
                        }
                        if (!expect_op(p, OP_RPAR)) { free(elts.items); p_leave(p); return NULL; }
                        tup = pnode(p, NK_Tuple, lp->line, lp->col);
                        ctx = ctx_leaf(p, NK_Load);
                        if (tup == NULL || ctx == NULL) { free(elts.items); p_leave(p); return NULL; }
                        NA(tup) = ctx;
                        tup->u.x.list = list_from(p->arena, &elts);
                        set_end(tup, p->last_end_line);
                        node = tup;
                    } else {
                        if (!expect_op(p, OP_RPAR)) { p_leave(p); return NULL; }
                        if (first->kind == NK_Starred) { p_fail(p); p_leave(p); return NULL; }
                        node = first;
                    }
                }
            } else if (at_op(p, OP_LBRACK)) {
                Token *lb = advance(p);
                if (match_op(p, OP_RBRACK)) {
                    Node *ls = pnode(p, NK_List, lb->line, lb->col);
                    Node *ctx = ctx_leaf(p, NK_Load);
                    if (ls == NULL || ctx == NULL) { p_leave(p); return NULL; }
                    NA(ls) = ctx; node = ls;
                } else {
                    Node *first = parse_star_expr(p);
                    if (first == NULL) { p_leave(p); return NULL; }
                    if (at_kw(p, "for") || (at_kw(p, "async") && tok_is_name(peek_tok(p, 1), "for"))) {
                        NodeList gl;
                        if (first->kind == NK_Starred || !parse_comp_clauses(p, first, &gl)) {
                            p_leave(p); return NULL;
                        }
                        if (!expect_op(p, OP_RBRACK)) { p_leave(p); return NULL; }
                        node = pnode(p, NK_ListComp, lb->line, lb->col);
                        if (node == NULL) { p_leave(p); return NULL; }
                        NA(node) = first; node->u.x.list = gl;
                        set_end(node, p->last_end_line);
                    } else {
                        NodeVec elts = { NULL, 0, 0 };
                        Node *ls, *ctx;
                        if (!vec_push(p->arena, &elts, first)) { free(elts.items); p_leave(p); return NULL; }
                        while (match_op(p, OP_COMMA)) {
                            Node *item;
                            if (at_op(p, OP_RBRACK)) break;
                            item = parse_star_expr(p);
                            if (item == NULL || !vec_push(p->arena, &elts, item)) {
                                free(elts.items); p_leave(p); return NULL;
                            }
                        }
                        if (!expect_op(p, OP_RBRACK)) { free(elts.items); p_leave(p); return NULL; }
                        ls = pnode(p, NK_List, lb->line, lb->col);
                        ctx = ctx_leaf(p, NK_Load);
                        if (ls == NULL || ctx == NULL) { free(elts.items); p_leave(p); return NULL; }
                        NA(ls) = ctx; ls->u.x.list = list_from(p->arena, &elts);
                        set_end(ls, p->last_end_line);
                        node = ls;
                    }
                }
            } else if (at_op(p, OP_LCURL)) {
                Token *lc = advance(p);
                if (match_op(p, OP_RCURL)) {
                    Node *d = pnode(p, NK_Dict, lc->line, lc->col);
                    if (d == NULL) { p_leave(p); return NULL; }
                    node = d;
                } else {
                    if (at_op(p, OP_DSTAR)) { p_fail(p); p_leave(p); return NULL; }
                    {
                        Node *first = parse_expr(p);
                        if (first == NULL) { p_leave(p); return NULL; }
                        if (match_op(p, OP_COLON)) {
                            Node *firstval = parse_expr(p);
                            if (firstval == NULL) { p_leave(p); return NULL; }
                            if (at_kw(p, "for") || (at_kw(p, "async") && tok_is_name(peek_tok(p, 1), "for"))) {
                                NodeList gl;
                                if (!parse_comp_clauses(p, first, &gl) || !expect_op(p, OP_RCURL)) {
                                    p_leave(p); return NULL;
                                }
                                node = pnode(p, NK_DictComp, lc->line, lc->col);
                                if (node == NULL) { p_leave(p); return NULL; }
                                NA(node) = first; NB(node) = firstval; node->u.x.list = gl;
                                set_end(node, p->last_end_line);
                            } else {
                                NodeVec keys = { NULL, 0, 0 }, vals = { NULL, 0, 0 };
                                Node *d;
                                if (!vec_push(p->arena, &keys, first) ||
                                    !vec_push(p->arena, &vals, firstval)) {
                                    free(keys.items); free(vals.items); p_leave(p); return NULL;
                                }
                                while (match_op(p, OP_COMMA)) {
                                    Node *k, *v;
                                    if (at_op(p, OP_RCURL)) break;
                                    if (at_op(p, OP_DSTAR)) { free(keys.items); free(vals.items); p_fail(p); p_leave(p); return NULL; }
                                    k = parse_expr(p);
                                    if (k == NULL || !expect_op(p, OP_COLON)) {
                                        free(keys.items); free(vals.items); p_leave(p); return NULL;
                                    }
                                    v = parse_expr(p);
                                    if (v == NULL || !vec_push(p->arena, &keys, k) ||
                                        !vec_push(p->arena, &vals, v)) {
                                        free(keys.items); free(vals.items); p_leave(p); return NULL;
                                    }
                                }
                                if (!expect_op(p, OP_RCURL)) { free(keys.items); free(vals.items); p_leave(p); return NULL; }
                                d = pnode(p, NK_Dict, lc->line, lc->col);
                                if (d == NULL) { free(keys.items); free(vals.items); p_leave(p); return NULL; }
                                d->u.x.list = list_from(p->arena, &keys);
                                d->u.x.list2 = list_from(p->arena, &vals);
                                set_end(d, p->last_end_line);
                                node = d;
                            }
                        } else if (at_kw(p, "for") || (at_kw(p, "async") && tok_is_name(peek_tok(p, 1), "for"))) {
                            NodeList gl;
                            if (first->kind == NK_Starred || !parse_comp_clauses(p, first, &gl) ||
                                !expect_op(p, OP_RCURL)) { p_leave(p); return NULL; }
                            node = pnode(p, NK_SetComp, lc->line, lc->col);
                            if (node == NULL) { p_leave(p); return NULL; }
                            NA(node) = first; node->u.x.list = gl;
                            set_end(node, p->last_end_line);
                        } else {
                            NodeVec elts = { NULL, 0, 0 };
                            Node *st;
                            if (!vec_push(p->arena, &elts, first)) { free(elts.items); p_leave(p); return NULL; }
                            while (match_op(p, OP_COMMA)) {
                                Node *item;
                                if (at_op(p, OP_RCURL)) break;
                                item = parse_expr(p);
                                if (item == NULL || !vec_push(p->arena, &elts, item)) {
                                    free(elts.items); p_leave(p); return NULL;
                                }
                            }
                            if (!expect_op(p, OP_RCURL)) { free(elts.items); p_leave(p); return NULL; }
                            st = pnode(p, NK_Set, lc->line, lc->col);
                            if (st == NULL) { free(elts.items); p_leave(p); return NULL; }
                            st->u.x.list = list_from(p->arena, &elts);
                            set_end(st, p->last_end_line);
                            node = st;
                        }
                    }
                }
            } else {
                p_fail(p);
            }
        }
    }
    if (node == NULL) { p_leave(p); return NULL; }
    for (;;) {
        if (++trailers > 64) { p_fail(p); p_leave(p); return NULL; }
        if (at_op(p, OP_DOT)) {
            Token *dot = advance(p);
            Token *attr = expect_ident(p);
            Node *at;
            Node *ctx;
            if (attr == NULL) { p_leave(p); return NULL; }
            at = pnode(p, NK_Attribute, node->line, node->col);
            ctx = ctx_leaf(p, NK_Load);
            if (at == NULL || ctx == NULL) { p_leave(p); return NULL; }
            NA(at) = node; NB(at) = ctx;
            at->text = attr->start; at->text_len = attr->len;
            set_end(at, p->last_end_line);
            node = at;
            (void)dot;
        } else if (at_op(p, OP_LPAR)) {
            node = parse_call(p, node);
            if (node == NULL) { p_leave(p); return NULL; }
        } else if (at_op(p, OP_LBRACK)) {
            node = parse_subscript(p, node);
            if (node == NULL) { p_leave(p); return NULL; }
        } else {
            break;
        }
    }
    (void)start;
    p_leave(p);
    return node;
}

static Node *parse_star_expr(Parser *p)
{
    if (at_op(p, OP_STAR)) {
        Token *st = advance(p);
        Node *val = parse_bitor(p);
        Node *star = pnode(p, NK_Starred, st->line, st->col);
        Node *ctx = ctx_leaf(p, NK_Load);
        if (val == NULL || star == NULL || ctx == NULL) return NULL;
        NA(star) = val; NB(star) = ctx;
        return star;
    }
    return parse_expr(p);
}

static Node *parse_exprlist(Parser *p)
{
    NodeVec items = { NULL, 0, 0 };
    Node *first = parse_star_expr(p);
    if (first == NULL) return NULL;
    if (!vec_push(p->arena, &items, first)) { free(items.items); return NULL; }
    if (!at_op(p, OP_COMMA)) {
        free(items.items);
        return first;
    }
    while (match_op(p, OP_COMMA)) {
        Node *item;
        if (at_op(p, OP_ASSIGN) || at_op(p, OP_COLON) || at_op(p, OP_SEMI) ||
            cur_tok(p)->type == TK_EOF || cur_tok(p)->type == TK_NEWLINE ||
            cur_tok(p)->type == TK_DEDENT || at_op(p, OP_RPAR) ||
            at_op(p, OP_RBRACK) || at_op(p, OP_RCURL)) break;
        item = parse_star_expr(p);
        if (item == NULL || !vec_push(p->arena, &items, item)) {
            free(items.items); return NULL;
        }
    }
    {
        Node *tup = pnode(p, NK_Tuple, first->line, first->col);
        Node *ctx = ctx_leaf(p, NK_Load);
        if (tup == NULL || ctx == NULL) { free(items.items); return NULL; }
        NA(tup) = ctx;
        tup->u.x.list = list_from(p->arena, &items);
        set_end(tup, p->last_end_line);
        return tup;
    }
}

static Node *parse_or(Parser *p)
{
    Node *first = parse_and(p);
    NodeVec vals = { NULL, 0, 0 };
    Node *op = NULL;
    if (first == NULL) return NULL;
    if (!at_kw(p, "or")) return first;
    if (!vec_push(p->arena, &vals, first)) { free(vals.items); return NULL; }
    op = op_leaf(p, NK_Or);
    while (match_kw(p, "or")) {
        Node *rhs = parse_and(p);
        if (rhs == NULL || op == NULL || !vec_push(p->arena, &vals, rhs)) {
            free(vals.items); return NULL;
        }
    }
    {
        Node *n = pnode(p, NK_BoolOp, first->line, first->col);
        if (n == NULL) { free(vals.items); return NULL; }
        NA(n) = op; n->u.x.list = list_from(p->arena, &vals);
        return n;
    }
}

static Node *parse_and(Parser *p)
{
    Node *first = parse_not(p);
    NodeVec vals = { NULL, 0, 0 };
    Node *op = NULL;
    if (first == NULL) return NULL;
    if (!at_kw(p, "and")) return first;
    if (!vec_push(p->arena, &vals, first)) { free(vals.items); return NULL; }
    op = op_leaf(p, NK_And);
    while (match_kw(p, "and")) {
        Node *rhs = parse_not(p);
        if (rhs == NULL || op == NULL || !vec_push(p->arena, &vals, rhs)) {
            free(vals.items); return NULL;
        }
    }
    {
        Node *n = pnode(p, NK_BoolOp, first->line, first->col);
        if (n == NULL) { free(vals.items); return NULL; }
        NA(n) = op; n->u.x.list = list_from(p->arena, &vals);
        return n;
    }
}

static Node *parse_not(Parser *p)
{
    if (at_kw(p, "not")) {
        Token *t = advance(p);
        Node *val, *op, *n;
        if (!p_enter(p)) return NULL;
        val = parse_not(p);
        if (val == NULL) { p_leave(p); return NULL; }
        op = op_leaf(p, NK_Not);
        n = pnode(p, NK_UnaryOp, t->line, t->col);
        if (op == NULL || n == NULL) { p_leave(p); return NULL; }
        NA(n) = op; NB(n) = val;
        p_leave(p);
        return n;
    }
    return parse_compare(p);
}

static Node *parse_compare(Parser *p)
{
    Node *left = parse_bitor(p);
    NodeVec ops = { NULL, 0, 0 }, vals = { NULL, 0, 0 };
    if (left == NULL) return NULL;
    for (;;) {
        NodeKind opk;
        if (at_op(p, OP_EQEQ)) { opk = NK_Eq; advance(p); }
        else if (at_op(p, OP_NE)) { opk = NK_NotEq; advance(p); }
        else if (at_op(p, OP_LT)) { opk = NK_Lt; advance(p); }
        else if (at_op(p, OP_LE)) { opk = NK_LtE; advance(p); }
        else if (at_op(p, OP_GT)) { opk = NK_Gt; advance(p); }
        else if (at_op(p, OP_GE)) { opk = NK_GtE; advance(p); }
        else if (at_kw(p, "in")) { opk = NK_In; advance(p); }
        else if (at_kw(p, "not") && tok_is_name(peek_tok(p, 1), "in")) {
            opk = NK_NotIn; advance(p); advance(p);
        } else if (at_kw(p, "is")) {
            advance(p);
            if (match_kw(p, "not")) opk = NK_IsNot; else opk = NK_Is;
        } else {
            break;
        }
        {
            Node *rhs = parse_bitor(p);
            Node *op = op_leaf(p, opk);
            if (rhs == NULL || op == NULL || !vec_push(p->arena, &ops, op) ||
                !vec_push(p->arena, &vals, rhs)) {
                free(ops.items); free(vals.items); return NULL;
            }
        }
    }
    if (ops.len == 0) {
        free(ops.items); free(vals.items);
        return left;
    }
    {
        Node *n = pnode(p, NK_Compare, left->line, left->col);
        if (n == NULL) { free(ops.items); free(vals.items); return NULL; }
        NA(n) = left;
        n->u.x.list = list_from(p->arena, &vals);
        n->u.x.list2 = list_from(p->arena, &ops);
        return n;
    }
}

static Node *parse_binlevel(Parser *p, Node *(*lower)(Parser *), int level)
{
    int depth_added = 0;
    Node *left = lower(p);
    if (left == NULL) return NULL;
    for (;;) {
        NodeKind opk;
        int matched = 1;
        if (level == 0) { /* bitwise or */
            if (at_op(p, OP_PIPE)) opk = NK_BitOr; else matched = 0;
        } else if (level == 1) {
            if (at_op(p, OP_CARET)) opk = NK_BitXor; else matched = 0;
        } else if (level == 2) {
            if (at_op(p, OP_AMP)) opk = NK_BitAnd; else matched = 0;
        } else if (level == 3) {
            if (at_op(p, OP_LSHIFT)) opk = NK_LShift;
            else if (at_op(p, OP_RSHIFT)) opk = NK_RShift;
            else matched = 0;
        } else if (level == 4) {
            if (at_op(p, OP_PLUS)) opk = NK_Add;
            else if (at_op(p, OP_MINUS)) opk = NK_Sub;
            else matched = 0;
        } else if (level == 5) {
            if (at_op(p, OP_STAR)) opk = NK_Mult;
            else if (at_op(p, OP_SLASH)) opk = NK_Div;
            else if (at_op(p, OP_DSLASH)) opk = NK_FloorDiv;
            else if (at_op(p, OP_PERCENT)) opk = NK_Mod;
            else if (at_op(p, OP_AT)) opk = NK_MatMult;
            else matched = 0;
        } else {
            matched = 0;
        }
        if (!matched) break;
        if (!p_enter(p)) {
            while (depth_added-- > 0) p_leave(p);
            return NULL;
        }
        depth_added++;
        advance(p);
        {
            Node *right = lower(p);
            Node *op = op_leaf(p, opk);
            Node *n;
            if (right == NULL || op == NULL) {
                while (depth_added-- > 0) p_leave(p);
                return NULL;
            }
            n = binop(p, NK_BinOp, left, op, right);
            if (n == NULL) {
                while (depth_added-- > 0) p_leave(p);
                return NULL;
            }
            left = n;
        }
    }
    while (depth_added-- > 0) p_leave(p);
    return left;
}

static Node *parse_sum(Parser *p);
static Node *parse_term(Parser *p);
static Node *parse_shift(Parser *p);
static Node *parse_bitand(Parser *p);
static Node *parse_bitxor(Parser *p);
static Node *parse_bitor(Parser *p);

static Node *parse_bitxor(Parser *p) { return parse_binlevel(p, parse_bitand, 1); }
static Node *parse_bitand(Parser *p) { return parse_binlevel(p, parse_shift, 2); }
static Node *parse_shift(Parser *p) { return parse_binlevel(p, parse_sum, 3); }
static Node *parse_sum(Parser *p) { return parse_binlevel(p, parse_term, 4); }
static Node *parse_term(Parser *p) { return parse_binlevel(p, parse_factor, 5); }
static Node *parse_bitor(Parser *p) { return parse_binlevel(p, parse_bitxor, 0); }

static Node *parse_factor(Parser *p)
{
    if (!p_enter(p)) return NULL;
    if (at_op(p, OP_PLUS) || at_op(p, OP_MINUS) || at_op(p, OP_TILDE)) {
        Token *t = advance(p);
        NodeKind opk = t->op == OP_PLUS ? NK_UAdd :
                       t->op == OP_MINUS ? NK_USub : NK_Invert;
        Node *val = parse_factor(p);
        Node *op, *n;
        if (val == NULL) { p_leave(p); return NULL; }
        op = op_leaf(p, opk);
        n = pnode(p, NK_UnaryOp, t->line, t->col);
        if (op == NULL || n == NULL) { p_leave(p); return NULL; }
        NA(n) = op; NB(n) = val;
        p_leave(p);
        return n;
    }
    {
        Node *n = parse_power(p);
        p_leave(p);
        return n;
    }
}

static Node *parse_power(Parser *p)
{
    Node *left = parse_primary(p);
    if (left == NULL) return NULL;
    if (match_op(p, OP_DSTAR)) {
        Node *right = parse_factor(p);
        Node *op = op_leaf(p, NK_Pow);
        Node *n;
        if (right == NULL || op == NULL) return NULL;
        n = binop(p, NK_BinOp, left, op, right);
        return n;
    }
    return left;
}

static Node *parse_expr(Parser *p)
{
    Node *body;
    if (!p_enter(p)) return NULL;
    body = parse_or(p);
    if (body == NULL) { p_leave(p); return NULL; }
    if (match_kw(p, "if")) {
        Node *test = parse_or(p);
        Node *orelse;
        Node *n;
        if (test == NULL || !expect_kw(p, "else")) { p_leave(p); return NULL; }
        orelse = parse_expr(p);
        if (orelse == NULL) { p_leave(p); return NULL; }
        n = pnode(p, NK_IfExp, body->line, body->col);
        if (n == NULL) { p_leave(p); return NULL; }
        NA(n) = test; NB(n) = body; NC(n) = orelse;
        p_leave(p);
        return n;
    }
    p_leave(p);
    return body;
}

static Node *parse_target_item(Parser *p)
{
    if (at_op(p, OP_STAR)) {
        Token *st = advance(p);
        Node *val = parse_bitor(p);
        Node *star = pnode(p, NK_Starred, st->line, st->col);
        Node *ctx = ctx_leaf(p, NK_Load);
        if (val == NULL || star == NULL || ctx == NULL) return NULL;
        NA(star) = val; NB(star) = ctx;
        return star;
    }
    return parse_bitor(p);
}

static Node *parse_target_list(Parser *p)
{
    NodeVec items = { NULL, 0, 0 };
    Node *first = parse_target_item(p);
    if (first == NULL) return NULL;
    if (!vec_push(p->arena, &items, first)) { free(items.items); return NULL; }
    if (!match_op(p, OP_COMMA)) {
        free(items.items);
        return first;
    }
    while (!at_kw(p, "in") && !at_op(p, OP_COLON) && cur_tok(p)->type != TK_EOF &&
           cur_tok(p)->type != TK_NEWLINE && !at_op(p, OP_RPAR) && !at_op(p, OP_RBRACK)) {
        Node *item = parse_target_item(p);
        if (item == NULL || !vec_push(p->arena, &items, item)) { free(items.items); return NULL; }
        if (!match_op(p, OP_COMMA)) break;
    }
    {
        Node *tup = pnode(p, NK_Tuple, first->line, first->col);
        Node *ctx = ctx_leaf(p, NK_Load);
        if (tup == NULL || ctx == NULL) { free(items.items); return NULL; }
        NA(tup) = ctx;
        tup->u.x.list = list_from(p->arena, &items);
        set_end(tup, p->last_end_line);
        return tup;
    }
}

static int set_context(Parser *p, Node *n, NodeKind ctx_kind)
{
    if (n == NULL) return 0;
    switch (n->kind) {
    case NK_Name:
        if (NA(n) != NULL) NA(n)->kind = ctx_kind; else { p_fail(p); return 0; }
        return 1;
    case NK_Attribute:
        if (ctx_kind == NK_Del && NB(n) == NULL) { p_fail(p); return 0; }
        if (NB(n) != NULL) NB(n)->kind = ctx_kind; else { p_fail(p); return 0; }
        return 1;
    case NK_Subscript:
        if (NC(n) != NULL) NC(n)->kind = ctx_kind; else { p_fail(p); return 0; }
        return 1;
    case NK_Starred:
        if (ctx_kind == NK_Del) { p_fail(p); return 0; }
        if (NB(n) != NULL) NB(n)->kind = ctx_kind; else { p_fail(p); return 0; }
        return set_context(p, NA(n), ctx_kind);
    case NK_Tuple:
    case NK_List:
        if (NA(n) != NULL) NA(n)->kind = ctx_kind; else { p_fail(p); return 0; }
        {
            uint32_t i;
            for (i = 0; i < n->u.x.list.len; i++) {
                if (!set_context(p, n->u.x.list.items[i], ctx_kind)) return 0;
            }
        }
        return 1;
    default:
        p_fail(p);
        return 0;
    }
}

/* ---- statement parser --------------------------------------------------- */

/* Build a dotted import name into the arena buffer without creating an AST node. */
static int join_name(Parser *p, Token *first, size_t count, const char **out,
                     uint32_t *out_len)
{
    size_t i, total = 1;
    char *buf;
    uint32_t pos = 0;
    size_t start_idx = (size_t)(first - p->tokens);
    for (i = 0; i < count; i++) {
        Token *t = &p->tokens[start_idx + i];
        if (t->type == TK_NAME || tok_is_op(t, OP_STAR)) total += t->len;
        else if (tok_is_op(t, OP_DOT)) total += 1;
    }
    buf = (char *)arena_bytes(p->arena, total);
    if (buf == NULL) { p_fail(p); return 0; }
    for (i = 0; i < count; i++) {
        Token *t = &p->tokens[start_idx + i];
        if (t->type == TK_NAME || tok_is_op(t, OP_STAR)) {
            memcpy(buf + pos, t->start, t->len);
            pos += t->len;
        } else if (tok_is_op(t, OP_DOT)) {
            buf[pos++] = '.';
        }
    }
    buf[pos] = 0;
    *out = buf;
    *out_len = pos;
    return 1;
}

static int parse_dotted_tokens(Parser *p, Token *first, Token **last_out)
{
    Token *last = first;
    while (match_op(p, OP_DOT)) {
        Token *part = expect_ident(p);
        if (part == NULL) return 0;
        last = part;
    }
    *last_out = last;
    return 1;
}

static int parse_import_stmt(Parser *p, Node **out)
{
    Token *kw = advance(p); /* import */
    NodeVec aliases = { NULL, 0, 0 };
    for (;;) {
        Token *first = expect_ident(p);
        Token *last = NULL;
        Token *asname = NULL;
        const char *name = NULL;
        uint32_t nlen = 0;
        Node *al;
        if (first == NULL || !parse_dotted_tokens(p, first, &last)) goto fail;
        if (match_kw(p, "as")) {
            asname = expect_ident(p);
            if (asname == NULL) goto fail;
        }
        if (!join_name(p, first, (size_t)(last - first) + 1, &name, &nlen)) goto fail;
        al = alias_node(p, first, name, nlen, asname);
        if (al == NULL || !vec_push(p->arena, &aliases, al)) goto fail;
        if (!match_op(p, OP_COMMA)) break;
    }
    {
        Node *n = pnode(p, NK_Import, kw->line, kw->col);
        if (n == NULL) goto fail;
        n->u.x.list = list_from(p->arena, &aliases);
        set_end(n, p->last_end_line);
        *out = n;
    }
    return 1;
fail:
    free(aliases.items);
    return 0;
}

static int parse_from_import(Parser *p, Node **out)
{
    Token *kw = advance(p); /* from */
    uint16_t level = 0;
    const char *module = NULL;
    uint32_t mlen = 0;
    NodeVec aliases = { NULL, 0, 0 };
    while (at_op(p, OP_DOT) || at_op(p, OP_ELLIPSIS)) {
        if (match_op(p, OP_DOT)) { level++; continue; }
        if (match_op(p, OP_ELLIPSIS)) { level += 3; continue; }
    }
    if (at_name(p) && !at_kw(p, "import") && !is_keyword(cur_tok(p)->start, cur_tok(p)->len)) {
        Token *first = expect_ident(p);
        Token *last = NULL;
        if (first == NULL || !parse_dotted_tokens(p, first, &last)) goto fail;
        if (!join_name(p, first, (size_t)(last - first) + 1, &module, &mlen)) goto fail;
    }
    if (level == 0 && module == NULL) { p_fail(p); goto fail; }
    if (!expect_kw(p, "import")) goto fail;
    if (at_op(p, OP_STAR)) {
        Token *star = advance(p);
        const char *nm;
        uint32_t nl;
        Node *al;
        if (!join_name(p, star, 1, &nm, &nl)) goto fail;
        al = alias_node(p, star, nm, nl, NULL);
        if (al == NULL || !vec_push(p->arena, &aliases, al)) goto fail;
    } else if (match_op(p, OP_LPAR)) {
        if (at_op(p, OP_RPAR)) { p_fail(p); goto fail; }
        for (;;) {
            Token *name = expect_ident(p);
            Token *asname = NULL;
            Node *al;
            if (name == NULL) goto fail;
            if (match_kw(p, "as")) {
                asname = expect_ident(p);
                if (asname == NULL) goto fail;
            }
            al = alias_node(p, name, name->start, name->len, asname);
            if (al == NULL || !vec_push(p->arena, &aliases, al)) goto fail;
            if (!match_op(p, OP_COMMA)) break;
            if (at_op(p, OP_RPAR)) break;
        }
        if (!expect_op(p, OP_RPAR)) goto fail;
    } else {
        for (;;) {
            Token *name = expect_ident(p);
            Token *asname = NULL;
            Node *al;
            if (name == NULL) goto fail;
            if (match_kw(p, "as")) {
                asname = expect_ident(p);
                if (asname == NULL) goto fail;
            }
            al = alias_node(p, name, name->start, name->len, asname);
            if (al == NULL || !vec_push(p->arena, &aliases, al)) goto fail;
            if (!match_op(p, OP_COMMA)) break;
        }
    }
    {
        Node *n = pnode(p, NK_ImportFrom, kw->line, kw->col);
        if (n == NULL) goto fail;
        n->text = module; n->text_len = mlen;
        n->aux = level;
        n->u.x.list = list_from(p->arena, &aliases);
        set_end(n, p->last_end_line);
        *out = n;
    }
    return 1;
fail:
    free(aliases.items);
    p_fail(p);
    return 0;
}

static Node *parse_arg(Parser *p, int allow_annotation)
{
    Token *name = expect_ident(p);
    Node *arg;
    if (name == NULL) return NULL;
    arg = pnode(p, NK_arg, name->line, name->col);
    if (arg == NULL) return NULL;
    arg->text = name->start;
    arg->text_len = name->len;
    if (allow_annotation && match_op(p, OP_COLON)) {
        Node *ann = parse_expr(p);
        if (ann == NULL) return NULL;
        NA(arg) = ann;
    }
    return arg;
}

static int arg_name_seen(Token **names, int count, Token *name)
{
    int i;
    for (i = 0; i < count; i++) {
        if (names[i]->len == name->len && memcmp(names[i]->start, name->start, name->len) == 0) {
            return 1;
        }
    }
    return 0;
}

static Node *parse_arguments(Parser *p)
{
    NodeVec posonly = { NULL, 0, 0 }, args = { NULL, 0, 0 };
    NodeVec kwonly = { NULL, 0, 0 }, kw_defaults = { NULL, 0, 0 }, defaults = { NULL, 0, 0 };
    Node *vararg = NULL, *kwarg = NULL;
    Token *seen_names[256];
    int nseen = 0;
    int seen_slash = 0, seen_star = 0, seen_default = 0, bare_star = 0;
    if (!expect_op(p, OP_LPAR)) return NULL;
    while (!at_op(p, OP_RPAR)) {
        if (at_op(p, OP_SLASH)) {
            uint32_t i;
            advance(p);
            if (seen_slash || seen_star || vararg != NULL || kwarg != NULL ||
                args.len == 0 || kwonly.len > 0 || kw_defaults.len > 0) {
                p_fail(p); goto fail;
            }
            seen_slash = 1;
            for (i = 0; i < args.len; i++) {
                if (!vec_push(p->arena, &posonly, args.items[i])) goto fail;
            }
            free(args.items);
            args.items = NULL; args.len = args.cap = 0;
            if (match_op(p, OP_COMMA)) {
                if (at_op(p, OP_RPAR)) break;
                continue;
            }
            if (!at_op(p, OP_RPAR)) { p_fail(p); goto fail; }
            break;
        }
        if (at_op(p, OP_STAR)) {
            advance(p);
            if (seen_star || kwarg != NULL) { p_fail(p); goto fail; }
            seen_star = 1;
            if (at_name(p) && !is_keyword(cur_tok(p)->start, cur_tok(p)->len)) {
                Token *name = cur_tok(p);
                if (nseen >= 256 || arg_name_seen(seen_names, nseen, name)) { p_fail(p); goto fail; }
                seen_names[nseen++] = name;
                vararg = parse_arg(p, 1);
                if (vararg == NULL) goto fail;
            } else {
                bare_star = 1;
            }
            if (match_op(p, OP_COMMA)) {
                if (at_op(p, OP_RPAR)) break;
                continue;
            }
            if (at_op(p, OP_RPAR)) break;
            p_fail(p); goto fail;
        }
        if (at_op(p, OP_DSTAR)) {
            advance(p);
            if (kwarg != NULL) { p_fail(p); goto fail; }
            {
                Token *name = cur_tok(p);
                if (name->type != TK_NAME || is_keyword(name->start, name->len) || nseen >= 256 ||
                    arg_name_seen(seen_names, nseen, name)) { p_fail(p); goto fail; }
                seen_names[nseen++] = name;
            }
            kwarg = parse_arg(p, 1);
            if (kwarg == NULL) goto fail;
            if (match_op(p, OP_COMMA)) {
                if (!at_op(p, OP_RPAR)) { p_fail(p); goto fail; }
            }
            break;
        }
        if (!at_name(p) || is_keyword(cur_tok(p)->start, cur_tok(p)->len)) {
            p_fail(p); goto fail;
        }
        {
            Token *name = cur_tok(p);
            Node *arg;
            if (nseen >= 256 || arg_name_seen(seen_names, nseen, name)) { p_fail(p); goto fail; }
            seen_names[nseen++] = name;
            arg = parse_arg(p, 1);
            if (arg == NULL) goto fail;
            if (seen_star) {
                if (!vec_push(p->arena, &kwonly, arg)) goto fail;
                if (match_op(p, OP_ASSIGN)) {
                    Node *def = parse_expr(p);
                    if (def == NULL || !vec_push(p->arena, &kw_defaults, def)) goto fail;
                } else {
                    if (!vec_push(p->arena, &kw_defaults, NULL)) goto fail;
                }
            } else {
                int has_default = 0;
                if (match_op(p, OP_ASSIGN)) {
                    Node *def = parse_expr(p);
                    if (def == NULL || !vec_push(p->arena, &defaults, def)) goto fail;
                    has_default = 1;
                    seen_default = 1;
                } else if (seen_default) {
                    p_fail(p); goto fail;
                }
                if (!vec_push(p->arena, &args, arg)) goto fail;
                (void)has_default;
            }
        }
        if (match_op(p, OP_COMMA)) {
            if (at_op(p, OP_RPAR)) break;
            continue;
        }
        break;
    }
    if (!expect_op(p, OP_RPAR)) goto fail;
    if (bare_star && kwonly.len == 0) { p_fail(p); goto fail; }
    if (seen_slash && posonly.len == 0) { p_fail(p); goto fail; }
    {
        ArgsPayload *ap = (ArgsPayload *)arena_bytes(p->arena, sizeof(ArgsPayload));
        Node *n;
        if (ap == NULL) { p_fail(p); goto fail; }
        memset(ap, 0, sizeof(*ap));
        ap->posonlyargs = list_from(p->arena, &posonly);
        ap->args = list_from(p->arena, &args);
        ap->kwonlyargs = list_from(p->arena, &kwonly);
        ap->kw_defaults = list_from(p->arena, &kw_defaults);
        ap->defaults = list_from(p->arena, &defaults);
        ap->vararg = vararg;
        ap->kwarg = kwarg;
        n = pnode(p, NK_arguments, 0, 0);
        if (n == NULL) return NULL;
        n->u.args.args = ap;
        return n;
    }
fail:
    free(posonly.items); free(args.items); free(kwonly.items);
    free(kw_defaults.items); free(defaults.items);
    return NULL;
}

static int aug_operator(Parser *p, uint16_t op, Node **out)
{
    NodeKind k;
    switch (op) {
    case OP_PLUSEQ: k = NK_Add; break;
    case OP_MINUSEQ: k = NK_Sub; break;
    case OP_STAREQ: k = NK_Mult; break;
    case OP_SLASHEQ: k = NK_Div; break;
    case OP_DSLASHEQ: k = NK_FloorDiv; break;
    case OP_PERCENTEQ: k = NK_Mod; break;
    case OP_ATEQ: k = NK_MatMult; break;
    case OP_AMPEQ: k = NK_BitAnd; break;
    case OP_PIPEEQ: k = NK_BitOr; break;
    case OP_CARETEQ: k = NK_BitXor; break;
    case OP_LSHIFTEQ: k = NK_LShift; break;
    case OP_RSHIFTEQ: k = NK_RShift; break;
    case OP_DSREQ: k = NK_Pow; break;
    default: p_fail(p); return 0;
    }
    *out = op_leaf(p, k);
    return *out != NULL;
}

static int is_augassign(Parser *p)
{
    uint16_t op = cur_tok(p)->op;
    return cur_tok(p)->type == TK_OP && (op == OP_PLUSEQ || op == OP_MINUSEQ ||
        op == OP_STAREQ || op == OP_SLASHEQ || op == OP_DSLASHEQ || op == OP_PERCENTEQ ||
        op == OP_ATEQ || op == OP_AMPEQ || op == OP_PIPEEQ || op == OP_CARETEQ ||
        op == OP_LSHIFTEQ || op == OP_RSHIFTEQ || op == OP_DSREQ);
}

static int at_stmt_end(Parser *p)
{
    Token *t = cur_tok(p);
    return t->type == TK_EOF || t->type == TK_NEWLINE || t->type == TK_DEDENT ||
           tok_is_op(t, OP_SEMI);
}

static int parse_simple_one(Parser *p, Node **out)
{
    Token *start = cur_tok(p);
    if (at_kw(p, "pass")) {
        advance(p); *out = pop_node(p, NK_Pass, start); return *out != NULL;
    }
    if (at_kw(p, "break") || at_kw(p, "continue")) {
        int is_break = at_kw(p, "break");
        advance(p);
        if (p->loop_depth <= 0) { p_fail(p); return 0; }
        *out = pop_node(p, is_break ? NK_Break : NK_Continue, start);
        return *out != NULL;
    }
    if (at_kw(p, "return")) {
        Node *val = NULL, *n;
        advance(p);
        if (p->func_depth <= 0) { p_fail(p); return 0; }
        if (!at_stmt_end(p)) {
            val = parse_exprlist(p);
            if (val == NULL) return 0;
        }
        n = pop_node(p, NK_Return, start);
        if (n == NULL) return 0;
        NA(n) = val; *out = n; return 1;
    }
    if (at_kw(p, "raise")) {
        Node *exc = NULL, *cause = NULL, *n;
        advance(p);
        if (!at_stmt_end(p)) {
            exc = parse_expr(p);
            if (exc == NULL) return 0;
            if (match_kw(p, "from")) {
                cause = parse_expr(p);
                if (cause == NULL) return 0;
            }
        }
        n = pop_node(p, NK_Raise, start);
        if (n == NULL) return 0;
        NA(n) = exc; NB(n) = cause; *out = n; return 1;
    }
    if (at_kw(p, "assert")) {
        Node *test, *msg = NULL, *n;
        advance(p);
        test = parse_expr(p);
        if (test == NULL) return 0;
        if (match_op(p, OP_COMMA)) {
            msg = parse_expr(p);
            if (msg == NULL) return 0;
        }
        n = pop_node(p, NK_Assert, start);
        if (n == NULL) return 0;
        NA(n) = test; NB(n) = msg; *out = n; return 1;
    }
    if (at_kw(p, "del")) {
        NodeVec targets = { NULL, 0, 0 };
        Node *n;
        advance(p);
        for (;;) {
            Node *target = parse_expr(p);
            if (target == NULL || target->kind == NK_Starred ||
                !set_context(p, target, NK_Del) ||
                !vec_push(p->arena, &targets, target)) { free(targets.items); return 0; }
            if (!match_op(p, OP_COMMA)) break;
            if (at_stmt_end(p)) break;
        }
        n = pop_node(p, NK_Delete, start);
        if (n == NULL) { free(targets.items); return 0; }
        n->u.x.list = list_from(p->arena, &targets);
        *out = n; return 1;
    }
    if (at_kw(p, "global") || at_kw(p, "nonlocal")) {
        int nonlocal = at_kw(p, "nonlocal");
        Node *n;
        advance(p);
        if (nonlocal && p->func_depth <= 0) { p_fail(p); return 0; }
        for (;;) {
            if (expect_ident(p) == NULL) return 0;
            if (!match_op(p, OP_COMMA)) break;
        }
        n = pop_node(p, nonlocal ? NK_Nonlocal : NK_Global, start);
        if (n == NULL) return 0;
        *out = n; return 1;
    }
    if (at_kw(p, "import")) return parse_import_stmt(p, out);
    if (at_kw(p, "from")) return parse_from_import(p, out);
    if (at_kw(p, "yield") || at_kw(p, "lambda")) { p_fail(p); return 0; }

    {
        Node *first = parse_exprlist(p);
        if (first == NULL) return 0;
        if (at_op(p, OP_COLON)) {
            Node *ann, *val = NULL, *n;
            advance(p);
            if (first->kind != NK_Name && first->kind != NK_Attribute &&
                first->kind != NK_Subscript) { p_fail(p); return 0; }
            if (!set_context(p, first, NK_Store)) return 0;
            ann = parse_expr(p);
            if (ann == NULL) return 0;
            if (match_op(p, OP_ASSIGN)) {
                val = parse_exprlist(p);
                if (val == NULL) return 0;
            }
            n = pop_node(p, NK_AnnAssign, start);
            if (n == NULL) return 0;
            NA(n) = first; NB(n) = ann; NC(n) = val;
            *out = n; return 1;
        }
        if (is_augassign(p)) {
            Node *target = first, *op = NULL, *val, *n;
            uint16_t aop = cur_tok(p)->op;
            advance(p);
            if (target->kind != NK_Name && target->kind != NK_Attribute &&
                target->kind != NK_Subscript) { p_fail(p); return 0; }
            if (!set_context(p, target, NK_Store)) return 0;
            if (!aug_operator(p, aop, &op)) return 0;
            val = parse_exprlist(p);
            if (val == NULL) return 0;
            n = pop_node(p, NK_AugAssign, start);
            if (n == NULL) return 0;
            NA(n) = target; NB(n) = op; NC(n) = val;
            *out = n; return 1;
        }
        if (at_op(p, OP_ASSIGN)) {
            NodeVec targets = { NULL, 0, 0 };
            Node *val = NULL, *n;
            if (first->kind == NK_Starred) { p_fail(p); return 0; }
            if (!set_context(p, first, NK_Store) || !vec_push(p->arena, &targets, first)) {
                free(targets.items); return 0;
            }
            while (match_op(p, OP_ASSIGN)) {
                Node *rhs = parse_exprlist(p);
                if (rhs == NULL) { free(targets.items); return 0; }
                if (at_op(p, OP_ASSIGN)) {
                    if (rhs->kind == NK_Starred) { free(targets.items); p_fail(p); return 0; }
                    if (!set_context(p, rhs, NK_Store) ||
                        !vec_push(p->arena, &targets, rhs)) { free(targets.items); return 0; }
                } else {
                    val = rhs;
                    break;
                }
            }
            if (val == NULL) { free(targets.items); p_fail(p); return 0; }
            n = pop_node(p, NK_Assign, start);
            if (n == NULL) { free(targets.items); return 0; }
            n->u.x.list = list_from(p->arena, &targets);
            NA(n) = val;
            *out = n; return 1;
        }
        if (first->kind == NK_Starred) { p_fail(p); return 0; }
        {
            Node *n = pop_node(p, NK_Expr, start);
            if (n == NULL) return 0;
            NA(n) = first; *out = n; return 1;
        }
    }
}

static int parse_simple_stmt_line(Parser *p, NodeVec *out)
{
    for (;;) {
        Node *stmt = NULL;
        if (!parse_simple_one(p, &stmt) || !vec_push(p->arena, out, stmt)) return 0;
        if (match_op(p, OP_SEMI)) {
            if (at_stmt_end(p)) break;
            continue;
        }
        break;
    }
    if (cur_tok(p)->type == TK_NEWLINE) {
        advance(p);
    } else if (cur_tok(p)->type != TK_EOF) {
        p_fail(p);
        return 0;
    }
    return 1;
}

static int parse_suite(Parser *p, NodeList *out, uint32_t *end_line)
{
    NodeVec body = { NULL, 0, 0 };
    if (cur_tok(p)->type == TK_NEWLINE) {
        advance(p);
        if (cur_tok(p)->type != TK_INDENT) { p_fail(p); return 0; }
        advance(p);
        while (cur_tok(p)->type != TK_DEDENT && cur_tok(p)->type != TK_EOF) {
            if (cur_tok(p)->type == TK_NEWLINE) { advance(p); continue; }
            if (!parse_item(p, &body)) { free(body.items); return 0; }
        }
        if (cur_tok(p)->type != TK_DEDENT) { free(body.items); p_fail(p); return 0; }
        advance(p);
    } else {
        if (!parse_simple_stmt_line(p, &body)) { free(body.items); return 0; }
    }
    if (body.len == 0) { free(body.items); p_fail(p); return 0; }
    *end_line = body.items[body.len - 1]->end_line;
    *out = list_from(p->arena, &body);
    return 1;
}

static int parse_function(Parser *p, int is_async, Token *start, NodeList decorators, Node **out)
{
    Token *name;
    Node *args, *returns = NULL, *fn;
    uint32_t end_line = start->line;
    NodeList body = { NULL, 0 };
    int saved_func = p->func_depth, saved_async = p->in_async, saved_loop = p->loop_depth;
    if (!expect_kw(p, "def")) return 0;
    name = expect_ident(p);
    if (name == NULL) return 0;
    args = parse_arguments(p);
    if (args == NULL) return 0;
    if (match_op(p, OP_ARROW)) {
        returns = parse_expr(p);
        if (returns == NULL) return 0;
    }
    if (!expect_op(p, OP_COLON)) return 0;
    p->func_depth++;
    p->in_async = is_async;
    p->loop_depth = 0;
    if (!parse_suite(p, &body, &end_line)) {
        p->func_depth = saved_func; p->in_async = saved_async; p->loop_depth = saved_loop;
        return 0;
    }
    p->func_depth = saved_func; p->in_async = saved_async; p->loop_depth = saved_loop;
    fn = pnode(p, is_async ? NK_AsyncFunctionDef : NK_FunctionDef, start->line, start->col);
    if (fn == NULL) return 0;
    fn->text = name->start; fn->text_len = name->len;
    NA(fn) = args; NB(fn) = returns;
    fn->u.x.list = body;
    fn->u.x.list2 = decorators;
    fn->end_line = end_line;
    *out = fn;
    return 1;
}

static int parse_class(Parser *p, Token *start, NodeList decorators, Node **out)
{
    Token *name;
    NodeVec bases = { NULL, 0, 0 }, keywords = { NULL, 0, 0 };
    Node *cls;
    NodeList body = { NULL, 0 };
    uint32_t end_line = start->line;
    int saved_func = p->func_depth, saved_async = p->in_async, saved_loop = p->loop_depth;
    int seen_kw = 0;
    if (!expect_kw(p, "class")) return 0;
    name = expect_ident(p);
    if (name == NULL) return 0;
    if (match_op(p, OP_LPAR)) {
        while (!at_op(p, OP_RPAR)) {
            if (at_op(p, OP_DSTAR)) {
                Token *st = advance(p);
                Node *val = parse_expr(p);
                Node *kw = pnode(p, NK_keyword, st->line, st->col);
                if (val == NULL || kw == NULL) goto fail;
                NA(kw) = val; seen_kw = 1;
                if (!vec_push(p->arena, &keywords, kw)) goto fail;
            } else if (at_name(p) && tok_is_op(peek_tok(p, 1), OP_ASSIGN)) {
                Token *kw_name = expect_ident(p);
                Node *val, *kw;
                size_t k;
                if (kw_name == NULL) goto fail;
                advance(p);
                val = parse_expr(p);
                if (val == NULL) goto fail;
                for (k = 0; k < keywords.len; k++) {
                    Node *old = keywords.items[k];
                    if (old->text != NULL && old->text_len == kw_name->len &&
                        memcmp(old->text, kw_name->start, kw_name->len) == 0) {
                        p_fail(p); goto fail;
                    }
                }
                kw = pnode(p, NK_keyword, kw_name->line, kw_name->col);
                if (kw == NULL) goto fail;
                kw->text = kw_name->start; kw->text_len = kw_name->len;
                NA(kw) = val; seen_kw = 1;
                if (!vec_push(p->arena, &keywords, kw)) goto fail;
            } else {
                Node *base;
                if (seen_kw) { p_fail(p); goto fail; }
                base = parse_expr(p);
                if (base == NULL || !vec_push(p->arena, &bases, base)) goto fail;
            }
            if (!match_op(p, OP_COMMA)) break;
        }
        if (!expect_op(p, OP_RPAR)) goto fail;
    }
    if (!expect_op(p, OP_COLON)) goto fail;
    p->func_depth = 0;
    p->in_async = 0;
    p->loop_depth = 0;
    if (!parse_suite(p, &body, &end_line)) {
        p->func_depth = saved_func; p->in_async = saved_async; p->loop_depth = saved_loop;
        goto fail;
    }
    p->func_depth = saved_func; p->in_async = saved_async; p->loop_depth = saved_loop;
    cls = pnode(p, NK_ClassDef, start->line, start->col);
    if (cls == NULL) goto fail;
    cls->text = name->start; cls->text_len = name->len;
    {
        FourLists *four = (FourLists *)arena_bytes(p->arena, sizeof(FourLists));
        if (four == NULL) goto fail;
        memset(four, 0, sizeof(*four));
        four->l1 = body;
        four->l2 = list_from(p->arena, &bases);
        four->l3 = list_from(p->arena, &keywords);
        four->l4 = decorators;
        cls->u.four.l1 = four->l1;
        cls->u.four.l2 = four->l2;
        cls->u.four.l3 = four->l3;
        cls->u.four.l4 = four->l4;
    }
    cls->end_line = end_line;
    *out = cls;
    return 1;
fail:
    free(bases.items); free(keywords.items);
    return 0;
}

static Node *make_if_node(Parser *p, Token *start, Node *test, NodeList body,
                          NodeList orelse, uint32_t end_line)
{
    Node *n = pnode(p, NK_If, start->line, start->col);
    if (n == NULL) return NULL;
    NA(n) = test;
    n->u.x.list = body;
    n->u.x.list2 = orelse;
    n->end_line = end_line;
    return n;
}

static int parse_if(Parser *p, Token *start, Node **out)
{
    struct Branch { Token *tok; Node *test; NodeList body; uint32_t end; };
    struct Branch branches[64];
    int count = 0, i;
    NodeList orelse = { NULL, 0 };
    uint32_t end_line = start->line;
    Token *tok = start;
    for (;;) {
        Node *test;
        NodeList body = { NULL, 0 };
        uint32_t bend = tok->line;
        if (count >= 64) { p_fail(p); return 0; }
        advance(p); /* if / elif */
        test = parse_expr(p);
        if (test == NULL || !expect_op(p, OP_COLON)) return 0;
        if (!parse_suite(p, &body, &bend)) return 0;
        branches[count].tok = tok; branches[count].test = test;
        branches[count].body = body; branches[count].end = bend;
        count++;
        if (at_kw(p, "elif")) { tok = cur_tok(p); continue; }
        if (match_kw(p, "else")) {
            if (!expect_op(p, OP_COLON)) return 0;
            if (!parse_suite(p, &orelse, &end_line)) return 0;
        }
        break;
    }
    {
        Node *inner = NULL;
        NodeList next = orelse;
        uint32_t next_end = end_line;
        for (i = count - 1; i >= 0; i--) {
            uint32_t branch_end = branches[i].end;
            if (i == count - 1 && orelse.len > 0 && end_line > branch_end) branch_end = end_line;
            if (next.len > 0 && next_end > branch_end) branch_end = next_end;
            inner = make_if_node(p, branches[i].tok, branches[i].test,
                                 branches[i].body, next, branch_end);
            if (inner == NULL) return 0;
            next.len = 1;
            next.items = (Node **)arena_bytes(p->arena, sizeof(Node *));
            if (next.items == NULL) { p_fail(p); return 0; }
            next.items[0] = inner;
            next_end = branch_end;
        }
        *out = inner;
        return inner != NULL;
    }
}

static int parse_while(Parser *p, Token *start, Node **out)
{
    Node *test, *n;
    NodeList body = { NULL, 0 }, orelse = { NULL, 0 };
    uint32_t end_line = start->line;
    advance(p);
    test = parse_expr(p);
    if (test == NULL || !expect_op(p, OP_COLON)) return 0;
    p->loop_depth++;
    if (!parse_suite(p, &body, &end_line)) { p->loop_depth--; return 0; }
    if (match_kw(p, "else")) {
        if (!expect_op(p, OP_COLON)) { p->loop_depth--; return 0; }
        if (!parse_suite(p, &orelse, &end_line)) { p->loop_depth--; return 0; }
    }
    p->loop_depth--;
    n = pnode(p, NK_While, start->line, start->col);
    if (n == NULL) return 0;
    NA(n) = test; n->u.x.list = body; n->u.x.list2 = orelse;
    n->end_line = end_line;
    *out = n;
    return 1;
}

static int parse_for(Parser *p, int is_async, Token *start, Node **out)
{
    Node *target, *iter, *n;
    NodeList body = { NULL, 0 }, orelse = { NULL, 0 };
    uint32_t end_line = start->line;
    if (!expect_kw(p, "for")) return 0;
    if (is_async && !p->in_async) { p_fail(p); return 0; }
    target = parse_target_list(p);
    if (target == NULL || !set_context(p, target, NK_Store)) return 0;
    if (!expect_kw(p, "in")) return 0;
    iter = parse_exprlist(p);
    if (iter == NULL || !expect_op(p, OP_COLON)) return 0;
    p->loop_depth++;
    if (!parse_suite(p, &body, &end_line)) { p->loop_depth--; return 0; }
    if (match_kw(p, "else")) {
        if (!expect_op(p, OP_COLON)) { p->loop_depth--; return 0; }
        if (!parse_suite(p, &orelse, &end_line)) { p->loop_depth--; return 0; }
    }
    p->loop_depth--;
    n = pnode(p, is_async ? NK_AsyncFor : NK_For, start->line, start->col);
    if (n == NULL) return 0;
    NA(n) = target; NB(n) = iter;
    n->u.x.list = body; n->u.x.list2 = orelse;
    n->end_line = end_line;
    *out = n;
    return 1;
}

static int parse_with(Parser *p, int is_async, Token *start, Node **out)
{
    NodeVec items = { NULL, 0, 0 };
    NodeList body = { NULL, 0 };
    Node *n;
    uint32_t end_line = start->line;
    if (!expect_kw(p, "with")) return 0;
    if (is_async && !p->in_async) { p_fail(p); return 0; }
    for (;;) {
        Node *expr = parse_expr(p);
        Node *target = NULL;
        Node *item;
        if (expr == NULL) goto fail;
        if (match_kw(p, "as")) {
            target = parse_expr(p);
            if (target == NULL || !set_context(p, target, NK_Store)) goto fail;
        }
        item = pnode(p, NK_withitem, expr->line, expr->col);
        if (item == NULL) goto fail;
        NA(item) = expr; NB(item) = target;
        if (!vec_push(p->arena, &items, item)) goto fail;
        if (!match_op(p, OP_COMMA)) break;
    }
    if (!expect_op(p, OP_COLON)) goto fail;
    if (!parse_suite(p, &body, &end_line)) goto fail;
    n = pnode(p, is_async ? NK_AsyncWith : NK_With, start->line, start->col);
    if (n == NULL) goto fail;
    n->u.x.list = list_from(p->arena, &items);
    n->u.x.list2 = body;
    n->end_line = end_line;
    *out = n;
    return 1;
fail:
    free(items.items);
    return 0;
}

static int parse_try(Parser *p, Token *start, Node **out)
{
    NodeList body = { NULL, 0 }, orelse = { NULL, 0 }, finalbody = { NULL, 0 };
    NodeVec handlers = { NULL, 0, 0 };
    Node *n;
    uint32_t end_line = start->line;
    int seen_bare = 0, seen_finally = 0;
    advance(p); /* try */
    if (!expect_op(p, OP_COLON)) return 0;
    if (!parse_suite(p, &body, &end_line)) return 0;
    while (at_kw(p, "except")) {
        Token *et = advance(p);
        Node *etype = NULL, *handler;
        Token *ename = NULL;
        NodeList hbody = { NULL, 0 };
        uint32_t hend = et->line;
        if (at_op(p, OP_STAR)) { p_fail(p); goto fail; }
        if (seen_bare) { p_fail(p); goto fail; }
        if (!at_op(p, OP_COLON)) {
            etype = parse_expr(p);
            if (etype == NULL) goto fail;
            if (match_kw(p, "as")) {
                ename = expect_ident(p);
                if (ename == NULL) goto fail;
            }
        } else {
            seen_bare = 1;
        }
        if (!expect_op(p, OP_COLON)) goto fail;
        if (!parse_suite(p, &hbody, &hend)) goto fail;
        handler = pnode(p, NK_ExceptHandler, et->line, et->col);
        if (handler == NULL) goto fail;
        NA(handler) = etype;
        handler->u.x.list = hbody;
        if (ename != NULL) { handler->text = ename->start; handler->text_len = ename->len; }
        handler->end_line = hend;
        if (!vec_push(p->arena, &handlers, handler)) goto fail;
        if (hend > end_line) end_line = hend;
    }
    if (handlers.len > 0 && match_kw(p, "else")) {
        if (!expect_op(p, OP_COLON)) goto fail;
        if (!parse_suite(p, &orelse, &end_line)) goto fail;
    }
    if (match_kw(p, "finally")) {
        seen_finally = 1;
        if (!expect_op(p, OP_COLON)) goto fail;
        if (!parse_suite(p, &finalbody, &end_line)) goto fail;
    }
    if (handlers.len == 0 && !seen_finally) { p_fail(p); goto fail; }
    n = pnode(p, NK_Try, start->line, start->col);
    if (n == NULL) goto fail;
    n->u.four.l1 = body;
    n->u.four.l2 = list_from(p->arena, &handlers);
    n->u.four.l3 = orelse;
    n->u.four.l4 = finalbody;
    n->end_line = end_line;
    *out = n;
    return 1;
fail:
    free(handlers.items);
    return 0;
}

static int parse_decorated(Parser *p, NodeVec *out)
{
    NodeVec decorators = { NULL, 0, 0 };
    Token *start = cur_tok(p);
    int is_async = 0;
    Node *node = NULL;
    NodeList dec_list;
    while (at_op(p, OP_AT)) {
        Node *dec;
        advance(p);
        dec = parse_expr(p);
        if (dec == NULL) { free(decorators.items); return 0; }
        if (cur_tok(p)->type == TK_NEWLINE) advance(p);
        else { p_fail(p); free(decorators.items); return 0; }
        if (!vec_push(p->arena, &decorators, dec)) { free(decorators.items); return 0; }
    }
    dec_list = list_from(p->arena, &decorators);
    if (at_kw(p, "async")) {
        start = advance(p);
        if (!at_kw(p, "def")) { p_fail(p); return 0; }
        is_async = 1;
        if (!parse_function(p, 1, start, dec_list, &node)) return 0;
    } else if (at_kw(p, "def")) {
        start = cur_tok(p);
        if (!parse_function(p, 0, start, dec_list, &node)) return 0;
    } else if (at_kw(p, "class")) {
        start = cur_tok(p);
        if (!parse_class(p, start, dec_list, &node)) return 0;
    } else {
        p_fail(p);
        return 0;
    }
    if (!vec_push(p->arena, out, node)) return 0;
    (void)is_async;
    return 1;
}

static int parse_compound(Parser *p, NodeVec *out)
{
    Token *start = cur_tok(p);
    Node *node = NULL;
    if (at_op(p, OP_AT)) return parse_decorated(p, out);
    if (at_kw(p, "if")) {
        if (!parse_if(p, start, &node)) return 0;
    } else if (at_kw(p, "while")) {
        if (!parse_while(p, start, &node)) return 0;
    } else if (at_kw(p, "for")) {
        if (!parse_for(p, 0, start, &node)) return 0;
    } else if (at_kw(p, "try")) {
        if (!parse_try(p, start, &node)) return 0;
    } else if (at_kw(p, "with")) {
        if (!parse_with(p, 0, start, &node)) return 0;
    } else if (at_kw(p, "def")) {
        NodeList empty = { NULL, 0 };
        if (!parse_function(p, 0, start, empty, &node)) return 0;
    } else if (at_kw(p, "class")) {
        NodeList empty = { NULL, 0 };
        if (!parse_class(p, start, empty, &node)) return 0;
    } else if (at_kw(p, "async")) {
        Token *async_tok = advance(p);
        if (at_kw(p, "def")) {
            NodeList empty = { NULL, 0 };
            if (!parse_function(p, 1, async_tok, empty, &node)) return 0;
        } else if (at_kw(p, "for")) {
            if (!parse_for(p, 1, async_tok, &node)) return 0;
        } else if (at_kw(p, "with")) {
            if (!parse_with(p, 1, async_tok, &node)) return 0;
        } else {
            p_fail(p);
            return 0;
        }
    } else {
        p_fail(p);
        return 0;
    }
    return vec_push(p->arena, out, node);
}

static int parse_item(Parser *p, NodeVec *out)
{
    if (cur_tok(p)->type == TK_NEWLINE) { advance(p); return 1; }
    if (cur_tok(p)->type == TK_INDENT || cur_tok(p)->type == TK_DEDENT) {
        p_fail(p); return 0;
    }
    if (at_op(p, OP_AT) || at_kw(p, "if") || at_kw(p, "while") ||
        at_kw(p, "for") || at_kw(p, "try") || at_kw(p, "with") ||
        at_kw(p, "def") || at_kw(p, "class")) {
        return parse_compound(p, out);
    }
    if (at_kw(p, "async")) {
        Token *nxt = peek_tok(p, 1);
        if (tok_is_name(nxt, "def") || tok_is_name(nxt, "for") || tok_is_name(nxt, "with")) {
            return parse_compound(p, out);
        }
    }
    return parse_simple_stmt_line(p, out);
}

static Node *parse_module(Parser *p)
{
    NodeVec body = { NULL, 0, 0 };
    Node *mod;
    while (cur_tok(p)->type != TK_EOF) {
        if (cur_tok(p)->type == TK_NEWLINE) { advance(p); continue; }
        if (!parse_item(p, &body)) { free(body.items); return NULL; }
    }
    mod = pnode(p, NK_Module, 1, 0);
    if (mod == NULL) { free(body.items); return NULL; }
    mod->u.x.list = list_from(p->arena, &body);
    mod->end_line = p->last_end_line;
    return mod;
}

/* ---- native extractors -------------------------------------------------- */
enum {
    OPT_BARE_EXCEPT, OPT_BROAD_EXCEPT, OPT_SPECIFIC,
    OPT_REQUESTS, OPT_HTTPX, OPT_AIOHTTP, OPT_URLLIB,
    OPT_PRINT, OPT_LOGGING,
    OPT_INTEGER_CENTS, OPT_FLOAT,
    OPT_FSTRING, OPT_FORMAT, OPT_PERCENT,
    OPT_PYTEST, OPT_UNITTEST,
    OPT_ANNOTATED, OPT_UNANNOTATED,
    OPT_COUNT
};
static const char *OPT_STR[OPT_COUNT] = {
    "bare-except", "broad-except", "specific",
    "requests", "httpx", "aiohttp", "urllib",
    "print", "logging",
    "integer-cents", "float",
    "f-string", "format", "percent",
    "pytest", "unittest",
    "annotated", "unannotated"
};
static PyObject *g_option_objs[OPT_COUNT];

enum {
    BIT_EXCEPTIONS = 1u << 0,
    BIT_HTTP = 1u << 1,
    BIT_LOGGING = 1u << 2,
    BIT_MONEY = 1u << 3,
    BIT_STRING = 1u << 4,
    BIT_TEST = 1u << 5,
    BIT_TYPEHINTS = 1u << 6
};
static const char *CHECKER_IDS[7] = {
    "exceptions", "http-client", "logging", "money",
    "string-format", "test-framework", "type-hints"
};

typedef struct { uint32_t line, col; uint8_t opt; } RawSite;
typedef struct { RawSite *items; uint32_t len, cap; } SiteVec;

typedef struct { const char *name; uint32_t nlen; const char *target; uint32_t tlen; } Bind;
typedef struct { uint32_t first, last; } Span;

typedef struct {
    Arena *arena;
    unsigned mask;
    int is_test_file, is_script;
    SiteVec sites[7];
    Bind *binds;
    size_t nbinds, capbinds;
    Span *spans;
    size_t nspans, capspans;
    int oom;
} Extract;

static int add_site(Extract *e, int checker, uint32_t line, uint32_t col, int opt)
{
    SiteVec *v = &e->sites[checker];
    if (v->len == v->cap) {
        uint32_t cap = v->cap ? v->cap * 2 : 16;
        RawSite *next = (RawSite *)realloc(v->items, (size_t)cap * sizeof(RawSite));
        if (next == NULL) { e->oom = 1; return 0; }
        v->items = next;
        v->cap = cap;
    }
    v->items[v->len].line = line;
    v->items[v->len].col = col;
    v->items[v->len].opt = (uint8_t)opt;
    v->len++;
    return 1;
}

static int str_eq(const char *p, uint32_t plen, const char *lit)
{
    size_t n = strlen(lit);
    return plen == n && memcmp(p, lit, n) == 0;
}
static int str_starts(const char *p, uint32_t plen, const char *lit)
{
    size_t n = strlen(lit);
    return plen >= n && memcmp(p, lit, n) == 0;
}
static int str_ends(const char *p, uint32_t plen, const char *lit)
{
    size_t n = strlen(lit);
    return plen >= n && memcmp(p + plen - n, lit, n) == 0;
}

/* Explicit traversal stacks keep hostile deep ASTs off the C call stack. */
typedef struct { Node **items; size_t len, cap; } WalkStack;

static int walk_push(int *oom, WalkStack *st, Node *n)
{
    if (n == NULL) return 1;
    if (st->len == st->cap) {
        size_t cap = st->cap ? st->cap * 2 : 64;
        Node **next;
        if (cap > 2000000u) { *oom = 1; return 0; }
        next = (Node **)realloc(st->items, cap * sizeof(Node *));
        if (next == NULL) { *oom = 1; return 0; }
        st->items = next;
        st->cap = cap;
    }
    st->items[st->len++] = n;
    return 1;
}

static int walk_push_list(int *oom, WalkStack *st, NodeList list)
{
    uint32_t i;
    for (i = list.len; i > 0; i--) {
        if (!walk_push(oom, st, list.items[i - 1])) return 0;
    }
    return 1;
}

/* ---- import table for the http-client extractor -------------------------- */
static int bind_set(Extract *e, const char *name, uint32_t nlen,
                    const char *target, uint32_t tlen)
{
    size_t i;
    for (i = 0; i < e->nbinds; i++) {
        Bind *b = &e->binds[i];
        if (b->nlen == nlen && memcmp(b->name, name, nlen) == 0) {
            b->target = target;
            b->tlen = tlen;
            return 1;
        }
    }
    if (e->nbinds == e->capbinds) {
        size_t cap = e->capbinds ? e->capbinds * 2 : 16;
        Bind *next = (Bind *)realloc(e->binds, cap * sizeof(Bind));
        if (next == NULL) { e->oom = 1; return 0; }
        e->binds = next;
        e->capbinds = cap;
    }
    e->binds[e->nbinds].name = name;
    e->binds[e->nbinds].nlen = nlen;
    e->binds[e->nbinds].target = target;
    e->binds[e->nbinds].tlen = tlen;
    e->nbinds++;
    return 1;
}

static int bind_import(Extract *e, Node *al)
{
    const char *name = al->text, *asname = al->text2;
    uint32_t nlen = al->text_len, alen = al->text2_len;
    if (asname != NULL && alen > 0) {
        return bind_set(e, asname, alen, name, nlen);
    }
    {
        uint32_t top = 0;
        while (top < nlen && name[top] != '.') top++;
        return bind_set(e, name, top, name, top);
    }
}

static int bind_import_from(Extract *e, Node *n)
{
    const char *mod = n->text;
    uint32_t mlen = n->text_len;
    uint32_t i;
    if (n->aux != 0 || mod == NULL || mlen == 0) return 1;
    for (i = 0; i < n->u.x.list.len; i++) {
        Node *al = n->u.x.list.items[i];
        const char *aname = al->text, *asname = al->text2;
        uint32_t anlen = al->text_len, alen = al->text2_len;
        const char *key; uint32_t klen;
        char *target;
        uint32_t tlen;
        if (aname == NULL || str_eq(aname, anlen, "*")) continue;
        if (asname != NULL && alen > 0) { key = asname; klen = alen; }
        else { key = aname; klen = anlen; }
        tlen = mlen + 1 + anlen;
        target = (char *)arena_bytes(e->arena, (size_t)tlen);
        if (target == NULL) { e->oom = 1; return 0; }
        memcpy(target, mod, mlen);
        target[mlen] = '.';
        memcpy(target + mlen + 1, aname, anlen);
        if (!bind_set(e, key, klen, target, tlen)) return 0;
    }
    return 1;
}

static void collect_imports(Extract *e, Node *stmt)
{
    WalkStack st = { NULL, 0, 0 };
    if (!walk_push(&e->oom, &st, stmt)) return;
    while (st.len > 0 && !e->oom) {
        Node *n = st.items[--st.len];
        uint32_t i;
        if (n == NULL) continue;
        switch (n->kind) {
        case NK_Import:
            for (i = 0; i < n->u.x.list.len; i++) {
                if (!bind_import(e, n->u.x.list.items[i])) goto done;
            }
            break;
        case NK_ImportFrom:
            if (!bind_import_from(e, n)) goto done;
            break;
        case NK_If: case NK_For: case NK_AsyncFor: case NK_While:
            if (!walk_push_list(&e->oom, &st, n->u.x.list2)) goto done;
            if (!walk_push_list(&e->oom, &st, n->u.x.list)) goto done;
            break;
        case NK_With: case NK_AsyncWith:
            if (!walk_push_list(&e->oom, &st, n->u.x.list2)) goto done;
            break;
        case NK_Try:
            if (!walk_push_list(&e->oom, &st, n->u.four.l4)) goto done;
            if (!walk_push_list(&e->oom, &st, n->u.four.l3)) goto done;
            for (i = n->u.four.l2.len; i > 0; i--) {
                Node *h = n->u.four.l2.items[i - 1];
                if (h != NULL && !walk_push_list(&e->oom, &st, h->u.x.list)) goto done;
            }
            if (!walk_push_list(&e->oom, &st, n->u.four.l1)) goto done;
            break;
        default:
            break;
        }
    }
done:
    free(st.items);
}

static int http_option_for_path(const char *path, uint32_t len)
{
    static const char *requests_names[] = {"get","post","put","patch","delete","head","options","request","Session","session",NULL};
    static const char *httpx_names[] = {"get","post","put","patch","delete","head","options","request","stream","Client","AsyncClient",NULL};
    static const char *aiohttp_names[] = {"ClientSession","request",NULL};
    static const char *urllib_names[] = {"urlopen","urlretrieve",NULL};
    const char *dot = memchr(path, '.', len);
    uint32_t root_len = dot == NULL ? len : (uint32_t)(dot - path);
    const char *rest = dot == NULL ? NULL : dot + 1;
    uint32_t rest_len = dot == NULL ? 0 : (uint32_t)(len - (uint32_t)(rest - path));
    int i;
    if (str_eq(path, root_len, "requests")) {
        for (i = 0; requests_names[i]; i++) if (str_eq(rest, rest_len, requests_names[i])) return OPT_REQUESTS;
    } else if (str_eq(path, root_len, "httpx")) {
        for (i = 0; httpx_names[i]; i++) if (str_eq(rest, rest_len, httpx_names[i])) return OPT_HTTPX;
    } else if (str_eq(path, root_len, "aiohttp")) {
        for (i = 0; aiohttp_names[i]; i++) if (str_eq(rest, rest_len, aiohttp_names[i])) return OPT_AIOHTTP;
    } else if (str_eq(path, root_len, "urllib") && rest != NULL && rest_len > 8 &&
               memcmp(rest, "request.", 8) == 0) {
        rest += 8; rest_len -= 8;
        for (i = 0; urllib_names[i]; i++) if (str_eq(rest, rest_len, urllib_names[i])) return OPT_URLLIB;
    }
    return -1;
}

static const Bind *bind_get(Extract *e, const char *name, uint32_t nlen)
{
    size_t i;
    for (i = 0; i < e->nbinds; i++) {
        if (e->binds[i].nlen == nlen && memcmp(e->binds[i].name, name, nlen) == 0) {
            return &e->binds[i];
        }
    }
    return NULL;
}

static void http_call(Extract *e, Node *call)
{
    Node *func = NA(call);
    const Bind *b;
    if (func == NULL) return;
    if (func->kind == NK_Name) {
        int opt;
        b = bind_get(e, func->text, func->text_len);
        if (b == NULL) return;
        opt = http_option_for_path(b->target, b->tlen);
        if (opt >= 0) add_site(e, 1, call->line, call->col, opt);
        return;
    }
    if (func->kind == NK_Attribute) {
        Node *base = func;
        const char *attrs[64];
        uint32_t attr_lens[64];
        int count = 0;
        char buf[1024];
        uint32_t pos;
        while (base != NULL && base->kind == NK_Attribute) {
            if (count >= 64) return;
            attrs[count] = base->text;
            attr_lens[count] = base->text_len;
            count++;
            base = NA(base);
        }
        if (base == NULL || base->kind != NK_Name) return;
        b = bind_get(e, base->text, base->text_len);
        if (b == NULL) return;
        pos = b->tlen;
        if (pos + 2 >= sizeof(buf)) return;
        memcpy(buf, b->target, b->tlen);
        while (count > 0) {
            int i = count - 1;
            if (pos + 1 + attr_lens[i] >= sizeof(buf)) return;
            buf[pos++] = '.';
            memcpy(buf + pos, attrs[i], attr_lens[i]);
            pos += attr_lens[i];
            count--;
        }
        {
            int opt = http_option_for_path(buf, pos);
            if (opt >= 0) add_site(e, 1, call->line, call->col, opt);
        }
    }
}

/* ---- main-guard spans ---------------------------------------------------- */
static int is_main_guard(Node *test)
{
    Node *left, *right;
    if (test == NULL || test->kind != NK_Compare) return 0;
    if (test->u.x.list2.len != 1 || test->u.x.list.len != 1) return 0;
    if (test->u.x.list2.items[0]->kind != NK_Eq) return 0;
    left = NA(test);
    right = test->u.x.list.items[0];
    {
        int lname = left->kind == NK_Name && str_eq(left->text, left->text_len, "__name__");
        int rname = right->kind == NK_Name && str_eq(right->text, right->text_len, "__name__");
        int lmain = left->kind == NK_Constant && left->flags == CONST_STR &&
                    str_eq(left->text, left->text_len, "__main__");
        int rmain = right->kind == NK_Constant && right->flags == CONST_STR &&
                    str_eq(right->text, right->text_len, "__main__");
        return (lname && rmain) || (lmain && rname);
    }
}

static int add_span(Extract *e, uint32_t first, uint32_t last)
{
    if (e->nspans == e->capspans) {
        size_t cap = e->capspans ? e->capspans * 2 : 8;
        Span *next = (Span *)realloc(e->spans, cap * sizeof(Span));
        if (next == NULL) { e->oom = 1; return 0; }
        e->spans = next;
        e->capspans = cap;
    }
    e->spans[e->nspans].first = first;
    e->spans[e->nspans].last = last;
    e->nspans++;
    return 1;
}

static void collect_guards(Extract *e, Node *stmt)
{
    WalkStack st = { NULL, 0, 0 };
    if (!walk_push(&e->oom, &st, stmt)) return;
    while (st.len > 0 && !e->oom) {
        Node *n = st.items[--st.len];
        uint32_t i;
        if (n == NULL) continue;
        if (n->kind == NK_FunctionDef || n->kind == NK_AsyncFunctionDef ||
            n->kind == NK_ClassDef) {
            continue;
        }
        if (n->kind == NK_If && is_main_guard(NA(n))) {
            NodeList body = n->u.x.list;
            if (body.len > 0) {
                Node *first = body.items[0], *last = body.items[body.len - 1];
                uint32_t end = last->end_line ? last->end_line : last->line;
                if (!add_span(e, first->line, end)) goto done;
            }
        }
        switch (n->kind) {
        case NK_If: case NK_For: case NK_AsyncFor: case NK_While:
            if (!walk_push_list(&e->oom, &st, n->u.x.list2)) goto done;
            if (!walk_push_list(&e->oom, &st, n->u.x.list)) goto done;
            break;
        case NK_With: case NK_AsyncWith:
            if (!walk_push_list(&e->oom, &st, n->u.x.list2)) goto done;
            break;
        case NK_Try:
            if (!walk_push_list(&e->oom, &st, n->u.four.l4)) goto done;
            if (!walk_push_list(&e->oom, &st, n->u.four.l3)) goto done;
            for (i = n->u.four.l2.len; i > 0; i--) {
                Node *h = n->u.four.l2.items[i - 1];
                if (h != NULL && !walk_push_list(&e->oom, &st, h->u.x.list)) goto done;
            }
            if (!walk_push_list(&e->oom, &st, n->u.four.l1)) goto done;
            break;
        default:
            break;
        }
    }
done:
    free(st.items);
}

static int in_main_guard(Extract *e, uint32_t line)
{
    size_t i;
    for (i = 0; i < e->nspans; i++) {
        if (e->spans[i].first <= line && line <= e->spans[i].last) return 1;
    }
    return 0;
}

/* ---- individual checker extractors --------------------------------------- */
static int is_broad_expr(Extract *e, Node *n)
{
    WalkStack st = { NULL, 0, 0 };
    int found = 0;
    if (!walk_push(&e->oom, &st, n)) return 0;
    while (st.len > 0 && !e->oom) {
        Node *cur = st.items[--st.len];
        if (cur == NULL) continue;
        if (cur->kind == NK_Tuple) {
            if (!walk_push_list(&e->oom, &st, cur->u.x.list)) break;
        } else if (cur->kind == NK_Name) {
            if (str_eq(cur->text, cur->text_len, "Exception") ||
                str_eq(cur->text, cur->text_len, "BaseException")) {
                found = 1;
                break;
            }
        } else if (cur->kind == NK_Attribute) {
            Node *base = NA(cur);
            if ((str_eq(cur->text, cur->text_len, "Exception") ||
                 str_eq(cur->text, cur->text_len, "BaseException")) &&
                base != NULL && base->kind == NK_Name &&
                str_eq(base->text, base->text_len, "builtins")) {
                found = 1;
                break;
            }
        }
    }
    free(st.items);
    return found;
}

static void extract_exception(Extract *e, Node *n)
{
    int opt;
    if (n->kind != NK_ExceptHandler) return;
    if (NA(n) == NULL) opt = OPT_BARE_EXCEPT;
    else if (is_broad_expr(e, NA(n))) opt = OPT_BROAD_EXCEPT;
    else opt = OPT_SPECIFIC;
    add_site(e, 0, n->line, n->col, opt);
}

static int level_method(const char *s, uint32_t len)
{
    return str_eq(s, len, "debug") || str_eq(s, len, "info") || str_eq(s, len, "warning") ||
           str_eq(s, len, "warn") || str_eq(s, len, "error") || str_eq(s, len, "exception") ||
           str_eq(s, len, "critical") || str_eq(s, len, "fatal") || str_eq(s, len, "log");
}

static int last_name_eq(Node *node, const char *lit)
{
    if (node == NULL) return 0;
    if (node->kind == NK_Name || node->kind == NK_Attribute) {
        return str_eq(node->text, node->text_len, lit);
    }
    return 0;
}

static int is_logger(Node *node)
{
    const char *s; uint32_t len, i, start, end;
    if (node == NULL) return 0;
    if (node->kind == NK_Call) return last_name_eq(NA(node), "getLogger");
    if (node->kind == NK_Name || node->kind == NK_Attribute) {
        s = node->text; len = node->text_len;
    } else {
        return 0;
    }
    start = 0; end = len;
    while (start < end && s[start] == '_') start++;
    while (end > start && s[end - 1] == '_') end--;
    len = end - start;
    s += start;
    if (str_eq(s, len, "log") || str_eq(s, len, "logging")) return 1;
    for (i = 0; i + 6 <= len; i++) {
        int k;
        int ok = 1;
        for (k = 0; k < 6; k++) {
            char c = s[i + k];
            if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
            if (c != "logger"[k]) { ok = 0; break; }
        }
        if (ok) return 1;
    }
    return 0;
}

static void extract_logging(Extract *e, Node *n)
{
    Node *func;
    if (n->kind != NK_Call) return;
    func = NA(n);
    if (func == NULL) return;
    if (func->kind == NK_Name && str_eq(func->text, func->text_len, "print")) {
        if (!(e->is_script || in_main_guard(e, n->line))) {
            add_site(e, 2, n->line, n->col, OPT_PRINT);
        }
        return;
    }
    if (func->kind == NK_Attribute && level_method(func->text, func->text_len) &&
        is_logger(NA(func))) {
        add_site(e, 2, n->line, n->col, OPT_LOGGING);
    }
}

static int is_str_constant(Node *n)
{
    return n != NULL && n->kind == NK_Constant && n->flags == CONST_STR;
}

static void extract_string_format(Extract *e, Node *n)
{
    if (n->kind == NK_JoinedStr) {
        add_site(e, 4, n->line, n->col, OPT_FSTRING);
    } else if (n->kind == NK_Call) {
        Node *func = NA(n);
        if (func != NULL && func->kind == NK_Attribute &&
            str_eq(func->text, func->text_len, "format") && is_str_constant(NA(func))) {
            add_site(e, 4, n->line, n->col, OPT_FORMAT);
        }
    } else if (n->kind == NK_BinOp) {
        if (NB(n) != NULL && NB(n)->kind == NK_Mod && is_str_constant(NA(n))) {
            add_site(e, 4, n->line, n->col, OPT_PERCENT);
        }
    }
}

static const char *class_base_name(Node *base, uint32_t *len)
{
    if (base == NULL) return NULL;
    if (base->kind == NK_Name) { *len = base->text_len; return base->text; }
    if (base->kind == NK_Attribute) {
        Node *val = NA(base);
        if (val != NULL && val->kind == NK_Name &&
            str_eq(val->text, val->text_len, "unittest")) {
            *len = base->text_len;
            return base->text;
        }
    }
    return NULL;
}

static void add_test_functions(Extract *e, NodeList body)
{
    uint32_t i;
    for (i = 0; i < body.len; i++) {
        Node *stmt = body.items[i];
        if ((stmt->kind == NK_FunctionDef || stmt->kind == NK_AsyncFunctionDef) &&
            str_starts(stmt->text, stmt->text_len, "test_")) {
            add_site(e, 5, stmt->line, stmt->col, OPT_PYTEST);
        }
    }
}

static void extract_test_framework(Extract *e, Node *n)
{
    if (!e->is_test_file) return;
    if (n->kind == NK_Module) {
        add_test_functions(e, n->u.x.list);
    } else if (n->kind == NK_ClassDef) {
        NodeList bases = n->u.four.l2;
        uint32_t i;
        int is_unittest = 0, all_object = 1;
        for (i = 0; i < bases.len; i++) {
            uint32_t blen = 0;
            const char *bname = class_base_name(bases.items[i], &blen);
            if (bname == NULL) {
                all_object = 0;
            } else if (str_eq(bname, blen, "TestCase") ||
                       str_eq(bname, blen, "IsolatedAsyncioTestCase")) {
                is_unittest = 1;
            } else if (!str_eq(bname, blen, "object")) {
                all_object = 0;
            }
        }
        if (is_unittest) {
            add_site(e, 5, n->line, n->col, OPT_UNITTEST);
        } else if (str_starts(n->text, n->text_len, "Test") && all_object) {
            add_test_functions(e, n->u.four.l1);
        }
    }
}

static int is_ignored_first(Node *arg)
{
    return arg != NULL && (str_eq(arg->text, arg->text_len, "self") ||
                           str_eq(arg->text, arg->text_len, "cls"));
}

static int arg_has_annotation(Node *arg)
{
    return arg != NULL && NA(arg) != NULL;
}

static void extract_type_hints(Extract *e, Node *n)
{
    ArgsPayload *ap;
    Node *args;
    uint32_t i, start;
    int annotated;
    if (n->kind != NK_FunctionDef && n->kind != NK_AsyncFunctionDef) return;
    annotated = NB(n) != NULL;
    args = NA(n);
    if (args == NULL || args->kind != NK_arguments || args->u.args.args == NULL) return;
    ap = args->u.args.args;
    if (!annotated) {
        if (ap->posonlyargs.len > 0) {
            start = is_ignored_first(ap->posonlyargs.items[0]) ? 1 : 0;
            for (i = start; i < ap->posonlyargs.len; i++) {
                if (arg_has_annotation(ap->posonlyargs.items[i])) { annotated = 1; break; }
            }
            start = 0;
        } else {
            start = (ap->args.len > 0 && is_ignored_first(ap->args.items[0])) ? 1 : 0;
        }
        if (!annotated) {
            for (i = start; i < ap->args.len; i++) {
                if (arg_has_annotation(ap->args.items[i])) { annotated = 1; break; }
            }
        }
        if (!annotated) {
            for (i = 0; i < ap->kwonlyargs.len; i++) {
                if (arg_has_annotation(ap->kwonlyargs.items[i])) { annotated = 1; break; }
            }
        }
        if (!annotated && arg_has_annotation(ap->vararg)) annotated = 1;
        if (!annotated && arg_has_annotation(ap->kwarg)) annotated = 1;
    }
    add_site(e, 6, n->line, n->col, annotated ? OPT_ANNOTATED : OPT_UNANNOTATED);
}

/* ---- money --------------------------------------------------------------- */
static int money_word(const char *s, uint32_t len)
{
    static const char *words[] = {
        "price","prices","amount","amounts","total","totals","subtotal","cost","costs",
        "cents","fee","fees","balance","payment","refund","tax","discount","salary",
        "wage","revenue",NULL
    };
    int i;
    for (i = 0; words[i]; i++) if (str_eq(s, len, words[i])) return 1;
    return 0;
}

static int ascii_lower(char c) { return (c >= 'A' && c <= 'Z') ? (char)(c - 'A' + 'a') : c; }
static int is_upper_c(char c) { return c >= 'A' && c <= 'Z'; }
static int is_lower_c(char c) { return c >= 'a' && c <= 'z'; }
static int is_digit_c(char c) { return c >= '0' && c <= '9'; }

static int is_named_like_money(const char *s, uint32_t len)
{
    uint32_t i = 0;
    if (s == NULL) return 0;
    while (i < len) {
        unsigned char c = (unsigned char)s[i];
        uint32_t start = i, end;
        if (is_upper_c((char)c)) {
            /* Find the consecutive uppercase run. */
            uint32_t run_end = i;
            while (run_end < len && is_upper_c(s[run_end])) run_end++;
            if (run_end - i >= 2 && run_end < len && is_lower_c(s[run_end])) {
                /* [A-Z]+(?=[A-Z][a-z]): drop the last uppercase of the run. */
                end = run_end - 1;
            } else if (run_end < len && is_lower_c(s[run_end])) {
                end = run_end;
                while (end < len && is_lower_c(s[end])) end++;
            } else {
                end = run_end;
            }
            i = end;
        } else if (is_lower_c((char)c)) {
            end = i;
            while (end < len && is_lower_c(s[end])) end++;
            i = end;
        } else if (is_digit_c((char)c)) {
            end = i;
            while (end < len && is_digit_c(s[end])) end++;
            i = end;
        } else {
            i++;
            continue;
        }
        if (end > start) {
            char buf[128];
            uint32_t n = end - start, k;
            if (n < sizeof(buf)) {
                for (k = 0; k < n; k++) buf[k] = ascii_lower(s[start + k]);
                if (money_word(buf, n)) return 1;
            }
        }
    }
    return 0;
}

static int ends_with_cents(Node *n)
{
    if (n == NULL) return 0;
    if (n->kind == NK_Name || n->kind == NK_Attribute) {
        return str_ends(n->text, n->text_len, "_cents");
    }
    return 0;
}

static int money_option_of(Node *value)
{
    if (value == NULL) return -1;
    if (value->kind == NK_UnaryOp && NB(value) != NULL &&
        (NA(value)->kind == NK_UAdd || NA(value)->kind == NK_USub)) {
        value = NB(value);
    }
    if (value->kind == NK_Constant) {
        if (value->flags == CONST_INT) return OPT_INTEGER_CENTS;
        if (value->flags == CONST_FLOAT) return OPT_FLOAT;
        return -1;
    }
    if (value->kind == NK_Call) {
        Node *func = NA(value);
        if (func != NULL && ((func->kind == NK_Name &&
            str_eq(func->text, func->text_len, "Decimal")) ||
            (func->kind == NK_Attribute && str_eq(func->text, func->text_len, "Decimal")))) {
            return OPT_INTEGER_CENTS;
        }
        return -1;
    }
    if (ends_with_cents(value)) return OPT_INTEGER_CENTS;
    return -1;
}

static void money_site_for(Extract *e, Node *target, Node *value)
{
    const char *ident = NULL;
    uint32_t len = 0;
    int opt;
    if (target == NULL) return;
    if (target->kind == NK_Name || target->kind == NK_Attribute) {
        ident = target->text; len = target->text_len;
    } else {
        return;
    }
    if (!is_named_like_money(ident, len)) return;
    opt = money_option_of(value);
    if (opt >= 0) add_site(e, 3, target->line, target->col, opt);
}

static void extract_money(Extract *e, Node *n)
{
    if (n->kind == NK_Assign) {
        uint32_t i;
        for (i = 0; i < n->u.x.list.len; i++) {
            money_site_for(e, n->u.x.list.items[i], NA(n));
        }
    } else if (n->kind == NK_AnnAssign || n->kind == NK_AugAssign || n->kind == NK_NamedExpr) {
        if (NC(n) != NULL) money_site_for(e, NA(n), NC(n));
    } else if (n->kind == NK_Call) {
        uint32_t i;
        for (i = 0; i < n->u.x.list2.len; i++) {
            Node *kw = n->u.x.list2.items[i];
            int opt;
            if (kw->text == NULL || !is_named_like_money(kw->text, kw->text_len)) continue;
            opt = money_option_of(NA(kw));
            if (opt >= 0) add_site(e, 3, kw->line, kw->col, opt);
        }
    }
}

/* ---- AST visitor (pre-order, all CPython child nodes) -------------------- */
static void visit_node(Extract *e, Node *root)
{
    WalkStack st = { NULL, 0, 0 };
    int *oom = &e->oom;
    if (!walk_push(oom, &st, root)) return;
    while (st.len > 0 && !e->oom) {
        Node *n = st.items[--st.len];
        if (n == NULL) continue;
        if ((e->mask & BIT_EXCEPTIONS) && n->kind == NK_ExceptHandler) extract_exception(e, n);
        if ((e->mask & BIT_HTTP) && n->kind == NK_Call) http_call(e, n);
        if ((e->mask & BIT_LOGGING) && n->kind == NK_Call) extract_logging(e, n);
        if (e->mask & BIT_MONEY) {
            if (n->kind == NK_Assign || n->kind == NK_AnnAssign || n->kind == NK_AugAssign ||
                n->kind == NK_NamedExpr || n->kind == NK_Call) {
                extract_money(e, n);
            }
        }
        if ((e->mask & BIT_STRING) &&
            (n->kind == NK_JoinedStr || n->kind == NK_Call || n->kind == NK_BinOp)) {
            extract_string_format(e, n);
        }
        if ((e->mask & BIT_TEST) && (n->kind == NK_Module || n->kind == NK_ClassDef)) {
            extract_test_framework(e, n);
        }
        if ((e->mask & BIT_TYPEHINTS) &&
            (n->kind == NK_FunctionDef || n->kind == NK_AsyncFunctionDef)) {
            extract_type_hints(e, n);
        }
        /* Push children in reverse pre-order so the explicit stack pops in the
         * exact recursive visitation order. */
        switch (n->kind) {
        case NK_Module:
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            break;
        case NK_Expr: case NK_Return: case NK_arg: case NK_keyword:
        case NK_Attribute: case NK_FormattedValue: case NK_Starred: case NK_Await:
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_Assign:
            if (!walk_push(oom, &st, NA(n))) goto done;
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            break;
        case NK_AugAssign: case NK_AnnAssign: case NK_IfExp: case NK_Slice:
            if (!walk_push(oom, &st, NC(n))) goto done;
            if (!walk_push(oom, &st, NB(n))) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_Delete:
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            break;
        case NK_Raise: case NK_Assert: case NK_withitem: case NK_Subscript:
            if (!walk_push(oom, &st, NB(n))) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_Import: case NK_ImportFrom: case NK_JoinedStr: case NK_Set:
        case NK_List: case NK_Tuple:
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            break;
        case NK_If: case NK_While:
            if (!walk_push_list(oom, &st, n->u.x.list2)) goto done;
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_For: case NK_AsyncFor:
            if (!walk_push_list(oom, &st, n->u.x.list2)) goto done;
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NB(n))) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_With: case NK_AsyncWith:
            if (!walk_push_list(oom, &st, n->u.x.list2)) goto done;
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            break;
        case NK_Try:
            if (!walk_push_list(oom, &st, n->u.four.l4)) goto done;
            if (!walk_push_list(oom, &st, n->u.four.l3)) goto done;
            if (!walk_push_list(oom, &st, n->u.four.l2)) goto done;
            if (!walk_push_list(oom, &st, n->u.four.l1)) goto done;
            break;
        case NK_ExceptHandler:
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_FunctionDef: case NK_AsyncFunctionDef:
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NB(n))) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            if (!walk_push_list(oom, &st, n->u.x.list2)) goto done;
            break;
        case NK_ClassDef:
            if (!walk_push_list(oom, &st, n->u.four.l1)) goto done;
            if (!walk_push_list(oom, &st, n->u.four.l3)) goto done;
            if (!walk_push_list(oom, &st, n->u.four.l2)) goto done;
            if (!walk_push_list(oom, &st, n->u.four.l4)) goto done;
            break;
        case NK_arguments: {
            ArgsPayload *ap = n->u.args.args;
            if (ap != NULL) {
                if (!walk_push_list(oom, &st, ap->defaults)) goto done;
                if (!walk_push(oom, &st, ap->kwarg)) goto done;
                if (!walk_push_list(oom, &st, ap->kw_defaults)) goto done;
                if (!walk_push_list(oom, &st, ap->kwonlyargs)) goto done;
                if (!walk_push(oom, &st, ap->vararg)) goto done;
                if (!walk_push_list(oom, &st, ap->args)) goto done;
                if (!walk_push_list(oom, &st, ap->posonlyargs)) goto done;
            }
            break;
        }
        case NK_Call:
            if (!walk_push_list(oom, &st, n->u.x.list2)) goto done;
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_BinOp:
            if (!walk_push(oom, &st, NC(n))) goto done;
            if (!walk_push(oom, &st, NB(n))) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_UnaryOp:
            if (!walk_push(oom, &st, NB(n))) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_BoolOp:
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_Compare:
            if (!walk_push_list(oom, &st, n->u.x.list2)) goto done;
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_Dict:
            if (!walk_push_list(oom, &st, n->u.x.list2)) goto done;
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            break;
        case NK_ListComp: case NK_SetComp: case NK_GeneratorExp:
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_DictComp:
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NB(n))) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        case NK_comprehension:
            if (!walk_push_list(oom, &st, n->u.x.list)) goto done;
            if (!walk_push(oom, &st, NB(n))) goto done;
            if (!walk_push(oom, &st, NA(n))) goto done;
            break;
        default:
            /* operator leaves, names/constants/contexts and aliases have no children */
            break;
        }
    }
done:
    free(st.items);
}

/* ---- CPython module ------------------------------------------------------ */
static void extract_free(Extract *e)
{
    int i;
    for (i = 0; i < 7; i++) free(e->sites[i].items);
    free(e->binds);
    free(e->spans);
}

static int tuple_set_owned(PyObject *tuple, Py_ssize_t index, PyObject *value)
{
    if (value == NULL) return -1;
    if (PyTuple_SetItem(tuple, index, value) != 0) {
        Py_DECREF(value);
        return -1;
    }
    return 0;
}

static PyObject *make_site_row(unsigned long line, unsigned long col, PyObject *option)
{
    PyObject *line_obj = PyLong_FromUnsignedLong(line);
    PyObject *col_obj = PyLong_FromUnsignedLong(col);
    PyObject *row;
    if (line_obj == NULL || col_obj == NULL) {
        Py_XDECREF(line_obj);
        Py_XDECREF(col_obj);
        return NULL;
    }
    row = PyTuple_Pack(3, line_obj, col_obj, option);
    Py_DECREF(line_obj);
    Py_DECREF(col_obj);
    return row;
}

static PyObject *build_result(Extract *e, uint32_t nodes)
{
    PyObject *entries = PyTuple_New(7);
    PyObject *count;
    PyObject *result;
    int idx;
    if (entries == NULL) return NULL;
    for (idx = 0; idx < 7; idx++) {
        PyObject *sites;
        uint32_t i;
        if (!(e->mask & (1u << idx))) {
            Py_INCREF(Py_None);
            if (tuple_set_owned(entries, idx, Py_None) < 0) {
                Py_DECREF(entries);
                return NULL;
            }
            continue;
        }
        sites = PyTuple_New((Py_ssize_t)e->sites[idx].len);
        if (sites == NULL) { Py_DECREF(entries); return NULL; }
        for (i = 0; i < e->sites[idx].len; i++) {
            RawSite *rs = &e->sites[idx].items[i];
            PyObject *row = make_site_row(rs->line, rs->col, g_option_objs[rs->opt]);
            if (row == NULL || tuple_set_owned(sites, (Py_ssize_t)i, row) < 0) {
                Py_DECREF(sites);
                Py_DECREF(entries);
                return NULL;
            }
        }
        {
            PyObject *cid = PyUnicode_FromString(CHECKER_IDS[idx]);
            PyObject *pair;
            if (cid == NULL) { Py_DECREF(sites); Py_DECREF(entries); return NULL; }
            pair = PyTuple_Pack(2, cid, sites);
            Py_DECREF(cid);
            Py_DECREF(sites);
            if (pair == NULL) { Py_DECREF(entries); return NULL; }
            if (tuple_set_owned(entries, idx, pair) < 0) {
                Py_DECREF(entries);
                return NULL;
            }
        }
    }
    count = PyLong_FromUnsignedLong(nodes);
    if (count == NULL) { Py_DECREF(entries); return NULL; }
    result = PyTuple_Pack(2, count, entries);
    Py_DECREF(count);
    Py_DECREF(entries);
    return result;
}

static PyObject *py_analyze(PyObject *self, PyObject *args)
{
    Py_buffer view;
    int is_test_file, is_script;
    unsigned int mask;
    Arena arena;
    Lexer lx;
    Parser p;
    Extract e;
    Node *root;
    PyObject *result = NULL;
    size_t i;
    (void)self;
    if (!PyArg_ParseTuple(args, "y*ppI", &view, &is_test_file, &is_script, &mask)) {
        return NULL;
    }
    if (view.len > 4u * 1024u * 1024u || view.len < 0) {
        PyBuffer_Release(&view);
        Py_RETURN_NONE;
    }
    for (i = 0; i < (size_t)view.len; i++) {
        unsigned char c = (unsigned char)((const char *)view.buf)[i];
        if (c == 0 || c >= 0x80) {
            PyBuffer_Release(&view);
            Py_RETURN_NONE; /* encoding/BOM/cookie/NUL edges use Python */
        }
    }
    memset(&arena, 0, sizeof(arena));
    memset(&lx, 0, sizeof(lx));
    if (!tokenize((const char *)view.buf, (size_t)view.len, &arena, &lx)) {
        if (lx.status == 2 || arena.status == 2) { PyErr_NoMemory(); }
        else { Py_INCREF(Py_None); result = Py_None; }
        free(lx.tokens);
        arena_free(&arena);
        PyBuffer_Release(&view);
        return result;
    }
    memset(&p, 0, sizeof(p));
    p.arena = &arena;
    p.tokens = lx.tokens;
    p.ntokens = lx.ntokens;
    root = parse_module(&p);
    if (root == NULL || p.failed || arena.status != 0) {
        if (arena.status == 2) { PyErr_NoMemory(); }
        else { Py_INCREF(Py_None); result = Py_None; }
        free(lx.tokens);
        arena_free(&arena);
        PyBuffer_Release(&view);
        return result;
    }
    memset(&e, 0, sizeof(e));
    e.arena = &arena;
    e.mask = mask;
    e.is_test_file = is_test_file ? 1 : 0;
    e.is_script = is_script ? 1 : 0;
    if (mask & BIT_HTTP) {
        uint32_t k;
        for (k = 0; k < root->u.x.list.len; k++) collect_imports(&e, root->u.x.list.items[k]);
    }
    if (mask & BIT_LOGGING) {
        uint32_t k;
        for (k = 0; k < root->u.x.list.len; k++) collect_guards(&e, root->u.x.list.items[k]);
    }
    visit_node(&e, root);
    if (e.oom || arena.status == 2) {
        PyErr_NoMemory();
        result = NULL;
    } else {
        result = build_result(&e, arena.node_count);
    }
    extract_free(&e);
    free(lx.tokens);
    arena_free(&arena);
    PyBuffer_Release(&view);
    return result;
}

static PyMethodDef native_parse_methods[] = {
    {"analyze", py_analyze, METH_VARARGS,
     "Parse certified ASCII Python into an arena AST and run built-in extractors."},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef native_parse_module = {
    PyModuleDef_HEAD_INIT,
    "_native_parse",
    "Optional arena Python parser and built-in extractors (CON-59 Slice 2B).",
    -1,
    native_parse_methods,
    NULL,
    NULL,
    NULL,
    NULL
};

PyMODINIT_FUNC PyInit__native_parse(void)
{
    int i;
    for (i = 0; i < OPT_COUNT; i++) {
        g_option_objs[i] = PyUnicode_InternFromString(OPT_STR[i]);
        if (g_option_objs[i] == NULL) return NULL;
    }
    return PyModule_Create(&native_parse_module);
}
