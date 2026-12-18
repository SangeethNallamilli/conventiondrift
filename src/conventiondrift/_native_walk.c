/*
 * _native_walk.c: CPython-API walker for conventiondrift's shared AST walk.
 *
 * This module accelerates only the generic traversal and handler dispatch of
 * ``Walker.walk``. Parsing stays in Python (``ast.parse``) and the pure-Python
 * walker remains the fallback whenever this extension is not built/importable.
 * Behaviour is intentionally identical to the Python loop: same pre-order visit
 * order, same node counts, same per-checker failure isolation and Site checks.
 */
#define PY_SSIZE_T_CLEAN
#ifndef Py_LIMITED_API
#define Py_LIMITED_API 0x030B0000
#endif
#include <Python.h>

#include <stdint.h>
#include <string.h>

typedef struct {
    PyObject *cid;      /* checker id string (borrowed from caller tuple) */
    PyObject *handlers; /* type -> callable mapping (borrowed) */
    PyObject *options;  /* frozenset of option strings (borrowed) */
    PyObject *target;   /* set collecting validated sites (borrowed) */
    int failed;         /* 1 once failed on this or an earlier file */
} CheckerTable;

typedef struct {
    int table_index;
    PyObject *handler; /* borrowed from CheckerTable.handlers */
} HandlerRef;

typedef struct {
    PyTypeObject *kind;
    int ref_count;
    HandlerRef *refs;
    PyObject *fields; /* owned tuple from type._fields */
} TypeInfo;

typedef struct {
    PyObject **items;
    Py_ssize_t size;
    Py_ssize_t cap;
} NodeStack;

typedef struct {
    PyObject *ctx;
    PyObject *failed_dict;
    PyObject *site_type;
    PyTypeObject *ast_type;
    PyTypeObject *name_type;
    int name_fast;
    PyObject *files_set;
    PyObject *str_file;
    PyObject *str_line;
    PyObject *str_col;
    PyObject *str_option;
    PyObject *str_fields;
    PyObject *str_mro;
    PyObject *str_name;
    CheckerTable *tables;
    Py_ssize_t table_count;
    NodeStack stack;
    TypeInfo *infos;
    Py_ssize_t info_count;
    Py_ssize_t info_cap;
    int *slots; /* hash table: type pointer hash -> index into infos, -1 empty */
    Py_ssize_t slot_count;
} WalkState;

#define INFO_SLOTS 512
#define INFO_SLOT_MASK (INFO_SLOTS - 1)

static int stack_push(WalkState *st, PyObject *node)
{
    if (st->stack.size == st->stack.cap) {
        Py_ssize_t cap = st->stack.cap ? st->stack.cap * 2 : 256;
        PyObject **items = (PyObject **)PyMem_Realloc(st->stack.items,
                                                       (size_t)cap * sizeof(PyObject *));
        if (items == NULL) {
            PyErr_NoMemory();
            return -1;
        }
        st->stack.items = items;
        st->stack.cap = cap;
    }
    st->stack.items[st->stack.size++] = node; /* takes ownership of node's ref */
    return 0;
}

static void state_clear(WalkState *st)
{
    Py_ssize_t i;
    while (st->stack.size > 0) {
        Py_DECREF(st->stack.items[--st->stack.size]);
    }
    PyMem_Free(st->stack.items);
    for (i = 0; i < st->info_count; i++) {
        PyMem_Free(st->infos[i].refs);
        Py_XDECREF(st->infos[i].fields);
    }
    PyMem_Free(st->infos);
    PyMem_Free(st->slots);
    PyMem_Free(st->tables);
    Py_XDECREF(st->files_set);
    Py_XDECREF(st->str_file);
    Py_XDECREF(st->str_line);
    Py_XDECREF(st->str_col);
    Py_XDECREF(st->str_option);
    Py_XDECREF(st->str_fields);
    Py_XDECREF(st->str_mro);
    Py_XDECREF(st->str_name);
}

static size_t ptr_hash(const void *ptr)
{
    uintptr_t value = (uintptr_t)ptr;
    value >>= 4;
    return (size_t)(value * (uintptr_t)11400714819323198485ULL);
}

static TypeInfo *find_type_info(WalkState *st, PyTypeObject *kind)
{
    Py_ssize_t slot = (Py_ssize_t)(ptr_hash(kind) & INFO_SLOT_MASK);
    Py_ssize_t probes;
    for (probes = 0; probes < INFO_SLOTS; probes++) {
        int index = st->slots[slot];
        if (index < 0) {
            return NULL;
        }
        if (st->infos[index].kind == kind) {
            return &st->infos[index];
        }
        slot = (slot + 1) & INFO_SLOT_MASK;
    }
    return NULL;
}

static int insert_type_info(WalkState *st, TypeInfo *info)
{
    Py_ssize_t slot = (Py_ssize_t)(ptr_hash(info->kind) & INFO_SLOT_MASK);
    Py_ssize_t probes;
    for (probes = 0; probes < INFO_SLOTS; probes++) {
        if (st->slots[slot] < 0) {
            st->slots[slot] = (int)(info - st->infos);
            return 0;
        }
        slot = (slot + 1) & INFO_SLOT_MASK;
    }
    PyErr_SetString(PyExc_RuntimeError, "AST type cache is full");
    return -1;
}

static int build_type_info(WalkState *st, PyTypeObject *kind, TypeInfo **out)
{
    PyObject *mro = NULL;
    PyObject *fields = NULL;
    HandlerRef *refs = NULL;
    int count = 0;
    int cap = 0;
    Py_ssize_t t;
    TypeInfo *grown;
    TypeInfo *info;

    mro = PyObject_GetAttr((PyObject *)kind, st->str_mro);
    if (mro == NULL) {
        return -1;
    }
    if (!PyTuple_Check(mro)) {
        Py_DECREF(mro);
        PyErr_SetString(PyExc_TypeError, "AST type __mro__ is not a tuple");
        return -1;
    }
    for (t = 0; t < st->table_count; t++) {
        PyObject *table = st->tables[t].handlers;
        Py_ssize_t pos = 0;
        PyObject *key, *value;
        while (PyDict_Next(table, &pos, &key, &value)) {
            int contains = PySequence_Contains(mro, key);
            if (contains < 0) {
                goto error;
            }
            if (contains) {
                if (count == cap) {
                    int next_cap = cap ? cap * 2 : 4;
                    HandlerRef *next = (HandlerRef *)PyMem_Realloc(
                        refs, (size_t)next_cap * sizeof(HandlerRef));
                    if (next == NULL) {
                        PyErr_NoMemory();
                        goto error;
                    }
                    refs = next;
                    cap = next_cap;
                }
                refs[count].table_index = (int)t;
                refs[count].handler = value; /* borrowed, table alive for walk */
                count++;
            }
        }
    }
    Py_DECREF(mro);
    mro = NULL;

    fields = PyObject_GetAttr((PyObject *)kind, st->str_fields);
    if (fields == NULL) {
        goto error;
    }
    if (!PyTuple_Check(fields)) {
        Py_DECREF(fields);
        fields = NULL;
        PyErr_SetString(PyExc_TypeError, "AST type _fields is not a tuple");
        goto error;
    }

    if (st->info_count == st->info_cap) {
        Py_ssize_t next_cap = st->info_cap ? st->info_cap * 2 : 64;
        grown = (TypeInfo *)PyMem_Realloc(st->infos, (size_t)next_cap * sizeof(TypeInfo));
        if (grown == NULL) {
            PyErr_NoMemory();
            goto error;
        }
        st->infos = grown;
        st->info_cap = next_cap;
    }
    info = &st->infos[st->info_count];
    memset(info, 0, sizeof(*info));
    info->kind = kind;
    info->ref_count = count;
    info->refs = refs;
    info->fields = fields;
    if (insert_type_info(st, info) < 0) {
        Py_XDECREF(fields);
        PyMem_Free(refs);
        return -1;
    }
    st->info_count++;
    *out = info;
    return 0;

error:
    Py_XDECREF(mro);
    Py_XDECREF(fields);
    PyMem_Free(refs);
    return -1;
}

static int fail_checker(WalkState *st, CheckerTable *table, const char *fixed_name)
{
    PyObject *name = NULL;
    if (fixed_name != NULL) {
        name = PyUnicode_FromString(fixed_name);
        if (name == NULL) {
            return -1;
        }
    } else {
        PyObject *etype = NULL, *evalue = NULL, *etb = NULL;
        PyErr_Fetch(&etype, &evalue, &etb);
        PyErr_NormalizeException(&etype, &evalue, &etb);
        if (etype != NULL) {
            name = PyObject_GetAttr(etype, st->str_name);
        }
        if (name == NULL) {
            PyErr_Clear();
            name = PyUnicode_FromString("Exception");
        }
        Py_XDECREF(etype);
        Py_XDECREF(evalue);
        Py_XDECREF(etb);
        if (name == NULL) {
            return -1;
        }
    }
    table->failed = 1;
    if (PyDict_SetItem(st->failed_dict, table->cid, name) < 0) {
        Py_DECREF(name);
        return -1;
    }
    Py_DECREF(name);
    return 0;
}

/* Returns 1 for a valid, added site; 0 for a contract defect (CheckerFault);
 * -1 when a Python exception is set (caller records it as the checker failure). */
static int validate_site(WalkState *st, CheckerTable *table, PyObject *item)
{
    int is_site, contains, overflow;
    PyObject *file = NULL, *option = NULL, *line = NULL, *col = NULL;
    long long value;

    is_site = PyObject_IsInstance(item, st->site_type);
    if (is_site < 0) {
        return -1;
    }
    if (!is_site) {
        return 0;
    }
    file = PyObject_GetAttr(item, st->str_file);
    if (file == NULL) {
        return -1;
    }
    contains = PySet_Contains(st->files_set, file);
    Py_DECREF(file);
    if (contains < 0) {
        return -1;
    }
    if (!contains) {
        return 0; /* wrong file */
    }
    option = PyObject_GetAttr(item, st->str_option);
    if (option == NULL) {
        return -1;
    }
    contains = PySet_Contains(table->options, option);
    Py_DECREF(option);
    if (contains < 0) {
        return -1;
    }
    if (!contains) {
        return 0; /* unknown option */
    }
    line = PyObject_GetAttr(item, st->str_line);
    if (line == NULL) {
        return -1;
    }
    col = PyObject_GetAttr(item, st->str_col);
    if (col == NULL) {
        Py_DECREF(line);
        return -1;
    }
    if (Py_TYPE(line) != &PyLong_Type || Py_TYPE(col) != &PyLong_Type) {
        Py_DECREF(line);
        Py_DECREF(col);
        return 0; /* bad position: bool/float/str are not an exact int */
    }
    overflow = 0;
    value = PyLong_AsLongLongAndOverflow(line, &overflow);
    if (value == -1 && PyErr_Occurred()) {
        Py_DECREF(line);
        Py_DECREF(col);
        return -1;
    }
    if (overflow < 0 || (overflow == 0 && value < 1)) {
        Py_DECREF(line);
        Py_DECREF(col);
        return 0;
    }
    overflow = 0;
    value = PyLong_AsLongLongAndOverflow(col, &overflow);
    if (value == -1 && PyErr_Occurred()) {
        Py_DECREF(line);
        Py_DECREF(col);
        return -1;
    }
    Py_DECREF(line);
    Py_DECREF(col);
    if (overflow < 0 || (overflow == 0 && value < 0)) {
        return 0;
    }
    if (PySet_Add(table->target, item) < 0) {
        return -1;
    }
    return 1;
}

static int call_handler(
    WalkState *st, CheckerTable *table, PyObject *handler, PyObject *node)
{
    PyObject *call_args;
    PyObject *result;
    PyObject *iter;
    int status = 0;

    /* PyObject_Vectorcall is outside the 3.11 limited API; a 2-tuple keeps the
     * stable-ABI build byte-for-byte equivalent while handler calls stay rare. */
    call_args = PyTuple_Pack(2, node, st->ctx);
    if (call_args == NULL) {
        if (PyErr_ExceptionMatches(PyExc_KeyboardInterrupt)) {
            return -1;
        }
        return fail_checker(st, table, NULL);
    }
    result = PyObject_CallObject(handler, call_args);
    Py_DECREF(call_args);
    if (result == NULL) {
        if (PyErr_ExceptionMatches(PyExc_KeyboardInterrupt)) {
            return -1;
        }
        return fail_checker(st, table, NULL);
    }
    iter = PyObject_GetIter(result);
    Py_DECREF(result);
    if (iter == NULL) {
        if (PyErr_ExceptionMatches(PyExc_KeyboardInterrupt)) {
            return -1;
        }
        return fail_checker(st, table, NULL);
    }
    for (;;) {
        PyObject *item = PyIter_Next(iter);
        int verdict;
        if (item == NULL) {
            if (PyErr_Occurred()) {
                if (PyErr_ExceptionMatches(PyExc_KeyboardInterrupt)) {
                    status = -1;
                } else {
                    status = fail_checker(st, table, NULL);
                }
            }
            break;
        }
        verdict = validate_site(st, table, item);
        Py_DECREF(item);
        if (verdict < 0) {
            if (PyErr_ExceptionMatches(PyExc_KeyboardInterrupt)) {
                status = -1;
            } else {
                status = fail_checker(st, table, NULL);
            }
            break;
        }
        if (verdict == 0) {
            status = fail_checker(st, table, "CheckerFault");
            break;
        }
    }
    Py_DECREF(iter);
    return status;
}

static int push_children(WalkState *st, PyObject *node, TypeInfo *info,
                         unsigned long long *nodes)
{
    Py_ssize_t fi;
    Py_ssize_t nfields = PyTuple_Size(info->fields);
    for (fi = nfields - 1; fi >= 0; fi--) {
        PyObject *name = PyTuple_GetItem(info->fields, fi);
        PyObject *value = PyObject_GetAttr(node, name);
        if (value == NULL) {
            if (PyErr_ExceptionMatches(PyExc_AttributeError)) {
                PyErr_Clear();
                continue;
            }
            return -1;
        }
        if (PyList_CheckExact(value)) {
            Py_ssize_t count = PyList_Size(value);
            Py_ssize_t i;
            for (i = count - 1; i >= 0; i--) {
                PyObject *child = PyList_GetItem(value, i);
                if (st->name_fast && Py_TYPE(child) == st->name_type) {
                    *nodes += 2; /* Name + its expr_context child, as in pure Python */
                    continue;
                }
                if (!PyObject_TypeCheck(child, st->ast_type)) {
                    continue;
                }
                Py_INCREF(child);
                if (stack_push(st, child) < 0) {
                    Py_DECREF(child);
                    Py_DECREF(value);
                    return -1;
                }
            }
        } else if (PyObject_TypeCheck(value, st->ast_type)) {
            if (st->name_fast && Py_TYPE(value) == st->name_type) {
                *nodes += 2; /* Name + its expr_context child, as in pure Python */
                Py_DECREF(value);
                continue;
            }
            if (stack_push(st, value) < 0) {
                Py_DECREF(value);
                return -1;
            }
            value = NULL; /* ownership moved to stack */
        }
        Py_XDECREF(value);
    }
    return 0;
}

static PyObject *native_walk(PyObject *self, PyObject *args)
{
    PyObject *tree = NULL, *ctx = NULL, *path = NULL, *checkers = NULL;
    PyObject *failed_dict = NULL, *site_type = NULL, *ast_type_obj = NULL;
    PyObject *name_type_obj = NULL;
    int name_fast = 0;
    WalkState st;
    unsigned long long nodes = 0;
    Py_ssize_t i;
    PyObject *root = NULL;
    PyObject *result = NULL;

    (void)self;
    if (!PyArg_ParseTuple(args, "OOOOOOOOp:walk", &tree, &ctx, &path, &checkers,
                          &failed_dict, &site_type, &ast_type_obj, &name_type_obj,
                          &name_fast)) {
        return NULL;
    }
    if (!PyType_Check(ast_type_obj) || !PyType_Check(name_type_obj) ||
        !PyType_Check(site_type) || !PyTuple_Check(checkers) || !PyDict_Check(failed_dict) ||
        !PyUnicode_Check(path)) {
        PyErr_SetString(PyExc_TypeError, "invalid walk arguments");
        return NULL;
    }
    if (!PyObject_TypeCheck(tree, (PyTypeObject *)ast_type_obj)) {
        PyErr_SetString(PyExc_TypeError, "tree is not an AST node");
        return NULL;
    }
    memset(&st, 0, sizeof(st));
    st.ctx = ctx;
    st.failed_dict = failed_dict;
    st.site_type = site_type;
    st.ast_type = (PyTypeObject *)ast_type_obj;
    st.name_type = (PyTypeObject *)name_type_obj;
    st.name_fast = name_fast;
    st.table_count = PyTuple_Size(checkers);
    st.tables = (CheckerTable *)PyMem_Calloc(
        (size_t)(st.table_count ? st.table_count : 1), sizeof(CheckerTable));
    if (st.tables == NULL) {
        PyErr_NoMemory();
        return NULL;
    }
    st.slots = (int *)PyMem_Malloc(INFO_SLOTS * sizeof(int));
    if (st.slots == NULL) {
        state_clear(&st);
        PyErr_NoMemory();
        return NULL;
    }
    for (i = 0; i < INFO_SLOTS; i++) {
        st.slots[i] = -1;
    }
    st.str_file = PyUnicode_InternFromString("file");
    st.str_line = PyUnicode_InternFromString("line");
    st.str_col = PyUnicode_InternFromString("col");
    st.str_option = PyUnicode_InternFromString("option");
    st.str_fields = PyUnicode_InternFromString("_fields");
    st.str_mro = PyUnicode_InternFromString("__mro__");
    st.str_name = PyUnicode_InternFromString("__name__");
    if (st.str_file == NULL || st.str_line == NULL || st.str_col == NULL ||
        st.str_option == NULL || st.str_fields == NULL || st.str_mro == NULL ||
        st.str_name == NULL) {
        state_clear(&st);
        return NULL;
    }
    st.files_set = PySet_New(NULL);
    if (st.files_set == NULL || PySet_Add(st.files_set, path) < 0) {
        state_clear(&st);
        return NULL;
    }
    for (i = 0; i < st.table_count; i++) {
        PyObject *entry = PyTuple_GetItem(checkers, i);
        PyObject *cid, *handlers, *options, *target;
        int contains;
        if (!PyTuple_Check(entry) || PyTuple_Size(entry) != 4) {
            PyErr_SetString(PyExc_TypeError, "checker table entry must be a 4-tuple");
            goto error;
        }
        cid = PyTuple_GetItem(entry, 0);
        handlers = PyTuple_GetItem(entry, 1);
        options = PyTuple_GetItem(entry, 2);
        target = PyTuple_GetItem(entry, 3);
        if (!PyDict_Check(handlers) || !PyAnySet_Check(options) || !PyAnySet_Check(target)) {
            PyErr_SetString(PyExc_TypeError, "invalid checker table entry");
            goto error;
        }
        contains = PyDict_Contains(failed_dict, cid);
        if (contains < 0) {
            goto error;
        }
        st.tables[i].cid = cid;
        st.tables[i].handlers = handlers;
        st.tables[i].options = options;
        st.tables[i].target = target;
        st.tables[i].failed = contains;
    }
    root = tree;
    Py_INCREF(root);
    if (stack_push(&st, root) < 0) {
        Py_DECREF(root);
        goto error;
    }
    root = NULL;
    while (st.stack.size > 0) {
        PyObject *node = st.stack.items[--st.stack.size];
        PyTypeObject *kind = Py_TYPE(node);
        TypeInfo *info = find_type_info(&st, kind);
        nodes++;
        if (info == NULL) {
            if (build_type_info(&st, kind, &info) < 0) {
                Py_DECREF(node);
                goto error;
            }
        }
        for (i = 0; i < info->ref_count; i++) {
            CheckerTable *table = &st.tables[info->refs[i].table_index];
            if (table->failed) {
                continue;
            }
            if (call_handler(&st, table, info->refs[i].handler, node) < 0) {
                Py_DECREF(node);
                goto error;
            }
        }
        if (push_children(&st, node, info, &nodes) < 0) {
            Py_DECREF(node);
            goto error;
        }
        Py_DECREF(node);
    }
    result = PyLong_FromUnsignedLongLong(nodes);
error:
    state_clear(&st);
    return result;
}

static PyMethodDef methods[] = {
    {"walk", native_walk, METH_VARARGS,
     "Walk a parsed AST tree, dispatch handlers, validate sites, return node count."},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef moduledef = {
    PyModuleDef_HEAD_INIT,
    "_native_walk",
    "Fast CPython-API AST walker for conventiondrift (optional, pure-Python fallback).",
    -1,
    methods,
    NULL,
    NULL,
    NULL,
    NULL
};

PyMODINIT_FUNC PyInit__native_walk(void)
{
    return PyModule_Create(&moduledef);
}
