import sys,warnings,json,pickle; warnings.filterwarnings('ignore'); sys.path.insert(0,'/home/claude/midas')
import numpy as np,pandas as pd
from hmmlearn.hmm import GaussianHMM
from lightgbm import LGBMRegressor
from midas.v3 import research as R, ml as M; from midas.v3.registry import Registry
import hashlib,os
T=lambda s:pd.Timestamp(s,tz='UTC').timestamp(); g=Registry('/home/claude/v3data/learning.db'); D='/home/claude/data/'
o=pd.read_parquet(D+'opps.parquet'); b_=pd.read_parquet(D+'BTC.parquet'); b_=b_[b_.timestamp<T('2025-07-01')]; day=b_.assign(k=b_.timestamp//86400).groupby('k').agg(c=('close','last'),v=('volume','sum')); dr=day.c.pct_change()
q=o[(o.asset=='BTC')&o.passed&o.sid.isin(list('BCDG'))&o.g0.notna()]; dv=pd.DataFrame(dict(r=dr,v=dr.rolling(7).std())).dropna(); dv=dv[dv.index>=T('2017-01-01')//86400]; res=[]
for k in range(2019,2026):
    c=int(T(f'{k}-01-01')//86400); tr=dv[dv.index<c-4]; mu,sd=tr.mean(),tr.std(); m=GaussianHMM(3,'diag',n_iter=100,random_state=0).fit(((tr-mu)/sd).values); seq=dv[dv.index<c+366]; z=((seq-mu)/sd).values
    st=pd.Series({seq.index[i]:m.predict(z[max(0,i-250):i+1])[-1] for i in range(len(z)) if seq.index[i]>=c-2}); s0=pd.Series(m.predict(z[:len(tr)]),tr.index)
    a=q[q.x0<(c-4)*86400]; w=q[(q.t>=c*86400)&(q.t<T(f'{k+1}-01-01'))]; best=a.g0.groupby(s0.reindex((a.t//86400-1).astype(int)).values).mean().idxmax(); res.append(w.g0[st.reindex((w.t//86400-1).astype(int)).values==best])
v=pd.concat(res); hm=round(v.mean()*1e4,1); print('HMM n',len(v),'gross',hm)
# datasets, observations, model
for a in ('BTC','ETH','XRP','LTC','EOS','IOT','NEO'):
    f=D+a+'.parquet'; x=pd.read_parquet(f,columns=['timestamp']); g.con.execute('insert or replace into datasets values(?,?,?,?,?,?,?,?,?,?)',(a+'-1m',0,'Bitstamp via ff137/bitstamp-btcusd-minute-data' if a=='BTC' else 'Bitfinex via Zombie-3000/Bitfinex-historical-data',a,float(x.timestamp.min()),float(x.timestamp.max()),len(x),hashlib.sha256(open(f,'rb').read()).hexdigest(),'development to 2025-06, holdout after' if a=='BTC' else 'development',''))
p=o[o.passed&o.g0.notna()]; n=0; nn=lambda z:None if pd.isna(z) else float(z)
F=p[M.FEAT].round(5).to_dict('records')
rows=[dict(source='research',asset=r.asset,strategy=r.sid,ts=float(r.t),kind='hypothetical',decision='passed cost rules',features=json.dumps(f),feature_version='f1',regime='strong down' if r.tr7<-1 else 'strong up' if r.tr7>1 else 'other',outcome_gross=r.g0,outcome_net=r.g0-.002,exit_ts=nn(r.x0),mfe_r=nn(r.mfe),mae_r=nn(r.mae),reason=str(int(r.why)),quality='ok',usable='train' if r.t<T('2025-07-01') else 'holdout',strategy_version='v1') for r,f in zip(p.itertuples(),F)]
print('added',g.add(rows))
W=dict(S='stop',T='trailing stop',M='momentum faded',L='below breakout',X='time limit',G='target'); L=[]
for l in open('/home/claude/rca/t.txt'):
    P,s,a,b,gr,fe,r,mf,w=l.split(); L.append(dict(source='live-18h',asset=s,strategy=P,ts=1798000000.0+int(a),kind='executed',decision='BUY',outcome_gross=float(gr),outcome_net=float(gr)-float(fe),exit_ts=1798000000.0+int(b),mfe_r=float(mf),reason=W[w],quality='entry features not recorded',usable='diagnostic only',strategy_version='v1.0.0'))
print('live',g.add(L),'again',g.add(L)); g.con.commit()
x=pd.read_parquet(D+'grid.parquet'); f=x.f240.to_numpy(); a=~np.isnan(f); lim=np.nanpercentile(np.abs(f),99); md=LGBMRegressor(n_estimators=200,num_leaves=15,learning_rate=.03,min_child_samples=500,subsample=.7,subsample_freq=1,colsample_bytree=.6,n_jobs=2,random_state=0,verbose=-1).fit(x[M.FEAT].astype(float)[a],np.clip(f[a],-lim,lim))
g.con.execute('insert or replace into models values(?,?,?,?,?,?,?,?,?)',('lgbm-4h-f1',0,'LightGBM regressor, 4h return','BTC-1m',json.dumps(M.FEAT),'fixed','candidate',json.dumps(dict(gross_bps=17.3,net_bps=-2.7,breakeven_bps=17.3)),pickle.dumps(md))); g.con.commit()
for nm,k,r in (('base strategies BTC and 6 altcoins',10,'none positive after 20 bps'),('exit rules',40,'none positive after costs; best trend trail-only 5.9 bps gross'),('cooldown after loss 0/30/60/120',20,'no improvement'),('price extension quartiles',16,'no consistent effect'),('regime tables',40,'none reliably positive after costs in both datasets'),('six classifiers + EV filter',6,'AUC .545-.549, all net negative'),('feature ablation',4,'no group essential'),('seven horizons',7,'4h and 24h leads'),('4h/24h stress, 3 seeds each',6,'4h beats random, net -2.7; 24h not distinguishable'),('moving average windows',4,'all lower drawdown than holding'),('HMM regimes',1,hm),('isolation forest',1,'unusual trades -7.6 vs 1.7'),('LSTM 4h',1,'rank IC .050, top decile 10.0')): g.experiment(nm,{'fixed in advance':False,'logged':'after the results were seen'},{'summary':r},k)
print('trials',g.trials(),'chain ok',g.verify(),g.con.execute('select source,usable,count(*) from observations group by 1,2').fetchall(),os.path.getsize('/home/claude/v3data/learning.db')/1e6)
# effective size: weeks, and concurrency
z=p[(p.asset=='BTC')&p.sid.isin(list('BCDG'))]; acc=R.account(z); print('raw BTC signals',len(z),'taken',len(acc),'distinct hours',(acc.t//14400).nunique(),'4h blocks; weeks',(acc.t//604800).nunique())
# capacity: square-root impact on BTC daily volume of ONE exchange (Bitstamp)
u=day[day.index>=T('2024-07-01')//86400]; adv=(u.c*u.v).median(); s=dr[u.index].std(); print('ADV $m',adv/1e6)
for E in (1e4,5e4,1e5,5e5,1e6):
    Q=E*.25; day_i=s*(Q/adv)**.5*1e4; Q2=E*.25; mn=s*(Q2/(adv))**.5*1e4; print(int(E),'25%% order $%d impact one-way bps %.1f'%(Q,day_i),'trend step (6.25%% of equity) %.1f'%(s*(E*.0625/adv)**.5*1e4))
