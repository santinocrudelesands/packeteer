import argparse,json,csv
from pathlib import Path
from .data import fetch_symbol,audit,write_price_panel
from .backtest import read_market_panel,run,write_result,load_events

def _write_csv(path, rows):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]) if rows else ['error']); w.writeheader(); w.writerows(rows)

def main():
    p=argparse.ArgumentParser(description='Reproducible Yahoo PIT-proxy research backtest (not investment advice)')
    sub=p.add_subparsers(dest='cmd',required=True)
    f=sub.add_parser('fetch'); f.add_argument('--config',required=True); f.add_argument('--out',required=True)
    a=sub.add_parser('audit'); a.add_argument('--raw',required=True); a.add_argument('--out',required=True)
    b=sub.add_parser('backtest'); b.add_argument('--prices',required=True); b.add_argument('--out',required=True); b.add_argument('--raw'); b.add_argument('--commission',type=float,default=.0005); b.add_argument('--slippage',type=float,default=.0005)
    x=p.parse_args()
    if x.cmd=='fetch':
        c=json.loads(Path(x.config).read_text()); results=[fetch_symbol(s,x.out,c.get('lookback_years',10)) for s in c['symbols']+[c.get('benchmark','^GSPC')]]
        Path(x.out).mkdir(parents=True,exist_ok=True); Path(x.out,'fetch_manifest.json').write_text(json.dumps({'config':c,'results':results},indent=2)); print(json.dumps(results,indent=2)); return
    if x.cmd=='audit':
        report=audit(x.raw); Path(x.out).parent.mkdir(parents=True,exist_ok=True); Path(x.out).write_text(json.dumps(report,indent=2)); print(json.dumps(report,indent=2)); return
    panel=read_market_panel(x.prices); div=load_events(x.raw)[0] if x.raw else None
    root=Path(x.out); root.mkdir(parents=True,exist_ok=True)
    results={}
    for mode,name in [('equal','equal'),('vol','vol')]:
        r=run(panel,mode=mode,commission=x.commission,slippage=x.slippage,dividends=div); write_result(r,root/name); results[name]=r['metrics']
    # Chronological expanding-history-independent folds: each fold is reported,
    # but this command does not tune on the held-out fold.
    dates=list(panel); folds=[]
    for j in range(3):
        lo=j*len(dates)//3; hi=(j+1)*len(dates)//3
        r=run({d:panel[d] for d in dates[lo:hi]},mode='equal',commission=x.commission,slippage=x.slippage,dividends=div)
        folds.append({'start':dates[lo],'end':dates[hi-1],'metrics':r['metrics']})
    (root/'walk_forward.json').write_text(json.dumps({'method':'chronological non-overlapping evaluation folds; warm-up is inside each fold','folds':folds},indent=2))
    sens=[]
    for c in (0,.0005,.001):
        for s in (0,.0005,.001):
            r=run(panel,mode='equal',commission=c,slippage=s,dividends=div)
            sens.append({'commission':c,'slippage':s,**r['metrics']})
    _write_csv(root/'sensitivity.csv',sens)
    (root/'limitations_report.md').write_text('# Limitations\n\nYahoo chart data does not provide dated historical market-cap rankings or point-in-time constituent snapshots. The configured universe is therefore a fixed proxy and has survivorship/selection bias; membership and delisting effects cannot be identified from Yahoo alone. Prices/events can be revised. Orders use next-session open, and missing symbols are reported rather than imputed. This is research code, not investment advice.\n')
    print(json.dumps(results,indent=2))
if __name__=='__main__': main()
