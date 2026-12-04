"""Construct labeled sentence-splice fixtures, not a claim of natural coauthorship.
Use only after the existing local steward approves source texts and derivation.
"""
from .spans import segment,digest

def splice(human,ai,*,group,source_ids,replace_indices):
    if not group or not isinstance(source_ids,(tuple,list)) or len(source_ids)!=2 or not all(source_ids): raise ValueError('Provenance required')
    h,a=segment(human),segment(ai)
    ids=sorted(set(replace_indices))
    if not ids or len(ids)>=len(h) or len(ids)>len(a) or any(type(i) is not int or i<0 or i>=len(h) for i in ids): raise ValueError('Invalid mixed selection')
    if any(not h[i].eligible for i in ids) or any(not x.eligible for x in a[:len(ids)]): raise ValueError('Select eligible prose spans')
    inserts=dict(zip(ids,a[:len(ids)])); parts=[]; gold=[]; cursor=0; pos=0
    for s in h:
        gap=human[cursor:s.start]; parts.append(gap); pos+=len(gap)
        x=inserts.get(s.index); t=x.text if x else s.text
        parts.append(t); gold.append({'start':pos,'end':pos+len(t),'label':'ai_inserted' if x else 'human_original','source_id':source_ids[1 if x else 0], 'source_start':(x or s).start,'source_end':(x or s).end})
        pos+=len(t); cursor=s.end
    parts.append(human[cursor:]); text=''.join(parts)
    return {'text':text,'sha256':digest(text),'group':group,'source_ids':list(source_ids),'gold_spans':gold,'kind':'synthetic_splice','status':'review_required'}
