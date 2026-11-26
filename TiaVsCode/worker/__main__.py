"""python -X utf8 -m TiaVsCode.worker [--cache-dir FOLDER]

(from the clone's folder, on its .venv's python)

The worker of the VS Code extension: JSON-RPC 2.0 requests, one line of JSON each, on stdin, and the answers on stdout,
one line each, in the order the requests came (server.py). What else is said goes to stderr. It ends when stdin ends.
--cache-dir: the folder of the diff cache, diff-cache.sqlite (default %LOCALAPPDATA%\\tia-co-op). The methods and what
they answer are in the head of __init__.py.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from TiaVsCode.worker.server import Worker, serve   # noqa: E402


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m TiaVsCode.worker')
    p.add_argument('--cache-dir', help='folder of the diff cache (default %%LOCALAPPDATA%%\\tia-co-op)')
    a = p.parse_args(argv)
    out = sys.stdout.buffer
    sys.stdout = sys.stderr              # stdout carries the answers alone: a print anywhere goes to stderr
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')     # a byte that is no UTF-8 ends no line: U+FFFD
    worker = Worker(cache_dir=a.cache_dir)
    try:
        serve(worker, sys.stdin, out)
    finally:
        worker.close()
    return 0


if __name__ == '__main__':
    sys.stderr.reconfigure(encoding='utf-8')
    sys.exit(main())
