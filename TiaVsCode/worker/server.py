"""The worker's JSON-RPC 2.0 over lines: Worker.handle answers one request, serve() reads requests from a stream and
writes the answers to another, one at a time in the order they came.

A request is one line of JSON, an answer one line of JSON, UTF-8. A request with no id is a notification and gets no
answer. A batch (a JSON list) is an invalid request. params is an object of named parameters, or left out. The errors:

  -32700  the line is no JSON                    -32600  a request of another form
  -32601  no method of that name                 -32602  a parameter the method does not take, or one it needs left out
  -32000  the request cannot be met: its message says why (no commit of that name, a folder that is none, ...)
  -32001  diff_object: no manifest of that id (the worker started again since; ask diff_manifest again)
  -32002  diff_object: the working tree changed since the manifest (ask diff_manifest again)
  -32603  a fault of the worker; its traceback goes to stderr, and the worker goes on
"""
import inspect
import json
import sys
import traceback

PARSE_ERROR, INVALID_REQUEST, NO_METHOD, INVALID_PARAMS, INTERNAL = -32700, -32600, -32601, -32602, -32603
FAILED, UNKNOWN_MANIFEST, STALE_MANIFEST = -32000, -32001, -32002


class RequestError(Exception):
    """A request a method refuses with a code of its own (UNKNOWN_MANIFEST, STALE_MANIFEST)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Worker:
    """The methods of the worker by name. cache_dir: the folder of the diff cache (None: cache.default_dir()); procs:
    the process table status_snapshot reads (None: this machine's)."""

    def __init__(self, cache_dir=None, procs=None):
        from . import cache, changes, history, objects, status
        self.cache = cache.Cache(cache_dir)
        self.changes = changes.Changes(self.cache)
        self.methods = {
            'view_object': objects.view_object,
            'diff_manifest': self.changes.manifest,
            'diff_object': self.changes.diff_object,
            'commits': history.commits,
            'status_snapshot': lambda projectsRoot=None: status.snapshot(projectsRoot, procs),
        }

    def close(self):
        self.cache.close()

    def handle(self, line):
        """The answer to one line, as a line of JSON without its end; None for a notification."""
        try:
            req = json.loads(line)
        except ValueError as ex:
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
        return json.dumps({'jsonrpc': '2.0', 'id': rid, **answer}, ensure_ascii=False)

    def _call(self, name, params):
        method = self.methods.get(name)
        if method is None:
            return _fault(NO_METHOD, 'no method %s' % name)
        try:
            inspect.signature(method).bind(**params)
        except TypeError as ex:
            return _fault(INVALID_PARAMS, '%s: %s' % (name, ex))
        try:
            return {'result': method(**params)}
        except RequestError as ex:
            return _fault(ex.code, str(ex))
        except (ValueError, OSError) as ex:
            return _fault(FAILED, str(ex) or type(ex).__name__)
        except Exception as ex:                          # noqa: BLE001 - said, and the worker goes on
            traceback.print_exc(file=sys.stderr)
            return _fault(INTERNAL, '%s: %s' % (type(ex).__name__, ex))


def _fault(code, message):
    return {'error': {'code': code, 'message': message}}


def _error(rid, code, message):
    return json.dumps({'jsonrpc': '2.0', 'id': rid, **_fault(code, message)}, ensure_ascii=False)


def serve(worker, lines, out):
    """Answers each line of lines (str) on out (a binary stream), flushed after each; ends with lines."""
    for line in lines:
        if not line.strip():
            continue
        answer = worker.handle(line)
        if answer is not None:
            out.write(answer.encode('utf-8') + b'\n')
            out.flush()
