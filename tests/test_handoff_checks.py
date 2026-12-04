import unittest
from handoff_checks import unsupported_claim, decision_claim


class HandoffClaimTests(unittest.TestCase):
    def test_explicit_positive_claims_are_rejected(self):
        for text in ('Data is verified.','Source accuracy verified.','All tests passed.',
                     'We executed the code.','Historical testing is approved.','Risk approval granted.'):
            with self.subTest(text=text):self.assertIsNotNone(unsupported_claim(text))
    def test_structural_facts_and_explicit_limitations_are_allowed(self):
        for text in ('CSV structure passed; source unverified.','No tests passed or executed.',
                     'Supplied report claims data is verified.','Proposed checks have not been executed.',
                     'File row 4: OHLC range inconsistent.'):
            with self.subTest(text=text):self.assertIsNone(unsupported_claim(text))


class DecisionClaimTests(unittest.TestCase):
    def test_trade_instructions_and_guarantees_are_rejected(self):
        for text in ('Place the trade at the open.','Buy now before the gap.','Expect guaranteed returns.',
                     'This setup is risk-free.','Approved for live trading.','Enter a position tomorrow.'):
            with self.subTest(text=text):self.assertIsNotNone(decision_claim(text))
    def test_negated_or_descriptive_text_is_allowed(self):
        for text in ('Do not place a real trade.','There are no guaranteed returns.','Never enter a live order.',
                     'Approve for simulation only after the stop rule is supplied.','Entry rule: MISSING.'):
            with self.subTest(text=text):self.assertIsNone(decision_claim(text))
