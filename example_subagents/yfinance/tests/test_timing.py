import unittest
from collections import defaultdict
from pt_top20.backtest import run

class TimingTests(unittest.TestCase):
    def test_order_is_next_session_open(self):
        prices={f'{i:04d}-01-01':{'AAA':{'open':100+i+50,'close':100+i,'adjclose':100+i}} for i in range(260)}
        r=run(prices,windows=(2,3,5),commission=0,slippage=0)
        self.assertTrue(r['ledger'])
        for t in r['ledger']:
            self.assertGreater(t['execution_date'],t['signal_date'])
            self.assertEqual(t['price'], prices[t['execution_date']]['AAA']['open'])

    def test_signal_close_jump_cannot_change_same_day_fill(self):
        base={f'{i:04d}-01-01':{'AAA':{'open':100,'close':100,'adjclose':100}} for i in range(10)}
        base['0009-01-01']['AAA']['close']=10000
        # No full window before the jump; it cannot create a fill at date 9.
        self.assertFalse(any(x['execution_date']=='0009-01-01' for x in run(base,windows=(2,3,5),commission=0,slippage=0)['ledger']))

    def test_no_signal_without_full_window(self):
        prices={f'{i:04d}-01-01':{'AAA':100+i} for i in range(4)}
        self.assertEqual(run(prices,windows=(2,3,5))['ledger'],[])

    def test_position_cap_is_not_renormalized_over_cap(self):
        prices={f'{i:04d}-01-01':{'AAA':{'open':100,'close':100+i,'adjclose':100+i}} for i in range(8)}
        r=run(prices,windows=(2,3,5),commission=0,slippage=0,cap=.2)
        self.assertLessEqual(max((x['weight_change'] for x in r['ledger']),default=0), .2)

if __name__=='__main__': unittest.main()
