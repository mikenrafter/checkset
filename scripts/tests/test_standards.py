"""Standards routing and the shrinking hand-parser ownership contract."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core_lines


class StandardsRouting(unittest.TestCase):
    def test_ratchet_current_and_both_directions(self):
        # why: the manifest must neither admit a new heuristic language nor retain an AST owner.
        # catches: a one-way subset ratchet or an empty capability set
        expected = {'kotlin', 'ts', 'rust', 'java', 'swift', 'go', 'c', 'hash'}
        import json
        listed = set(json.loads(Path(core_lines.__file__).with_name('hand_parsed_languages.json').read_text()))
        self.assertEqual(listed, expected)
        self.assertEqual(core_lines.hand_parsed_languages(), expected)
        self.assertEqual(core_lines.validate_hand_languages(listed), [])
        self.assertEqual(core_lines.validate_hand_languages(expected - {'go'}), ['unlisted hand-parser languages: go'])
        self.assertEqual(core_lines.validate_hand_languages(expected | {'dart'}), ['languages now served by pattern-core: dart'])

    def test_ast_route_shared_for_kinds_and_spans(self):
        # why: all consumers must see the same AST output rather than independent parsing.
        # catches: blocks still consulting the hand parser while classify uses AST
        payload = {'lines':[{'kind':'docstring','in_body':False}, {'kind':'code','in_body':False}], 'declarations':[{'kind':'getter','name':'x','start':2,'end':2,'body_start':2,'body_end':2}], 'errors':[]}
        with patch('core_lines._standards', return_value=payload), patch('core_lines._scan_hand', side_effect=AssertionError('hand parser used')):
            self.assertEqual([l.kind for l in core_lines.classify('/// docs\nint get x => 1;','x.dart')], ['comment','code'])
            self.assertEqual([(b.kind,b.name,b.start,b.end) for b in core_lines.blocks('/// docs\nint get x => 1;','x.dart')], [('method','x',2,2)])

    def test_unavailable_warns_and_falls_back(self):
        # why: checkset remains usable in installations without pattern-core.
        # catches: silent fallback or a mandatory runtime dependency
        import io
        stderr = io.StringIO()
        with patch('core_lines._standards', return_value=None), patch('core_lines._warned', set()), patch('sys.stderr', stderr):
            self.assertEqual([l.kind for l in core_lines.classify('# c\nx=1\n','x.py')], ['comment','code'])
        self.assertEqual(stderr.getvalue(), 'checkset: pattern-core unavailable; using hand parser for python\n')

    def test_parse_errors_do_not_fallback(self):
        # why: syntax recovery must not become confident counts through the legacy parser.
        # catches: treating an AST diagnostic like a missing dependency
        with patch('core_lines._standards', return_value={'errors':[{'line':2,'end_line':3,'text':'broken'}]}):
            with self.assertRaisesRegex(RuntimeError, 'x.py:2-3: syntax error: broken'):
                core_lines.classify('x\ny\nz','x.py')
