import unittest
from decimal import Decimal
from datetime import datetime,date,timezone
from threading import Barrier,Thread
from script_engine import *


class AccountingTest(unittest.TestCase):
    def setUp(self):self.pricing=Pricing('p','model','USD','Synthetic test pricing',date(2026,1,1),Decimal('2'),Decimal('4'),Decimal('1'),Decimal('3'))
    def test_cost_reasoning_not_double_counted_and_unknown_cache(self):
        usage=Tokens(100,30,20,10,5);self.assertEqual(self.pricing.calculate(usage).amount,Decimal('.000305'))
        self.assertIsNone(self.pricing.calculate(Tokens(100,30,None,10,None)))
        self.assertIsNone(self.pricing.calculate(Tokens(None,30)))
        self.assertEqual(self.pricing.reserve_estimate(Tokens(100,30)).amount,Decimal('.00042'))

    def test_reservation_atomic_outstanding_monthly_and_reconciliation(self):
        ledger=UsageLedger(lambda:datetime(2026,12,18,tzinfo=timezone.utc));limits=BudgetLimits(monthly=Decimal('.0005'));barrier=Barrier(2);results=[]
        def work(i):
            barrier.wait()
            try:results.append(ledger.reserve(str(i),'p','model',Tokens(100,30),self.pricing,limits,metered=True))
            except EngineError as e:results.append(e.code)
        ts=[Thread(target=work,args=(i,)) for i in range(2)]
        for t in ts:t.start()
        for t in ts:t.join()
        self.assertEqual(results.count(ErrorCode.BUDGET),1);reservation=next(x for x in results if x!=ErrorCode.BUDGET)
        record=ledger.settle(reservation,duration=.2,retry=False,tokens=None,pricing=self.pricing,error=ErrorCode.TIMEOUT);self.assertIsNone(record.calculated_cost);self.assertEqual(record.guard_cost.amount,Decimal('.00042'))
        with self.assertRaises(EngineError):ledger.reserve('new','p','model',Tokens(100,30),self.pricing,limits,metered=True)
        ledger.record_actual_billing(reservation.id,Money(Decimal('.00001'),'USD'),'synthetic billing reconciliation');self.assertEqual(ledger.summary().actual_billing.amount,Decimal('.00001'))
        next_res=ledger.reserve('new','p','model',Tokens(100,30),self.pricing,limits,metered=True);ledger.release_unsent(next_res);self.assertFalse(ledger.outstanding())

    def test_unknown_pricing_no_zero_and_per_job_budget(self):
        ledger=UsageLedger();r=ledger.reserve('a','p','model',Tokens(100,10),None,BudgetLimits(),metered=True);ledger.settle(r,duration=0,retry=False,tokens=None,error=ErrorCode.TIMEOUT)
        self.assertIsNone(ledger.summary().known_calculated_cost);self.assertEqual(ledger.summary().unknown_calculated_requests,1)
        with self.assertRaises(EngineError):ledger.reserve('b','p','model',Tokens(100,10),self.pricing,BudgetLimits(monthly=Decimal('1')),metered=True)
        with self.assertRaises(EngineError):ledger.reserve('a','p','model',Tokens(100,10),self.pricing,BudgetLimits(job=Decimal('1')),metered=True)

    def test_time_based_calculation_reserves_peak_and_settles_off_peak(self):
        price=Pricing('deepseek','deepseek-flash','USD','fixture rates',date(2026,12,19),Decimal('.30'),Decimal('1.20'),Decimal('.006'),Decimal('.30'),Decimal('.5'),(0,1,2,3,4),((1,4),(6,10)))
        tokens=Tokens(1000,100,200)
        saturday=datetime(2026,12,19,8,tzinfo=timezone.utc)
        monday=datetime(2026,12,21,8,tzinfo=timezone.utc)
        crossing=datetime(2026,12,21,5,59,59,tzinfo=timezone.utc)
        peak=Decimal('.0003612')
        self.assertEqual(price.calculate(tokens,at=monday,duration=5).amount,peak)
        self.assertEqual(price.calculate(tokens,at=crossing,duration=5).amount,peak)
        self.assertEqual(price.calculate(tokens,at=saturday,duration=5).amount,peak/2)
        ledger=UsageLedger(lambda:saturday)
        reservation=ledger.reserve('job','deepseek','deepseek-flash',Tokens(1000,100),price,BudgetLimits(monthly=Decimal('2')),metered=True)
        self.assertEqual(reservation.estimated_cost.amount,Decimal('.00042'))
        self.assertEqual(ledger.settle(reservation,duration=5,retry=False,tokens=tokens,pricing=price).calculated_cost.amount,peak/2)
        self.assertIsNone(ledger.summary().actual_billing)


if __name__=='__main__':unittest.main()
