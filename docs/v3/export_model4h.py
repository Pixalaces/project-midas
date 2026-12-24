import sys,json; sys.path.insert(0,'/home/claude/midas')
import numpy as np,pandas as pd
from lightgbm import LGBMRegressor
from midas.v3 import ml as M, signal4h as S, research as R
from midas.v3.registry import Registry
T=lambda s:pd.Timestamp(s,tz='UTC').timestamp(); x=pd.read_parquet('/home/claude/data/grid.parquet'); X=x[M.FEAT].astype(float); f=x.f240.to_numpy(); a=~np.isnan(f)&(x.t<T('2025-07-01')-5*3600).to_numpy(); lim=np.nanpercentile(np.abs(f[a]),99)
m=LGBMRegressor(n_estimators=200,num_leaves=15,learning_rate=.03,min_child_samples=500,subsample=.7,subsample_freq=1,colsample_bytree=.6,n_jobs=2,random_state=0,verbose=-1).fit(X[a],np.clip(f[a],-lim,lim)); p=m.predict(X[a]); th=float(np.quantile(p,.9))
def tr(n):
    if 'leaf_value' in n: return n['leaf_value']
    assert n['decision_type']=='<=' ; mt=n['missing_type']; dl=n['default_left'] if mt=='NaN' else (0.0<=n['threshold'])
    return [n['split_feature'],n['threshold'],bool(dl),tr(n['left_child']),tr(n['right_child'])]
d=dict(features=M.FEAT,threshold=th,trained_to='2025-06-30',trees=[tr(t['tree_structure']) for t in m.booster_.dump_model()['tree_info']]); json.dump(d,open('/home/claude/midas/midas/v3/model4h.json','w'),separators=(',',':'))
S._M=d; ix=np.random.default_rng(0).choice(np.flatnonzero(a),3000); q=np.array([S.predict(dict(zip(M.FEAT,r)),d) for r in X.iloc[ix].to_numpy()]); print('model parity max diff',np.abs(q-m.predict(X.iloc[ix])).max(),'threshold bp',th*1e4)
# feature parity on real data
b=pd.read_parquet('/home/claude/data/BTC.parquet'); b=b[(b.timestamp>=T('2024-06-01'))&(b.timestamp<T('2025-03-01'))].drop_duplicates('timestamp').set_index('timestamp'); idx=np.arange(int(b.index[0]),int(b.index[-1])+60,60); b=b.reindex(idx); b['close']=b.close.ffill(); 
for c in ('open','high','low'): b[c]=b[c].fillna(b.close)
b['volume']=b.volume.fillna(0); v=[idx]+[b[c].to_numpy(float) for c in ('open','high','low','close','volume')]; z=R.build(*v,rate=1/6,seed=3); z=z[z.sid=='Z'].reset_index(drop=True); z=z[(z.t%1800==0)&(z.t>z.t.max()-86400*60)].reset_index(drop=True); print('checks',len(z))
A={y:R.tf(v[0],*v[1:],k) for y,k in (('1m',1),('5m',5),('15m',15),('1h',60),('4h',240),('1d',1440))}; err={k:0 for k in M.FEAT}; pd_=[];n=0
for r in z.iloc[::4].to_dict('records'):
    now=int(r['t'])*1000; k={}
    for y,q in A.items():
        e=np.searchsorted(q['close_t'],r['t'],'right'); s=max(0,e-(1500 if y=='1m' else 200 if y=='1d' else 1000)); k[y]=[(int(q['t'][i])*1000,*(float(q[c][i]) for c in ('o','h','l','c','v'))) for i in range(s,e)]
    g=S.features(k,now); n+=1
    for c in M.FEAT:
        u,w=g[c],r[c]
        if u is None or w!=w: continue
        err[c]=max(err[c],abs(u-w))
    pd_.append((S.predict(g,d),S.predict(r,d)))
P=np.array(pd_); print('n',n,'worst features',sorted(err.items(),key=lambda t:-t[1])[:6]); print('pred corr',np.corrcoef(P.T)[0,1],'same decision',np.mean((P[:,0]>th)==(P[:,1]>th)),'signals',(P[:,1]>th).mean())
