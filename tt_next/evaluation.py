"""Research metrics. No protected data access and no auto-promotion."""
import math
from collections import defaultdict
from scipy.stats import beta


def upper95(k,n):
    """One-sided exact binomial upper bound; valid only for independent units."""
    if not 0 <= k <= n or n<=0: raise ValueError('Invalid counts')
    return 1.0 if k==n else float(beta.ppf(.95,k+1,n-k))


def validate_rows(rows):
    seen=set()
    groups_by_document = {}
    for r in rows:
        if not r['group'] or not r['document'] or r['sentence_id'] is None or r['sentence_id']=='': raise ValueError('Missing grouping or ID')
        if groups_by_document.setdefault(r['document'], r['group']) != r['group']:
            raise ValueError('A document belongs to multiple groups')
        key=(r['document'],r['sentence_id'])
        if key in seen: raise ValueError('Duplicate sentence')
        seen.add(key)
        if type(r['label']) is not int or r['label'] not in (0,1): raise ValueError('Binary gold only; separate edited/unknown cases')
        if r['score'] is not None and (not math.isfinite(r['score']) or not 0<=r['score']<=1): raise ValueError('Invalid score')


def disjoint(*partitions):
    seen=set(); docs=set()
    for rows in partitions:
        validate_rows(rows)
        groups={r['group'] for r in rows}; ids={r['document'] for r in rows}
        if seen & groups or docs & ids: raise ValueError('Partition leakage')
        seen |= groups; docs |= ids


def evaluate(rows, low, high):
    validate_rows(rows)
    if not 0<=low<high<=1: raise ValueError('Invalid thresholds')
    def pred(r):
        s=r['score']; return None if s is None or low<s<high else int(s>=high)
    pos=[r for r in rows if r['label']==1]; neg=[r for r in rows if r['label']==0]
    tp=sum(pred(r)==1 for r in pos); fp=sum(pred(r)==1 for r in neg)
    tn=sum(pred(r)==0 for r in neg); fn=sum(pred(r)==0 for r in pos)
    decided=sum(pred(r) is not None for r in rows)
    docs=defaultdict(list); groups=defaultdict(list)
    for r in rows: docs[r['document']].append(r); groups[r['group']].append(r)
    human_docs=[v for v in docs.values() if all(r['label']==0 for r in v)]
    # Only independently sampled all-human groups are valid for group-level CI.
    human_groups=[v for v in groups.values() if all(r['label']==0 for r in v)]
    d_fp=sum(any(pred(r)==1 for r in v) for v in human_docs)
    g_fp=sum(any(pred(r)==1 for r in v) for v in human_groups)
    rate=lambda a,b: a/b if b else None
    scored=[r for r in rows if r['score'] is not None]
    return {'sentences':len(rows),'ai_recall':rate(tp,len(pos)),'human_fpr':rate(fp,len(neg)),
            'precision':rate(tp,tp+fp),
            'ai_f1':rate(2*tp, len(pos)+tp+fp),
            'human_precision':rate(tn,tn+fn),
            'human_recall':rate(tn,len(neg)),
            'human_f1':rate(2*tn,len(neg)+tn+fn),
            'coverage':rate(decided,len(rows)),
            'ai_coverage':rate(sum(pred(r) is not None for r in pos),len(pos)),
            'human_coverage':rate(sum(pred(r) is not None for r in neg),len(neg)),
            'ai_abstain':sum(pred(r) is None for r in pos),'human_abstain':sum(pred(r) is None for r in neg),
            'human_documents':len(human_docs),'human_documents_flagged':d_fp,'human_document_any_flag_rate':rate(d_fp,len(human_docs)),
            'all_human_groups':len(human_groups),'human_groups_flagged':g_fp,
            'human_group_any_flag_rate':rate(g_fp,len(human_groups)),
            'human_group_upper95_if_independent':upper95(g_fp,len(human_groups)) if human_groups else None,
            'brier_scored_only':rate(sum((r['score']-r['label'])**2 for r in scored),len(scored)),
            'scored_coverage':rate(len(scored),len(rows))}


def select_high(calibration_rows, *, low, max_group_fpr=.01, min_groups=100, min_ai_coverage=.5):
    """Development calibration only. FPR point estimate, not an approval/CI gate.
    Candidate grid is finite; independent prospective evaluation still required.
    Returns None when no useful threshold clears the constraints.
    """
    validate_rows(calibration_rows)
    best=None
    for high in sorted({i/200 for i in range(1,201) if i/200>low}):
        if high<=low: continue
        m=evaluate(calibration_rows,low,high)
        if m['all_human_groups']<min_groups or m['human_group_any_flag_rate']>max_group_fpr: continue
        if m['ai_coverage'] is None or m['ai_coverage']<min_ai_coverage or not m['ai_recall']: continue
        rank=(m['ai_recall'], -m['human_group_any_flag_rate'], high)
        if best is None or rank>best[0]: best=(rank,high,m)
    return None if best is None else {'high':best[1],'metrics':best[2],'status':'calibration_only'}


def span_overlap(gold, predicted):
    """Character overlap and exact boundary matches for one source snapshot.

    Both inputs are lists of half-open codepoint pairs for positive spans only.
    Merge adjacent ranges so contiguous positive sentences count as a region.
    """
    def regions(spans):
        merged = []
        for start, end in sorted(spans):
            if type(start) is not int or type(end) is not int or not 0 <= start < end:
                raise ValueError("Invalid source span")
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        return merged

    gold, predicted = regions(gold), regions(predicted)
    shared = 0
    j = 0
    for start, end in gold:
        while j < len(predicted) and predicted[j][1] <= start:
            j += 1
        k = j
        while k < len(predicted) and predicted[k][0] < end:
            left, right = predicted[k]
            shared += max(0, min(end, right) - max(start, left))
            k += 1
    total = sum(end - start for start, end in gold + predicted)
    gold_bounds = {(start, "start") for start, _ in gold} | {(end, "end") for _, end in gold}
    predicted_bounds = {(start, "start") for start, _ in predicted} | {(end, "end") for _, end in predicted}
    hits = len(gold_bounds & predicted_bounds)
    return {
        "intersection_characters": shared,
        "union_characters": total - shared,
        "iou": shared / (total - shared) if total else None,
        "span_f1": 2 * shared / total if total else None,
        "exact_boundary_precision": hits / len(predicted_bounds) if predicted_bounds else None,
        "exact_boundary_recall": hits / len(gold_bounds) if gold_bounds else None,
    }
