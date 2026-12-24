import sys,time,warnings; warnings.filterwarnings('ignore'); sys.path.insert(0,'/home/claude/midas')
import numpy as np,pandas as pd
from sklearn.metrics import roc_auc_score as auc,brier_score_loss as br,log_loss
from midas.v3 import research as R, ml as M
x=pd.read_parquet('/home/claude/data/opps.parquet'); d=x[x.passed&x.sid.isin(list('BCDG'))&x.g0.notna()].sort_values('t').reset_index(drop=True); Y=range(2019,2026)
def ci(v,w,n=2000):
    g=pd.DataFrame(dict(v=v,w=w)).groupby('w').v.agg(['sum','size']).to_numpy(); r=np.random.default_rng(1); i=r.integers(0,len(g),(n,len(g))); return np.percentile(g[i,0].sum(1)/g[i,1].sum(1),[2.5,97.5])*1e4
btc=(d.asset=='BTC').to_numpy(); y=(d.g0>.002).astype(int).to_numpy(); P={}
print('rows',len(d),'btc',btc.sum(),'weeks',(d.t//604800).nunique(),'base rate',y.mean())
ov=d.sort_values('t'); print('mean concurrent open outcomes (BTC)', (lambda q: (q.x0-q.t).sum()/(q.t.max()-q.t.min()))(d[btc]))
for n,mk in M.models().items():
    t0=time.time(); p,ev,base=M.oos(d,lambda n=n:M.models()[n],Y); P[n]=(p,ev); k=~np.isnan(p)&btc
    r=np.argsort(-p[k]); g=d.g0.to_numpy()[k]; top=g[r[:len(r)//10]]; sel=k&(ev>0); a=R.account(d[sel]) if sel.sum() else d[:0]
    c=ci(a.g0.to_numpy()-.002,(a.t//604800).to_numpy()) if len(a)>20 else (np.nan,np.nan)
    print(f"{n:20s} AUC {auc(y[k],p[k]):.3f} Brier {br(y[k],p[k]):.4f} base {br(y[k],base[k]):.4f} LL {log_loss(y[k],p[k]):.4f}/{log_loss(y[k],base[k]):.4f} | top10% gross {top.mean()*1e4:.1f} | EV>0 taken n={len(a)} net {(a.g0-.002).mean()*1e4 if len(a) else 0:.1f} CI[{c[0]:.1f},{c[1]:.1f}] {time.time()-t0:.0f}s",flush=True)
k=~np.isnan(P['LightGBM'][0])&btc; p=P['LightGBM'][0][k]; q=pd.qcut(p,10,labels=False); print('LGBM reliability pred/actual/gross',[(round(p[q==i].mean(),3),round(y[k][q==i].mean(),3),round(d.g0.to_numpy()[k][q==i].mean()*1e4,1)) for i in range(10)])
print('by year AUC',{yr:round(auc(y[k][m],p[m]),3) for yr in Y if (m:=(pd.to_datetime(d.t[k],unit='s').dt.year==yr).to_numpy()).sum()>50})
print('AUC of single feature costrisk', auc(y[k],-d.costrisk[k]), 'atr5', auc(y[k],d.atr5[k].fillna(0)))
pd.DataFrame(dict(t=d.t,asset=d.asset,sid=d.sid,g0=d.g0,**{n:v[0] for n,v in P.items()},**{n+'_ev':v[1] for n,v in P.items()})).to_parquet('/home/claude/data/pred.parquet')
# importance + ablation
from lightgbm import LGBMClassifier,LGBMRegressor
m=M.models()['LightGBM']; X=M.matrix(d); tr=np.flatnonzero(d.x0<pd.Timestamp('2024-01-01').timestamp()-M.EMBARGO); te=np.flatnonzero((d.t>=pd.Timestamp('2024-01-01').timestamp())&btc); m.fit(X.iloc[tr],y[tr]); c=m.predict(X.iloc[te],pred_contrib=True)[:,:-1]
print('SHAP mean abs',pd.Series(np.abs(c).mean(0),X.columns).sort_values(ascending=False).head(8).round(3).to_dict()); a0=auc(y[te],m.predict_proba(X.iloc[te])[:,1])
G=dict(cost_and_volatility=['atr5','atr60','costrisk','rr','volratio','volpct'],returns=[c for c in X if c.startswith('ret')]+['accel','run5','ext60'],volume=['vr1','vr5','vr60'],trend=['d_ema5','d_ema60','d_vwap','sp5','sp60','sp240','hist15','tr7','pos24'])
print('ablation AUC full',round(a0,3),{n:round(auc(y[te],M.models()['LightGBM'].fit(X.drop(columns=f).iloc[tr],y[tr]).predict_proba(X.drop(columns=f).iloc[te])[:,1]),3) for n,f in G.items()})
# horizons on a neutral grid (random entry times), BTC
z=x[(x.sid=='Z')&(x.asset=='BTC')].reset_index(drop=True); XZ=z[M.FEAT].astype(float); yr=pd.to_datetime(z.t,unit='s').dt.year
print('grid n',len(z))
for h in (1,5,15,30,60,240,1440):
    f=z[f'f{h}'].to_numpy(); pr=np.full(len(z),np.nan)
    for k in Y:
        t0=pd.Timestamp(f'{k}-01-01').timestamp(); a=(z.t+h*60+3600<t0).to_numpy()&~np.isnan(f); b=(yr==k).to_numpy(); lim=np.nanpercentile(np.abs(f[a]),99)
        pr[b]=LGBMRegressor(n_estimators=200,num_leaves=15,learning_rate=.03,min_child_samples=100,subsample=.7,subsample_freq=1,colsample_bytree=.6,n_jobs=2,random_state=0,verbose=-1).fit(XZ[a],np.clip(f[a],-lim,lim)).predict(XZ[b])
    k=~np.isnan(pr)&~np.isnan(f); r=np.argsort(-pr[k]); t=f[k][r[:k.sum()//10]]; c=ci(t,(z.t.to_numpy()[k][r[:k.sum()//10]]//604800)); print(f"{h}m typical |move| {np.median(np.abs(f[k]))*1e4:.1f} rankIC {pd.Series(pr[k]).corr(pd.Series(f[k]),method='spearman'):.3f} all {f[k].mean()*1e4:.1f} top10% gross {t.mean()*1e4:.1f} CI[{c[0]:.1f},{c[1]:.1f}] predicted>cost: n={(pr[k]>.002).sum()} gross={(f[k][pr[k]>.002]).mean()*1e4 if (pr[k]>.002).any() else float('nan'):.1f}",flush=True)
