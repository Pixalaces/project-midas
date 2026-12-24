"""Walk-forward model benchmark. One fixed, untuned configuration per model, so results are not the best of many tries."""
import numpy as np
import pandas as pd

from .research import FEAT

COST, EMBARGO = 0.0020, 4 * 86400        # longest hold is 72h, so 4 days separates training outcomes from the test year


def models():
    from catboost import CatBoostClassifier
    from lightgbm import LGBMClassifier
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline as P
    from sklearn.preprocessing import QuantileTransformer
    from xgboost import XGBClassifier
    q = lambda: (SimpleImputer(strategy="median"), QuantileTransformer(output_distribution="normal", n_quantiles=200, random_state=0))
    return {"Logistic regression": P(*q(), LogisticRegression(C=0.05, max_iter=500)),
            "Random forest": P(SimpleImputer(strategy="median"), RandomForestClassifier(300, max_depth=7, min_samples_leaf=100, n_jobs=2, random_state=0)),
            "XGBoost": XGBClassifier(n_estimators=250, max_depth=4, learning_rate=.03, subsample=.7, colsample_bytree=.6, min_child_weight=60, n_jobs=2, random_state=0),
            "LightGBM": LGBMClassifier(n_estimators=250, num_leaves=15, learning_rate=.03, subsample=.7, subsample_freq=1, colsample_bytree=.6, min_child_samples=150, n_jobs=2, random_state=0, verbose=-1),
            "CatBoost": CatBoostClassifier(iterations=300, depth=5, learning_rate=.04, l2_leaf_reg=10, thread_count=2, random_seed=0, verbose=0, allow_writing_files=False),
            "Neural network": P(*q(), MLPClassifier((32, 16), alpha=1.0, early_stopping=True, random_state=0, max_iter=60))}


def matrix(d):
    X = d[FEAT].copy()
    for s in "BCDG": X["is_" + s] = (d.sid == s).astype(float)
    return X.astype(float)


def folds(d, years, col="x0"):
    y = pd.to_datetime(d.t, unit="s").dt.year.to_numpy()
    for k in years:
        t0 = pd.Timestamp(f"{k}-01-01", tz="UTC").timestamp()
        yield k, np.flatnonzero(d[col].to_numpy() < t0 - EMBARGO), np.flatnonzero(y == k)     # training outcomes must be finished before the gap


def oos(d, make, years):
    """Out-of-sample probability of a net win for every test-year row, plus the training-set average win and loss for expected value."""
    X, y, g = matrix(d), (d.g0 > COST).astype(int).to_numpy(), d.g0.to_numpy(); p = np.full(len(d), np.nan); ev = p.copy(); base = p.copy()
    for _, tr, te in folds(d, years):
        tr = tr[~np.isnan(g[tr])]; m = make(); m.fit(X.iloc[tr], y[tr]); p[te] = m.predict_proba(X.iloc[te])[:, 1]; base[te] = y[tr].mean()
        for s in d.sid.unique():
            a = tr[d.sid.to_numpy()[tr] == s]; b = te[d.sid.to_numpy()[te] == s]; w, l = g[a][y[a] == 1].mean(), -g[a][y[a] == 0].mean()
            ev[b] = p[b] * w - (1 - p[b]) * l - COST        # costs deducted exactly once
    return p, ev, base
