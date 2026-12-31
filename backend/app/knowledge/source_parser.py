"""Run one isolated interpreter per untrusted input. Never import from the project."""

import json
import subprocess
import sys
from pathlib import Path


def installed(package):
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(package)
    except PackageNotFoundError:
        return "missing"


LANGUAGES = frozenset(("python", "javascript", "typescript", "tsx", "java"))
# Only the parent determines cache identity. Avoid scanning package metadata for every file.
if __name__ != "__main__":
    ENGINE = installed("tree-sitter")
    GRAMMARS = {
        lang: installed("tree-sitter-" + ("typescript" if lang == "tsx" else lang))
        for lang in LANGUAGES
    }
MAX_BYTES = 2 * 1024 * 1024


class ParserFailure(RuntimeError):
    def __init__(self, path, reason):
        self.path = path
        self.reason = reason
        super().__init__(f"{path}: {reason}")


def structured(language):
    """Explicit deployment choice; grammar failures must never select text mode."""
    import os

    return language in LANGUAGES and not (
        language == "java" and os.getenv("KH_JAVA_INDEX") == "text"
    )


def analyze(path, language, data, *, timeout=5):
    if len(data) > MAX_BYTES:
        raise ParserFailure(path, "file_size")
    try:
        child = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve()), language],
            input=data,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise ParserFailure(path, "timeout") from None
    except OSError:
        raise ParserFailure(path, "startup") from None
    if child.returncode:
        raise ParserFailure(path, {70: "grammar", 71: "resource"}.get(child.returncode, "crash"))
    try:
        return json.loads(child.stdout)
    except ValueError:
        raise ParserFailure(path, "protocol") from None


def limit_memory():
    limit = 256 * 1024 * 1024
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        return

    import ctypes as ct
    from ctypes import wintypes as win

    class Basic(ct.Structure):
        _fields_ = [
            ("times", ct.c_longlong * 2),
            ("flags", win.DWORD),
            ("working_set", ct.c_size_t * 2),
            ("processes", win.DWORD),
            ("affinity", ct.c_size_t),
            ("priority", win.DWORD),
            ("scheduling", win.DWORD),
        ]

    class Extended(ct.Structure):
        _fields_ = [
            ("basic", Basic),
            ("io", ct.c_ulonglong * 6),
            ("process_memory", ct.c_size_t),
            ("other", ct.c_size_t * 3),
        ]

    api = ct.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.restype = win.HANDLE
    job = win.HANDLE(api.CreateJobObjectW(None, None))
    info = Extended()
    info.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    info.process_memory = limit
    if not (
        job
        and api.SetInformationJobObject(job, 9, ct.byref(info), ct.sizeof(info))
        and api.AssignProcessToJobObject(job, win.HANDLE(-1))
    ):
        sys.exit(71)
    # This short-lived process holds the job handle until exit.
    api.SetErrorMode(3)


def grammar(language):
    try:
        from tree_sitter import Language, Parser

        if language == "python":
            from tree_sitter_python import language as factory
        elif language == "java":
            from tree_sitter_java import language as factory
        elif language == "javascript":
            from tree_sitter_javascript import language as factory
        elif language == "typescript":
            from tree_sitter_typescript import language_typescript as factory
        elif language == "tsx":
            from tree_sitter_typescript import language_tsx as factory
        else:
            sys.exit(70)
        return Parser(Language(factory()))
    except (ImportError, ValueError, TypeError):
        sys.exit(70)


def parse(language, data):
    from app.knowledge.source_text import SourceText

    if language not in LANGUAGES:
        return {
            "language": language,
            "status": "unsupported",
            "symbols": [],
            "uses": [],
            "errors": [],
            "chunks": [],
        }
    try:
        source = SourceText(data)
    except ValueError:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            return {
                "language": language,
                "status": "invalid_utf8",
                "symbols": [],
                "uses": [],
                "chunks": [],
                "errors": [{"start": exc.start, "end": exc.end}],
            }
        raise
    # Keep byte positions unchanged while making lone CR a physical newline for the grammar.
    import re

    tree = grammar(language).parse(re.sub(rb"\r(?!\n)", b"\n", data))
    root = tree.root_node
    if root.descendant_count > 300_000:
        sys.exit(71)
    from app.knowledge.source_symbols import extract

    details = extract(source, root, language)
    from app.knowledge.relations import imports

    details["imports"] = [] if language == "java" else list(imports(root, language, details, data))
    status = "partial" if details["errors"] else "ok"
    return dict(
        language=language, root=root.type, status=status, starts=list(source.starts), **details
    )


if __name__ == "__main__":
    limit_memory()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    try:
        language = sys.argv[1]
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
        if language.startswith("rate:"):
            from app.knowledge.rate_limit import inspect_branch

            result = inspect_branch(grammar(language[5:]).parse(data).root_node)
        else:
            result = parse(language, data)
        encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
        if len(encoded) > 16 * 1024 * 1024:
            sys.exit(71)
        sys.stdout.buffer.write(encoded)
    except (MemoryError, RecursionError):
        sys.exit(71)
