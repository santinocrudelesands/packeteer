from __future__ import annotations
import csv, json, time, urllib.request, urllib.error, urllib.parse
from datetime import datetime, timezone, timedelta
from pathlib import Path

URL='https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1={start}&period2={end}&interval=1d&events=div%2Csplits&includeAdjustedClose=true'

def fetch_symbol(symbol, out, years=10, retries=3):
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    now=datetime.now(timezone.utc); end=int(now.timestamp()); start=int((now-timedelta(days=365.25*years+10)).timestamp())
    url=URL.format(symbol=urllib.parse.quote(symbol,safe=''),start=start,end=end); errors=[]
    for attempt in range(retries):
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'pt-top20-research/0.2'})
            with urllib.request.urlopen(req,timeout=30) as r: payload=json.loads(r.read())
            result=payload['chart']['result'][0]; q=result['indicators']['quote'][0]
            adj=result['indicators'].get('adjclose',[{}])[0].get('adjclose',[]); ts=result.get('timestamp',[])
            rows=[]
            for i,t in enumerate(ts):
                rows.append({'date':datetime.fromtimestamp(t,timezone.utc).date().isoformat(),'symbol':symbol,
                    'open':q.get('open',[None]*len(ts))[i],'high':q.get('high',[None]*len(ts))[i],
                    'low':q.get('low',[None]*len(ts))[i],'close':q.get('close',[None]*len(ts))[i],
                    'adjclose':adj[i] if i<len(adj) else None,'volume':q.get('volume',[None]*len(ts))[i]})
            safe=symbol.replace('^','INDEX_')
            with (out/(safe+'.csv')).open('w',newline='') as f:
                w=csv.DictWriter(f,fieldnames=['date','symbol','open','high','low','close','adjclose','volume']); w.writeheader(); w.writerows(rows)
            events=[]
            for kind,items in (result.get('events') or {}).items():
                for t,event in items.items(): events.append({'symbol':symbol,'event_type':kind,'timestamp':t,**event})
            with (out/(safe+'_events.csv')).open('w',newline='') as f:
                w=csv.DictWriter(f,fieldnames=['symbol','event_type','timestamp','amount','date','numerator','denominator'],extrasaction='ignore'); w.writeheader(); w.writerows(events)
            return {'symbol':symbol,'status':'ok','rows':len(rows),'events':len(events),'url':url}
        except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError,KeyError,IndexError,json.JSONDecodeError) as e:
            errors.append(f'{type(e).__name__}: {e}')
            if attempt+1<retries: time.sleep(2**attempt)
    return {'symbol':symbol,'status':'failed','errors':errors,'url':url}

def audit(raw):
    raw=Path(raw); report={'source':'Yahoo Finance chart endpoint','source_contract':{
        'historical_market_cap':False,'historical_constituents':False,
        'observed_fields':['open','high','low','close','adjclose','volume','dividends','splits']},
        'files':[],'missing_symbols':[],'calendar':{},'checks':[]}
    symbols=[]; calendars={}
    for p in sorted(raw.glob('*.csv')):
        if p.name.endswith('_events.csv'): continue
        with p.open(newline='') as f: rows=list(csv.DictReader(f))
        dates=[r.get('date') for r in rows]; symbols.append(p.stem)
        missing={k:sum(not (r.get(k) or '').strip() for r in rows) for k in ('open','high','low','close','adjclose','volume')}
        bad=sum((r.get('close') or '').strip() in ('0','0.0') for r in rows)
        report['files'].append({'file':str(p),'rows':len(rows),'first':min(dates) if dates else None,'last':max(dates) if dates else None,
            'missing':missing,'duplicate_dates':len(dates)-len(set(dates)),'close_nonpositive':bad,
            'adjustment_mismatches':sum(bool(r.get('close') and r.get('adjclose')) and float(r['close'])>0 and float(r['adjclose'])<=0 for r in rows)})
        for d in dates: calendars.setdefault(d,[]).append(p.stem)
    if calendars:
        counts=[len(x) for x in calendars.values()]
        report['calendar']={'sessions':len(calendars),'min_symbols_per_session':min(counts),'max_symbols_per_session':max(counts),
                            'partial_sessions':sum(c != max(counts) for c in counts)}
    report['missing_symbols']=[s for s in symbols if not (raw/(s+'.csv')).exists()]
    report['checks']=['Adjusted close is a total-return series; do not also add its dividend return.',
                      'OHLC and events are vendor-supplied and may be revised.',
                      'A fixed proxy universe is not point-in-time membership.']
    return report

def write_price_panel(raw,out):
    fields=['date','symbol','open','high','low','close','adjclose','volume']; rows=[]
    for p in sorted(Path(raw).glob('*.csv')):
        if p.name.endswith('_events.csv'): continue
        with p.open(newline='') as f: rows.extend(csv.DictReader(f))
    rows.sort(key=lambda x:(x['date'],x['symbol']))
    with Path(out).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
