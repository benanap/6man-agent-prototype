import copy
import unittest
from live_full_workflow import require_complete_decision_run,ROLES


class LiveContractTests(unittest.TestCase):
    def test_early_failure_cannot_pass_a_decision_scenario(self):
        run={'status':'completed','stages':{r:{'status':'completed'} for r in ROLES},
             'result':{'briefing_complete':True,'stages':{'risk':{'risk_decision':{'final':'REJECT'}}}}}
        require_complete_decision_run(run)
        for broken in ('error','risk','boss','decision'):
            bad=copy.deepcopy(run)
            if broken=='error':bad['status']='error'
            elif broken=='decision':bad['result']['stages']['risk']={}
            else:bad['stages'][broken]['status']='not_started'
            with self.subTest(broken=broken),self.assertRaises(AssertionError):require_complete_decision_run(bad)
