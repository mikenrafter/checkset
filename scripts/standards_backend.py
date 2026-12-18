"""Optional AST provider, imported directly or kept alive as one CLI worker.

An absent installation returns None. Provider failures propagate; silently
falling back after a syntax or protocol error would publish unreliable counts.
"""
import atexit
from dataclasses import asdict
from functools import lru_cache
import json
import shutil
import subprocess


_worker = None


def _close():
    global _worker
    if _worker is not None:
        _worker.stdin.close()
        try:
            _worker.wait(timeout=2)
        except subprocess.TimeoutExpired:
            _worker.kill()
            _worker.wait()
        _worker.stdout.close()
        _worker = None


atexit.register(_close)


@lru_cache(maxsize=8)
def analyze(text, language, path):
    """Return a standards JSON object, or None when pattern-core is absent."""
    global _worker
    try:
        from pattern_core.standards import analyze as classify
    except ModuleNotFoundError as error:
        if error.name not in ('pattern_core', 'pattern_core.standards'):
            raise
    else:
        return asdict(classify(text, language, path=path))
    executable = shutil.which('pattern-core')
    if executable is None:
        return None
    if _worker is None:
        _worker = subprocess.Popen([executable, 'standards', '--stream'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    _worker.stdin.write(json.dumps({'text': text, 'language': language, 'path': path}) + '\n')
    _worker.stdin.flush()
    line = _worker.stdout.readline()
    if not line:
        raise RuntimeError('pattern-core standards worker failed; install a version supporting standards --stream')
    try:
        return json.loads(line)
    except json.JSONDecodeError as error:
        raise RuntimeError('pattern-core standards worker returned invalid JSON') from error
