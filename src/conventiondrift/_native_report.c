/*
 * _native_report.c: optional CPython-API JSON report site writer (CON-59).
 *
 * The C writer is used only for validated CompactSiteResults and TrustedSiteResults.
 * Unique path/option strings are pre-escaped through the existing Python
 * _string_bytes (json.dumps(ensure_ascii=True)) once and interned into a C table.
 * Schema v3 renders a side's sites as one compact columnar JSON object:
 *   {"cols":[...],"flags":[...],"lines":[...],"option_ids":[...],
 *    "option_names":[...],"paths":[[file,count],...]}
 * where flags bit 0 is follows and bit 1 is recent. Rows are packed in bounded batches
 * while holding the GIL; the column buffers keep every raw value and are assembled into
 * one byte-identical JSON object chunk. Generic or hand-built rows never reach here;
 * jsonreport.py keeps the defensive Python path.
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
    Py_ssize_t option_id; /* intern id; -1 means JSON null */
    int follows;
    int recent;
} Row;

typedef struct {
    char *data;
    size_t len;
    size_t cap;
} Buf;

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
    int done;

    PyObject *intern;
    char **str_data;
    Py_ssize_t *str_len;
    Py_ssize_t *str_opt_slot; /* option table index per intern id, or -1 */
    int8_t *str_opt_follow; /* cached follow_map bool per intern id, or -1 */
    size_t n_str;
    size_t cap_str;
    Py_ssize_t none_opt_slot;
    int8_t none_opt_follow;
    Py_ssize_t opt_name_count;

    PyObject *last_file;
    Py_ssize_t last_file_id;
    PyObject *last_recent;
    int last_recent_is_set;
    PyObject *last_option;
    Py_ssize_t last_option_id;

    Row *rows;
    Buf cols;
    Buf flags;
    Buf lines;
    Buf opt_ids;
    Buf opt_names;
    Buf paths;
    Py_ssize_t rows_built;
    int have_path_run;
    Py_ssize_t path_file_id;
    Py_ssize_t path_run_count;
    Py_ssize_t path_pairs;
} Writer;

static PyTypeObject *WriterType = NULL;

static int buf_reserve(Buf *b, size_t extra) {
    if (extra > (size_t)-1 - b->len) {
        return -1;
    }
    size_t need = b->len + extra;
    if (need <= b->cap) {
        return 0;
    }
    size_t cap = b->cap ? b->cap : 256;
    while (cap < need) {
        if (cap > (size_t)-1 / 2) {
            return -1;
        }
        cap *= 2;
    }
    char *grown = (char *)realloc(b->data, cap);
    if (grown == NULL) {
        return -1;
    }
    b->data = grown;
    b->cap = cap;
    return 0;
}

static int buf_append(Buf *b, const char *data, size_t len) {
    if (len == 0) {
        return 0;
    }
    if (buf_reserve(b, len) < 0) {
        return -1;
    }
    memcpy(b->data + b->len, data, len);
    b->len += len;
    return 0;
}

static int buf_append_ch(Buf *b, char ch) {
    return buf_append(b, &ch, 1);
}

static void buf_free(Buf *b) {
    free(b->data);
    b->data = NULL;
    b->len = 0;
    b->cap = 0;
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

static int buf_append_i64(Buf *b, int64_t value) {
    char num[32];
    int n = format_i64(value, num);
    return buf_append(b, num, (size_t)n);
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
    Py_ssize_t *slots = (Py_ssize_t *)realloc(w->str_opt_slot, cap * sizeof(Py_ssize_t));
    if (slots == NULL) {
        return -1;
    }
    int8_t *follows = (int8_t *)realloc(w->str_opt_follow, cap * sizeof(int8_t));
    if (follows == NULL) {
        return -1;
    }
    for (size_t i = w->cap_str; i < cap; i++) {
        slots[i] = -1;
        follows[i] = -1;
    }
    w->str_opt_slot = slots;
    w->str_opt_follow = follows;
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
    w->str_opt_slot[w->n_str] = -1;
    w->str_opt_follow[w->n_str] = -1;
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
    PyObject *col_obj = NULL;
    PyObject *line_obj = NULL;
    PyObject *file_obj = NULL;
    PyObject *option_obj = NULL;
    PyObject *follow_obj = NULL;
    int rc = -1;
    Py_ssize_t file_id = 0;
    Py_ssize_t option_id = -1;
    int recent = 0;

    col_obj = PyObject_GetAttr(site, w->key_col);
    if (col_obj == NULL) {
        goto done;
    }
    line_obj = PyObject_GetAttr(site, w->key_line);
    if (line_obj == NULL) {
        goto done;
    }
    file_obj = PyObject_GetAttr(site, w->key_file);
    if (file_obj == NULL) {
        goto done;
    }
    option_obj = PyObject_GetAttr(site, w->key_option);
    if (option_obj == NULL) {
        goto done;
    }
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
        Py_CLEAR(file_obj);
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
        Py_CLEAR(option_obj);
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
    int follows_flag;
    if (option_id < 0) {
        follows_flag = w->none_opt_follow;
    } else {
        follows_flag = w->str_opt_follow[option_id];
    }
    if (follows_flag < 0) {
        follow_obj = PyDict_GetItemWithError(w->follow_map, w->last_option);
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
        follows_flag = follow_obj == Py_True ? 1 : 0;
        if (option_id < 0) {
            w->none_opt_follow = (int8_t)follows_flag;
        } else {
            w->str_opt_follow[option_id] = (int8_t)follows_flag;
        }
    }
    row->follows = follows_flag;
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
    PyObject *site_obj = NULL;
    PyObject *follow_obj = NULL;
    PyObject *recent_obj = NULL;
    PyObject *col_obj = NULL;
    PyObject *line_obj = NULL;
    PyObject *file_obj = NULL;
    PyObject *option_obj = NULL;
    int rc = -1;
    Py_ssize_t file_id = 0;
    Py_ssize_t option_id = -1;

    site_obj = PyObject_GetAttr(item, w->key_site);
    if (site_obj == NULL) {
        goto done;
    }
    follow_obj = PyObject_GetAttr(item, w->key_follows);
    if (follow_obj == NULL) {
        goto done;
    }
    recent_obj = PyObject_GetAttr(item, w->key_recent);
    if (recent_obj == NULL) {
        goto done;
    }
    if (!PyBool_Check(follow_obj) || !PyBool_Check(recent_obj)) {
        PyErr_SetString(PyExc_TypeError, "trusted follows/recent must be bool");
        goto done;
    }
    row->follows = (follow_obj == Py_True);
    row->recent = (recent_obj == Py_True);
    col_obj = PyObject_GetAttr(site_obj, w->key_col);
    if (col_obj == NULL) {
        goto done;
    }
    line_obj = PyObject_GetAttr(site_obj, w->key_line);
    if (line_obj == NULL) {
        goto done;
    }
    file_obj = PyObject_GetAttr(site_obj, w->key_file);
    if (file_obj == NULL) {
        goto done;
    }
    option_obj = PyObject_GetAttr(site_obj, w->key_option);
    if (option_obj == NULL) {
        goto done;
    }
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
    Py_XDECREF(site_obj);
    Py_XDECREF(follow_obj);
    Py_XDECREF(recent_obj);
    Py_XDECREF(col_obj);
    Py_XDECREF(line_obj);
    Py_XDECREF(file_obj);
    Py_XDECREF(option_obj);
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
        if (item == NULL) {
            return -1;
        }
        int rc = w->mode == 0 ? pack_compact_row(w, item, &w->rows[i])
                              : pack_trusted_row(w, item, &w->rows[i]);
        if (rc < 0) {
            return -1;
        }
    }
    return 0;
}

static int flush_path_run(Writer *w) {
    if (w->path_pairs > 0) {
        if (buf_append_ch(&w->paths, ',') < 0) {
            return -1;
        }
    }
    if (buf_append_ch(&w->paths, '[') < 0 ||
        buf_append(&w->paths, w->str_data[w->path_file_id],
                   (size_t)w->str_len[w->path_file_id]) < 0 ||
        buf_append_ch(&w->paths, ',') < 0 ||
        buf_append_i64(&w->paths, (int64_t)w->path_run_count) < 0 ||
        buf_append_ch(&w->paths, ']') < 0) {
        return -1;
    }
    w->path_pairs += 1;
    return 0;
}

static int append_option_name(Writer *w, Py_ssize_t option_id) {
    Py_ssize_t slot;
    if (option_id < 0) {
        slot = w->none_opt_slot;
        if (slot < 0) {
            slot = w->opt_name_count;
            w->none_opt_slot = slot;
            w->opt_name_count += 1;
            if (slot > 0 && buf_append_ch(&w->opt_names, ',') < 0) {
                return -1;
            }
            if (buf_append(&w->opt_names, "null", 4) < 0) {
                return -1;
            }
        }
        return (int)slot;
    }
    slot = w->str_opt_slot[option_id];
    if (slot < 0) {
        slot = w->opt_name_count;
        w->str_opt_slot[option_id] = slot;
        w->opt_name_count += 1;
        if (slot > 0 && buf_append_ch(&w->opt_names, ',') < 0) {
            return -1;
        }
        if (buf_append(&w->opt_names, w->str_data[option_id],
                       (size_t)w->str_len[option_id]) < 0) {
            return -1;
        }
    }
    return (int)slot;
}

static int render_row_columns(Writer *w, const Row *row) {
    if (w->rows_built > 0) {
        if (buf_append_ch(&w->cols, ',') < 0 || buf_append_ch(&w->flags, ',') < 0 ||
            buf_append_ch(&w->lines, ',') < 0 || buf_append_ch(&w->opt_ids, ',') < 0) {
            return -1;
        }
    }
    if (buf_append_i64(&w->cols, row->col) < 0 ||
        buf_append_i64(&w->lines, row->line) < 0) {
        return -1;
    }
    char flag = (char)('0' + (row->follows ? 1 : 0) + (row->recent ? 2 : 0));
    if (buf_append_ch(&w->flags, flag) < 0) {
        return -1;
    }
    int opt_slot = append_option_name(w, row->option_id);
    if (opt_slot < 0) {
        return -1;
    }
    char num[32];
    int n = format_i64((int64_t)opt_slot, num);
    if (buf_append(&w->opt_ids, num, (size_t)n) < 0) {
        return -1;
    }
    if (!w->have_path_run) {
        w->have_path_run = 1;
        w->path_file_id = row->file_id;
        w->path_run_count = 1;
    } else if (row->file_id == w->path_file_id) {
        w->path_run_count += 1;
    } else {
        if (flush_path_run(w) < 0) {
            return -1;
        }
        w->path_file_id = row->file_id;
        w->path_run_count = 1;
    }
    w->rows_built += 1;
    return 0;
}

static int process_all_rows(Writer *w) {
    while (w->pos < w->total) {
        Py_ssize_t remaining = w->total - w->pos;
        Py_ssize_t count = remaining < NATIVE_CHUNK_ROWS ? remaining : NATIVE_CHUNK_ROWS;
        if (pack_batch(w, count) < 0) {
            return -1;
        }
        for (Py_ssize_t i = 0; i < count; i++) {
            if (render_row_columns(w, &w->rows[i]) < 0) {
                PyErr_NoMemory();
                return -1;
            }
        }
        w->pos += count;
    }
    if (w->have_path_run && flush_path_run(w) < 0) {
        PyErr_NoMemory();
        return -1;
    }
    return 0;
}

static int finish_object(Writer *w, Buf *out) {
    if (buf_append(out, "{\"cols\":[", 9) < 0 ||
        buf_append(out, w->cols.data, w->cols.len) < 0 ||
        buf_append(out, "],\"flags\":[", 11) < 0 ||
        buf_append(out, w->flags.data, w->flags.len) < 0 ||
        buf_append(out, "],\"lines\":[", 11) < 0 ||
        buf_append(out, w->lines.data, w->lines.len) < 0 ||
        buf_append(out, "],\"option_ids\":[", 16) < 0 ||
        buf_append(out, w->opt_ids.data, w->opt_ids.len) < 0 ||
        buf_append(out, "],\"option_names\":[", 18) < 0 ||
        buf_append(out, w->opt_names.data, w->opt_names.len) < 0 ||
        buf_append(out, "],\"paths\":[", 11) < 0 ||
        buf_append(out, w->paths.data, w->paths.len) < 0 ||
        buf_append(out, "]}", 2) < 0) {
        return -1;
    }
    return 0;
}

static PyObject *writer_iternext(Writer *w) {
    if (w->done) {
        return NULL;
    }
    if (process_all_rows(w) < 0) {
        return NULL;
    }
    w->done = 1;
    Buf out = {NULL, 0, 0};
    if (finish_object(w, &out) < 0) {
        buf_free(&out);
        return PyErr_NoMemory();
    }
    PyObject *result = PyBytes_FromStringAndSize(out.data, (Py_ssize_t)out.len);
    buf_free(&out);
    return result;
}

static void writer_dealloc(Writer *w) {
    PyTypeObject *type = Py_TYPE((PyObject *)w);
    if (w->str_data != NULL) {
        for (size_t i = 0; i < w->n_str; i++) {
            free(w->str_data[i]);
        }
        free(w->str_data);
    }
    free(w->str_len);
    free(w->str_opt_slot);
    free(w->str_opt_follow);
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
    buf_free(&w->cols);
    buf_free(&w->flags);
    buf_free(&w->lines);
    buf_free(&w->opt_ids);
    buf_free(&w->opt_names);
    buf_free(&w->paths);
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
    PyObject *string_bytes = NULL;
    if (!PyArg_ParseTuple(args, "iOOOO", &mode, &sites, &follow_map, &recent_by_file,
                          &string_bytes)) {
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
    w->none_opt_slot = -1;
    w->none_opt_follow = -1;
    w->last_option_id = -1;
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
    w->rows = (Row *)malloc(sizeof(Row) * NATIVE_CHUNK_ROWS);
    if (w->rows == NULL) {
        Py_DECREF(w);
        return PyErr_NoMemory();
    }
    return (PyObject *)w;
}

static PyMethodDef module_methods[] = {
    {"iter_sites", native_iter_sites, METH_VARARGS,
     "Yield one byte-identical v3 sites object for validated compact/trusted rows."},
    {NULL, NULL, 0, NULL},
};

static struct PyModuleDef moduledef = {
    PyModuleDef_HEAD_INIT,
    .m_name = "_native_report",
    .m_doc = "Optional native JSON report site writer for conventiondrift (CON-59).",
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
