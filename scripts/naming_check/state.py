"""Versioned policy inputs and reviewable baseline proposals; checks never expand state."""
import datetime as dt
import fnmatch
import hashlib
import json
import re
from collections import Counter
from pathlib import Path, PurePosixPath

RULE_VERSION = '4'
BLOCKABLE = {'R4', 'R5', 'R12'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def normalized_scope(qualified):
    qualified = re.sub(r'<(Lambda|ListComp|SetComp|DictComp|GeneratorExp)@\d+:\d+>', r'<\1>', qualified)
    qualified = re.sub(r'<callback@\d+>', '<callback>', qualified)
    return re.sub(r'#\d+$', '', qualified)


def declaration_key(row):
    """Shared admission, history and policy identity; locations remain resolver data."""
    path = str(PurePosixPath(row['path'].replace('\\', '/')))
    if path.startswith('/') or '..' in PurePosixPath(path).parts:
        raise ValueError('Finding paths must be repository relative')
    return path, normalized_scope(row['qualified']), row.get('kind', '')


def fingerprint(row):
    return digest([row['rule'], *declaration_key(row)])


def read_json(path, default):
    if not path.exists():
        return default
    value = json.loads(path.read_text())
    if not isinstance(value, dict) or value.get('version') != 1:
        raise ValueError(f'{path.name}: incompatible schema; migrate to version 1 in a reviewed change')
    return value


def read_exceptions(path):
    """Read the deliberately small YAML mapping/list schema without a YAML dependency."""
    if not path.exists():
        return []
    text = path.read_text()
    if text.lstrip().startswith('{'):
        data = json.loads(text)
    else:
        data, current = {}, None
        for original in text.splitlines():
            line = original.strip()
            if not line or line.startswith('#'):
                continue
            if line == 'exceptions:' or line == 'exceptions: []':
                data['exceptions'] = []; continue
            new = line.startswith('- ')
            if new:
                current = {}; data.setdefault('exceptions', []).append(current); line = line[2:]
            if ':' not in line:
                raise ValueError('naming-exceptions.yaml: use scalar key: value entries')
            key, value = (part.strip() for part in line.split(':', 1))
            if value.startswith('"'):
                value = json.loads(value)
            elif value.startswith("'") and value.endswith("'"):
                value = value[1:-1].replace("''", "'")
            elif value in ('|', '>') or any(c in value for c in '{}[]'):
                raise ValueError('naming-exceptions.yaml: multiline/collection values are unsupported; use quoted scalars')
            target = current if original.startswith(' ') and current is not None else data
            target[key] = int(value) if key == 'version' else value
    if data.get('version') != 1 or not isinstance(data.get('exceptions'), list):
        raise ValueError('naming-exceptions.yaml: migrate to version 1 with an exceptions list')
    for entry in data['exceptions']:
        if not isinstance(entry, dict) or any(not isinstance(entry.get(k), str) or not entry[k].strip()
                                             for k in ('scope', 'reason', 'approved_by', 'date', 'expires')):
            raise ValueError('Each exception needs exact scope, reason, approved_by, date and expires')
        if any(char in entry['scope'] for char in '*?[') or '::' not in entry['scope'] or '#R' not in entry['scope']:
            raise ValueError('Exception scope must be an exact path::symbol#rule')
        start, end = (dt.date.fromisoformat(entry[k]) for k in ('date', 'expires'))
        if not 0 < (end-start).days <= 180:
            raise ValueError('Exception expiry must be later than its approval date and at most 180 days after it')
    return data['exceptions']


class Settings:
    def __init__(self, config=None, baseline=None, exceptions=None, order=None):
        self.config = config or {'version': 1}
        self.baseline = baseline or {'version': 1, 'rule_version': RULE_VERSION, 'findings': [], 'order': {}, 'suffixes': {}}
        self.exceptions = exceptions or []
        self.order = order or {'version': 1, 'kinds': {}}
        self.signature = digest([RULE_VERSION, self.config, self.order])
        stages = self.config.get('stages', {})
        if not isinstance(stages, dict):
            raise ValueError('stages must map rule IDs to suggest, warn or block')
        for rule, stage in stages.items():
            if rule not in {'R'+str(i) for i in range(1,17)} or stage not in ('suggest','warn','block'):
                raise ValueError(f'Unknown naming stage: {rule}={stage}')
            if stage != 'suggest' and rule in {'R12','R13','R14'}:
                raise ValueError(f'{rule} is unimplemented; only suggest is supported until its contracts are implemented')
            if stage == 'block' and rule not in BLOCKABLE:
                raise ValueError(f'{rule} is permanently advisory')
            if stage != 'suggest' and not self.approvals(rule):
                raise ValueError(f'{rule}: stage {stage} requires recorded owner approval, project/language scope and fixture evidence')
        if self.baseline.get('rule_version', RULE_VERSION) != RULE_VERSION:
            raise ValueError('naming-baseline.json rule version changed; migrate the baseline after reviewing proposed findings')
        if not isinstance(self.baseline.get('findings', []), list) or not isinstance(self.baseline.get('order', {}), dict):
            raise ValueError('naming-baseline.json: findings must be a list and order a mapping')
        for entry in self.baseline.get('findings', []):
            if not isinstance(entry, dict) or not isinstance(entry.get('fingerprint'), str) or len(entry['fingerprint']) != 64 or not isinstance(entry.get('reason'),str) or not entry['reason'].strip() or entry['reason'].strip() == 'Inventory proposal; owner review required' or type(entry.get('count')) is not int or entry['count'] < 1:
                raise ValueError('Baseline findings require a normalized context fingerprint, positive count and justification; migrate the baseline')
        pairs = {'function':'verb', 'type':'head', 'field':'head', 'getter':'head', 'predicate':'predicate'}
        for kind, value in self.order.get('kinds', {}).items():
            if kind not in pairs or not isinstance(value, dict) or value.get('order') not in (pairs[kind]+'-first',pairs[kind]+'-last'):
                raise ValueError(f'Unknown order kind/direction: {kind}')
            bar = value.get('bar', .8)
            if isinstance(bar, bool) or not isinstance(bar, (float,int)) or not .8 <= bar <= 1:
                raise ValueError('Order bars must be between 0.80 and 1')
        for key in ('include','exclude','generated','languages'):
            if key in self.config and (not isinstance(self.config[key], list) or any(not isinstance(v,str) for v in self.config[key])):
                raise ValueError(f'{key} must be a list of strings')
        if set(self.config.get('languages', ['python','dart'])) - {'python','dart'}:
            raise ValueError('Unsupported configured naming language; install a resolved adapter first')

    @classmethod
    def load(cls, root, config=None, baseline=None, exceptions=None, order=None, migration=False):
        root = Path(root)
        baseline_data = read_json(Path(baseline) if baseline else root/'naming-baseline.json', {})
        if migration and baseline_data.get('rule_version',RULE_VERSION) != RULE_VERSION:
            baseline_data = dict(baseline_data,rule_version=RULE_VERSION,findings=[])
        return cls(read_json(Path(config) if config else root/'naming-check.json', {'version':1}),
                   baseline_data,
                   read_exceptions(Path(exceptions) if exceptions else root/'naming-exceptions.yaml'),
                   read_json(Path(order) if order else root/'.naming-order.json', {'version':1,'kinds':{}}))

    def approvals(self, rule):
        matches = []
        for approval in self.config.get('approvals', []):
            if not isinstance(approval,dict):
                raise ValueError('approvals must contain approval records')
            if isinstance(self.config.get('project'),str) and self.config['project'].strip() and approval.get('rule') == rule and approval.get('project') == self.config.get('project') and all(approval.get(k) for k in ('approved_by','date','evidence')) and approval.get('language') in ('python','dart'):
                dt.date.fromisoformat(approval['date'])
                if not isinstance(approval['evidence'],list) or any(not isinstance(e,str) or not e.strip() for e in approval['evidence']):
                    raise ValueError('Approval evidence must be a nonempty list of fixture references')
                matches.append(approval)
        return matches

    def domain(self, path):
        for pattern, domain in self.config.get('domains', {}).items():
            if fnmatch.fnmatch(path,pattern):
                return domain
        return 'global'


def apply_policy(findings, settings, admitted, today):
    today = dt.date.fromisoformat(today)
    baseline = {entry['fingerprint']: entry['count'] for entry in settings.baseline.get('findings', [])}
    occurrences = Counter()
    result = []
    for source in sorted(findings,key=lambda r: r['path']+'::'+r['qualified'] in admitted):
        row = dict(source)
        identity = row['path']+'::'+row['qualified']
        row['identity'] = identity
        row['fingerprint'] = fingerprint(row)
        occurrences[row['fingerprint']] += 1
        row['baseline_status'] = 'existing' if occurrences[row['fingerprint']] <= baseline.get(row['fingerprint'],0) else 'new'
        row['admitted'] = identity in admitted
        language = 'dart' if row['path'].endswith('.dart') else 'python'
        approved = any(a['language']==language for a in settings.approvals(row['rule']))
        severity = settings.config.get('stages',{}).get(row['rule'],'suggest') if approved else 'suggest'
        if severity == 'block' and (not row['admitted'] or row['baseline_status']=='existing' or not row.get('deterministic', False) or row.get('admission') == 'ambiguous'):
            severity = 'suggest'
        row['exception'] = next((entry for entry in settings.exceptions if entry['scope']==declaration_key(row)[0]+'::'+declaration_key(row)[1]+'#'+row['rule'] and dt.date.fromisoformat(entry['date']) <= today < dt.date.fromisoformat(entry['expires'])),None)
        if row['exception']:
            severity = 'suggest'
        row['severity'] = severity
        result.append(row)
    return sorted(result,key=lambda row:(row['path'],row['line'],row['rule'],row['identity']))


def baseline_proposal(findings, settings, revisions, measurements):
    counts = Counter(fingerprint(row) for row in findings)
    entries = {}
    for row in findings:
        key = fingerprint(row)
        entries[key] = dict(fingerprint=key, rule=row['rule'], path=declaration_key(row)[0],
                            context=list(declaration_key(row)[1:]), count=counts[key],
                            reason='')
    return dict(version=1, rule_version=RULE_VERSION, config_version=settings.signature,
                revisions=revisions, findings=list(entries.values()),
                order=measurements.get('proposed_order',{}), suffixes=measurements.get('suffixes',{}))


def exception_report(findings, settings, today):
    """Surface expired and unmatched approvals, independently of active suppression."""
    today = dt.date.fromisoformat(today)
    scopes = {declaration_key(row)[0]+'::'+declaration_key(row)[1]+'#'+row['rule'] for row in findings}
    return [dict(entry, matched=entry['scope'] in scopes,
                 expired=today >= dt.date.fromisoformat(entry['expires'])) for entry in settings.exceptions]
