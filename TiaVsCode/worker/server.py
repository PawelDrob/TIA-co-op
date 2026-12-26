"""The worker's JSON-RPC 2.0 over lines: Worker.handle answers one request, serve() reads requests from a stream and
writes the answers to another. Three threads answer, each its requests one at a time in the order they came:
status_snapshot's, status_project's, and the draws' (every other request). So the views do not wait for a draw, and a
draw or a snapshot does not wait for the git a status_project asks for its subjects (status.Status.project). An answer
is one whole line, so one may come before the answer of an older request.

A request is one line of JSON in UTF-8 (a byte of none is read as U+FFFD), an answer one line of JSON in ASCII (every
other character escaped, a lone surrogate too). A request with no id is a notification and gets no answer. A batch (a
JSON list) is an invalid request. params is an object of named parameters, or left out; a parameter is of the type its
method's annotation names. The errors:

  -32700  the line is no JSON json.loads reads (one nested too deep too)
  -32600  a request of another form
  -32601  no method of that name
  -32602  a parameter the method does not take, one of another type, or one it needs left out
  -32000  the request cannot be met: its message says why (no commit of that name, a folder that is none, ...)
  -32001  diff_object: no manifest of that id (the worker started again since; ask diff_manifest again)
  -32002  diff_object: the working tree changed since the manifest (ask diff_manifest again)
  -32603  a fault of the worker (a result JSON cannot hold too); its traceback goes to stderr, and the worker goes on
"""
import inspect
import json
import queue
import sys
import threading
import traceback
import typing

PARSE_ERROR, INVALID_REQUEST, NO_METHOD, INVALID_PARAMS, INTERNAL = -32700, -32600, -32601, -32602, -32603
FAILED, UNKNOWN_MANIFEST, STALE_MANIFEST = -32000, -32001, -32002
SNAPSHOT, PROJECT = 'status_snapshot', 'status_project'    # each answered on a thread of its own
DRAWS = 'draws'                                      # the thread of every other request
JSON_TYPES = {str: 'a string', int: 'an integer', bool: 'true or false', list: 'a list', type(None): 'null'}


class RequestError(Exception):
    """A request a method refuses with a code of its own (UNKNOWN_MANIFEST, STALE_MANIFEST)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Worker:
    """The methods of the worker by name. cache_dir: the folder of the diff cache (None: cache.default_dir()); procs:
    the process table status_snapshot and status_project read (None: this machine's); clock: the time of their rounds
    (None: now)."""

    def __init__(self, cache_dir=None, procs=None, clock=None):
        from . import cache, changes, history, objects, project, status, xref as xref_mod
        self.cache = cache.Cache(cache_dir)
        self.changes = changes.Changes(self.cache)
        self.status = status.Status(procs, clock)
        self.projects = project.Projects()
        self.xref = xref_mod.XrefService(self.changes, self.projects)
        self.methods = {
            'view_object': objects.Viewer(self.projects).view_object,
            'project_tree': self.projects.project_tree,
            'project_index': self.projects.project_index,
            'project_find': self.projects.project_find,
            'project_uses': self.projects.project_uses,
            'diff_manifest': self.changes.manifest,
            'diff_object': self.changes.diff_object,
            'xref_tag': self.xref.xref_tag,
            'xref_manifest_tag': self.xref.xref_manifest_tag,
            'xref_manifest_index': self.xref.xref_manifest_index,
            'commits': history.commits,
            SNAPSHOT: self._status_snapshot,
            PROJECT: self._status_project,
        }

    def _status_snapshot(self, projectsRoot: str | None = None, workspace: list | None = None):
        if workspace is not None and not all(isinstance(f, str) for f in workspace):
            raise ValueError('status_snapshot: workspace is a list of folders')
        return self.status.snapshot(projectsRoot, workspace)

    def _status_project(self, name: str, projectsRoot: str | None = None):
        return self.status.project(name, projectsRoot)

    def close(self):
        self.cache.close()

    def handle(self, line):
        """The answer to one line, as a line of JSON without its end; None for a notification."""
        try:
            req = json.loads(line)
        except Exception as ex:                          # noqa: BLE001 - a line nested too deep too: RecursionError
            return _error(None, PARSE_ERROR, 'not JSON: %s' % ex)
        if not isinstance(req, dict):
            return _error(None, INVALID_REQUEST, 'a request is a JSON object')
        rid = req.get('id')
        if not isinstance(rid, (str, int, type(None))) or isinstance(rid, bool):
            return _error(None, INVALID_REQUEST, 'an id is a string, a number or null')
        params = req.get('params', {})
        if req.get('jsonrpc') != '2.0' or not isinstance(req.get('method'), str) or not isinstance(params, dict):
            return _error(rid, INVALID_REQUEST, 'a request has jsonrpc "2.0", a method and named params')
        answer = self._call(req['method'], params)
        if 'id' not in req:
            return None
        try:
            return json.dumps({'jsonrpc': '2.0', 'id': rid, **answer})
        except Exception as ex:                          # noqa: BLE001 - a result JSON cannot hold: the method's fault
            traceback.print_exc(file=sys.stderr)
            return _error(rid, INTERNAL, '%s: %s' % (type(ex).__name__, ex))

    def _call(self, name, params):
        method = self.methods.get(name)
        if method is None:
            return _fault(NO_METHOD, 'no method %s' % name)
        signature = inspect.signature(method)
        try:
            signature.bind(**params)
        except TypeError as ex:
            return _fault(INVALID_PARAMS, '%s: %s' % (name, ex))
        wrong = _wrong_type(signature, params)
        if wrong:
            return _fault(INVALID_PARAMS, '%s: %s' % (name, wrong))
        try:
            return {'result': method(**params)}
        except RequestError as ex:
            return _fault(ex.code, str(ex))
        except (ValueError, OSError) as ex:
            return _fault(FAILED, str(ex) or type(ex).__name__)
        except Exception as ex:                          # noqa: BLE001 - said, and the worker goes on
            traceback.print_exc(file=sys.stderr)
            return _fault(INTERNAL, '%s: %s' % (type(ex).__name__, ex))


def _wrong_type(signature, params):
    """What a parameter of params is that is not of the type its annotation in signature names, else None."""
    for name, value in params.items():
        want = getattr(signature.parameters.get(name), 'annotation', inspect.Parameter.empty)
        if want is inspect.Parameter.empty:
            continue
        types = typing.get_args(want) or (want,)
        if not isinstance(value, types) or (isinstance(value, bool) and bool not in types):
            return '%s is %s' % (name, ' or '.join(JSON_TYPES.get(t, t.__name__) for t in types))
    return None


def _fault(code, message):
    return {'error': {'code': code, 'message': message}}


def _error(rid, code, message):
    return json.dumps({'jsonrpc': '2.0', 'id': rid, **_fault(code, message)})


def serve(worker, lines, out):
    """Answers each line of lines (str) on out (a binary stream), a whole line at a time, flushed after each; ends with
    lines, once every request read is answered. A status_snapshot goes to a thread of its own, a status_project to
    another, every other line to a third, each in the order they came. A fault in writing an answer ends the reading at
    the next line, or when lines end, and is raised."""
    lock, failed = threading.Lock(), []

    def answer(q):
        for line in iter(q.get, None):
            if failed:
                continue                                 # out is gone: what is left is not answered
            try:
                text = worker.handle(line)
                if text is not None:
                    with lock:
                        out.write(text.encode('ascii') + b'\n')
                        out.flush()
            except BaseException as ex:                  # noqa: BLE001 - out is gone (handle answers its own faults)
                failed.append(ex)
    lanes = {SNAPSHOT: queue.SimpleQueue(), PROJECT: queue.SimpleQueue(), DRAWS: queue.SimpleQueue()}
    threads = [threading.Thread(target=answer, args=(q,), daemon=True) for q in lanes.values()]
    for t in threads:
        t.start()
    try:
        for line in lines:
            if failed:
                break
            if line.strip():
                method = _method(line)
                lanes[method if method in (SNAPSHOT, PROJECT) else DRAWS].put(line)
    finally:
        for q in lanes.values():
            q.put(None)
        for t in threads:
            t.join()
    if failed:
        raise failed[0]


def _method(line):
    """The method a line asks for, None when it is no request."""
    try:
        req = json.loads(line)
    except Exception:                                    # noqa: BLE001 - handle says what it is
        return None
    return req.get('method') if isinstance(req, dict) else None
