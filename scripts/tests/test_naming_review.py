"""Regression witnesses from the install-readiness review."""
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from naming_check.lexicon import Lexicon
from naming_check.state import Settings

class ReviewTests(unittest.TestCase):
    # why: repository policy is untrusted input, never executable selection.
    # catches: launching residual.command from tracked or working-tree configuration.
    def test_project_cannot_select_residual_command(self):
        with tempfile.TemporaryDirectory() as directory:
            settings=Settings({'version':1,'residual':{'command':['sh','-c','touch marker']}})
            with patch('naming_check.lexicon.subprocess.run') as run:
                with self.assertRaisesRegex(ValueError,'residual.command'):
                    Lexicon.load(Path(directory),settings)
                run.assert_not_called()

    # why: indistinguishable locals are reviewable without authorizing a gate.
    # catches: aborting all diagnostics or blocking an uncertain admission.
    def test_ambiguous_admission_is_advisory(self):
        from naming_check.cli import admitted_declarations
        from naming_check.state import apply_policy
        old = dict(path='a.py', qualified='f.<ListComp@2:0>.data', line=2)
        rows = [dict(old, qualified='f.<ListComp@3:0>.data', line=3),
                dict(old, qualified='f.<ListComp@4:0>.data', line=4)]
        with patch('naming_check.cli.git', return_value=b'@@ -2 +3,2 @@\n'):
            admitted = admitted_declarations(Path('.'),'base','head',rows,[old],False)
        self.assertEqual(len(admitted),2)
        self.assertEqual({r.get('admission') for r in rows},{'ambiguous'})
        config={'version':1,'project':'fixture','stages':{'R5':'block'},'approvals':[
            dict(rule='R5',project='fixture',language='python',approved_by='owner',date='2026-12-17',evidence=['fixture'])]}
        findings=[dict(r,name='data',kind='local',rule='R5',deterministic=True) for r in rows]
        self.assertEqual({r['severity'] for r in apply_policy(findings,Settings(config),admitted,'2026-12-17')},{'suggest'})

    # why: staged and untracked moves cannot turn legacy aliases into new blockers.
    # catches: comparing HEAD instead of the working tree and ignoring weak Git renames.
    def test_working_tree_moves_retain_legacy(self):
        from naming_check.cli import rename_comparison, admitted_declarations
        prior=[dict(path='old.py',qualified='old_packet',line=1)]
        for status in (b'R100\0old.py\0new.py\0', b'D\0old.py\0'):
            rows=[dict(prior[0],path='new.py')]
            with patch('naming_check.cli.git',return_value=status) as git:
                comparison=rename_comparison(Path('.'),'base','head',rows,prior,True)
            self.assertNotIn('head',git.call_args.args[1:])
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                import subprocess
                subprocess.run(['git', 'init', '-q', directory], check=True)
                self.assertEqual(admitted_declarations(root,'base','head',rows,comparison,True),set())
            rows.append(dict(path='new.py',qualified='send_packet',line=2))
            with patch('naming_check.cli.git',return_value=b'@@ -1 +1,2 @@\n'):
                self.assertEqual(admitted_declarations(Path('.'),'base','head',rows,comparison,False),{'new.py::send_packet'})

    # why: comment shifts preserve policy scope while extra duplicates exceed its allowance.
    # catches: positional/ordinal fingerprints, exact-offset exceptions and set baselines.
    def test_stable_context_and_counted_baseline(self):
        from naming_check.state import fingerprint, apply_policy, baseline_proposal
        first=dict(path='a.py',qualified='f.<Lambda@2:5>.data',name='data',kind='parameter',line=2,rule='R5',deterministic=True)
        moved=dict(first,qualified='f.<Lambda@90:5>.data#2',line=90)
        self.assertEqual(fingerprint(first),fingerprint(moved))
        proposal=baseline_proposal([first,moved],Settings(),{}, {})
        self.assertEqual(len(proposal['findings']),1)
        self.assertEqual(proposal['findings'][0]['count'],2)
        proposal['findings'][0]['reason']='Compatibility names in callbacks'
        settings=Settings(baseline=proposal,exceptions=[dict(scope='a.py::f.<Lambda>.data#R5',reason='Compatibility',approved_by='owner',date='2026-12-01',expires='2026-12-30')])
        third=dict(first,qualified='f.<Lambda@100:5>.data#3',line=100)
        found=apply_policy([first,moved,third],settings,set(),'2026-12-17')
        self.assertEqual([r['baseline_status'] for r in found],['existing','existing','new'])
        self.assertTrue(all(r['exception'] for r in found))

    # why: a successful check must cover actual supported source, not an empty selection.
    # catches: unsupported-only includes and absent configured languages reported clean.
    def test_empty_and_unsupported_coverage_is_explicit(self):
        import contextlib, io, json, subprocess
        from naming_check.cli import inventory, main
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            subprocess.run(['git','init','-qb','main',directory],check=True,capture_output=True)
            (root/'only.js').write_text('const data = 1;')
            subprocess.run(['git','-C',directory,'add','.'],check=True)
            subprocess.run(['git','-C',directory,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture'],check=True)
            rows,coverage,_=inventory(root,'HEAD',['*.js'],[])
            self.assertEqual(coverage['unsupported'],1)
            self.assertEqual(rows,[])
            for config, selection, message in [({},'*.js','no supported'),({'languages':['dart']},'*.py','dart')]:
                (root/'naming-check.json').write_text(json.dumps(dict(version=1,**config)))
                output=io.StringIO()
                with contextlib.redirect_stdout(output),contextlib.redirect_stderr(io.StringIO()):
                    code=main(['--repo',directory,'--base','HEAD','--include',selection,'--json'])
                self.assertEqual(code,2)
                self.assertIn(message,json.loads(output.getvalue())['error'])
            (root/'naming-check.json').write_text('{"version":1}')
            errors=io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(errors):
                code=main(['--repo',directory,'--base','HEAD','--include','*.js'])
            self.assertEqual(code,2)
            self.assertIn('unsupported files: 1',errors.getvalue())

    # why: one unsupported binding must not discard diagnostics from covered files.
    # catches: all-or-nothing Python parsing and success exits after partial coverage.
    def test_unmodelled_binding_preserves_other_findings(self):
        import contextlib, io, json, subprocess
        from naming_check.cli import main
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            subprocess.run(['git','init','-qb','main',directory],check=True,capture_output=True)
            (root/'good.py').write_text('data = 1\n')
            (root/'bad.py').write_text('values = [saved := item for item in range(2)]\n')
            subprocess.run(['git','-C',directory,'add','.'],check=True)
            subprocess.run(['git','-C',directory,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture'],check=True)
            output=io.StringIO()
            with patch('naming_check.adapters.Client') as client,contextlib.redirect_stdout(output),contextlib.redirect_stderr(io.StringIO()):
                client.return_value.request.side_effect=lambda method,params: {'capabilities':{'referencesProvider':True}} if method=='initialize' else []
                code=main(['--repo',directory,'--base','HEAD','--inventory','--json','--cache-dir',directory+'/cache'])
            report=json.loads(output.getvalue())
            self.assertEqual(code,2)
            self.assertTrue(any(r['name']=='data' for r in report['findings']))
            self.assertEqual([entry['path'] for entry in report['coverage']['incomplete']],['bad.py'])

    # why: proposals are unapproved evidence and exceptions need bounded visible lifetimes.
    # catches: accepted sentinel justifications, unbounded waivers and silent stale entries.
    def test_proposal_and_exception_lifecycle(self):
        import datetime as dt, json
        from naming_check.state import baseline_proposal, read_exceptions, exception_report
        row=dict(path='a.py',qualified='data',kind='field',name='data',rule='R5')
        proposal=baseline_proposal([row],Settings(),{}, {})
        self.assertEqual(proposal['findings'][0]['reason'],'')
        for reason in ('', 'Inventory proposal; owner review required'):
            proposal['findings'][0]['reason']=reason
            with self.assertRaisesRegex(ValueError,'justification'):
                Settings(baseline=proposal)
        start=dt.date(2026,1,1)
        entry=dict(scope='a.py::data#R5',reason='Protocol spelling',approved_by='owner',date=str(start),expires=str(start+dt.timedelta(days=181)))
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'exceptions.json'
            path.write_text(json.dumps(dict(version=1,exceptions=[entry])))
            with self.assertRaisesRegex(ValueError,'180'):
                read_exceptions(path)
            entry['expires']=str(start+dt.timedelta(days=180))
            path.write_text(json.dumps(dict(version=1,exceptions=[entry])))
            self.assertEqual(len(read_exceptions(path)),1)
        settings=Settings(exceptions=[entry,dict(entry,scope='a.py::missing#R5')])
        report=exception_report([row],settings,'2026-12-17')
        self.assertTrue(all(r['expired'] for r in report))
        self.assertEqual([r['matched'] for r in report],[True,False])

    # why: an approved stage cannot imply coverage for a rule that has no implementation.
    # catches: silently accepting warn/block on test-label families.
    def test_unimplemented_rule_cannot_advance(self):
        for rule in ('R12','R13','R14'):
            Settings({'version':1,'stages':{rule:'suggest'}})
            config={'version':1,'project':'fixture','stages':{rule:'warn'},'approvals':[
                dict(rule=rule,project='fixture',language='python',approved_by='owner',date='2026-12-17',evidence=['fixture'])]}
            with self.assertRaisesRegex(ValueError,'unimplemented'):
                Settings(config)

    # why: terminal consumers need the same severity that controls the optional gate.
    # catches: text output hiding warn/block and undocumented adoption-contract changes.
    def test_text_severity_and_gate_contract(self):
        from naming_check.cli import finding_text
        for severity in ('suggest','warn','block'):
            output=finding_text(dict(path='a.py',line=7,rule='R5',name='packet',message='alias',action='use frame',severity=severity))
            self.assertIn('readability: '+severity+' R5',output)

    # why: adapter setup instructions must describe the shipping policy and coverage contract.
    # catches: stale chunk-two guidance claiming history, exceptions and gating do not exist.
    def test_adapter_documentation_tracks_shipping_contract(self):
        text=(Path(__file__).resolve().parents[1]/'naming_check/ADAPTERS.md').read_text()
        self.assertIn('NAMING_REQUIRE_LIVE',text)
        self.assertIn('counted baseline',text)
        self.assertNotIn('no rule can activate it in this chunk',text)

    # why: missing resolver configuration must not hide a residual project's vocabulary.
    # catches: silent empty lexicon fallback without setup guidance.
    def test_empty_residual_lexicon_warns_once(self):
        import contextlib,io,os
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'residual').mkdir()
            errors=io.StringIO()
            with patch.dict(os.environ,{'NAMING_RESIDUAL':''}),contextlib.redirect_stderr(errors):
                self.assertEqual(Lexicon.load(root,Settings()).entries,[])
            self.assertEqual(errors.getvalue().count('NAMING_RESIDUAL'),1)
            import subprocess
            (root/'residual/lexicon.csv').write_text('term,definition,domain,aliases\nframe,A message,global,\n')
            response=subprocess.CompletedProcess([],0,'metadata_dir = residual\n','')
            with patch('naming_check.lexicon.subprocess.run',return_value=response):
                self.assertEqual(len(Lexicon.load(root,Settings(),'/trusted/residual').entries),1)


sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_naming_state import RepositoryFixture

class ReviewHistoryTests(RepositoryFixture):
    # why: slow history parsing requests an override instead of crashing a resolved check.
    # catches: subprocess timeout escaping the unknown-history boundary.
    def test_history_timeout_requests_override(self):
        import subprocess
        from naming_check.history import HistoryIndex
        from naming_check.adapters import python_declarations
        source='def read_frame():\n    return 1\n'
        self.commit(source,'2026-12-01T00:00:00Z')
        with patch('naming_check.history.parse_historical',side_effect=subprocess.TimeoutExpired('dart',600)) as parser:
            rows=HistoryIndex(self.root,'main','2026-12-17T00:00:00Z',self.cache).attach(python_declarations(source,'a.py'),parser)
        self.assertTrue(rows[0]['history']['override_request'])
        self.assertIn('timed out',rows[0]['history']['reason'])

    # why: normalized age proof survives comments but cannot multiply across anonymous siblings.
    # catches: offset-dependent history and sharing one old callback vote across duplicates.
    def test_anonymous_history_is_stable_and_conservative(self):
        from naming_check.history import HistoryIndex
        from naming_check.adapters import python_declarations
        source='def collect():\n    return lambda data: data\n'
        self.commit(source,'2026-12-01T00:00:00Z')
        index=HistoryIndex(self.root,'main','2026-12-17T00:00:00Z',self.cache)
        shifted=python_declarations('# comment\n'+source,'a.py')
        result=index.attach(shifted,self.parse)
        self.assertTrue(next(r for r in result if r['name']=='data')['history']['eligible'])
        duplicated=python_declarations('def collect():\n    first = lambda data: data\n    return lambda data: data\n','a.py')
        result=index.attach(duplicated,self.parse)
        self.assertTrue(all(not r['history']['eligible'] for r in result if r['name']=='data'))

    # why: historic Dart records inherit their path from the blob being indexed.
    # catches: requiring resolved-row path fields from the syntax-only history adapter.
    def test_historical_record_uses_indexed_path(self):
        from naming_check.history import HistoryIndex
        from naming_check.adapters import python_declarations
        source='def read_frame():\n    return 1\n'
        self.commit(source,'2026-12-01T00:00:00Z')
        def parse(blobs):
            return {key:[dict(qualified='read_frame',kind='function')] for key in blobs}
        rows=HistoryIndex(self.root,'main','2026-12-17T00:00:00Z',self.cache).attach(python_declarations(source,'a.py'),parse)
        self.assertTrue(rows[0]['history']['eligible'])

    # why: an untracked move must retain legacy names and admit its appended declaration.
    # catches: asking git for an empty diff of an untracked destination.
    def test_untracked_move_admits_new_alias(self):
        import contextlib, io, json
        from naming_check.adapters import python_declarations
        from naming_check.cli import main
        source='def old_packet():\n    pass\n'
        self.commit(source,'2026-12-01T00:00:00Z')
        (self.root/'a.py').rename(self.root/'new.py')
        (self.root/'new.py').write_text(source+'def send_packet():\n    pass\n')
        (self.root/'docs').mkdir()
        (self.root/'docs/lexicon.md').write_text('| Term | Definition | Banned synonyms |\n|---|---|---|\n| frame | Message | packet |\n')
        (self.root/'naming-check.json').write_text(json.dumps(dict(version=1,project='fixture',stages={'R5':'block'},approvals=[dict(rule='R5',project='fixture',language='python',approved_by='owner',date='2026-12-01',evidence=['fixture'])])))
        def resolve(root,revision,*args):
            path='new.py' if revision is None else 'a.py'
            text=(self.root/path).read_text() if revision is None else source
            return python_declarations(text,path),{'python':1},[]
        output=io.StringIO()
        with patch('naming_check.cli.inventory',side_effect=resolve),contextlib.redirect_stdout(output):
            code=main(['--repo',str(self.root),'--base','HEAD','--working-tree','--gate','--json','--cache-dir',str(self.cache)])
        self.assertEqual(code,1)
        report=json.loads(output.getvalue())
        self.assertEqual(report['admitted'],1)
        self.assertEqual([r['name'] for r in report['findings'] if r['severity']=='block'],['send_packet'])
        self.assertFalse(next(r for r in report['findings'] if r['name']=='old_packet')['admitted'])

    # why: unrelated deletion is no evidence that a new file is a move.
    # catches: downgrading a zero-overlap new declaration to ambiguous.
    def test_unrelated_deletion_keeps_new_admission(self):
        from naming_check.cli import rename_comparison, admitted_declarations
        prior=[dict(path='old.py',qualified='read_frame',kind='function',line=1)]
        rows=[dict(path='new.py',qualified='send_packet',kind='function',line=1)]
        with patch('naming_check.cli.git',return_value=b'D\0old.py\0'):
            comparison=rename_comparison(self.root,'base','head',rows,prior,True)
            admitted=admitted_declarations(self.root,'base','head',rows,comparison,True)
        self.assertEqual(admitted,{'new.py::send_packet'})
        self.assertNotEqual(rows[0].get('admission'),'ambiguous')

    # why: duplicate lexical names in a new file have no legacy occurrence to preserve.
    # catches: using normalized-key repetition alone to suppress deterministic gates.
    def test_repeated_new_file_bindings_are_new(self):
        from naming_check.cli import admitted_declarations
        rows=[dict(path='new.py',qualified='f.<Lambda@2:0>.data',line=2),dict(path='new.py',qualified='f.<Lambda@3:0>.data',line=3)]
        admitted=admitted_declarations(self.root,'base','head',rows,[],False)
        self.assertEqual(len(admitted),2)
        self.assertTrue(all(r.get('admission')!='ambiguous' for r in rows))

    # why: inventory mode cannot change the baseline classification of a diff finding.
    # catches: consuming counted allowances only from the filtered diff diagnostics.
    def test_baseline_counts_match_inventory_and_diff(self):
        import contextlib,io,json,copy
        from naming_check.cli import main
        from naming_check.adapters import python_declarations
        from naming_check.state import fingerprint
        before='def read_frame():\n    first = lambda data: data\n    return first\n'
        self.commit(before,'2026-12-01T00:00:00Z');self.git('tag','base')
        after=before.replace('    return first','    second = lambda data: data\n    return first, second')
        self.commit(after,'2026-12-17T00:00:00Z')
        old=python_declarations(before,'a.py');current=python_declarations(after,'a.py')
        finding=dict(next(r for r in old if r['name']=='data'),rule='R9')
        (self.root/'naming-baseline.json').write_text(json.dumps(dict(version=1,rule_version='4',findings=[dict(fingerprint=fingerprint(finding),count=1,reason='Reviewed legacy callback')],order={})))
        results=[]
        for mode in ([],['--inventory']):
            output=io.StringIO()
            with patch('naming_check.cli.inventory',side_effect=lambda root,revision,*args:(copy.deepcopy(current if revision==self.git('rev-parse','HEAD') else old),{'python':1},[])),contextlib.redirect_stdout(output):
                self.assertEqual(main(['--repo',str(self.root),'--base','base','--json','--cache-dir',str(self.cache),*mode]),0)
            results.append([(r['line'],r['baseline_status']) for r in json.loads(output.getvalue())['findings'] if r['rule']=='R9' and r['admitted']])
        self.assertEqual(results[0],results[1])
        self.assertEqual(results[0],[(3,'new')])

    # why: an incompatible baseline needs a safe proposal path before it can be migrated.
    # catches: rejecting old state before inventory can generate replacement fingerprints.
    def test_old_baseline_can_generate_migration_proposal(self):
        import contextlib,io,json
        from naming_check.cli import main
        from naming_check.adapters import python_declarations
        source='data = 1\n';self.commit(source,'2026-12-01T00:00:00Z')
        old=dict(version=1,rule_version='3',findings=[dict(fingerprint='a'*64,reason='Legacy')],order={})
        target=self.root/'naming-baseline.json';target.write_text(json.dumps(old));original=target.read_bytes()
        proposal=Path(self.temporary.name)/'migration.json'
        for options,expected in [([],2),(['--inventory','--baseline-out',str(proposal)],0)]:
            with patch('naming_check.cli.inventory',return_value=(python_declarations(source,'a.py'),{'python':1},[])),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(['--repo',str(self.root),'--base','HEAD','--json','--cache-dir',str(self.cache),*options]),expected)
        self.assertEqual(target.read_bytes(),original)
        self.assertEqual(json.loads(proposal.read_text())['rule_version'],'4')
        self.assertTrue(json.loads(proposal.read_text())['findings'])

    # why: policy and documentation files are not unsupported programming languages.
    # catches: reporting ordinary project metadata as missing adapter coverage.
    def test_noncode_files_do_not_inflate_unsupported_count(self):
        from naming_check.cli import inventory
        self.commit('frame = 1\n','2026-12-01T00:00:00Z')
        for name in ('notes.md','config.yml','state.json','pubspec.lock'):
            (self.root/name).write_text('{}\n')
        self.git('add','.');self.git('commit','-m','metadata',date='2026-12-02T00:00:00Z')
        with patch('naming_check.cli.analyze',return_value=[]):
            _,coverage,_=inventory(self.root,'HEAD',['*'],[])
        self.assertEqual(coverage['unsupported'],0)
