/*
 * _native_report.c: optional CPython-API JSON site-row writer (CON-59 Slice 2A).
 *
 * The C writer is used only for validated CompactSiteResults and TrustedSiteResults.
 * Unique path/option strings are pre-escaped through the existing Python
 * _string_bytes (json.dumps(ensure_ascii=True)) once and interned into a C table.
 * Each chunk packs a bounded batch of rows while holding the GIL, then renders the
 * byte-identical JSON text into a C buffer with the GIL released. Generic or
 * hand-built rows never reach here; jsonreport.py keeps the defensive Python path.
 */
#define PY_SSIZE_T_CLEAN
#ifndef Py_LIMITED_API
#define Py_LIMITED_API 0x030B0000
#endif
#include <Python.h>

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define NATIVE_CHUNK_ROWS 16384

typedef struct {
    int64_t col;
    int64_t line;
    Py_ssize_t file_id;
    Py_ssize_t option_id; /* -1 means JSON null */
    int follows;
    int recent;
} Row;

typedef struct {
    PyObject_HEAD
    int mode; /* 0 = CompactSiteResults sites, 1 = TrustedSiteResults rows */
    PyObject *sites;
    PyObject *follow_map;
    PyObject *recent_by_file;
    PyObject *string_bytes;
    PyObject *key_col;
    PyObject *key_line;
    PyObject *key_file;
    PyObject *key_option;
    PyObject *key_site;
    PyObject *key_follows;
    PyObject *key_recent;
    Py_ssize_t total;
    Py_ssize_t pos;

    char *seg[7];
    Py_ssize_t seg_len[7];
    char *inner;
    Py_ssize_t inner_len;
    char *separating;
    Py_ssize_t sep_len;
    char *closing;
    Py_ssize_t closing_len;

    PyObject *intern;
    char **str_data;
    Py_ssize_t *str_len;
    size_t n_str;
    size_t cap_str;

    PyObject *last_file;
    Py_ssize_t last_file_id;
    PyObject *last_recent;
    int last_recent_is_set;
    PyObject *last_option;
    Py_ssize_t last_option_id;

    Row *rows;
    char *out;
    size_t out_cap;
    size_t out_len;
} Writer;

static PyTypeObject *WriterType = NULL;

static int append_bytes(Writer *w, const char *data, size_t len) {
    if (len == 0) {
        return 0;
    }
    if (w->out_len + len > w->out_cap) {
        size_t cap = w->out_cap ? w->out_cap : 65536;
        while (cap < w->out_len + len) {
            if (cap > (size_t)-1 / 2) {
                return -1;
            }
            cap *= 2;
        }
        char *grown = (char *)realloc(w->out, cap);
        if (grown == NULL) {
            return -1;
        }
        w->out = grown;
        w->out_cap = cap;
    }
    memcpy(w->out + w->out_len, data, len);
    w->out_len += len;
    return 0;
}

static int format_i64(int64_t value, char *buf) {
    char tmp[32];
    uint64_t u;
    int n = 0;
    int pos = 0;
    if (value < 0) {
        buf[pos++] = '-';
        u = (uint64_t)(-(value + 1));
        u += 1;
    } else {
        u = (uint64_t)value;
    }
    do {
        tmp[n++] = (char)('0' + (u % 10));
        u /= 10;
    } while (u != 0);
    while (n > 0) {
        buf[pos++] = tmp[--n];
    }
    return pos;
}

static int ensure_str_cap(Writer *w) {
    if (w->n_str < w->cap_str) {
        return 0;
    }
    size_t cap = w->cap_str ? w->cap_str * 2 : 64;
    char **data = (char **)realloc(w->str_data, cap * sizeof(char *));
    if (data == NULL) {
        return -1;
    }
    w->str_data = data;
    Py_ssize_t *lens = (Py_ssize_t *)realloc(w->str_len, cap * sizeof(Py_ssize_t));
    if (lens == NULL) {
        return -1;
    }
    w->str_len = lens;
    w->cap_str = cap;
    return 0;
}

static int intern_string(Writer *w, PyObject *value, Py_ssize_t *out_id) {
    PyObject *found = PyDict_GetItemWithError(w->intern, value);
    if (found != NULL) {
        Py_ssize_t id = PyLong_AsSsize_t(found);
        if (id == -1 && PyErr_Occurred()) {
            return -1;
        }
        *out_id = id;
        return 0;
    }
    if (PyErr_Occurred()) {
        return -1;
    }
    PyObject *call_args = PyTuple_Pack(1, value);
    if (call_args == NULL) {
        return -1;
    }
    PyObject *encoded = PyObject_CallObject(w->string_bytes, call_args);
    Py_DECREF(call_args);
    if (encoded == NULL) {
        return -1;
    }
    if (!PyBytes_Check(encoded)) {
        Py_DECREF(encoded);
        PyErr_SetString(PyExc_TypeError, "_string_bytes must return bytes");
        return -1;
    }
    Py_ssize_t len = 0;
    char *raw = NULL;
    if (PyBytes_AsStringAndSize(encoded, &raw, &len) < 0) {
        Py_DECREF(encoded);
        return -1;
    }
    if (ensure_str_cap(w) < 0) {
        Py_DECREF(encoded);
        PyErr_NoMemory();
        return -1;
    }
    size_t alloc_len = len > 0 ? (size_t)len : 1;
    char *copy = (char *)malloc(alloc_len);
    if (copy == NULL) {
        Py_DECREF(encoded);
        PyErr_NoMemory();
        return -1;
    }
    if (len > 0) {
        memcpy(copy, raw, (size_t)len);
    }
    Py_DECREF(encoded);
    Py_ssize_t id = (Py_ssize_t)w->n_str;
    w->str_data[w->n_str] = copy;
    w->str_len[w->n_str] = len;
    w->n_str += 1;
    PyObject *id_obj = PyLong_FromSsize_t(id);
    if (id_obj == NULL) {
        return -1;
    }
    int rc = PyDict_SetItem(w->intern, value, id_obj);
    Py_DECREF(id_obj);
    if (rc < 0) {
        return -1;
    }
    *out_id = id;
    return 0;
}

static int get_int64(PyObject *obj, const char *what, int64_t *out) {
    if (!PyLong_CheckExact(obj)) {
        PyErr_Format(PyExc_TypeError, "site %s is not an exact int", what);
        return -1;
    }
    int overflow = 0;
    long long value = PyLong_AsLongLongAndOverflow(obj, &overflow);
    if (value == -1 && PyErr_Occurred()) {
        return -1;
    }
    if (overflow != 0) {
        PyErr_Format(PyExc_OverflowError, "site %s exceeds 64-bit range", what);
        return -1;
    }
    *out = (int64_t)value;
    return 0;
}

static int pack_compact_row(Writer *w, PyObject *site, Row *row) {
    PyObject *col_obj = PyObject_GetAttr(site, w->key_col);
    if (col_obj == NULL) {
        return -1;
    }
    PyObject *line_obj = PyObject_GetAttr(site, w->key_line);
    if (line_obj == NULL) {
        Py_DECREF(col_obj);
        return -1;
    }
    PyObject *file_obj = PyObject_GetAttr(site, w->key_file);
    if (file_obj == NULL) {
        Py_DECREF(col_obj);
        Py_DECREF(line_obj);
        return -1;
    }
    PyObject *option_obj = PyObject_GetAttr(site, w->key_option);
    if (option_obj == NULL) {
        Py_DECREF(col_obj);
        Py_DECREF(line_obj);
        Py_DECREF(file_obj);
        return -1;
    }
    int rc = -1;
    Py_ssize_t file_id = 0;
    Py_ssize_t option_id = -1;
    PyObject *follow_obj = NULL;
    int recent = 0;
    if (get_int64(col_obj, "col", &row->col) < 0 ||
        get_int64(line_obj, "line", &row->line) < 0) {
        goto done;
    }
    if (!PyUnicode_Check(file_obj)) {
        PyErr_SetString(PyExc_TypeError, "site file is not a str");
        goto done;
    }
    if (option_obj != Py_None && !PyUnicode_Check(option_obj)) {
        PyErr_SetString(PyExc_TypeError, "site option is not a str or None");
        goto done;
    }
    if (file_obj == w->last_file) {
        file_id = w->last_file_id;
        Py_DECREF(file_obj);
        file_obj = NULL;
    } else {
        if (intern_string(w, file_obj, &file_id) < 0) {
            goto done;
        }
        Py_XDECREF(w->last_file);
        Py_XDECREF(w->last_recent);
        w->last_file = file_obj;
        file_obj = NULL;
        w->last_file_id = file_id;
        w->last_recent = NULL;
        w->last_recent_is_set = 0;
        if (w->recent_by_file != Py_None) {
            PyObject *recent_set = PyDict_GetItemWithError(w->recent_by_file, w->last_file);
            if (recent_set == NULL) {
                if (PyErr_Occurred()) {
                    goto done;
                }
            } else {
                Py_INCREF(recent_set);
                w->last_recent = recent_set;
                w->last_recent_is_set = PyAnySet_Check(recent_set);
            }
        }
    }
    if (option_obj == w->last_option) {
        option_id = w->last_option_id;
        Py_DECREF(option_obj);
        option_obj = NULL;
    } else {
        if (option_obj == Py_None) {
            option_id = -1;
        } else if (intern_string(w, option_obj, &option_id) < 0) {
            goto done;
        }
        Py_XDECREF(w->last_option);
        w->last_option = option_obj;
        option_obj = NULL;
        w->last_option_id = option_id;
    }
    follow_obj = PyDict_GetItemWithError(w->follow_map, option_obj != NULL ? option_obj
                                                                       : (w->last_option));
    /* option_obj was transferred to last_option in the cache path above. */
    if (follow_obj == NULL) {
        if (!PyErr_Occurred()) {
            PyErr_SetObject(PyExc_KeyError, w->last_option);
        }
        goto done;
    }
    if (follow_obj != Py_True && follow_obj != Py_False) {
        PyErr_SetString(PyExc_TypeError, "follow_map values must be bool");
        goto done;
    }
    row->follows = (follow_obj == Py_True);
    if (w->last_recent != NULL) {
        int contains = w->last_recent_is_set
                           ? PySet_Contains(w->last_recent, line_obj)
                           : PySequence_Contains(w->last_recent, line_obj);
        if (contains < 0) {
            goto done;
        }
        recent = contains;
    }
    row->file_id = file_id;
    row->option_id = option_id;
    row->recent = recent;
    rc = 0;

done:
    Py_XDECREF(col_obj);
    Py_XDECREF(line_obj);
    Py_XDECREF(file_obj);
    Py_XDECREF(option_obj);
    return rc;
}

static int pack_trusted_row(Writer *w, PyObject *item, Row *row) {
    PyObject *site_obj = PyObject_GetAttr(item, w->key_site);
    if (site_obj == NULL) {
        return -1;
    }
    PyObject *follow_obj = PyObject_GetAttr(item, w->key_follows);
    if (follow_obj == NULL) {
        Py_DECREF(site_obj);
        return -1;
    }
    PyObject *recent_obj = PyObject_GetAttr(item, w->key_recent);
    if (recent_obj == NULL) {
        Py_DECREF(site_obj);
        Py_DECREF(follow_obj);
        return -1;
    }
    if (!PyBool_Check(follow_obj) || !PyBool_Check(recent_obj)) {
        Py_DECREF(site_obj);
        Py_DECREF(follow_obj);
        Py_DECREF(recent_obj);
        PyErr_SetString(PyExc_TypeError, "trusted follows/recent must be bool");
        return -1;
    }
    row->follows = (follow_obj == Py_True);
    row->recent = (recent_obj == Py_True);
    Py_DECREF(follow_obj);
    Py_DECREF(recent_obj);

    PyObject *col_obj = PyObject_GetAttr(site_obj, w->key_col);
    if (col_obj == NULL) {
        Py_DECREF(site_obj);
        return -1;
    }
    PyObject *line_obj = PyObject_GetAttr(site_obj, w->key_line);
    if (line_obj == NULL) {
        Py_DECREF(site_obj);
        Py_DECREF(col_obj);
        return -1;
    }
    PyObject *file_obj = PyObject_GetAttr(site_obj, w->key_file);
    if (file_obj == NULL) {
        Py_DECREF(site_obj);
        Py_DECREF(col_obj);
        Py_DECREF(line_obj);
        return -1;
    }
    PyObject *option_obj = PyObject_GetAttr(site_obj, w->key_option);
    Py_DECREF(site_obj);
    if (option_obj == NULL) {
        Py_DECREF(col_obj);
        Py_DECREF(line_obj);
        Py_DECREF(file_obj);
        return -1;
    }
    int rc = -1;
    Py_ssize_t file_id = 0;
    Py_ssize_t option_id = -1;
    if (get_int64(col_obj, "col", &row->col) < 0 ||
        get_int64(line_obj, "line", &row->line) < 0) {
        goto done;
    }
    if (!PyUnicode_Check(file_obj)) {
        PyErr_SetString(PyExc_TypeError, "site file is not a str");
        goto done;
    }
    if (option_obj != Py_None && !PyUnicode_Check(option_obj)) {
        PyErr_SetString(PyExc_TypeError, "site option is not a str or None");
        goto done;
    }
    if (file_obj == w->last_file) {
        file_id = w->last_file_id;
    } else {
        if (intern_string(w, file_obj, &file_id) < 0) {
            goto done;
        }
        Py_XDECREF(w->last_file);
        w->last_file = file_obj;
        Py_INCREF(file_obj);
        w->last_file_id = file_id;
    }
    if (option_obj == w->last_option) {
        option_id = w->last_option_id;
    } else {
        if (option_obj == Py_None) {
            option_id = -1;
        } else if (intern_string(w, option_obj, &option_id) < 0) {
            goto done;
        }
        Py_XDECREF(w->last_option);
        w->last_option = option_obj;
        Py_INCREF(option_obj);
        w->last_option_id = option_id;
    }
    row->file_id = file_id;
    row->option_id = option_id;
    rc = 0;

done:
    Py_DECREF(col_obj);
    Py_DECREF(line_obj);
    Py_DECREF(file_obj);
    Py_DECREF(option_obj);
    return rc;
}

/* PySequence_Fast_GET_* expand to macros outside the 3.11 limited API; these
 * helpers keep the same borrowed-reference fast path over a list or tuple. */
static Py_ssize_t seq_fast_size(PyObject *seq) {
    return PyList_Check(seq) ? PyList_Size(seq) : PyTuple_Size(seq);
}

static PyObject *seq_fast_item(PyObject *seq, Py_ssize_t index) {
    return PyList_Check(seq) ? PyList_GetItem(seq, index)
                             : PyTuple_GetItem(seq, index);
}

static int pack_batch(Writer *w, Py_ssize_t count) {
    for (Py_ssize_t i = 0; i < count; i++) {
        PyObject *item = seq_fast_item(w->sites, w->pos + i);
        int rc = w->mode == 0 ? pack_compact_row(w, item, &w->rows[i])
                              : pack_trusted_row(w, item, &w->rows[i]);
        if (rc < 0) {
            return -1;
        }
    }
    return 0;
}

static int render_row(Writer *w, const Row *row) {
    char num[32];
    int n = format_i64(row->col, num);
    if (append_bytes(w, w->seg[0], (size_t)w->seg_len[0]) < 0 ||
        append_bytes(w, num, (size_t)n) < 0 ||
        append_bytes(w, w->seg[1], (size_t)w->seg_len[1]) < 0 ||
        append_bytes(w, w->str_data[row->file_id], (size_t)w->str_len[row->file_id]) < 0 ||
        append_bytes(w, w->seg[2], (size_t)w->seg_len[2]) < 0 ||
        append_bytes(w, row->follows ? "true" : "false", row->follows ? 4 : 5) < 0 ||
        append_bytes(w, w->seg[3], (size_t)w->seg_len[3]) < 0) {
        return -1;
    }
    n = format_i64(row->line, num);
    if (append_bytes(w, num, (size_t)n) < 0 ||
        append_bytes(w, w->seg[4], (size_t)w->seg_len[4]) < 0) {
        return -1;
    }
    if (row->option_id < 0) {
        if (append_bytes(w, "null", 4) < 0) {
            return -1;
        }
    } else if (append_bytes(w, w->str_data[row->option_id],
                            (size_t)w->str_len[row->option_id]) < 0) {
        return -1;
    }
    if (append_bytes(w, w->seg[5], (size_t)w->seg_len[5]) < 0 ||
        append_bytes(w, row->recent ? "true" : "false", row->recent ? 4 : 5) < 0 ||
        append_bytes(w, w->seg[6], (size_t)w->seg_len[6]) < 0) {
        return -1;
    }
    return 0;
}

static int render_batch(Writer *w, Py_ssize_t count, Py_ssize_t start_pos) {
    w->out_len = 0;
    const char *prefix = start_pos == 0 ? "[\n" : ",\n";
    if (append_bytes(w, prefix, 2) < 0 ||
        append_bytes(w, w->inner, (size_t)w->inner_len) < 0) {
        return -1;
    }
    for (Py_ssize_t i = 0; i < count; i++) {
        if (i > 0) {
            if (append_bytes(w, w->separating, (size_t)w->sep_len) < 0) {
                return -1;
            }
        }
        if (render_row(w, &w->rows[i]) < 0) {
            return -1;
        }
    }
    if (start_pos + count >= w->total) {
        if (append_bytes(w, w->closing, (size_t)w->closing_len) < 0) {
            return -1;
        }
    }
    return 0;
}

static PyObject *writer_iternext(Writer *w) {
    if (w->pos >= w->total) {
        return NULL;
    }
    Py_ssize_t start = w->pos;
    Py_ssize_t remaining = w->total - start;
    Py_ssize_t count = remaining < NATIVE_CHUNK_ROWS ? remaining : NATIVE_CHUNK_ROWS;
    if (pack_batch(w, count) < 0) {
        return NULL;
    }
    w->pos = start + count;

    int render_rc = 0;
    Py_BEGIN_ALLOW_THREADS
    render_rc = render_batch(w, count, start);
    Py_END_ALLOW_THREADS
    if (render_rc < 0) {
        return PyErr_NoMemory();
    }
    return PyBytes_FromStringAndSize(w->out, (Py_ssize_t)w->out_len);
}

static int copy_bytes(PyObject *obj, char **out_data, Py_ssize_t *out_len) {
    if (!PyBytes_Check(obj)) {
        PyErr_SetString(PyExc_TypeError, "expected bytes");
        return -1;
    }
    Py_ssize_t len = 0;
    char *raw = NULL;
    if (PyBytes_AsStringAndSize(obj, &raw, &len) < 0) {
        return -1;
    }
    size_t alloc_len = len > 0 ? (size_t)len : 1;
    char *copy = (char *)malloc(alloc_len);
    if (copy == NULL) {
        PyErr_NoMemory();
        return -1;
    }
    if (len > 0) {
        memcpy(copy, raw, (size_t)len);
    }
    *out_data = copy;
    *out_len = len;
    return 0;
}

static int parse_template(Writer *w, PyObject *template) {
    if (!PyBytes_Check(template)) {
        PyErr_SetString(PyExc_TypeError, "template must be bytes");
        return -1;
    }
    Py_ssize_t len = 0;
    char *raw = NULL;
    if (PyBytes_AsStringAndSize(template, &raw, &len) < 0) {
        return -1;
    }
    Py_ssize_t start = 0;
    int part = 0;
    for (Py_ssize_t i = 0; i + 1 < len; i++) {
        if (raw[i] == '%' && raw[i + 1] == 's') {
            if (part >= 6) {
                PyErr_SetString(PyExc_ValueError, "template has more than six %s placeholders");
                return -1;
            }
            Py_ssize_t seg_len = i - start;
            size_t alloc_len = seg_len > 0 ? (size_t)seg_len : 1;
            char *copy = (char *)malloc(alloc_len);
            if (copy == NULL) {
                PyErr_NoMemory();
                return -1;
            }
            if (seg_len > 0) {
                memcpy(copy, raw + start, (size_t)seg_len);
            }
            w->seg[part] = copy;
            w->seg_len[part] = seg_len;
            part++;
            i++;
            start = i + 1;
        }
    }
    if (part != 6) {
        PyErr_SetString(PyExc_ValueError, "template must contain six %s placeholders");
        return -1;
    }
    Py_ssize_t seg_len = len - start;
    char *copy = (char *)malloc(seg_len > 0 ? (size_t)seg_len : 1);
    if (copy == NULL) {
        PyErr_NoMemory();
        return -1;
    }
    if (seg_len > 0) {
        memcpy(copy, raw + start, (size_t)seg_len);
    }
    w->seg[6] = copy;
    w->seg_len[6] = seg_len;
    return 0;
}

static void writer_dealloc(Writer *w) {
    PyTypeObject *type = Py_TYPE((PyObject *)w);
    for (int i = 0; i < 7; i++) {
        free(w->seg[i]);
    }
    free(w->inner);
    free(w->separating);
    free(w->closing);
    if (w->str_data != NULL) {
        for (size_t i = 0; i < w->n_str; i++) {
            free(w->str_data[i]);
        }
        free(w->str_data);
    }
    free(w->str_len);
    Py_XDECREF(w->sites);
    Py_XDECREF(w->follow_map);
    Py_XDECREF(w->recent_by_file);
    Py_XDECREF(w->string_bytes);
    Py_XDECREF(w->key_col);
    Py_XDECREF(w->key_line);
    Py_XDECREF(w->key_file);
    Py_XDECREF(w->key_option);
    Py_XDECREF(w->key_site);
    Py_XDECREF(w->key_follows);
    Py_XDECREF(w->key_recent);
    Py_XDECREF(w->intern);
    Py_XDECREF(w->last_file);
    Py_XDECREF(w->last_recent);
    Py_XDECREF(w->last_option);
    free(w->rows);
    free(w->out);
    PyObject_Del(w);
    Py_DECREF(type);
}

static PyObject *key_name(const char *name) {
    PyObject *key = PyUnicode_InternFromString(name);
    if (key == NULL) {
        PyErr_NoMemory();
    }
    return key;
}

static PyObject *native_iter_sites(PyObject *module, PyObject *args) {
    (void)module;
    int mode = 0;
    PyObject *sites = NULL;
    PyObject *follow_map = NULL;
    PyObject *recent_by_file = NULL;
    PyObject *template = NULL;
    PyObject *inner = NULL;
    PyObject *separating = NULL;
    PyObject *closing = NULL;
    PyObject *string_bytes = NULL;
    if (!PyArg_ParseTuple(args, "iOOOOOOOO", &mode, &sites, &follow_map, &recent_by_file,
                          &template, &inner, &separating, &closing, &string_bytes)) {
        return NULL;
    }
    if (mode != 0 && mode != 1) {
        PyErr_SetString(PyExc_ValueError, "mode must be 0 (compact) or 1 (trusted)");
        return NULL;
    }
    if (mode == 0) {
        if (!PyDict_Check(follow_map) || !PyDict_Check(recent_by_file)) {
            PyErr_SetString(PyExc_TypeError, "compact mode needs dict maps");
            return NULL;
        }
    }
    PyObject *fast = PySequence_Fast(sites, "sites must be a sequence");
    if (fast == NULL) {
        return NULL;
    }
    PyObject *writer_obj = PyObject_CallNoArgs((PyObject *)WriterType);
    if (writer_obj == NULL) {
        Py_DECREF(fast);
        return NULL;
    }
    Writer *w = (Writer *)writer_obj;
    memset((char *)w + offsetof(Writer, mode), 0,
           sizeof(Writer) - offsetof(Writer, mode));
    w->mode = mode;
    w->sites = fast;
    w->follow_map = follow_map;
    Py_INCREF(follow_map);
    w->recent_by_file = mode == 0 ? recent_by_file : Py_None;
    Py_INCREF(w->recent_by_file);
    w->string_bytes = string_bytes;
    Py_INCREF(string_bytes);
    w->total = seq_fast_size(fast);
    w->intern = PyDict_New();
    if (w->intern == NULL) {
        Py_DECREF(w);
        return NULL;
    }
    w->key_col = key_name("col");
    w->key_line = key_name("line");
    w->key_file = key_name("file");
    w->key_option = key_name("option");
    w->key_site = key_name("site");
    w->key_follows = key_name("follows");
    w->key_recent = key_name("recent");
    if (w->key_col == NULL || w->key_line == NULL || w->key_file == NULL ||
        w->key_option == NULL || w->key_site == NULL || w->key_follows == NULL ||
        w->key_recent == NULL) {
        Py_DECREF(w);
        return NULL;
    }
    if (parse_template(w, template) < 0 || copy_bytes(inner, &w->inner, &w->inner_len) < 0 ||
        copy_bytes(separating, &w->separating, &w->sep_len) < 0 ||
        copy_bytes(closing, &w->closing, &w->closing_len) < 0) {
        Py_DECREF(w);
        return NULL;
    }
    w->rows = (Row *)malloc(sizeof(Row) * NATIVE_CHUNK_ROWS);
    if (w->rows == NULL) {
        Py_DECREF(w);
        return PyErr_NoMemory();
    }
    return (PyObject *)w;
}

static PyMethodDef module_methods[] = {
    {"iter_sites", native_iter_sites, METH_VARARGS,
     "Yield byte-identical JSON site-row chunks for validated compact/trusted rows."},
    {NULL, NULL, 0, NULL},
};

static struct PyModuleDef moduledef = {
    PyModuleDef_HEAD_INIT,
    .m_name = "_native_report",
    .m_doc = "Optional native JSON site-row writer for conventiondrift (CON-59).",
    .m_size = -1,
    .m_methods = module_methods,
};

static PyType_Slot Writer_slots[] = {
    {Py_tp_new, PyType_GenericNew},
    {Py_tp_dealloc, writer_dealloc},
    {Py_tp_iter, PyObject_SelfIter},
    {Py_tp_iternext, writer_iternext},
    {0, NULL},
};

static PyType_Spec Writer_spec = {
    .name = "conventiondrift._native_report.SiteWriter",
    .basicsize = sizeof(Writer),
    .itemsize = 0,
    .flags = Py_TPFLAGS_DEFAULT,
    .slots = Writer_slots,
};

PyMODINIT_FUNC PyInit__native_report(void) {
    if (WriterType == NULL) {
        WriterType = (PyTypeObject *)PyType_FromSpec(&Writer_spec);
        if (WriterType == NULL) {
            return NULL;
        }
    }
    PyObject *module = PyModule_Create(&moduledef);
    if (module == NULL) {
        Py_CLEAR(WriterType);
        return NULL;
    }
    return module;
}
