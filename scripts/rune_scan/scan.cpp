#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <new>
#include <unordered_set>
#include <vector>

// All queued pointers are borrowed from the live game graph under the GIL.
// Only exact builtin containers and the known Random namespace use this path.
// Returning None delegates the entire scan to the existing Python implementation.
static PyObject* scan(PyObject*, PyObject* args) {
    PyObject *game, *state, *rune_ids, *random_type;
    if (!PyArg_ParseTuple(args, "OOOO", &game, &state, &rune_ids, &random_type))
        return nullptr;
    if (!PyDict_CheckExact(state) || !PySet_CheckExact(rune_ids)) Py_RETURN_NONE;
    try {
        std::unordered_set<void*> targets;
        std::unordered_set<PyObject*> seen{game, state};
        std::vector<PyObject*> pending;
        PyObject *key, *value;
        Py_ssize_t pos = 0;
        Py_hash_t hash;
        while (_PySet_NextEntry(rune_ids, &pos, &value, &hash)) {
            void* ptr = PyLong_AsVoidPtr(value);
            if (PyErr_Occurred()) return nullptr;
            targets.insert(ptr);
        }
        auto add = [&](PyObject* obj) {
            if (obj == Py_None || PyBool_Check(obj) || PyLong_CheckExact(obj) ||
                PyFloat_CheckExact(obj) || PyUnicode_CheckExact(obj) || PyBytes_CheckExact(obj)) return;
            pending.push_back(obj);
        };
        pos = 0;
        while (PyDict_Next(state, &pos, &key, &value)) {
            if (!PyUnicode_CheckExact(key)) Py_RETURN_NONE;
            if (PyUnicode_CompareWithASCIIString(key, "runes") != 0) add(value);
        }
        std::unordered_set<PyObject*> found;
        while (!pending.empty()) {
            PyObject* obj = pending.back();
            pending.pop_back();
            if (targets.count(obj)) {
                found.insert(obj);
                if (found.size() == targets.size()) break;
                continue;
            }
            if (!seen.insert(obj).second) continue;
            if (PyDict_CheckExact(obj)) {
                pos = 0;
                while (PyDict_Next(obj, &pos, &key, &value)) { add(key); add(value); }
            } else if (PyList_CheckExact(obj)) {
                for (Py_ssize_t i=0; i<PyList_GET_SIZE(obj); ++i) add(PyList_GET_ITEM(obj,i));
            } else if (PyTuple_CheckExact(obj)) {
                for (Py_ssize_t i=0; i<PyTuple_GET_SIZE(obj); ++i) add(PyTuple_GET_ITEM(obj,i));
            } else if (PySet_CheckExact(obj) || PyFrozenSet_CheckExact(obj)) {
                pos = 0;
                while (_PySet_NextEntry(obj, &pos, &value, &hash)) add(value);
            } else if (reinterpret_cast<PyObject*>(Py_TYPE(obj)) == random_type) {
                PyObject* ns = PyObject_GetAttrString(obj,"__dict__");
                if (!ns) return nullptr;
                // The exact Random object owns this dictionary throughout traversal.
                pending.push_back(ns);
                Py_DECREF(ns);
            } else {
                Py_RETURN_NONE;
            }
        }
        PyObject* result = PySet_New(nullptr);
        if (!result) return nullptr;
        for (auto obj : found) {
            PyObject* id = PyLong_FromVoidPtr(obj);
            if (!id || PySet_Add(result,id) < 0) {
                Py_XDECREF(id); Py_DECREF(result); return nullptr;
            }
            Py_DECREF(id);
        }
        return result;
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
}

static PyMethodDef methods[] = {
    {"scan",scan,METH_VARARGS,"Find externally referenced rune identities."},
    {nullptr,nullptr,0,nullptr}
};
static PyModuleDef module = {PyModuleDef_HEAD_INIT,"_rune_scan",nullptr,-1,methods};
PyMODINIT_FUNC PyInit__rune_scan() { return PyModule_Create(&module); }
