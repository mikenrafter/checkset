"""Binding naming-spec boundary cases, independent of language-server startup."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from naming_check.rules import concepts, exposure, order_verdict, tokens


class NamingRuleTests(unittest.TestCase):
    # why: registered compounds must not hide their constituent vague words.
    # catches: camel-case splitting that destroys acronym runs.
    def test_real_names_preserve_constituents_and_acronyms(self):
        for name, expected in [('TodayData', ['today', 'data']),
                               ('CoachData', ['coach', 'data']),
                               ('StressData', ['stress', 'data']),
                               ('UpdateInfo', ['update', 'info']),
                               ('BannerInfo', ['banner', 'info']),
                               ('HRVBaseline', ['hrv', 'baseline'])]:
            with self.subTest(name=name):
                self.assertEqual(tokens(name), expected)

    # why: self-registration cannot admit an arbitrarily long public name.
    # catches: counting the declaration itself in the admission vocabulary.
    def test_literal_and_admission_counts_diverge_for_self_match(self):
        vocabulary = {'WardrobeManager': 'wardrobe-manager',
                      'WardrobeManagerInitializer': 'initializer'}
        self.assertEqual(concepts('WardrobeManagerInitializer', vocabulary,
                                  self_name='WardrobeManagerInitializer'),
                         (['initializer'], ['wardrobe-manager', 'initializer']))

    # why: public exposure assumes distant uses while local parameters stay local.
    # catches: inherited public visibility and measured-only public reach.
    def test_exposure_public_floor_and_local_parameters(self):
        self.assertEqual(exposure('public', 0, 0, 0),
                         {'V': 6, 'R': 4, 'D': 0, 'C': 0, 'score': 10, 'tier': 'T3'})
        self.assertEqual(exposure('local', 0, 0, 0),
                         {'V': 0, 'R': 0, 'D': 0, 'C': 0, 'score': 0, 'tier': 'T0'})

    # why: fewer than twenty aged known-role names cannot establish convention.
    # catches: applying a dominance share without its sample-size requirement.
    def test_order_requires_twenty_qualifying_names(self):
        self.assertEqual(order_verdict(19, 0, 'last')['verdict'], 'insufficient')
        self.assertEqual(order_verdict(20, 0, 'last')['verdict'], 'deviation')

    # why: a one-hundred-percent compliance bar keeps reporting legacy dissent.
    # catches: silently lowering the recorded bar to current dominance.
    def test_order_preserves_full_compliance_bar(self):
        self.assertEqual(order_verdict(99, 1, 'first', bar=1),
                         {'verdict': 'below-bar', 'bar': 1, 'first': 99,
                          'last': 1, 'sample_size': 100, 'share': .99})


if __name__ == '__main__':
    unittest.main()

class ModuleReachTests(unittest.TestCase):
    # why: Dart parts are separate files in one library, not cross-module consumers.
    # catches: equating every cross-file reference with a cross-module reference.
    def test_parts_preserve_library_reach_with_cross_module_control(self):
        from naming_check.cli import measure
        row = dict(path='lib/a.dart', module='lib/a.dart', scope='', class_scope='', block=0,
                   qualified='_counter', references=[dict(path='lib/part.dart', module='lib/a.dart',
                   scope='readCount', class_scope='', block=0, line=5)])
        self.assertEqual(measure(row), (2, 0))
        row['references'][0]['module'] = 'lib/consumer.dart'
        self.assertEqual(measure(row), (4, 0))

class BindingCoverageTests(unittest.TestCase):
    # why: unsupported binding ownership must fail rather than invent local exposure.
    # catches: silently treating global/nonlocal assignments as new local declarations.
    def test_unmodeled_bindings_refuse_with_ordinary_binding_control(self):
        from naming_check.adapters import python_declarations
        ordinary = python_declarations('def read(record):\n    return record\n', 'a.py')
        self.assertEqual([row['name'] for row in ordinary], ['read', 'record'])
        cases = ['def outer():\n    global target\n    def target():\n        return 1\n',
                 'def outer():\n    def target():\n        return 1\n    def inner():\n        nonlocal target\n        def target():\n            return 2\n',
                 "def read(record):\n    match record:\n        case {'sample': count}:\n            return count\n"]
        for source in cases:
            with self.subTest(source=source):
                with self.assertRaises(RuntimeError):
                    python_declarations(source, 'a.py')
