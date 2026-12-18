"""Authoritative lexicon readers; residual alias strings retain their source meaning."""
import csv
import io
from pathlib import Path
import re
import subprocess
import os
import sys

from .rules import tokens
from .state import digest


class Lexicon:
    def __init__(self, entries, context=None):
        self.entries=entries
        self.context=context or {'status':'unavailable','classification':'unknown'}

    @classmethod
    def from_residual(cls, records, context=None):
        entries=[]
        for record in records:
            if any(not isinstance(record.get(k),str) for k in ('term','definition','domain','aliases')):
                raise ValueError('Residual lexicon requires term, definition, domain and raw aliases strings')
            entries.append(dict(record,id=digest(['residual',record['domain'],record['term']]),
                                aliases_raw=record['aliases'],banned=[],source='residual'))
        return cls(entries,context)

    @classmethod
    def from_markdown(cls, text):
        entries=[]; header=None; domain='global'
        for line in text.splitlines():
            if line.startswith('## '):
                domain=line[3:].strip().lower(); header=None
            if line.strip().startswith('|'):
                fields=[cell.strip() for cell in line.strip().strip('|').split('|')]
                normalized=[field.lower().replace('_',' ') for field in fields]
                if 'term' in normalized and 'definition' in normalized:
                    header=normalized;continue
                if header and not all(re.fullmatch(r'[:\- ]+',field) for field in fields):
                    record=dict(zip(header,fields))
                    if not record.get('term') or not record.get('definition'):
                        raise ValueError('Lexicon table entries require nonempty term and definition')
                    scoped=record.get('domain','global')
                    entries.append(dict(term=record['term'].strip('`'),definition=record['definition'],domain=scoped,
                        banned=[alias.strip().strip('`') for alias in record.get('banned synonyms','').split(',') if alias.strip()],
                        id=digest(['docs/lexicon.md',scoped,record['term']]),source='docs/lexicon.md'))
            match=re.match(r'^\*\*(.+?)\.\*\*\s+(.+)',line)
            if match:
                term,definition=match.groups()
                entries.append(dict(term=term,definition=definition,domain=domain,banned=[],
                    id=digest(['docs/lexicon.md',domain,term]),source='docs/lexicon.md'))
        return cls(entries)

    def applicable(self, domain):
        return [entry for entry in self.entries if entry['domain'] in (domain,'global')]

    def banned(self, name, domain):
        words=tokens(name)
        found=[]
        for entry in self.applicable(domain):
            for alias in entry.get('banned',[]):
                parts=tokens(alias)
                if parts and any(words[i:i+len(parts)]==parts for i in range(len(words))):found.append(alias)
        return sorted(set(found))

    @classmethod
    def load(cls, root, settings, executable=None):
        root=Path(root)
        residual=settings.config.get('residual')
        if isinstance(residual,dict) and 'command' in residual:
            raise ValueError('residual.command is forbidden in project config; use --residual-executable or NAMING_RESIDUAL')
        def checked(lex):
            if not lex.entries and (residual or (root/'residual').exists() or (root/'.residual').exists()):
                print('naming-check: residual project loaded zero lexicon entries; set NAMING_RESIDUAL to the trusted residual executable',file=sys.stderr)
            return lex
        executable=executable or os.environ.get('NAMING_RESIDUAL')
        if residual is None and executable:
            probe=subprocess.run([executable,'config'],cwd=root,capture_output=True,text=True,timeout=30)
            if probe.returncode==0 and re.search(r'^metadata_dir = (.+)$',probe.stdout,re.MULTILINE):
                directory=Path(re.search(r'^metadata_dir = (.+)$',probe.stdout,re.MULTILINE)[1])
                directory=directory if directory.is_absolute() else root/directory
                if (directory/'lexicon.csv').is_file():residual=True
        if residual:
            if not executable:raise ValueError('Residual executable missing; set NAMING_RESIDUAL')
            command=[executable]
            def run(arguments):
                result=subprocess.run(command+arguments,cwd=root,capture_output=True,text=True,timeout=30)
                if result.returncode:raise ValueError('Residual list unavailable: '+result.stderr.strip())
                return result.stdout
            # The existing list interface confirms configuration; a directory is insufficient.
            configuration=run(['config'])
            metadata=re.search(r'^metadata_dir = (.+)$',configuration,re.MULTILINE)
            if not metadata:raise ValueError('Residual config did not resolve metadata_dir')
            directory=Path(metadata[1]); directory=directory if directory.is_absolute() else root/directory
            run(['list','terminology'])
            records=list(csv.DictReader(io.StringIO((directory/'lexicon.csv').read_text())))
            context={}
            for kind in ('stressors','purposes','attractors'):
                context[kind]={'source':'residual list '+kind,'raw':run(['list',kind])}
            context['matrix']=run(['matrix','show','--csv'])
            context['classification']='unknown'
            lex=cls.from_residual(records,context)
            for entry in lex.entries:
                reviewed=settings.config.get('reviewed_residual_aliases',{}).get(entry['id'])
                if reviewed:
                    if not reviewed.get('approved_by') or not reviewed.get('evidence') or not isinstance(reviewed.get('banned'),list):
                        raise ValueError('Reviewed residual aliases need owner approval, evidence and explicit banned spellings')
                    entry['banned']=reviewed['banned']
            return checked(lex)
        path=root/'docs/lexicon.md'
        lex = cls.from_markdown(path.read_text()) if path.exists() else cls([])
        return checked(lex)
