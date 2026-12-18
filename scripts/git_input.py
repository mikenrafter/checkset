"""Git execution and hunk selection shared by the project checks.

Git failures raise RuntimeError with Git's diagnostic. Selection keeps the
existing committed-range semantics, including optional deletion anchors.
"""
import re
import subprocess
import sys

HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def git(repo, *args, binary=False, errors="replace", error_style="diagnostic"):
    """Run Git as text or bytes; failures raise RuntimeError in the requested style."""
    if error_style not in {"diagnostic", "command", "stderr"}:
        raise ValueError(f"Unknown Git error style: {error_style}")
    options = {} if binary else {"text": True, "encoding": "utf-8", "errors": errors}
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, **options)
    if out.returncode != 0:
        diagnostic = out.stderr.decode(errors="replace") if binary else out.stderr
        diagnostic = diagnostic.strip()
        if error_style == "command":
            diagnostic = f"git {' '.join(args)} failed: {diagnostic}"
        elif error_style == "diagnostic":
            diagnostic = diagnostic or f"git {' '.join(args)} failed"
        raise RuntimeError(diagnostic)
    return out.stdout


_git = git


def added_lines(repo, old, new, anchors=False):
    """({path: added 1-based line numbers in new}, {path: deleted line count}) for old..new.

    With `anchors`, a pure deletion also marks the lines either side of the gap in new, so a check on
    touched code sees a block whose lines were only removed."""
    added, deleted, path = {}, {}, None
    diff = _git(repo, "diff", "-U0", "--no-color", "--no-renames", "--no-ext-diff", old, new)
    for row in diff.splitlines():
        if row.startswith("diff --git "):
            path = None
        elif row.startswith("--- "):
            source = row[4:]
            path = source[2:] if source.startswith("a/") else None
        elif row.startswith("+++ "):
            target = row[4:]
            path = target[2:] if target.startswith("b/") else path
            if path is not None:
                added.setdefault(path, set())
                deleted.setdefault(path, 0)
        elif path is not None:
            m = HUNK.match(row)
            if m:
                old_len = 1 if m.group(1) is None else int(m.group(1))
                start, length = int(m.group(2)), 1 if m.group(3) is None else int(m.group(3))
                added[path].update(range(start, start + length))
                if anchors and length == 0 and old_len and target != "/dev/null":
                    added[path].update(n for n in (start, start + 1) if n > 0)
                deleted[path] += old_len
    return added, deleted


def merge_base(repo, base, head="HEAD", **options):
    """Resolve the common ancestor of base and head, or raise RuntimeError."""
    return git(repo, "merge-base", base, head, **options).strip()


def source_text(repo, revision, path):
    """Read a UTF-8 blob, or warn and return None when its encoding is unsupported."""
    content = git(repo, "show", f"{revision}:{path}", binary=True)
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        print(f"warning: skipping non-UTF-8 file {revision}:{path}", file=sys.stderr)
        return None
