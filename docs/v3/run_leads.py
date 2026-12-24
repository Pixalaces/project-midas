import sys,warnings; warnings.filterwarnings('ignore'); sys.path.insert(0,'/home/claude/midas')
import numpy as np,pandas as pd
from lightgbm import LGBMRegressor
from midas.v3 import research as R, ml as M
T=lambda s:pd.Timestamp(s,tz='UTC').timestamp()
d=pd.read_parquet('/home/claude/data/BTC.parquet'); d=d[(d.timestamp>=T('2017-09-01'))&(d.timestamp<T('2025-07-01'))&(d.volume>0)]
x=R.build(*(d[c].to_numpy(float) for c in ('timestamp','open','high','low','close','volume')),rate=1/6,seed=11); x=x[(x.sid=='Z')&(x.t>=T('2018-01-01'))].reset_index(drop=True); x.to_parquet('/home/claude/data/grid.parquet')
print('grid',len(x)); X=x[M.FEAT].astype(float); yr=pd.to_datetime(x.t,unit='s').dt.year.to_numpy()
day=d.assign(day=d.timestamp//86400).groupby('day').close.last(); dr=day.pct_change()
def stats(r): eq=(1+r).cumprod(); return dict(cagr=round((eq.iloc[-1]**(365/len(r))-1)*100,1),sharpe=round(r.mean()/r.std()*365**.5,2) if r.std()>0 else 0,maxdd=round((1-eq/eq.cummax()).max()*100,1))
for h in (240,1440):
    f=x[f'f{h}'].to_numpy()
    for seed in (0,1,2):
        take=[];rows=[]
        for k in range(2019,2026):
            a=(x.t+h*60+3600<T(f'{k}-01-01')).to_numpy()&~np.isnan(f); b=np.flatnonzero((yr==k)&~np.isnan(f)); lim=np.nanpercentile(np.abs(f[a]),99)
            m=LGBMRegressor(n_estimators=200,num_leaves=15,learning_rate=.03,min_child_samples=500,subsample=.7,subsample_freq=1,colsample_bytree=.6,n_jobs=2,random_state=seed,verbose=-1).fit(X[a],np.clip(f[a],-lim,lim))
            th=np.quantile(m.predict(X[a]),.9); p=m.predict(X.iloc[b]); free=0; n0=len(take)
            for i,q in zip(b,p):
                if q>th and x.t[i]>=free: take.append(i); free=x.t[i]+h*60+60
            g=f[take[n0:]]; mu=np.nanmean(f[b]); rows.append((k,len(g),round(g.mean()*1e4,1) if len(g) else None,round(mu*1e4,1)))
        g=f[take]; wk=(x.t.to_numpy()[take]//(4*604800)); rng=np.random.default_rng(0); G=pd.DataFrame(dict(v=g-.002,w=wk)).groupby('w').v.agg(['sum','size']).to_numpy(); bs=[(lambda q:q[:,0].sum()/q[:,1].sum())(G[rng.integers(0,len(G),len(G))]) for _ in range(3000)]
        # matched control: same number per year, random non-overlapping-ish entries
        rn=[np.mean([f[rng.choice(np.flatnonzero((yr==k)&~np.isnan(f)),n)].mean()*n for k,n,_,_ in rows if n])*len([1 for r in rows if r[1]])/len(g) for _ in range(500)]
        dy=pd.Series(g-.002).groupby(x.t.to_numpy()[take]//86400).sum().reindex(range(int(T('2019-01-01')//86400),int(T('2025-07-01')//86400)),fill_value=0)
        print(h,'seed',seed,'n',len(g),'gross %.1f net %.1f CI[%.1f,%.1f]'%(g.mean()*1e4,g.mean()*1e4-20,*(np.percentile(bs,[2.5,97.5])*1e4)),'random matched gross mean %.1f, 95pct %.1f'%(np.mean(rn)*1e4,np.quantile(rn,.95)*1e4),stats(dy)); 
        if seed==0: print('  year,n,gross,avg all',rows)
r=dr[(dr.index>=T('2019-01-01')//86400)]; print('hold BTC',stats(r))
for w in (28,50,100,200): 
    s=(day>day.rolling(w).mean()).shift(1).astype(float); q=(s*dr-(s.diff().abs()*.001)).loc[r.index].fillna(0); print('above',w,'day average',stats(q),'switches',int(s.loc[r.index].diff().abs().sum()),{y:round(((1+q[(pd.to_datetime(q.index*86400,unit="s").year==y)]).prod()-1)*100) for y in range(2019,2026)})
print('hold by year',{y:round(((1+r[(pd.to_datetime(r.index*86400,unit="s").year==y)]).prod()-1)*100) for y in range(2019,2026)})
# HMM regimes, isolation forest
from hmmlearn.hmm import GaussianHMM; from sklearn.ensemble import IsolationForest
o=pd.read_parquet('/home/claude/data/opps.parquet'); o=o[(o.asset=='BTC')&o.passed&o.sid.isin(list('BCDG'))&o.g0.notna()]; dv=pd.DataFrame(dict(r=dr,v=dr.rolling(7).std())).dropna(); res=[];iso=[]
for k in range(2019,2026):
    c=int(T(f'{k}-01-01')//86400); tr=dv[dv.index<c-4]; mu,sd=tr.mean(),tr.std(); m=GaussianHMM(3,'diag',n_iter=100,random_state=0).fit(((tr-mu)/sd).values)
    seq=dv[dv.index<c+366]; z=((seq-mu)/sd).values; st=pd.Series([m.predict(z[max(0,i-250):i+1])[-1] if seq.index[i]>=c-1 else -1 for i in range(len(z))],seq.index); st0=pd.Series(m.predict(z[:len(tr)]),tr.index)
    a=o[o.x0<(c-4)*86400]; b=o[(o.t>=c*86400)&(o.t<T(f'{k+1}-01-01'))]; sa=st0.reindex((a.t//86400-1).astype(int)).values; e=a.g0.groupby(sa).mean(); best=e.idxmax(); sb=st.reindex((b.t//86400-1).astype(int)).values; res.append(b.g0[sb==best])
    Fm=a[M.FEAT].median(); i=IsolationForest(200,random_state=0,n_jobs=2).fit(a[M.FEAT].fillna(Fm)); s=i.score_samples(b[M.FEAT].fillna(Fm)); iso.append(pd.DataFrame(dict(s=pd.Series(s).rank(pct=True).values,g=b.g0.values)))
v=pd.concat(res); print('HMM best regime trades n',len(v),'gross bps',round(v.mean()*1e4,1)); I=pd.concat(iso); print('IsolationForest: most unusual 10%',round(I.g[I.s<.1].mean()*1e4,1),'rest',round(I.g[I.s>=.1].mean()*1e4,1))
