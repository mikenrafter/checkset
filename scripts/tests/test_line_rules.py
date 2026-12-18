"""Literal witnesses for local credits, density boundaries and advisories."""
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))
import core_lines as cl

loader = importlib.machinery.SourceFileLoader('density_rules', str(SCRIPTS / 'comment-density'))
spec = importlib.util.spec_from_loader(loader.name, loader)
density = importlib.util.module_from_spec(spec)
loader.exec_module(density)


class LineRules(unittest.TestCase):
    def test_short_density_boundaries(self):
        # why: LR-1 removes the short-method floor and caps ceil(30%) at ten.
        # catches: retaining the 50-line floor or the old ten-percent ceiling
        for length, bounds in [(3, (0, 1)), (10, (0, 3)), (34, (0, 10)),
                               (99, (0, 10)), (100, (1, 10)), (201, (2, 21))]:
            with self.subTest(length=length):
                self.assertEqual(density.method_bounds(length), bounds)

    def test_public_docstring_flat_credit_once_and_local_cap(self):
        # why: LR-2 adds three once; surplus credits cannot cancel the next function.
        # catches: per-line bonus, no public bonus, or file-wide flooring
        text = 'def run():\n    """Why.\n    More.\n    """\n    return 1\n\ndef other():\n    return 2\n'
        count = cl.count_added(text, set(range(1, 9)), 'a.py')
        self.assertEqual((count.code, count.comments, count.credited), (4, 3, 2))
        self.assertEqual(count.breakdown(0), {'comments': 1, 'body_blanks': 0, 'docstrings': 1, 'docs': 0})
        private = text.replace('def run', 'def _run')
        self.assertEqual(cl.count_added(private, set(range(1, 9)), 'a.py').credited, 3)

    def test_credits_stay_in_method_class_and_file(self):
        # why: excess class-level and top-level comments cannot erase method code.
        # catches: global or file-level flooring instead of smallest-scope ownership
        text = '# top\n' * 8 + 'class A:\n    # class\n    # class\n    # class\n    # class\n    def run(self):\n        return 1\n'
        count = cl.count_added(text, set(range(1, 30)), 'a.py')
        self.assertEqual((count.code, count.credited), (3, 2))
        self.assertEqual(count.breakdown(0), {'comments': 1, 'body_blanks': 0, 'docstrings': 0, 'docs': 0})
        total = cl.total({'a': count, 'b': cl.count_added('x = 1\n', {1}, 'b.py')})
        self.assertEqual(total.credited_core(0), 3)

    def test_public_docs_excluded_private_docs_in_density(self):
        # why: public documentation must not trigger a method density ceiling.
        # catches: excluding private docs as well, or counting public docs
        text = 'def run():\n    """Why.\n    More.\n    Again.\n    Still.\n    """\n    return 1\n'
        self.assertEqual(density.violations(text, 'a.py', set(range(1, 8))), [])
        self.assertEqual(len(density.violations(text.replace('def run', 'def _run'), 'a.py', set(range(1, 8)))), 1)

    def test_size_warning_is_advisory_and_strictly_over_200(self):
        # why: a method at the cap passes, while 201 warns without a density failure.
        # catches: >=200 or mixing warnings into errors
        for length, expected in [(200, 0), (201, 1)]:
            text = 'def run():\n' + '    # reason\n' * 2 + '    x()\n' * (length - 3)
            self.assertEqual(len(density.advisories(text, 'a.py', set(range(1, length + 1)))), expected)
            self.assertEqual(density.violations(text, 'a.py', set(range(1, length + 1))), [])

    def test_passthrough_and_exclusions(self):
        # why: LR-5 flags unchanged arguments, but leaves documented and semantic wrappers.
        # catches: treating changed/reordered arguments or handlers as pass-throughs
        cases = [('def send(a, b):\n    return other(a, b)\n', 1),
                 ('async def send(a):\n    return await other(a)\n', 1),
                 ('def send(a, b):\n    return other(b, a)\n', 0),
                 ('def send(a):\n    return other(a + 1)\n', 0),
                 ('def handleClick(a):\n    return other(a)\n', 0),
                 ('def send(a):\n    """Keep the transport seam for plugins."""\n    return other(a)\n', 0)]
        import method_rules
        if not any(b.standards for b in cl.blocks(cases[0][0], 'a.py')):
            self.skipTest('pass-through requires the optional standards provider')
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(len(method_rules.pass_throughs(text, 'a.py')), expected)
        self.assertEqual(method_rules.pass_throughs(cases[0][0], 'tests/a.py'), [])

    def test_existing_docs_bonus_and_added_blanks_stay_local(self):
        # why: presence earns the bonus once, and blank credit cannot cross scopes.
        # catches: requiring newly added docs or pooling blank remainders across methods
        text = 'def run():\n    """Keep the stable API."""\n    x()\n    y()\n    z()\n    return 1\n'
        count = cl.count_added(text, {3, 4, 5, 6}, 'a.py')
        self.assertEqual((count.credited, count.breakdown(0)['docstrings']), (1, 3))
        text = 'def a():\n    x()\n\n\n    return 1\ndef b():\n    x()\n\n\n    return 2\n'
        count = cl.count_added(text, set(range(1, 11)), 'a.py')
        self.assertEqual((count.body_blanks, count.credited), (4, 6))

    def test_dart_docs_and_passthroughs(self):
        # why: Dart docs precede declarations, and overrides/tear-offs are exclusions.
        # catches: assigning method docs to a containing class or ignoring callback use
        import method_rules
        text = '/// Stable API.\n/// More detail.\nint send(int a) => other(a);\n'
        count = cl.count_added(text, {1, 2, 3}, 'a.dart')
        self.assertEqual((count.code, count.comments, count.credited), (1, 2, 0))
        self.assertEqual(method_rules.pass_throughs(text, 'a.dart'), [])
        positive = 'int send(int a, int b) => other(a, b);\n'
        if not any(b.standards for b in cl.blocks(positive, 'a.dart')):
            self.skipTest('pass-through requires the optional standards provider')
        self.assertEqual([b.name for b in method_rules.pass_throughs(positive, 'a.dart')], ['send'])
        for source in ['int send(int a, int b) => other(b, a);\n',
                       '@override\nint send(int a) => other(a);\n',
                       '@visibleForTesting\nint send(int a) => other(a);\n',
                       'Availability disabled(String reason) => _Disabled(reason);\n',
                       'int send(int a) => super.send(a);\n',
                       'int onClick(int a) => other(a);\n',
                       'int send(int a) => other(a);\nvoid init() { register(send); }\n']:
            self.assertEqual(method_rules.pass_throughs(source, 'a.dart'), [])

    def test_callback_detection_keeps_direct_calls(self):
        # why: a normal caller does not turn a declaration into a callback handler.
        # catches: excluding every function whose name appears at a call site
        import method_rules
        text = 'def send(a):\n    return other(a)\nsend(1)\n'
        if not any(b.standards for b in cl.blocks(text, 'a.py')):
            self.skipTest('pass-through requires the optional standards provider')
        self.assertEqual([b.name for b in method_rules.pass_throughs(text, 'a.py')], ['send'])
        self.assertEqual(method_rules.pass_throughs(text + 'register(send)\n', 'a.py'), [])

    def test_class_docstring_bonus_stays_outside_method_code(self):
        # why: LR-2 also awards public classes, capped against class-owned code only.
        # catches: method-only bonuses or charging class credits against nested method code
        text = 'class A:\n    """Explain.\n    """\n    a = 1\n    b = 2\n    c = 3\n    d = 4\n    def run(self):\n        return 1\n'
        count = cl.count_added(text, set(range(1, 10)), 'a.py')
        self.assertEqual((count.code, count.comments, count.credited), (7, 2, 3))
        self.assertEqual(count.breakdown(0), {'comments': 1, 'body_blanks': 0, 'docstrings': 3, 'docs': 0})
        private = cl.count_added(text.replace('class A:', 'class _A:'), set(range(1, 10)), 'a.py')
        self.assertEqual(private.credited, 6)

    def test_nested_public_docs_excluded_from_outer_density(self):
        # why: a public inner declaration's docs are still public docs inside its parent.
        # catches: excluding only the enclosing declaration's own docstring lines
        text = 'def outer():\n    def inner():\n        """Explain.\n        More.\n        Detail.\n        Context.\n        Reason.\n        Still.\n        """\n        return 1\n    return inner()\n'
        self.assertEqual(density.violations(text, 'a.py', set(range(1, 12))), [])
