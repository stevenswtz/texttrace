"""Conservative English prose segmentation with exact original-text offsets.
Not a linguistic gold tokenizer: ambiguous abbreviations and non-prose need review.
"""
import re
import hashlib
from dataclasses import dataclass, asdict

MAX_CHARS = 75_000
MIN_WORDS = 12  # provisional research eligibility; tune on development only
PARA = re.compile(r'(?:\r?\n)[ \t]*(?:\r?\n)(?:[ \t]*\r?\n)*')
END = re.compile(r'[.!?]+[”’\"\')\]]*(?=\s|$)')
WORD = re.compile(r"[^\W\d_]+(?:[’'-][^\W\d_]+)*", re.UNICODE)
ABBR = re.compile(r'(?:\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|vs|etc|e\.g|i\.e|Fig|Eq|No|al)\.|\b(?:[A-Za-z]\.){2,}|\b[A-Z]\.)$', re.I)
REF = re.compile(r'^\s*(references|bibliography|works cited)\s*:?[ \t]*$', re.I)

@dataclass(frozen=True)
class Span:
    index: int
    paragraph: int
    start: int
    end: int
    start_utf16: int
    end_utf16: int
    text: str
    words: int
    eligible: bool
    reason: str | None


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def validate(text):
    if not isinstance(text, str) or not text.strip() or '\x00' in text or len(text) > MAX_CHARS:
        raise ValueError('Expected nonempty text within 75,000 characters, without NUL.')
    # reject lone surrogates; both offset encodings must be well-defined
    text.encode('utf-8')


def segment(text: str) -> list[Span]:
    validate(text)
    u16 = [0]
    for c in text:
        u16.append(u16[-1] + (2 if ord(c)>0xffff else 1))
    starts = [0] + [m.end() for m in PARA.finditer(text)]
    ends = [m.start() for m in PARA.finditer(text)] + [len(text)]
    result = []
    references = False
    inside_fence = False
    for p, (a,b) in enumerate(zip(starts,ends)):
        para = text[a:b]
        if REF.fullmatch(para.splitlines()[0] if para.splitlines() else ''): references = True
        # Don't turn fenced code or reference sections into alleged prose predictions.
        # Mixed code/prose paragraph is conservatively excluded as a unit.
        nonprose = references or inside_fence or '```' in para or bool(re.match(r'^\s*(?:#{1,6}\s|[-*]\s|\d+\.\s)', para))
        if para.count('```') % 2: inside_fence = not inside_fence
        boundaries = [] if nonprose else [m.end() for m in END.finditer(para)
                      if not (m.end() < len(para) and ABBR.search(para[max(0, m.end()-96):m.end()].rstrip('”’\"\')]').rstrip()))]
        last = 0
        for q in sorted(set(boundaries+[len(para)])):
            raw = para[last:q]
            s = a+last+len(raw)-len(raw.lstrip()); e = a+last+len(raw.rstrip()); last=q
            if s>=e: continue
            t = text[s:e]; n=len(WORD.findall(t))
            reason = ('non_prose_or_reference' if nonprose else 'quoted_text' if t.startswith(('"','“','>')) else
                      'short_sentence' if n < MIN_WORDS else None)
            result.append(Span(len(result),p,s,e,u16[s],u16[e],t,n,reason is None,reason))
    return result


def context_features(spans, i, radius=1):
    """Separate fields prevent target/context confusion. Do not cross paragraphs."""
    s=spans[i]
    prev=[x.text for x in spans[max(0,i-radius):i] if x.paragraph==s.paragraph and x.eligible]
    nxt=[x.text for x in spans[i+1:i+radius+1] if x.paragraph==s.paragraph and x.eligible]
    return {'target':s.text,'previous':prev,'next':nxt}


def analyze(text, predictor=None, *, model_id=None, low=None, high=None):
    """Predictor is injected by the approved runtime, never from client input.
    No predictor -> segmentation only. Thresholds require an independent calibration receipt.
    """
    import math
    spans=segment(text)
    if predictor is not None and (not model_id or low is None or high is None or not 0<=low<high<=1):
        raise ValueError('Model ID and distinct calibrated thresholds required.')
    rows=[]
    for s in spans:
        r=asdict(s); r.pop('text') # client maps original immutable text
        r.update(score=None,label='not_applicable' if not s.eligible else 'unavailable')
        if s.eligible and predictor is not None:
            score=float(predictor(context_features(spans,s.index)))
            if not math.isfinite(score) or not 0<=score<=1: raise ValueError('Invalid prediction.')
            r.update(score=score,label='ai_signal' if score>=high else 'human_signal' if score<=low else 'inconclusive')
        rows.append(r)
    return {'text_sha256':digest(text),'offset_unit':'unicode_codepoint','browser_offset_unit':'utf16',
            'model_id':model_id if predictor is not None else None,'status':'research' if predictor is not None else 'unavailable',
            'spans':rows,'notice':'Estimated signals, not proof of authorship. No AI percentage of words.'}


def from_utf16(text, start, end):
    """Map browser selections to Python indexes and reject split surrogate pairs."""
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise ValueError("Select a nonempty passage.")
    positions = {}
    offset = 0
    for index, char in enumerate(text):
        if offset in (start, end):
            positions[offset] = index
        offset += 2 if ord(char) > 0xffff else 1
        if offset > end:
            break
    if offset == end:
        positions[end] = index + 1
    if start not in positions or end not in positions:
        raise ValueError("The selection does not align with the original text.")
    return positions[start], positions[end]
