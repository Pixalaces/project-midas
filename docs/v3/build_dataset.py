import sys,time; sys.path.insert(0,'/home/claude/midas')
import numpy as np,pandas as pd
from midas.v3 import research as R
P='/home/claude/data/'; ts=lambda s:int(pd.Timestamp(s,tz='UTC').timestamp()); out=[]
CUT=ts('2025-07-01')
for k in ('BTC','ETH','XRP','LTC','EOS','IOT','NEO'):
    d=pd.read_parquet(P+k+'.parquet'); d=d[(d.timestamp>=ts('2017-09-01'))&(d.timestamp<CUT)]      # sealed holdout is cut here and never loaded
    if k=='BTC': d=d[d.volume>0]
    t0=time.time(); x=R.build(*(d[c].to_numpy(float) for c in ('timestamp','open','high','low','close','volume')),half=.00005 if k=='BTC' else .0003,rate=1/60)
    x['asset']=k; out.append(x); print(k,len(d),len(x),dict(x.groupby('sid').size()),round(time.time()-t0,1))
x=pd.concat(out,ignore_index=True); x=x[x.t>=ts('2018-01-01')]; x.to_parquet(P+'opps.parquet')
