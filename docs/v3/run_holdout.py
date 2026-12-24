import sys,warnings,json,hashlib,time; warnings.filterwarnings('ignore'); sys.path.insert(0,'/home/claude/midas')
import numpy as np,pandas as pd
from midas.v3 import research as R, ml as M; from midas.v3.registry import Registry
import os; os.makedirs('/home/claude/v3data',exist_ok=True); g=Registry('/home/claude/v3data/learning.db')
T=lambda s:pd.Timestamp(s,tz='UTC').timestamp()
from sklearn.ensemble import IsolationForest
o=pd.read_parquet('/home/claude/data/opps.parquet'); o=o[(o.asset=='BTC')&o.passed&o.sid.isin(list('BCDG'))&o.g0.notna()]; iso=[]
for k in range(2019,2026):
    a=o[o.x0<T(f'{k}-01-01')-4*86400]; b=o[(o.t>=T(f'{k}-01-01'))&(o.t<T(f'{k+1}-01-01'))]; F=a[M.FEAT].median(); i=IsolationForest(n_estimators=200,random_state=0,n_jobs=2).fit(a[M.FEAT].fillna(F)); iso.append(pd.DataFrame(dict(s=pd.Series(i.score_samples(b[M.FEAT].fillna(F))).rank(pct=True).values,g=b.g0.values)))
I=pd.concat(iso); print('Iso weird10 %.1f rest %.1f'%(I.g[I.s<.1].mean()*1e4,I.g[I.s>=.1].mean()*1e4))
d=pd.read_parquet('/home/claude/data/BTC.parquet'); dev=d[(d.timestamp<T('2025-07-01'))&(d.timestamp>=T('2017-06-01'))]
# LSTM on hourly bars, 4h horizon
import torch; torch.set_num_threads(2); torch.manual_seed(0)
h=dev.assign(k=dev.timestamp//3600).groupby('k').agg(o=('open','first'),h=('high','max'),l=('low','min'),c=('close','last'),v=('volume','sum')); r=np.log(h.c).diff().fillna(0).values; rv=(np.log(h.h/h.l)).values; lv=np.log(h.v+1).values; lv=lv-pd.Series(lv).rolling(168,min_periods=1).mean().values
S=np.stack([r*100,rv*100,lv],1).astype('f4'); fw=np.full(len(r),np.nan); fw[:-4]=h.c.values[4:]/h.c.values[:-4]-1; ts=(h.index.values+1)*3600; L=48; pr=np.full(len(r),np.nan)
for y in range(2019,2026):
    a=np.flatnonzero((ts+4*3600<T(f'{y}-01-01'))&(np.arange(len(r))>=L)&~np.isnan(fw)); b=np.flatnonzero((ts>=T(f'{y}-01-01'))&(ts<T(f'{y+1}-01-01'))&~np.isnan(fw))
    if not len(b): continue
    net=torch.nn.LSTM(3,24,batch_first=True); hd=torch.nn.Linear(24,1); op=torch.optim.AdamW([*net.parameters(),*hd.parameters()],1e-3,weight_decay=1e-2); get=lambda i:torch.from_numpy(S[i[:,None]+np.arange(-L+1,1)]); yy=np.clip(fw[a]*100,-5,5).astype('f4'); rg=np.random.default_rng(0)
    for ep in range(3):
        q=rg.permutation(len(a))
        for i in range(0,len(q),512): j=q[i:i+512]; ls=torch.nn.functional.huber_loss(hd(net(get(a[j]))[0][:,-1])[:,0],torch.from_numpy(yy[j])); op.zero_grad(); ls.backward(); op.step()
    with torch.no_grad(): pr[b]=np.concatenate([hd(net(get(b[i:i+4096]))[0][:,-1])[:,0].numpy() for i in range(0,len(b),4096)])
k=~np.isnan(pr)&~np.isnan(fw); q=np.argsort(-pr[k]); print('LSTM 4h rankIC %.3f top10%% gross %.1f all %.1f'%(pd.Series(pr[k]).corr(pd.Series(fw[k]),method='spearman'),fw[k][q[:k.sum()//10]].mean()*1e4,fw[k].mean()*1e4))
# pre-registration then single holdout look
plan=dict(rule='Daily BTC close above its 28/50/100/200-day mean; weight = share of the four that are true; act next day',cost_per_side_bps=12,cap='also shown at 25% maximum position (existing MIDAS limit)',holdout='2025-07-01..2026-12-22',judge='net return and drawdown vs holding BTC and vs cash; no parameter changes after opening')
g.experiment('PREREGISTRATION slow trend ensemble',plan,{'status':'registered before holdout was read'},0)
def run(d,a,b,cost=.0012,cap=1.0):
    c=d[d.timestamp<b].assign(k=lambda x:x.timestamp//86400).groupby('k').close.last(); w=sum((c>c.rolling(n).mean()).astype(float) for n in (28,50,100,200))/4*cap; w=w.shift(1); q=(w*c.pct_change()-w.diff().abs()*cost); m=q.index>=a//86400; q=q[m].fillna(0); hd=c.pct_change()[m].fillna(0); return q,hd,w[m]
def st(r): e=(1+r).cumprod(); dn=r[r<0].std(); return dict(total_pct=round((e.iloc[-1]-1)*100,1),cagr_pct=round((e.iloc[-1]**(365/len(r))-1)*100,1),sharpe=round(r.mean()/r.std()*365**.5,2) if r.std() else 0,sortino=round(r.mean()/dn*365**.5,2) if dn else 0,maxdd_pct=round((1-e/np.maximum(e.cummax(),1)).max()*100,1))
res={}
for nm,a,b in (('dev 2019-01..2025-06',T('2019-01-01'),T('2025-07-01')),('HOLDOUT 2025-07..2026-12',T('2025-07-01'),T('2026-12-23'))):
    for cn,c,cap in (('base',.0012,1),('2x cost',.0024,1),('25% cap',.0012,.25),('25% cap 2x',.0024,.25)):
        q,hd,w=run(d,a,b,c,cap); res[f'{nm} {cn}']=st(q)
    res[f'{nm} hold']=st(hd); res[f'{nm} exposure']=round(w.mean()/.25,2); res[f'{nm} changes']=int((w.diff().abs()>0).sum()); res[f'{nm} turnover']=round(w.diff().abs().sum()/.25,1)
    q,hd,w=run(d,a,b); rng=np.random.default_rng(0); n=len(q); B=30; e=(q-hd*0).values; bs=[]
    for _ in range(3000): i=(rng.integers(0,n,(n//B+1,1))+np.arange(B)).ravel()[:n]%n; z=e[i]; bs.append(z.mean()/z.std()*365**.5)
    res[f'{nm} sharpe CI']=[round(v,2) for v in np.percentile(bs,[2.5,97.5])]
    # placebo: same exposure path, randomly shifted in time
    pl=[st(pd.Series(np.roll((w/.25).fillna(0).values,s)*hd.values))['total_pct'] for s in rng.integers(30,n-30,500)]; res[f'{nm} beats time-shifted copies pct']=round(np.mean(np.array(pl)<res[f'{nm} base']['total_pct'])*100)
for k,v in res.items(): print(k,v)
g.experiment('HOLDOUT slow trend ensemble (opened once)',plan,res,1); json.dump(res,open('/home/claude/v3data/trend.json','w'),default=str)
print(d.tail(1).to_string())
