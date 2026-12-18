"""Pure measurements for naming specification sections 3, 4 and 13.

No repository discovery, baseline mutation, or enforcement activation occurs here.
Callers supply resolved visibility and qualifying aged order counts.
"""
import re


def tokens(name):
    return [part.lower() for part in re.findall(
        r'[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+|[0-9]+|[A-Z]+', name.lstrip('_'))]


class ConceptVocabulary:
    """Read-only term index built once for an analyzed declaration set."""
    def __init__(self, vocabulary):
        from types import MappingProxyType
        self.terms = MappingProxyType(dict(vocabulary))
        indexed = {}
        for spelling, identity in vocabulary.items():
            parts = tuple(tokens(spelling))
            if parts:
                indexed.setdefault(parts[0], []).append((parts, identity, spelling))
        self.index = MappingProxyType({first: tuple(sorted(entries, key=lambda entry: (-len(entry[0]), entry[1])))
                                      for first, entries in indexed.items()})


def concepts(name, vocabulary, *, self_name=None):
    """Return literal/admission IDs, excluding self and self aliases on admission."""
    if not isinstance(vocabulary, ConceptVocabulary):
        vocabulary = ConceptVocabulary(vocabulary)
    words = tokens(name)
    self_id = vocabulary.terms.get(self_name)

    def merge(admission):
        merged, offset = [], 0
        while offset < len(words):
            match = next(((parts, identity) for parts, identity, spelling in vocabulary.index.get(words[offset], ())
                          if (not admission or (spelling != self_name and identity != self_id))
                          and words[offset:offset + len(parts)] == list(parts)), None)
            if match:
                parts, identity = match
                merged.append(identity)
                offset += len(parts)
            else:
                merged.append(words[offset])
                offset += 1
        return merged

    return merge(False), merge(True)


def exposure(visibility, reach, distance, complexity, *, overridable=False):
    """Score resolved inputs; unknown visibility is an error, never a T0 default."""
    visibility_points = {'local': 0, 'private': 0, 'file': 0, 'family': 1,
                         'package': 1, 'assembly': 1, 'library': 1,
                         'public': 6, 'exported': 7}
    if visibility not in visibility_points:
        raise ValueError(f'Unresolved visibility: {visibility}')
    if reach not in range(5) or distance not in range(3) or complexity not in range(3):
        raise ValueError('Resolved R/D/C outside specification bounds')
    visibility_score = visibility_points[visibility]
    reach = max(reach, 4) if visibility_score >= 6 or overridable else reach
    score = visibility_score + reach + distance + complexity
    tier = 'T0' if score <= 1 else 'T1' if score <= 3 else 'T2' if score <= 5 else 'T3'
    return dict(V=visibility_score, R=reach, D=distance, C=complexity, score=score, tier=tier)


def order_verdict(first, last, observed, *, bar=.8, direction='first'):
    """Evaluate an explicit compliance bar without modifying stored order state.

    Counts must already exclude unknown roles and declarations lacking aged proof.
    Fields remain report-only at the diagnostic layer.
    """
    if first < 0 or last < 0 or direction not in ('first', 'last') or not .8 <= bar <= 1:
        raise ValueError('Invalid order counts, direction or compliance bar')
    total = first + last
    share = (first if direction == 'first' else last) / total if total else 0
    verdict = ('insufficient' if total < 20 else 'below-bar' if share < bar
               else 'deviation' if observed != direction else 'consistent')
    return dict(verdict=verdict, bar=bar, first=first, last=last, sample_size=total, share=share)
