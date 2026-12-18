"""Expected stderr depends on whether the optional AST provider is installed."""
import importlib.util
import shutil


def parser_warning(language):
    if importlib.util.find_spec('pattern_core') is not None or shutil.which('pattern-core'):
        return ''
    return f'checkset: pattern-core unavailable; using hand parser for {language}\n'
