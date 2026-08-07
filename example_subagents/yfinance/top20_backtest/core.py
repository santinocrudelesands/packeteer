"""Dependency-free, auditable backtest primitives."""
import csv, json, math, random, statistics
from datetime import date, timedelta
from urllib.request import Request, urlopen
from urllib.parse import quote

WINDOWS=(25,100,250)

def yahoo_chart(symbol, start, end):
    p1=int(date.fromisoformat(start).strftime('%s')); p2=int(date.fromisoformat(end).strftime('%s'))
    url=f'https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}?period1={p1}&period2={p2}&interval=1d&events=div%2Csplits'
    req=Request(url,headers={'User-Agent':'Mozilla/5.0 (research backtest; contact unavailable)'})
    with urlopen(req,timeout=30) as r: return json.loads(r.read())

def parse_chart(payload, symbol):
    r=payload['chart']['result'][0]; q=r['indicators']['quote'][0]
    adj=(r['indicators'].get('adjclose') or [{'adjclose':[None]*len(r['timestamp'])}])[0]['adjclose']
    rows=[]
    for i,ts in enumerate(r['timestamp']):
        if q['close'][i] is None: continue
        rows.append({'date':date.fromtimestamp(ts).isoformat(),'symbol':symbol,'open':q['open'][i],'high':q['high'][i],'low':q['low'][i],'close':q['close'][i],'adj_close':adj[i],'volume':q['volume'][i]})
    events=r.get('events',{})
    bydate={x['date']:x for x in rows}
    for d,v in events.get('dividends',{}).items():
        ds=date.fromtimestamp(int(d)).isoformat()
        if ds in bydate: bydate[ds]['dividend']=v['amount']
    for d,v in events.get('splits',{}).items():
        ds=date.fromtimestamp(int(d)).isoformat()
        if ds in bydate: bydate[ds]['split']=v['numerator']/v['denominator']
    return rows

def sma(xs,n): return sum(xs[-n:])/n if len(xs)>=n else None

def signal(rows, windows=WINDOWS):
    """Signal at close. It is assigned to the next row by the caller."""
    out=[]; closes=[]
    for r in rows:
        closes.append(r['adj_close'])
        mas={n:sma(closes,n) for n in windows}
        # long when fast > slow; all three are reported for audit
        out.append({'date':r['date'],'ma':mas,'long': bool(all(mas[n] is not None for n in windows) and mas[25]>mas[100] and mas[100]>mas[250])})
    return out

def synthetic(symbols, start='2015-01-02', years=10):
    random.seed(20250220); d=date.fromisoformat(start); end=d.replace(year=d.year+years); out={s:[] for s in symbols}
    levels={s:50+random.random()*150 for s in symbols}
    while d<end:
        if d.weekday()<5:
            for s in symbols:
                ret=random.gauss(.00025,.018); op=levels[s]*(1+random.gauss(0,.004)); cl=levels[s]*(1+ret); levels[s]=cl
                out[s].append({'date':d.isoformat(),'symbol':s,'open':op,'high':max(op,cl)*1.01,'low':min(op,cl)*.99,'close':cl,'adj_close':cl,'volume':1000000})
        d+=timedelta(days=1)
    return out

def write_csv(path, rows, fields):
    with open(path,'w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)

def backtest(data, variant='equal', commission=0.0005, slippage=0.0005, cap=.10, windows=WINDOWS):
    symbols=list(data); dates=sorted({r['date'] for rs in data.values() for r in rs}); by={s:{r['date']:r for r in rs} for s,rs in data.items()}
    sig={s:signal(data[s], windows) for s in symbols}; sig={s:{r['date']:r for r in v} for s,v in sig.items()}
    cash=1_000_000.; pos={}; ledger=[]; equity=[]; prev={}
    for i,d in enumerate(dates):
        if i>0:
            # orders generated using prior close signal, filled today open
            active=[s for s in symbols if sig[s].get(dates[i-1],{}).get('long') and d in by[s]]
            weights={s:1/len(active) for s in active} if active else {}
            if variant=='vol' and active:
                iv={s:1/max(1e-9,statistics.pstdev([math.log(by[s][x]['adj_close']/by[s][dates[max(0,j-1)]]['adj_close']) for j,x in enumerate(sorted(by[s])) if j>0 and j>=max(1,len(by[s])-60)])) for s in active}
                z=sum(iv.values()); weights={s:iv[s]/z for s in active}
            for s in symbols:
                p=by[s].get(d,{}).get('open'); target=min(cap,weights.get(s,0))* (cash+sum(pos.get(x,0)*by[x].get(d,by[x].get(dates[i-1],{})).get('open',0) for x in pos)) if p else 0
                old=pos.get(s,0); delta=target-old*p if p else -old*by[s].get(dates[i-1],{}).get('close',0)
                if abs(delta)>1e-8 and p:
                    shares=delta/(p*(1+slippage if delta>0 else 1-slippage)); fee=abs(delta)*commission; cash-=shares*p+fee; pos[s]=old+shares
                    ledger.append({'date':d,'symbol':s,'side':'BUY' if shares>0 else 'SELL','shares':shares,'price':p,'commission':fee,'slippage':slippage,'signal_date':dates[i-1]})
        val=cash+sum(q*by[s].get(d,by[s].get(dates[i-1],{})).get('close',0) for s,q in pos.items()); equity.append({'date':d,'equity':val,'cash':cash})
    peak=0
    for r in equity: peak=max(peak,r['equity']); r['drawdown']=r['equity']/peak-1 if peak else 0
    return ledger,equity

def metrics(eq):
    vals=[x['equity'] for x in eq]; rets=[vals[i]/vals[i-1]-1 for i in range(1,len(vals)) if vals[i-1]]; years=max(1,len(vals)/252)
    return {'start':vals[0],'end':vals[-1],'total_return':vals[-1]/vals[0]-1,'cagr':(vals[-1]/vals[0])**(1/years)-1,'vol_annualized':statistics.pstdev(rets)*math.sqrt(252) if rets else None,'max_drawdown':min(x['drawdown'] for x in eq),'observations':len(vals)}

def bootstrap(rets, n=1000):
    random.seed(42); out=[]
    for _ in range(n):
        x=[random.choice(rets) for _ in rets]; out.append(math.prod(1+r for r in x)-1)
    out.sort(); return {'n':n,'ci95':[out[int(.025*n)],out[int(.975*n)-1]]} if out else {'n':0,'ci95':None}
