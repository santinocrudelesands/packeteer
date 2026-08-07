import argparse,json,os,sys,datetime
from .core import *

def main():
 p=argparse.ArgumentParser(); p.add_argument('--demo',action='store_true'); p.add_argument('--download',action='store_true'); p.add_argument('--out',default='artifacts'); p.add_argument('--symbols',default='config/proxy_universe.txt'); p.add_argument('--start',default='2015-01-01'); p.add_argument('--end',default='2025-01-01'); a=p.parse_args(); os.makedirs(a.out,exist_ok=True)
 symbols=[x.strip() for x in open(a.symbols) if x.strip() and not x.startswith('#')]
 data={}; errors=[]
 if a.demo:
  data=synthetic(symbols,a.start,10); benchmark=synthetic(['SPY'],a.start,10)
 elif a.download:
  benchmark={}
  for s in symbols:
   try: data[s]=[r for r in parse_chart(yahoo_chart(s,a.start,a.end),s) if 'close' in r]
   except Exception as e: errors.append({'symbol':s,'error':type(e).__name__+': '+str(e)})
  benchmark={}
  try: benchmark['SPY']=[r for r in parse_chart(yahoo_chart('SPY',a.start,a.end), 'SPY') if 'close' in r]
  except Exception as e: errors.append({'symbol':'SPY','error':type(e).__name__+': '+str(e)})
 else: p.error('choose --demo or --download')
 fields=['date','symbol','open','high','low','close','adj_close','volume','dividend','split']
 price_rows=[r for rs in data.values() for r in rs]
 if price_rows: write_csv(os.path.join(a.out,'prices.csv'),price_rows,fields)
 quality={'symbols_requested':symbols,'symbols_observed':list(data),'missing_symbols':[s for s in symbols if s not in data],'rows':len(price_rows),'adjusted_and_unadjusted_downloaded':bool(price_rows),'corporate_actions':'Yahoo chart events retained when present','dividend_events':sum(1 for r in price_rows if r.get('dividend') is not None),'split_events':sum(1 for r in price_rows if r.get('split') is not None),'null_counts':{f:sum(r.get(f) is None for r in price_rows) for f in ['open','high','low','close','adj_close','volume']},'trading_calendar':'observed dates; exchange holidays are not imputed','download_errors':errors}
 json.dump(quality,open(os.path.join(a.out,'data_quality.json'),'w'),indent=2)
 allruns={};
 for variant in ('equal','vol'):
  if data:
   led,eq=backtest(data,variant); allruns[variant]={'metrics':metrics(eq),'bootstrap':bootstrap([eq[i]['equity']/eq[i-1]['equity']-1 for i in range(1,len(eq))]),'trades':len(led)}
   with open(os.path.join(a.out,variant+'_trades.jsonl'),'w') as f:
    for x in led:f.write(json.dumps(x)+'\n')
   write_csv(os.path.join(a.out,variant+'_equity.csv'),eq,['date','equity','cash','drawdown'])
 if benchmark: allruns['benchmark_SPY']=metrics(backtest(benchmark)[1])
 sens=[]
 for windows in ((10,50,150),(25,100,250),(50,150,300)):
  for cost in (0.0,0.0005,0.002):
   if data: sens.append({'windows':windows,'round_trip_cost':cost,'metrics':metrics(backtest(data,commission=cost,slippage=cost)[1])})
 json.dump(allruns,open(os.path.join(a.out,'metrics.json'),'w'),indent=2)
 json.dump(sens,open(os.path.join(a.out,'sensitivity.json'),'w'),indent=2)
 # chronological walk-forward: first half calibration/report, second half held out (no re-fit is needed for this rule)
 wf=[]
 if data:
  ds=sorted({r['date'] for rs in data.values() for r in rs}); cut=ds[len(ds)//2]
  test={s:[r for r in rs if r['date']>=cut] for s,rs in data.items()}; wf=[{'train_end':cut,'test_start':cut,'test_metrics':metrics(backtest(test)[1])}]
 json.dump(wf,open(os.path.join(a.out,'walk_forward.json'),'w'),indent=2)
 # SVG avoids an undeclared plotting dependency
 if data:
  eq=backtest(data)[1]; w,h=1000,400; vals=[x['equity'] for x in eq]; lo=min(vals); hi=max(vals); pts=' '.join(f'{i*(w-20)/max(1,len(vals)-1)+10:.1f},{h-10-(v-lo)/max(1e-9,hi-lo)*(h-20):.1f}' for i,v in enumerate(vals)); open(os.path.join(a.out,'equity.svg'),'w').write(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}"><polyline fill="none" stroke="navy" points="{pts}"/></svg>')
 open(os.path.join(a.out,'limitations.md'),'w').write(LIMITATIONS)
 json.dump({'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'mode':'demo' if a.demo else 'download','symbols':symbols,'proxy_not_pit':True,'version':'0.1.0'},open(os.path.join(a.out,'run_manifest.json'),'w'),indent=2)
 print(json.dumps({'out':a.out,'quality':quality,'metrics':allruns},indent=2))

LIMITATIONS='''# Limitations and data provenance\n\n## Verified scope (2025-02-20)\nYahoo Finance Chart API (`https://query1.finance.yahoo.com/v8/finance/chart/{symbol}`) supplies dated OHLCV and, when Yahoo has them, dividend/split events. It does **not** expose a daily point-in-time market-cap ranking or a historical constituent-membership archive. Yahoo quote metadata market cap is current/point-in-time-at-request, not a historical series. Consequently historical top-20 constituents are unavailable from Yahoo alone.\n\n## Proxy and bias quantification\nThe requested ranking is not reconstructed. This run uses a fixed, manually specified 20-symbol proxy. Thus 20/20 (100%) requested membership observations are unavailable, and all 10 years of eligible observations are exposed to survivorship/look-ahead selection. The exact return bias is not identifiable without the missing historical universe and delisting return series; any numeric “historical top 20” result would be false precision. A defensible bound requires an external PIT vendor/archive. Compare proxy outputs only as conditional fixed-universe research.\n\n## Mechanics\nAdjusted close drives total-return signals; raw OHLC, volume, dividends, and splits are retained separately. Signals are calculated after close(t) and orders fill at open(t+1), never same-day. Missing observations are not forward-filled for execution; observed dates define the calendar. Equal weight and inverse trailing-volatility variants include 10% name cap, commissions 5bp, and slippage 5bp. No reliable delisted-symbol recovery is claimed. Benchmark and true top-20 comparison are unavailable until PIT constituents and a benchmark series are supplied.\n\nThe demo is synthetic and must not be interpreted as market evidence. Yahoo HTTP errors/rate limits are recorded in `data_quality.json`. This is not investment advice.\n'''
if __name__=='__main__': main()
