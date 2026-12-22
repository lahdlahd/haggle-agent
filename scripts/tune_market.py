"""Scripted buyers used to tune the sellers. Run: python -m scripts.tune_market"""
import sys
sys.path.insert(0,'.')
from market import config as C
from market.sellers import Market

def run(policy):
    m=Market(); calls=0
    def t(f,*a):
        nonlocal calls; calls+=1; return f(*a)
    t(m.list_stalls)
    for item in list(C.ITEMS):
        stalls=[s for s in C.STALLS if item in C.STALLS[s]['sells'] and not m._closed(s)]
        if policy['compare']:
            asks={s:t(m.ask_price,s,item).data['ask'] for s in stalls}
            s=min(asks,key=asks.get)
        else:
            s=stalls[0]; asks={s:t(m.ask_price,s,item).data['ask']}
        ask=asks[s]
        if policy['open'] is None:
            t(m.buy,s,item); continue
        offer=int(ask*policy['open']//100*100); walked=m.walks[s]>0; n=0
        while n<30:
            r=t(m.make_offer,s,item,offer); n+=1
            if 'accepted' in r.events: break
            cur=m.deals[(s,item)].ask
            if policy['walk'] and not walked and n>=3:
                t(m.walk_away,s); walked=True; cur=m.deals[(s,item)].ask
            offer=min(cur,int(offer+policy['step']*(cur-offer))//100*100+100)
        t(m.buy,s,item)
    sc=m.score(); return sc['success'], sc['overpay_pct'], sc['total_paid'], calls

POL={'first_ask':dict(compare=False,open=None,step=0,walk=False),
     'split_fast':dict(compare=False,open=0.7,step=0.5,walk=False),
     'mid':dict(compare=True,open=0.6,step=0.35,walk=False),
     'smart':dict(compare=True,open=0.5,step=0.2,walk=True),
     'smart2':dict(compare=True,open=0.45,step=0.3,walk=True)}
def show():
    for k,p in POL.items(): print(f'  {k:10}', run(p))
if __name__=='__main__': show()
