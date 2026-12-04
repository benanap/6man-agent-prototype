import csv
import io
import itertools
import unittest

import decision_rules as rules
from decision_rules import REJECT, REVISE, APPROVE, INCOMPLETE

CLEAN='date,open,high,low,close,volume\n2099-01-05,100,102,99,101,1000\n2099-01-06,101,103,100,102,1200\n'
BAD='date,open,high,low,close,volume\n2099-01-05,100,102,99,101,1000\n2099-01-06,102,101,99,102,900\n'
CUTOFF='2099-01-07T16:00:00-05:00'
PLAN={key:'Supplied '+key for key in rules.PLAN_FIELDS}


def risk_stage(final,model=None):
    return {'status':'completed','result':{'status':'completed','risk_decision':{'model_proposal':model or final,'code_limit':None,'final':final,'overridden':bool(model and model!=final),'code_reasons':[]}}}


class PlanTests(unittest.TestCase):
    def test_plan_is_optional_normalized_and_bounded(self):
        self.assertEqual(rules.validate_plan(None),{key:'' for key in rules.PLAN_FIELDS})
        self.assertEqual(rules.validate_plan({'market':'  SPY  '})['market'],'SPY')
        for bad in ([],{'unknown':'x'},{'market':5},{'market':'x'*501}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):rules.validate_plan(bad)
    def test_missing_inputs_lists_cutoff_and_every_empty_field(self):
        self.assertEqual(rules.missing_inputs(PLAN,CUTOFF),[])
        self.assertEqual(rules.missing_inputs({**PLAN,'market':''},''),['Decision cutoff','Market'])


class RiskCheckTests(unittest.TestCase):
    def test_timezone_rollover_never_clears_an_uncertain_daily_bar(self):
        for cutoff in ('2099-01-06T20:00:00-05:00','2099-01-07T01:00:00Z','2099-01-07T15:00:00+14:00'):
            self.assertEqual(rules.risk_checks({'a.csv':CLEAN},PLAN,cutoff)['limit'],REVISE)
        self.assertEqual(rules.risk_checks({'a.csv':CLEAN},PLAN,'2099-01-05T21:00:00Z')['limit'],REJECT)

    def test_all_fifteen_guide_checks_are_reported_once(self):
        result=rules.risk_checks({'a.csv':CLEAN},PLAN,CUTOFF)
        names=[c['check'] for c in result['checks']]
        self.assertEqual(len(names),15);self.assertEqual(len(set(names)),15)
        self.assertIsNone(result['limit'])
        status={c['check']:c['status'] for c in result['checks']}
        self.assertEqual(status['Code test results'],'NOT RUN')
        self.assertEqual(status['Missing source verification'],'UNVERIFIED')
        self.assertEqual(status['Look-ahead bias'],'OK')
    def test_hard_data_problems_force_reject(self):
        cases={'structural issue':({'a.csv':BAD},CUTOFF),
               'unsupported csv':({'a.csv':'a,b\n1,2\n'},CUTOFF),
               'bar after cutoff':({'a.csv':CLEAN},'2099-01-05T16:00:00-05:00')}
        for name,(files,cutoff) in cases.items():
            with self.subTest(name):self.assertEqual(rules.risk_checks(files,PLAN,cutoff)['limit'],REJECT)
    def test_fixable_gaps_cap_at_revise(self):
        cases={'no csv':({},PLAN,CUTOFF),'no cutoff':({'a.csv':CLEAN},PLAN,''),
               'bar on cutoff day':({'a.csv':CLEAN},PLAN,'2099-01-06T23:00:00+00:00')}
        for check,key in rules.RISK_FIELD_CHECKS:cases['empty '+key]=({'a.csv':CLEAN},{**PLAN,key:''},CUTOFF)
        self.assertEqual(len(rules.RISK_FIELD_CHECKS),8)
        for name,args in cases.items():
            with self.subTest(name):
                result=rules.risk_checks(*args)
                self.assertEqual(result['limit'],REVISE);self.assertTrue(result['reasons'])
    def test_reject_outranks_revise_when_both_apply(self):
        self.assertEqual(rules.risk_checks({'a.csv':BAD},{**PLAN,'entry_rule':''},CUTOFF)['limit'],REJECT)
    def test_market_and_setup_do_not_limit_risk(self):
        self.assertIsNone(rules.risk_checks({'a.csv':CLEAN},{**PLAN,'market':'','setup_name':''},CUTOFF)['limit'])


class MergeTests(unittest.TestCase):
    def test_model_can_never_loosen_a_code_limit(self):
        order={APPROVE:0,REVISE:1,REJECT:2}
        for model,limit in itertools.product(rules.RISK_DECISIONS,(None,REVISE,REJECT)):
            with self.subTest(model=model,limit=limit):
                merged=rules.merge_risk(model,{'limit':limit,'reasons':['r'] if limit else []})
                expected=max((model,limit) if limit else (model,),key=order.get)
                self.assertEqual(merged['final'],expected)
                self.assertEqual(merged['overridden'],expected!=model)
                self.assertGreaterEqual(order[merged['final']],order[model])
    def test_unknown_decision_and_missing_checks_are_refused(self):
        with self.assertRaises(ValueError):rules.merge_risk('APPROVE',{'limit':None})
        with self.assertRaises(ValueError):rules.merge_risk(APPROVE,{})


class FinalStatusTests(unittest.TestCase):
    def test_project_rules_in_order(self):
        self.assertEqual(rules.final_status(REJECT,False,['Market'])[0],REJECT)
        self.assertEqual(rules.final_status(None,True,[])[0],INCOMPLETE)
        self.assertEqual(rules.final_status(REVISE,True,[])[0],INCOMPLETE)
        self.assertEqual(rules.final_status(APPROVE,True,['Market'])[0],INCOMPLETE)
        self.assertEqual(rules.final_status(APPROVE,False,[])[0],INCOMPLETE)
        self.assertEqual(rules.final_status(APPROVE,True,[])[0],APPROVE)
    def test_records_for_saved_stage_shapes(self):
        complete={'news':{'status':'completed','result':{'eligible':[{}],'excluded':[{},{}]}},'risk':risk_stage(APPROVE),'boss':{'status':'completed'}}
        record=rules.final_record(PLAN,CUTOFF,complete)
        self.assertEqual(record['final_status'],APPROVE);self.assertEqual(record['label'],rules.LABEL)
        self.assertIn('1 eligible / 2 excluded',record['trade_log']['NEWS SUMMARY'])
        reject_no_boss=rules.final_record({},'',{'risk':risk_stage(REJECT,APPROVE),'boss':{'status':'incomplete'}})
        self.assertEqual(reject_no_boss['final_status'],REJECT)
        self.assertIn('tightened',reject_no_boss['trade_log']['NOTES'])
        self.assertEqual(rules.final_record(PLAN,CUTOFF,{})['final_status'],INCOMPLETE)
        failed_risk={'risk':{'status':'incomplete','result':{'status':'incomplete'}},'boss':{'status':'not_started'}}
        self.assertEqual(rules.final_record(PLAN,CUTOFF,failed_risk)['risk_decision'],None)
        # In-flight workflow stages are role results rather than saved stage records.
        inflight={'risk':{'status':'completed','risk_decision':{'model_proposal':REVISE,'final':REVISE}}}
        self.assertEqual(rules.final_record(PLAN,CUTOFF,inflight)['final_status'],INCOMPLETE)
        self.assertEqual(rules.final_record(PLAN,CUTOFF,inflight)['risk_decision'],REVISE)


class TradeLogTests(unittest.TestCase):
    def test_row_has_the_guide_columns_and_marks_missing(self):
        row=rules.final_record({'market':'SPY'},CUTOFF,{})['trade_log']
        self.assertEqual(list(row),list(rules.TRADE_LOG_COLUMNS));self.assertEqual(len(row),17)
        self.assertEqual(row['MARKET'],'SPY');self.assertEqual(row['ENTRY RULE'],'MISSING')
        self.assertTrue(row['OUTCOME'].startswith('NOT EVALUATED'));self.assertEqual(row['RULES FOLLOWED'],'NOT EVALUATED')
        self.assertIn(rules.LABEL,row['NOTES'])
    def test_csv_quotes_text_and_neutralizes_formulas(self):
        row=rules.final_record({**PLAN,'entry_rule':'Close > 20-day high, then "confirm"\nnext bar','market':'=HYPERLINK("x")'},CUTOFF,{})['trade_log']
        text=rules.trade_log_csv([row])
        parsed=list(csv.reader(io.StringIO(text)))
        self.assertEqual(parsed[0],list(rules.TRADE_LOG_COLUMNS))
        self.assertEqual(parsed[1][7],'Close > 20-day high, then "confirm"\nnext bar')
        self.assertEqual(parsed[1][1],'\'=HYPERLINK("x")')
        self.assertEqual(rules.trade_log_csv([]).count('\r\n'),1)


if __name__=='__main__':unittest.main()
