"""First-parent integration evidence with blob-keyed declaration caches.

The parser callback reconstructs declaration identities from syntax, not reference
reach. It may return no identity for unsupported historic syntax. Such names have
unknown history. File renames never transfer proof without a resolved mapping.
"""
import datetime as dt
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import tempfile

from .state import digest, declaration_key


def git(root, *args):
    result = subprocess.run(['git','-C',str(root),*args],capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors='replace').strip())
    return result.stdout.decode(errors='replace').strip()


def stamp(value):
    return int(dt.datetime.fromisoformat(value.replace('Z','+00:00')).timestamp())


def store(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as stream:
        json.dump(data,stream,sort_keys=True); temporary=stream.name
    os.replace(temporary,path)


class HistoryIndex:
    def __init__(self, root, default, cutoff, cache=None, version='3'):
        self.root=Path(root); self.default=default; self.cutoff=cutoff; self.version=version
        self.cache=Path(cache) if cache else Path(os.environ.get('XDG_CACHE_HOME',Path.home()/'.cache'))/'naming-check'

    def attach(self, rows, parse_blobs):
        result=[dict(row) for row in rows]
        def unknown(reason):
            for row in result:row['history']=dict(eligible=False,reason=reason,override_request=True,cutoff=self.cutoff)
            return result
        try:
            tip=git(self.root,'rev-parse',self.default+'^{commit}')
            remote=subprocess.run(['git','-C',str(self.root),'config','--get','remote.origin.url'],capture_output=True,text=True).stdout.strip()
            identity=remote or git(self.root,'rev-parse','--path-format=absolute','--git-common-dir')
            paths=sorted({row['path'] for row in rows})
            provenance=dict(schema=1,repository=digest(identity),tip=tip,version=self.version,paths=paths)
            location=self.cache/'indexes'/(digest(provenance)+'.json')
            cached=None
            if location.exists():
                try:
                    candidate=json.loads(location.read_text())
                    if candidate.get('provenance')==provenance and candidate.get('checksum')==digest(candidate.get('entries')):
                        cached=candidate['entries']
                except (ValueError,KeyError):pass
            if cached is None:
                if git(self.root,'rev-parse','--is-shallow-repository')=='true':
                    return unknown('shallow history has no verified cache; request an owner-scoped override')
                commits=[line.split() for line in git(self.root,'log','--first-parent','--reverse','--format=%H %ct',tip).splitlines()]
                times=[int(item[1]) for item in commits]
                if any(b<a for a,b in zip(times,times[1:])) or any(time>stamp(self.cutoff) for time in times):
                    return unknown('integration clock inconsistency; request owner review of rewritten/future timestamps')
                snapshots={}; needed={}; parsed={}
                blob_dir=self.cache/'blobs'/digest(self.version)
                for path in paths:
                    changes=git(self.root,'log','--first-parent','--reverse','--format=%H %ct',tip,'--',path).splitlines()
                    snapshots[path]=[]
                    for line in changes:
                        commit,time=line.split()
                        exists=subprocess.run(['git','-C',str(self.root),'rev-parse','--verify',commit+':'+path],capture_output=True,text=True)
                        blob=exists.stdout.strip() if exists.returncode==0 else None
                        snapshots[path].append((commit,int(time),blob))
                        if blob is None:continue
                        # Language is part of the key: identical text may belong to two grammars.
                        language='dart' if path.endswith('.dart') else 'python'
                        key=language+':'+blob
                        target=blob_dir/(key.replace(':','-')+'.json')
                        if key not in parsed and key not in needed:
                            if target.exists():
                                try:
                                    entry=json.loads(target.read_text())
                                    if entry['blob']==blob and entry['version']==self.version and entry['checksum']==digest(entry['rows']):
                                        parsed[key]=entry['rows'];continue
                                except (ValueError,KeyError):pass
                            needed[key]=git(self.root,'show',blob)
                if needed:
                    supplied=parse_blobs(needed)
                    for key,source in needed.items():
                        # Public callback fixtures may use raw blob hashes; actual adapters use grammar-prefixed hashes.
                        declarations=supplied.get(key,[])
                        parsed[key]=declarations
                        store(blob_dir/(key.replace(':','-')+'.json'),dict(blob=key.split(':',1)[1],version=self.version,rows=declarations,checksum=digest(declarations)))
                cached={}
                for path, changes in snapshots.items():
                    active={}
                    language='dart' if path.endswith('.dart') else 'python'
                    for commit,time,blob in changes:
                        declarations=parsed.get(language+':'+blob,[]) if blob else []
                        counts={}
                        for row in declarations:
                            key='::'.join(declaration_key(dict(row,path=path))[1:])
                            counts[key]=counts.get(key,0)+1
                        current={}
                        for row in declarations:
                            key='::'.join(declaration_key(dict(row,path=path))[1:])
                            if counts[key]!=1 or row.get('binding_alias'):continue
                            current[key]=active.get(key,dict(integration_commit=commit,first_seen=time,blob=blob))
                        active=current
                    for key,evidence in active.items():
                        cached[path+'::'+key]={**evidence,'default_branch_tip':tip,'proof_chain':dict(first=evidence['integration_commit'],tip=tip,snapshots=digest(changes)), 'source':'default-branch first-parent committer time'}
                store(location,dict(provenance=provenance,entries=cached,checksum=digest(cached)))
            current_counts=Counter(declaration_key(row) for row in result)
            for row in result:
                evidence=cached.get(row['path']+'::'+'::'.join(declaration_key(row)[1:]))
                if evidence and current_counts[declaration_key(row)] == 1:
                    age=stamp(self.cutoff)-evidence['first_seen']
                    row['history']={**evidence,'eligible':age>=7*86400,'age_seconds':age,'cutoff':self.cutoff,'override_request':False}
                else:
                    row['history']=dict(eligible=False,reason='declaration identity not proven on the default branch',override_request=True,cutoff=self.cutoff)
            return result
        except (ValueError,OSError,subprocess.TimeoutExpired) as error:
            return unknown('history unavailable: '+str(error))


def parse_historical(blobs):
    """Reconstruct lexical declaration identities with Python AST/Dart analyzer AST."""
    from .adapters import python_declarations
    from .dart_helper import dart_package
    import shutil
    parsed={}; dart={}
    for key,source in blobs.items():
        if key.startswith('python:'):
            try:parsed[key]=python_declarations(source,'historic.py')
            except (SyntaxError,RuntimeError):parsed[key]=[]
        else:dart[key]=source
    if dart:
        executable=os.environ.get('NAMING_DART') or shutil.which('dart')
        if not executable:raise ValueError('Dart history parser missing; set NAMING_DART')
        package=dart_package()
        with tempfile.NamedTemporaryFile(mode='w',suffix='.json') as manifest:
            json.dump(dart,manifest);manifest.flush()
            result=subprocess.run([executable,'--packages='+str(package/'.dart_tool/package_config.json'),str(package/'bin/history.dart'),manifest.name],capture_output=True,text=True,timeout=600)
        if result.returncode:raise ValueError('Dart history parser: '+result.stderr.strip())
        parsed.update(json.loads(result.stdout))
    return parsed


def select_tip(root, default, base, cutoff):
    """A second-parent merge base cannot prove default integration."""
    available=set(git(root,'rev-list',base).splitlines())
    commits=git(root,'log','--first-parent','--reverse','--format=%H %ct',default).splitlines()
    candidates=[commit for line in commits for commit,time in [line.split()] if commit in available and int(time)<=stamp(cutoff)]
    return candidates[-1] if candidates else None
