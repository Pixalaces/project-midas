import sys; sys.path.insert(0,'/home/claude/midas')
import numpy as np,pandas as pd
from midas.v3 import research as R
x=pd.read_parquet('/home/claude/data/opps.parquet'); x=x[x.passed].reset_index(drop=True)
def boot(v,wk,n=1000):
    g=pd.DataFrame(dict(v=v,w=wk)).groupby('w').v.agg(['sum','size']).to_numpy(); r=np.random.default_rng(1); i=r.integers(0,len(g),(n,len(g))); m=g[i,0].sum(1)/g[i,1].sum(1); return np.percentile(m,[2.5,97.5])*1e4
print('BASE: gross/net bps per trade; breakeven = gross round-trip cost')
A={}
for name,sub in (('BTC 2018-Jun25',x[x.asset=='BTC']),('6 alts 2018-19',x[x.asset!='BTC'])):
    a=R.account(sub); A[name]=a; yrs=pd.to_datetime(a.t,unit='s')
    for s in 'BCDGZ':
        z=a[a.sid==s]; g=z.g0; lo,hi=boot(g.to_numpy(),(z.t//604800).to_numpy()); n=g-.002; pf=n[n>0].sum()/-n[n<0].sum()
        print(f"{name} {s} n={len(z)} win={(n>0).mean():.0%} gross={g.mean()*1e4:.1f} CI[{lo:.1f},{hi:.1f}] net={n.mean()*1e4:.1f} PF={pf:.2f} | 1.5x {(g-.003).mean()*1e4:.1f} 2x {(g-.004).mean()*1e4:.1f}")
    print(a.assign(y=yrs.dt.year).pivot_table(index='y',columns='sid',values='g0',aggfunc='mean').mul(1e4).round(1).to_string())
print('EXITS gross bps on identical signals')
a=A['BTC 2018-Jun25']; print(a.groupby('sid')[[f'g{i}' for i in range(5)]].mean().mul(1e4).round(1).to_string())
al=A['6 alts 2018-19']; print(al.groupby('sid')[[f'g{i}' for i in range(5)]].mean().mul(1e4).round(1).to_string())
print('COOLDOWN after loss: gross bps, n'); bt=x[x.asset=='BTC']
for w in (0,1800,3600,7200):
    q=R.account(bt,after_loss=w); print(w,{s:(len(q[q.sid==s]),round(q[q.sid==s].g0.mean()*1e4,1)) for s in 'BCDGZ'})
print('EXTENSION quartile gross bps (ext60)')
for n,a in A.items():
    for s in 'BC':
        z=a[a.sid==s]; print(n,s,z.groupby(pd.qcut(z.ext60,4,labels=False)).g0.mean().mul(1e4).round(1).tolist())
print('REGIME gross bps (tr7 terciles x vol)')
for n,a in A.items():
    a=a.assign(tr=np.select([a.tr7<-1,a.tr7<-.3,a.tr7<=.3,a.tr7<=1],['1 strong down','2 weak down','3 side','4 weak up'],'5 strong up'),v=np.where(a.volpct>.7,'hi',np.where(a.volpct<.3,'lo','mid')))
    print(n);print(a.pivot_table(index='tr',columns='sid',values='g0').mul(1e4).round(1).to_string());print(a.pivot_table(index='v',columns='sid',values='g0').mul(1e4).round(1).to_string())
a=A['BTC 2018-Jun25']; L=a[(a.g0-.002<=0)]; print('losers reached 1R',(L.mfe>=1).mean(), 'never 1R', (L.mfe<1).mean())
print('BE stop: winners(orig) turned worse', ((a.g0>.002)&(a.g2<a.g0-1e-4)).sum(),(a.g0>.002).sum(),'losers saved',((a.g0<=.002)&(a.g2>a.g0+1e-4)).sum())
