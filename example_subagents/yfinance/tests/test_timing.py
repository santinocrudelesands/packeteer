import unittest
from top20_backtest.core import signal, backtest
class Timing(unittest.TestCase):
 def test_signal_only_uses_close_through_today(self):
  rows=[{'date':f'2020-01-{i:02d}','adj_close':100+i,'open':100+i,'close':100+i} for i in range(1,301)]
  a=signal(rows); changed=list(rows); changed[-1]['adj_close']=999999
  b=signal(changed)
  self.assertEqual(a[-2],b[-2]) # today's close cannot alter yesterday's signal
 def test_trade_signal_date_precedes_fill(self):
  data={'X':[{'date':f'2020-01-{i:02d}','adj_close':100+i,'open':100+i,'close':100+i} for i in range(1,301)]}
  trades,_=backtest(data)
  self.assertTrue(all(t['signal_date'] < t['date'] for t in trades))
if __name__=='__main__': unittest.main()
