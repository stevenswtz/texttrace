"""Opt-in sentence baseline for approved in-memory development rows only.
The caller is responsible for verifying the source/authorization manifest before use.
No I/O, downloads, protected evaluation, or deployment is implemented here.
"""
from sklearn.pipeline import Pipeline, FeatureUnion
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.base import BaseEstimator, TransformerMixin
from .evaluation import disjoint

class Field(BaseEstimator, TransformerMixin):
    def __init__(self, key='target'): self.key=key
    def fit(self,X,y=None): return self
    def transform(self,X):
        return [r[self.key] if isinstance(r[self.key],str) else (' '.join(r[self.key]) or '[NO_CONTEXT]') for r in X]


def pipeline(context=False):
    branches=[('target_char',Pipeline([('field',Field()),('tfidf',TfidfVectorizer(analyzer='char',ngram_range=(3,5),min_df=2,max_features=30000,sublinear_tf=True))])),
              ('target_word',Pipeline([('field',Field()),('tfidf',TfidfVectorizer(ngram_range=(1,2),min_df=2,max_features=15000,sublinear_tf=True))]))]
    if context:
        for key in ('previous','next'):
            branches.append((key,Pipeline([('field',Field(key)),('tfidf',TfidfVectorizer(analyzer='char',ngram_range=(3,4),min_df=2,max_features=10000,sublinear_tf=True))])))
    return Pipeline([('features',FeatureUnion(branches)),('classifier',LogisticRegression(C=1.0,max_iter=1000,random_state=56,class_weight='balanced'))])


def fit_development(train, calibration, *, context=False):
    """Pass verified authorized rows, not a raw manifest. Expected row fields:
    group, document, sentence_id, label, score(None), target, previous(list), next(list).
    Both splits must be grouped and have both classes. Output scores are calibrated
    to the supplied development mixture only, not an authorship percentage.
    """
    disjoint(train,calibration)
    for rows in (train,calibration):
        if {r['label'] for r in rows}!={0,1}: raise ValueError('Both classes required')
        if not all(r.get('target','').strip() for r in rows): raise ValueError('Empty target')
    model=pipeline(context).fit(train,[r['label'] for r in train])
    # Separate group-disjoint logistic calibration. No threshold tuning on a test set.
    logits=model.decision_function(calibration).reshape(-1,1)
    calibrator=LogisticRegression(C=1.0,random_state=56).fit(logits,[r['label'] for r in calibration])
    return model,calibrator


def score(model,calibrator,rows):
    logits=model.decision_function(rows).reshape(-1,1)
    return calibrator.predict_proba(logits)[:,1]
