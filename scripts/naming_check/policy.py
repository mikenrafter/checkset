"""Advisory vocabulary, suffix and exact-fraction order measurements."""
from collections import Counter, defaultdict
from fractions import Fraction
import fnmatch

from .rules import tokens

VOCABULARY_VERSION = 1
VERBS=set('add apply begin build calculate call cancel check clear close collect compare compute connect convert copy count create decode delete derive discover emit encode end ensure evaluate export fetch filter find format get handle has have import index initialize insert is join keep link list load log make map measure merge move normalize notify open parse persist print prune read rebuild record refresh register remove render repair replace request reset resolve restore return run save scan select send set share show sort start stop store stream subscribe sum sync test track trim try update use validate verify wait watch write'.split())
NOUNS=set('a an and as at by for from in of on or the to with frame record row count size length index time date day label name path file directory root source target value result data info item error exception state policy event action batch signal input output sample command delivery context scope type field getter setter function method local parameter reference span token word term domain alias identity version schema cache history baseline rule finding report test group fixture kind role score share first last public private current previous next new old pending committed default branch head tip cutoff proof integration owner approval reason expiry status header body code line column python dart main cli id key entry list set map stream sync link store controller screen card view widget bool int float string number true false none null object self cls args kwargs options config settings text json payload result return module package library sql'.split())
HEADS=set('action adapter batch builder card command config controller count counts data delivery engine entry error event exception factory field frame gate helper identity index info input item label link list manager map metric name node object outcome output packet parser policy reader record repository request response result row rows sample schema scope screen service signal snapshot source span state store stream target token type util value view window writer'.split())
PREDICATES={'is','has','can','should'}


def identity(row):return row['path']+'::'+row['qualified']


def idiom(row, settings):
    parts=tokens(row['name'])
    return (row.get('overridable',False) or row.get('binding_alias',False) or row['kind']=='constructor'
            or '<' in row['qualified'] or (parts and parts[0]=='on')
            or any(fnmatch.fnmatch(identity(row),pattern) for pattern in settings.config.get('idioms',[])))


def roles(base, lexicon, settings):
    evidence=defaultdict(lambda:defaultdict(dict))
    for row in base:
        if not row.get('history',{}).get('eligible') or idiom(row,settings):continue
        parts=tokens(row['name'])
        if not parts:continue
        role='verb' if row['kind']=='function' else 'noun' if row['kind'] in ('type','field','getter','local') else None
        if role:
            for token in parts[:1] if role=='verb' else parts:
                evidence[token][role][identity(row)]=dict(path=row['path'],line=row['line'],history=row['history'])
    def classify(word, domain):
        known=[]; provenance={}
        for role, common in (('verb',VERBS | set(settings.config.get('common_verbs',[]))),('noun',NOUNS)):
            explicit=[]
            for entry in lexicon.applicable(domain):
                annotation=settings.config.get('annotations',{}).get(entry['id'],{})
                if role in annotation.get('roles',[]) and word in tokens(entry['term']):explicit.append(entry['id'])
            votes=evidence[word][role]
            if word in common or explicit or len(votes)>=3:
                known.append(role)
                provenance[role]=dict(common=word in common,lexicon=explicit,votes=list(votes.values()))
        return known,provenance
    return classify


def orientation(row,settings,classify=None):
    parts=[part for part in tokens(row['name']) if not part.isdigit()]
    if len(parts)<2 or idiom(row,settings):return None
    if parts[0] in PREDICATES or parts[-1] in PREDICATES:
        return 'predicate', 'first' if parts[0] in PREDICATES else 'last'
    if row['kind']=='function':
        verbs=VERBS | set(settings.config.get('common_verbs',[]))
        first = parts[0] in verbs or (classify and 'verb' in classify(parts[0],settings.domain(row['path']))[0])
        last = parts[-1] in verbs or (classify and 'verb' in classify(parts[-1],settings.domain(row['path']))[0])
        if first:return 'function','first'
        if last:return 'function','last'
    if row['kind'] in ('type','field','getter'):
        heads=HEADS | set(settings.config.get('heads',[]))
        first,last=parts[0] in heads,parts[-1] in heads
        if first!=last:return row['kind'],'first' if first else 'last'
    return None


def fraction(value):
    if isinstance(value,list) and len(value)==2 and all(isinstance(i,int) and not isinstance(i,bool) for i in value) and value[1]>0:
        return Fraction(*value)
    raise ValueError('Order high-water shares must be exact [numerator, denominator] fractions')


def pair(value):return [value.numerator,value.denominator]


def order_profiles(base,settings,previous,lexicon=None):
    from .lexicon import Lexicon
    classify=roles(base,lexicon or Lexicon([]),settings)
    counts={kind:Counter(first=0,last=0) for kind in ('function','type','field','getter','predicate')}
    seen=set()
    for row in base:
        if not row.get('history',{}).get('eligible') or identity(row) in seen:continue
        seen.add(identity(row)); order=orientation(row,settings,classify)
        if order:counts[order[0]][order[1]]+=1
    profiles={}
    for kind,counter in counts.items():
        total=sum(counter.values()); prior=previous.get(kind,{})
        minimum=Fraction(str(settings.order.get('kinds',{}).get(kind,{}).get('bar',.8)))
        old=fraction(prior.get('high_water',[4,5]))
        if old< Fraction(4,5) or old>1:raise ValueError('Stored order high-water bar must be in [0.80,1]')
        configured=settings.order.get('kinds',{}).get(kind,{}).get('order','').split('-')[-1]
        dominant='first' if counter['first']>=counter['last'] else 'last'
        direction=prior.get('direction') or (configured if configured in ('first','last') else dominant)
        if direction not in ('first','last'):raise ValueError('Stored order direction must be first or last')
        share=Fraction(counter[direction],total) if total else Fraction(0)
        bar=max(minimum,old)
        reversal=bool(prior and configured in ('first','last') and configured!=direction) or bool(total and dominant!=direction)
        status='insufficient' if total<20 else 'direction-review' if reversal else 'below-bar' if share<bar else 'established'
        profiles[kind]=dict(counts=dict(counter),sample_size=total,direction=direction,dominant=dominant,
            share=pair(share),bar=pair(bar),status=status,report_only=kind in ('field','getter'),
            proposed_high_water=pair(max(bar,share) if total>=20 and not reversal else bar))
    return profiles


def evaluate(rows,base,settings,lexicon):
    """Use base-only votes; new peers cannot approve each other [test_presence_votes_and_public_definitions]."""
    classify=roles(base,lexicon,settings)
    base_words={part for row in base for part in tokens(row['name'])}
    profiles=order_profiles(base,settings,settings.baseline.get('order',{}),lexicon)
    found=[]; unknown=0
    def emit(row,rule,message,action,deterministic=False,**extra):
        found.append(dict(row,rule=rule,severity='suggest',nm_source={'R4':'NM 3','R5':'NM 3','R6':'NM 5','R7':'NM 5','R10':'NM 6','R11':'NM 8'}[rule],message=message,action=action,deterministic=deterministic,**extra))
    for row in rows:
        if any(part in ('test','tests') for part in row['path'].split('/')) or row['name'].startswith('test_'):continue
        domain=settings.domain(row['path']); parts=tokens(row['name'])
        for alias in lexicon.banned(row['name'],domain):
            emit(row,'R5',f'forbidden alias {alias!r} in domain {domain}','use the scoped canonical term',True,context=[row['qualified'],'alias',alias,domain])
        defined={word for entry in lexicon.applicable(domain) for word in tokens(entry['term'])}
        new_words=sorted(set(parts)-base_words-VERBS-NOUNS-defined-set(settings.config.get('common_words',[])))
        new_words=[word for word in new_words if not word.isdigit() and word not in settings.config.get('acronyms',{})]
        if row['visibility'] in ('public','exported') and new_words:
            explicit=set(settings.config.get('public_vocabulary',[]))
            emit(row,'R4','undefined new public vocabulary: '+', '.join(new_words),'define the domain term in the authoritative lexicon',bool(set(new_words)<=explicit),context=[row['qualified'],'undefined',new_words,domain])
        if row['kind']=='function' and parts and not idiom(row,settings) and parts[0] not in PREDICATES:
            known,provenance=classify(parts[0],domain)
            row['roles']=dict(requested='verb',word=parts[0],known=known,provenance=provenance)
            if 'verb' not in known:
                unknown+=1
                emit(row,'R6','first word has no common, explicit or three-aged-declaration verb evidence','review the domain role; do not substitute a generic verb',role_provenance=row['roles'])
                missing=any(item.get('history',{}).get('override_request') for item in base if parts[0] in tokens(item['name']))
                if missing:
                    emit(row,'R7','history proof needed for the presence admission route','request owner approval for an exact symbol/rule history override',override_request=True)
        order=orientation(row,settings,classify)
        if order:
            profile=profiles[order[0]]
            if profile['status']=='established' and profile['direction']!=order[1]:
                emit(row,'R11',f'{order[0]} order differs from aged {profile["direction"]} convention ({profile["share"]}, n={profile["sample_size"]})','review convention and framework provenance',order=profile)
    types=[row for row in rows if row['kind']=='type']
    old_types=[row for row in base if row['kind']=='type']
    suffixes={}
    for family, words,cap in [('service-manager',{'service','manager'},Fraction(2,100)),('data',{'data'},Fraction(3,100)),('info',{'info'},Fraction(3,100)),('helper',{'helper'},Fraction(3,100)),('util',{'util'},Fraction(3,100))]:
        current=[row for row in types if tokens(row['name']) and tokens(row['name'])[-1] in words]
        previous=settings.baseline.get('suffixes',{}).get(family,{})
        old_ids=set(previous.get('identities',[identity(row) for row in old_types if tokens(row['name']) and tokens(row['name'])[-1] in words]))
        ids={identity(row) for row in current}; additions=ids-old_ids
        share=Fraction(len(current),len(types)) if types else Fraction(0)
        suffixes[family]=dict(identities=sorted(ids),added=sorted(additions),retired=sorted(old_ids-ids),count=len(current),denominator=len(types),share=pair(share),cap=pair(cap))
        if share>cap:
            for row in current:
                emit(row,'R10',f'{family} suffix share {len(current)}/{len(types)} exceeds advisory cap {float(cap):.0%}; new occurrence={identity(row) in additions}','review responsibility and domain meaning; do not add decorative suffixes',True)
        elif additions and len(old_ids)>0 and Fraction(len(old_ids),max(1,len(old_types)))>cap:
            for row in current:
                if identity(row) in additions:emit(row,'R10','new suffix identity exceeds the existing occurrence ceiling','review occurrence replacement even when another type was deleted',True)
    proposed={kind:dict(direction=profile['direction'],high_water=profile['proposed_high_water'],numerator=profile['counts'][profile['direction']],denominator=profile['sample_size']) for kind,profile in profiles.items()}
    return found,dict(order=profiles,proposed_order=proposed,suffixes=suffixes,unknown_role_count=unknown,lexicon_entries=len(lexicon.entries),lexicon=lexicon.entries,residual_context=lexicon.context,maintenance={'exceptions':len(settings.exceptions),'unreviewed_residual_aliases':sum(bool(entry.get('aliases_raw')) and not bool(entry.get('banned')) for entry in lexicon.entries)})
