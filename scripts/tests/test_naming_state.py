"""Policy and integration contracts for the naming rollout and aged vocabulary."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from naming_check.state import Settings, fingerprint, apply_policy
from naming_check.history import HistoryIndex
from naming_check.lexicon import Lexicon
from naming_check.policy import evaluate, order_profiles
from naming_check.adapters import python_declarations


def row(name, kind='function', path='src/a.py', line=1):
    return dict(name=name, qualified=name, scope='', kind=kind, path=path, line=line,
                column=0, end_line=line, end_column=len(name), visibility='public',
                complexity=1, enclosing_complexity=0, references=[], overridable=False)


class StateTests(unittest.TestCase):
    # why: baseline identity survives whitespace but cannot suppress a different symbol.
    # catches: fingerprints using source line numbers or ignoring lexical context.
    def test_baseline_context_and_schema(self):
        a = dict(row('readFrame'), rule='R9', message='vague')
        b = dict(a, line=900, path='src/./a.py')
        self.assertEqual(fingerprint(a), fingerprint(b))
        self.assertNotEqual(fingerprint(a), fingerprint(dict(a, qualified='Other.readFrame')))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'naming-baseline.json').write_text('{"version":999}')
            with self.assertRaisesRegex(ValueError, 'migrat'):
                Settings.load(root)

    # why: approved blocking cannot turn legacy inventory or inferred rules into failures.
    # catches: treating --inventory as admission or letting R11 block.
    def test_rollout_and_exact_expiring_exception(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            config={'version':1,'stages':{'R5':'block'},'approvals':[{'rule':'R5','project':'fixture', 'language':'python','approved_by':'owner','date':'2026-12-17','evidence':['fixture:a'] }], 'project':'fixture'}
            (root/'naming-check.json').write_text(json.dumps(config))
            settings=Settings.load(root)
            finding=dict(row('oldWord'), rule='R5', deterministic=True, severity='suggest')
            found=apply_policy([finding], settings, set(), '2026-12-17')
            self.assertEqual(found[0]['severity'], 'suggest')
            self.assertEqual(apply_policy([finding],settings,{'src/a.py::oldWord'},'2026-12-17')[0]['severity'],'block')
            (root/'naming-exceptions.yaml').write_text('version: 1\nexceptions:\n  - scope: "src/a.py::oldWord#R5"\n    reason: "Protocol requires this spelling"\n    approved_by: "owner"\n    date: "2026-12-16"\n    expires: "2026-12-18"\n')
            settings=Settings.load(root)
            self.assertEqual(apply_policy([finding],settings,{'src/a.py::oldWord'},'2026-12-17')[0]['severity'],'suggest')
            self.assertEqual(apply_policy([finding],settings,{'src/a.py::oldWord'},'2026-12-18')[0]['severity'],'block')
            config['stages']={'R11':'block'}
            (root/'naming-check.json').write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError,'R11'):
                Settings.load(root)

    # why: reviewed aliases preserve semantic domain; unreviewed residual aliases stay raw.
    # catches: global alias matching and splitting residual alias strings on commas.
    def test_docs_and_residual_lexicon_domains(self):
        text='| Term | Definition | Domain | Banned synonyms |\n|---|---|---|---|\n| frame | One band message | ble | packet |\n'
        lex=Lexicon.from_markdown(text)
        self.assertEqual(lex.banned('packetCount','ble'), ['packet'])
        self.assertEqual(lex.banned('packetCount','network'), [])
        residual=Lexicon.from_residual([{'term':'frame','definition':'One message','domain':'ble','aliases':'packet, telegram'}])
        self.assertEqual(residual.banned('packetCount','ble'), [])
        self.assertEqual(residual.entries[0]['aliases_raw'],'packet, telegram')
        self.assertNotEqual(lex.entries[0]['id'],Lexicon.from_markdown(text.replace('ble','network')).entries[0]['id'])

    # why: exact fractions retain the 100% bar; nineteen aged names never decide order.
    # catches: lowering a bar or counting young names toward the twenty-name floor.
    def test_order_bar_and_sample_size(self):
        eligible=[dict(row('readFrame'+str(i)), history={'eligible':True}) for i in range(20)]
        old={'function':{'direction':'first','high_water':[1,1]}}
        settings=Settings()
        profiles=order_profiles(eligible+[dict(row('frameRead'),history={'eligible':True})],settings,old)
        self.assertEqual(profiles['function']['counts'], {'first':20,'last':1})
        self.assertEqual(profiles['function']['bar'], [1,1])
        self.assertEqual(profiles['function']['status'], 'below-bar')
        self.assertEqual(order_profiles(eligible[:19],settings,{})['function']['status'],'insufficient')
        self.assertEqual(order_profiles(eligible,settings,{})['function']['proposed_high_water'],[1,1])

    # why: same-diff copies cannot manufacture verb familiarity, while aged votes can.
    # catches: using the head index instead of the base vocabulary.
    def test_presence_votes_and_public_definitions(self):
        settings=Settings()
        new=[row('florpFrame'+str(i)) for i in range(3)]
        for item in new:item['history']={'eligible':True}
        findings,measurements=evaluate(new, [], settings, Lexicon([]))
        self.assertTrue(any(f['rule']=='R6' for f in findings))
        findings,_=evaluate([row('florpOther')],new,settings,Lexicon([]))
        self.assertFalse(any(f['rule']=='R6' for f in findings))
        self.assertTrue(any(f['rule']=='R4' for f in findings))
        defined=Lexicon.from_markdown('| Term | Definition | Domain |\n|---|---|---|\n| florp | A fixture noun | global |\n| other | Another fixture noun | global |\n')
        findings,_=evaluate([row('florpOther')],new,settings,defined)
        self.assertFalse(any(f['rule']=='R4' for f in findings))


    # why: an approval with no project scope must not authorize a portable gate.
    # catches: comparing two missing project keys as if they were an exact scope.
    def test_unscoped_approval_is_rejected(self):
        config={'version':1,'stages':{'R5':'block'},'approvals':[{'rule':'R5','language':'python','approved_by':'owner','date':'2026-12-17','evidence':['fixture:a']}]}
        with self.assertRaisesRegex(ValueError,'approval'):
            Settings(config)

    # why: configured vocabulary and aged presence must reach the actual role/order caller.
    # catches: recognizing configured verbs only in the order helper, not role admission.
    def test_configured_verb_and_real_name_order(self):
        from naming_check.policy import orientation
        settings=Settings({'version':1,'common_verbs':['florp']})
        findings,_=evaluate([row('florpFrame')],[],settings,Lexicon([]))
        self.assertFalse(any(f['rule']=='R6' for f in findings))
        self.assertEqual(orientation(row('ecgStart'),settings),('function','last'))
        self.assertEqual(orientation(row('discoverAndValidate'),settings),('function','first'))
        self.assertEqual(orientation(row('waitForOsAutoConnect'),settings),('function','first'))
        self.assertIsNone(orientation(row('SampleBatch','type'),settings))


    # why: a justified canonical vague word exempts its scoped constituent use only.
    # catches: exempting all domains or requiring the full identifier to equal the term.
    def test_vague_constituent_escape_keeps_domain_control(self):
        from naming_check.cli import diagnostics
        lex=Lexicon.from_markdown('| Term | Definition | Domain |\n|---|---|---|\n| data | Device payload bytes | ble |\n')
        term=lex.entries[0]['id']
        settings=Settings({'version':1,'domains':{'ble/*':'ble','network/*':'network'},'annotations':{term:{'vague_rationale':'Protocol vocabulary names the received payload'}}})
        rows=[row('TodayData','type','ble/a.py'),row('CoachData','type','network/a.py')]
        found=diagnostics(rows,{'ble/a.py::TodayData','network/a.py::CoachData'},settings,lex)
        self.assertEqual([f['name'] for f in found if f['rule']=='R9'],['CoachData'])


class RepositoryFixture(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory(); self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)/'repo';self.root.mkdir()
        self.cache=Path(self.temporary.name)/'cache'
        self.git('init','-b','main');self.git('config','user.name','Fixture');self.git('config','user.email','fixture@example.invalid')

    def git(self,*args, date=None):
        env=dict(os.environ)
        if date:env.update(GIT_AUTHOR_DATE=date,GIT_COMMITTER_DATE=date)
        return subprocess.check_output(['git','-C',str(self.root),*args],env=env,stderr=subprocess.DEVNULL).decode().strip()

    def commit(self,source,date):
        (self.root/'a.py').write_text(source);self.git('add','a.py');self.git('commit','-m','fixture',date=date)
        return self.git('rev-parse','HEAD')

    def parse(self, blobs):
        return {blob:python_declarations(source,'a.py') for blob,source in blobs.items()}


class HistoryTests(RepositoryFixture):
    # why: integration time, not author age, supplies the exact seven-day boundary.
    # catches: author dates, feature dates and inclusive six-day thresholds.
    def test_integration_age_squash_and_cache(self):
        old=self.commit('def read_frame():\n    return 1\n','2026-12-01T00:00:00Z')
        self.git('checkout','-b','feature')
        self.commit('def read_frame():\n    return 1\ndef florp_frame():\n    return 2\n','2026-12-02T00:00:00Z')
        self.git('checkout','main');self.git('merge','--squash','feature')
        self.git('commit','-m','squashed',date='2026-12-10T00:00:00Z')
        tip=self.git('rev-parse','HEAD')
        rows=python_declarations((self.root/'a.py').read_text(),'a.py')
        six=HistoryIndex(self.root,'main','2026-12-16T00:00:00Z',self.cache,'v1').attach(rows,self.parse)
        self.assertEqual([r['name'] for r in six if r['history']['eligible']],['read_frame'])
        seven=HistoryIndex(self.root,'main','2026-12-17T00:00:00Z',self.cache,'v1').attach(rows,self.parse)
        florp=next(r for r in seven if r['name']=='florp_frame')
        self.assertTrue(florp['history']['eligible'])
        self.assertEqual(florp['history']['integration_commit'],tip)
        self.assertEqual(seven[0]['history']['integration_commit'],old)
        self.assertGreater(len(list(self.cache.rglob('*.json'))),0)

    # why: cached proof is reusable in shallow clones only for the same repo/tip/version.
    # catches: stale cache acceptance after rules change and silent shallow-history votes.
    def test_shallow_provenance_and_rule_invalidation(self):
        self.commit('def read_frame():\n    return 1\n','2026-12-01T00:00:00Z')
        rows=python_declarations((self.root/'a.py').read_text(),'a.py')
        index=HistoryIndex(self.root,'main','2026-12-17T00:00:00Z',self.cache,'v1')
        self.assertTrue(index.attach(rows,self.parse)[0]['history']['eligible'])
        (self.root/'.git/shallow').write_text(self.git('rev-parse','HEAD')+'\n')
        cached=HistoryIndex(self.root,'main','2026-12-17T00:00:00Z',self.cache,'v1').attach(rows,self.parse)
        self.assertTrue(cached[0]['history']['eligible'])
        invalid=HistoryIndex(self.root,'main','2026-12-17T00:00:00Z',self.cache,'v2').attach(rows,self.parse)
        self.assertFalse(invalid[0]['history']['eligible'])
        self.assertIn('shallow',invalid[0]['history']['reason'])

    # why: nonmonotonic integration clocks cannot establish presence age.
    # catches: accepting rewritten or future-dated first-parent chronology.
    def test_clock_inconsistency_requests_override(self):
        self.commit('def read_frame():\n    return 1\n','2026-12-11T00:00:00Z')
        self.commit('def read_frame():\n    return 2\n','2026-12-10T00:00:00Z')
        rows=python_declarations((self.root/'a.py').read_text(),'a.py')
        result=HistoryIndex(self.root,'main','2026-12-17T00:00:00Z',self.cache,'v1').attach(rows,self.parse)
        self.assertFalse(result[0]['history']['eligible'])
        self.assertIn('clock', result[0]['history']['reason'])


    # why: a merge-base on a second-parent branch is not a default-branch integration.
    # Launch-budget exception: this thirteenth contract covers a distinct provenance boundary found in the real inventory.
    # catches: using merge-base(default, base) as the aged default-branch tip.
    def test_default_tip_uses_first_parent_ancestry_and_cutoff(self):
        from naming_check.history import select_tip
        root=self.commit('def read_frame():\n    return 1\n','2026-12-01T00:00:00Z')
        self.git('checkout','-b','feature')
        feature=self.commit('def read_frame():\n    return 1\ndef florp_frame():\n    return 2\n','2026-12-02T00:00:00Z')
        self.git('checkout','main')
        (self.root/'other.txt').write_text('unrelated')
        self.git('add','other.txt');self.git('commit','-m','default advances',date='2026-12-08T00:00:00Z')
        prior=self.git('rev-parse','HEAD')
        self.git('merge','--no-ff','feature','-m','integrate',date='2026-12-10T00:00:00Z')
        merged=self.git('rev-parse','HEAD')
        self.assertEqual(select_tip(self.root,'main',feature,'2026-12-17T00:00:00Z'),root)
        self.assertEqual(select_tip(self.root,'main',merged,'2026-12-09T00:00:00Z'),prior)
        self.assertEqual(select_tip(self.root,'main',merged,'2026-12-17T00:00:00Z'),merged)
        import contextlib
        import copy
        import io
        from unittest.mock import patch
        from naming_check.cli import main
        self.git('checkout','feature')
        declarations=python_declarations((self.root/'a.py').read_text(),'a.py')
        output=io.StringIO()
        with patch('naming_check.cli.inventory',return_value=(copy.deepcopy(declarations),{'python':1},[])), contextlib.redirect_stdout(output):
            code=main(['--repo',str(self.root),'--base','HEAD','--inventory','--json','--cutoff','2026-12-17T00:00:00Z','--cache-dir',str(self.cache)])
        self.assertEqual(code,0)
        self.assertEqual(json.loads(output.getvalue())['measurements']['history'],{'eligible':1,'unknown':1})

class CliPolicyTests(RepositoryFixture):
    # why: the shipping entrypoint reports all aliases but gates only actual new identities.
    # catches: --inventory converting old aliases into new errors and bypassed config validation.
    def test_cli_inventory_and_baseline_proposal_do_not_gate_legacy(self):
        import contextlib
        import copy
        import io
        from unittest.mock import patch
        from naming_check.cli import main
        source='def old_packet():\n    return 1\n'
        self.commit(source,'2026-12-01T00:00:00Z')
        (self.root/'docs').mkdir()
        (self.root/'docs/lexicon.md').write_text('| Term | Definition | Domain | Banned synonyms |\n|---|---|---|---|\n| frame | A message | global | packet |\n')
        config={'version':1,'project':'fixture','default_branch':'main','stages':{'R5':'block'},'approvals':[{'rule':'R5','project':'fixture','language':'python','approved_by':'owner','date':'2026-12-01','evidence':['fixture:a']} ]}
        (self.root/'naming-check.json').write_text(json.dumps(config))
        self.git('add','docs/lexicon.md','naming-check.json');self.git('commit','-m','policy',date='2026-12-02T00:00:00Z')
        rows=python_declarations(source,'a.py')
        proposal=Path(self.temporary.name)/'proposal.json'
        stream=io.StringIO()
        # Assumption: adapter contract already proves these resolved fixture declarations.
        with patch('naming_check.cli.inventory',return_value=(copy.deepcopy(rows),{'python':1},[])), contextlib.redirect_stdout(stream):
            code=main(['--repo',str(self.root),'--base','HEAD','--inventory','--json','--cache-dir',str(self.cache),'--baseline-out',str(proposal)])
        self.assertEqual(code,0)
        report=json.loads(stream.getvalue())
        aliases=[finding for finding in report['findings'] if finding['rule']=='R5']
        self.assertEqual(len(aliases),1)
        self.assertFalse(aliases[0]['admitted'])
        self.assertEqual(aliases[0]['severity'],'suggest')
        self.assertEqual(json.loads(proposal.read_text())['version'],1)
        self.assertFalse((self.root/'naming-baseline.json').exists())
        # why: a proposal destination cannot overwrite any tracked source, not only naming state.
        # catches: protecting four state basenames while allowing --baseline-out a.py.
        original=(self.root/'a.py').read_bytes()
        output=io.StringIO()
        with patch('naming_check.cli.inventory',return_value=(copy.deepcopy(rows),{'python':1},[])), contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code=main(['--repo',str(self.root),'--base','HEAD','--inventory','--json','--cache-dir',str(self.cache),'--baseline-out',str(self.root/'a.py')])
        self.assertEqual(code,2)
        self.assertEqual((self.root/'a.py').read_bytes(),original)
        self.git('checkout','-b','feature')
        self.commit(source+'def new_packet():\n    return 2\n','2026-12-17T00:00:00Z')
        current=python_declarations((self.root/'a.py').read_text(),'a.py')
        def resolver(root, revision, *unused):
            return copy.deepcopy(current if revision==self.git('rev-parse','HEAD') else rows),{'python':1},[]
        stream=io.StringIO()
        with patch('naming_check.cli.inventory',side_effect=resolver), contextlib.redirect_stdout(stream):
            code=main(['--repo',str(self.root),'--base','main','--gate','--json','--cache-dir',str(self.cache)])
        self.assertEqual(code,1)
        report=json.loads(stream.getvalue())
        blocking=[finding['name'] for finding in report['findings'] if finding['severity']=='block']
        self.assertEqual(blocking,['new_packet'])
        (self.root/'naming-exceptions.yaml').write_text('version: 1\nexceptions:\n  - scope: "a.py::new_packet#R5"\n    reason: "Protocol compatibility"\n    approved_by: "owner"\n    date: "2026-12-16"\n    expires: "2026-12-18"\n')
        class Clock(dt.datetime):
            current_day=17
            @classmethod
            def now(cls,tz=None):return cls(2026,12,cls.current_day,tzinfo=dt.timezone.utc)
        # why: approval expiry uses current time, independently of history's cutoff.
        # catches: reviving an expired exception with an older commit/cutoff date.
        for day,cutoff,expected in [(17,'2026-12-01T00:00:00Z',0),(19,'2026-12-17T00:00:00Z',1)]:
            Clock.current_day=day
            output=io.StringIO()
            with patch('naming_check.cli.dt.datetime',Clock), patch('naming_check.cli.inventory',side_effect=resolver), contextlib.redirect_stdout(output):
                code=main(['--repo',str(self.root),'--base','main','--gate','--json','--cutoff',cutoff,'--cache-dir',str(self.cache)])
            self.assertEqual(code,expected)
        # why: cached history cannot hide a resolver outage on a repeated check.
        # catches: returning cached resolved rows before consulting the live adapter seam.
        output=io.StringIO()
        with patch('naming_check.cli.inventory',side_effect=RuntimeError('Python resolver missing')), contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code=main(['--repo',str(self.root),'--base','main','--json','--cache-dir',str(self.cache)])
        self.assertEqual(code,2)
        self.assertEqual(json.loads(output.getvalue()),{'version':1,'error':'Python resolver missing','coverage':'incomplete','findings':[]})
