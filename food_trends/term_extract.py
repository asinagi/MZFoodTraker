"""TREND-UPGRADE-1: candidate food-name extraction from short texts (news titles, keywords, product names, hashtags).

Kiwi (kiwipiepy) is the default analyser: runs of adjacent nouns (NNG/NNP/SL/XR) form compound candidates, trimmed of
trend / commerce words at both ends (편의점 신제품 피스타치오 크림 찹쌀떡 출시 -> 피스타치오 크림 찹쌀떡) and of a leading
brand (recorded as context). Quoted names (‘두쫀쿠’) and unknown proper nouns are candidates of their own. Without Kiwi a
rule tokenizer (spaces, punctuation, particles) does the same with lower recall; the result says which one ran.

Extraction finds NAMES only. Whether a name is food (food_judge) and whether it is trending (trend_scoring) are separate.
"""
import re
import unicodedata

from . import food_lexicon as lex

EXTRACTOR_VERSION = 'kiwi-rules-v2'
QUOTED = re.compile(r"[‘'“\"「『]([^‘'’“”\"」』\n]{2,24})[’'”\"」』]")
NOUN_TAGS = ('NNG', 'NNP', 'SL', 'XR', 'NR')
PARTICLES = re.compile(r'(?:은|는|이|가|을|를|의|에|에서|으로|로|도|만|과|와|이나|나|까지|부터|처럼|보다|에게|한테|이라|라|이란|란)$')
SPLIT = re.compile(r"[\s,.!?…·/|()\[\]{}<>:;~\-–—+&#@*=^%$‘’“”\"'「」『』]+")
MAX_TOKENS = 5


def flat(text):
    return ''.join(unicodedata.normalize('NFC', str(text or '')).split()).casefold()


def _kiwi():
    try:
        from kiwipiepy import Kiwi
    except ImportError:
        return None
    return Kiwi()


class Extractor:
    # Kiwi's own log-probability for a name it reads as ONE noun: dictionary words score about -7..-15 (주인 -8.7, 이슈 -12.1,
    # 모찌 -15.2), new coinages -20 and below (요아정 -26.7, 두쫀쿠 -32.3, 카다이프 -28.1). Measured 2026-12-07, kiwipiepy 0.2x.
    RARE_SCORE = -18.0

    def __init__(self, known_names=(), use_kiwi=True):
        self.kiwi = _kiwi() if use_kiwi else None
        self.engine = 'kiwi' if self.kiwi is not None else 'rules'
        self.known = set()
        self._rare = {}
        for name in known_names:
            self.add_word(name)

    def rare_word(self, text):
        """True when Kiwi reads the whole name as one noun it scores as rare (a coinage such as 요아정, not 주인 or 이슈);
        None without Kiwi. Request §5: an abbreviation is how a new food name usually looks, so it is not a common noun."""
        if self.kiwi is None:
            return None
        key = flat(text)
        if key not in self._rare:
            try:
                tokens = self.kiwi.tokenize(unicodedata.normalize('NFC', str(text or '')).strip())
            except Exception:
                tokens = []
            self._rare[key] = len(tokens) == 1 and tokens[0].tag.startswith('NN') and tokens[0].score < self.RARE_SCORE
        return self._rare[key]

    def add_word(self, name):
        """A reviewed name (approved food, alias, accepted candidate) is kept whole by the analyser."""
        name = unicodedata.normalize('NFC', str(name or '')).strip()
        if not name:
            return
        self.known.add(flat(name))
        if self.kiwi is not None and ' ' not in name and 2 <= len(name) <= 20:
            try:
                self.kiwi.add_user_word(name, 'NNP', 0)
            except Exception:
                pass

    # tokens: [(form, tag, start, end)]

    def _tokens(self, text):
        if self.kiwi is not None:
            return self._join_affixes([(t.form, t.tag, t.start, t.start + t.len) for t in self.kiwi.tokenize(text)])
        out = []
        for m in re.finditer(r'[^\s,.!?…·/|()\[\]{}<>:;~\-–—+&#@*=^%$‘’“”"\'「」『』]+', text):
            word = PARTICLES.sub('', m.group()) if len(m.group()) > 2 else m.group()
            if not word:
                continue
            tag = 'SL' if re.fullmatch(r'[A-Za-z0-9]+', word) else 'NNG' if re.search(r'[가-힣]', word) else 'SW'
            if re.search(r'(?:하다|했다|한다|된다|됐다|있다|없다|이다|였다|하는|되는|하고|해서|하며)$', word):
                tag = 'VV'
            out.append((word, tag, m.start(), m.start() + len(word)))
        return out

    @staticmethod
    def _join_affixes(tokens):
        """Kiwi splits some food words at an affix: 생+크림 (prefix), 흑+당 (one-syllable noun + suffix). Written together,
        they are one noun. 신/새/첫 stay prefixes (the trim drops them) and plural/honorific suffixes are not joined."""
        out = []
        for tok in tokens:
            prev = out[-1] if out else None
            touching = prev is not None and prev[3] == tok[2]
            if touching and prev[1] == 'XPN' and prev[0] not in ('신', '새', '첫', '제', '총') and tok[1] in NOUN_TAGS:
                out[-1] = (prev[0] + tok[0], 'NNG', prev[2], tok[3])
            elif touching and tok[1] == 'XSN' and prev[1] in ('NNG', 'NNP') and len(prev[0]) == 1 and tok[0] not in ('들', '님', '씨', '적'):
                out[-1] = (prev[0] + tok[0], 'NNG', prev[2], tok[3])
            else:
                out.append(tok)
        return out

    def _runs(self, text, tokens):
        runs, run = [], []
        for tok in tokens:
            if flat(tok[0]) in lex.BOUNDARY:  # a headline word ends the name (it is never part of one)
                if run:
                    runs.append(run)
                run = []
                continue
            if tok[1] in NOUN_TAGS and not (tok[1] == 'SL' and len(tok[0]) == 1):
                if run and not re.fullmatch(r'\s*', text[run[-1][3]:tok[2]]):
                    runs.append(run)
                    run = []
                run.append(tok)
            else:
                if run:
                    runs.append(run)
                run = []
        if run:
            runs.append(run)
        return runs

    @staticmethod
    def _trim(run):
        """Drop generic words at both ends and a leading brand; return (core tokens, brands)."""
        brands = []
        core = list(run)
        changed = True
        while core and changed:
            changed = False
            head = flat(core[0][0])
            if head in lex.GENERAL_SET or head in ('신', '새', '첫', '더', '총', '약'):
                core.pop(0)
                changed = True
            elif head in lex.BRAND_SET and len(core) > 1:
                brands.append(core.pop(0)[0])
                changed = True
        trimmed = True
        while trimmed and len(core) > 1:
            trimmed = False
            for k in (3, 2, 1):  # a generic word the analyser split (오픈+런 = 오픈런) is trimmed whole
                # ...but only as its own word: 버터+떡 written together is the dish 버터떡, not 버터 + a generic 떡
                joined = len(core[-k - 1]) > 3 and core[-k - 1][3] == core[-k][2] if len(core) > k else False
                if len(core) > k and not joined and ''.join(flat(tok[0]) for tok in core[-k:]) in lex.GENERAL_SET:
                    del core[-k:]
                    trimmed = True
                    break
        if len(core) == 1 and flat(core[0][0]) in lex.GENERAL_SET:
            core = []
        return core, brands

    def extract(self, text):
        """[{surface, normalized, tokens, head, quoted, brands, span, parts}] for one text; deterministic order."""
        text = unicodedata.normalize('NFC', str(text or ''))
        found, seen = [], set()

        def add(surface, tokens, quoted=False, brands=(), span=None, part_of=None):
            surface = re.sub(r'\s+', ' ', surface).strip(" -_.,'\"")
            norm = flat(surface)
            if not 2 <= len(norm) <= 24 or norm in seen or re.fullmatch(r'[0-9]+', norm):
                return
            seen.add(norm)
            found.append({'surface': surface, 'normalized': norm, 'tokens': tokens, 'head': lex.dish_head(norm), 'quoted': quoted,
                          'brands': list(brands), 'span': span, 'part_of': part_of, 'known': norm in self.known})

        for m in QUOTED.finditer(text):
            inner = m.group(1).strip()
            if 1 <= len(inner.split()) <= 4:
                add(inner, len(inner.split()), quoted=True, span=(m.start(1), m.end(1)))
        tokens = self._tokens(text)
        for run in self._runs(text, tokens):
            core, brands = self._trim(run)
            if not core:
                continue
            if len(core) > MAX_TOKENS:
                core = core[-MAX_TOKENS:]
            whole = text[core[0][2]:core[-1][3]]
            add(whole, len(core), brands=brands, span=(core[0][2], core[-1][3]))
            # Shorter tails that keep the dish head (피스타치오 크림 찹쌀떡 -> 크림 찹쌀떡 -> 찹쌀떡): parts of the longer name.
            for i in range(1, len(core)):
                tail = text[core[i][2]:core[-1][3]]
                if lex.dish_head(flat(tail)):
                    add(tail, len(core) - i, brands=brands, span=(core[i][2], core[-1][3]), part_of=flat(whole))
            # A proper noun inside a longer run is a name of its own (감바스 짜파게티 -> 짜파게티 stays a part).
            for tok in core:
                if tok[1] == 'NNP' and len(core) > 1:
                    add(tok[0], 1, brands=brands, span=(tok[2], tok[3]), part_of=flat(whole))
        return found

    def context(self, text):
        """Context flags of one text, shared by every name found in it."""
        low = flat(text)
        return {'food_words': [w for w in lex.FOOD_CONTEXT if w in low], 'trend_words': [w for w in lex.TREND_CONTEXT if w in low],
                'brands': sorted({b for b in lex.BRAND_SET if len(b) > 1 and b in low}),
                'person_cue': any(c in text for c in lex.PERSON_CUES)}


def hashtag_terms(tag):
    """A co-hashtag is one name already (no spaces). Returns [] for tags that are clearly not names."""
    name = flat(tag).lstrip('#')
    if not 2 <= len(name) <= 20 or re.fullmatch(r'[0-9_]+', name):
        return []
    return [{'surface': name, 'normalized': name, 'tokens': 1, 'head': lex.dish_head(name), 'quoted': False, 'brands': [], 'span': None,
             'part_of': None, 'known': False}]
