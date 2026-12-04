import re
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


class Controls(HTMLParser):
    def __init__(self):super().__init__();self.ids=[];self.options={};self.current_select=None;self.scripts=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if attrs.get('id'):self.ids.append(attrs['id'])
        if tag=='select':self.current_select=attrs.get('id');self.options[self.current_select]=[]
        if tag=='option' and self.current_select:self.options[self.current_select].append(attrs.get('value'))
        if tag=='script':self.scripts.append(attrs.get('src'))
    def handle_endtag(self,tag):
        if tag=='select':self.current_select=None


class WebContractTests(unittest.TestCase):
    def setUp(self):
        self.html=(ROOT/'web/index.html').read_text(encoding='utf-8')
        self.controls=Controls();self.controls.feed(self.html)
    def test_all_workflow_and_status_choices_are_real_options(self):
        self.assertEqual(set(self.controls.options['workflow']),{'researcher','researcher_news','full_research'})
        self.assertEqual(set(self.controls.options['history-workflow']),{'','researcher','researcher_news','full_research'})
        self.assertEqual(set(self.controls.options['history-status']),{'','running','cancel_requested','completed','needs_input','incomplete','cancelled','error','interrupted'})
        self.assertNotRegex(self.html,r'</[a-zA-Z][^>]*=')
    def test_script_controls_exist_and_ids_are_unique(self):
        ids=set(self.controls.ids)
        self.assertFalse([name for name,count in Counter(self.controls.ids).items() if count>1])
        script=(ROOT/'web/workflow.js').read_text(encoding='utf-8')
        referenced=set(re.findall(r"el\('([^']+)'\)",script))
        self.assertEqual(referenced-ids,set())
        self.assertLess(self.controls.scripts.index('/input-helpers.js'),self.controls.scripts.index('/app.js'))

    def test_every_plan_field_has_a_labelled_input_matching_the_server(self):
        import decision_rules
        ids=set(self.controls.ids)
        helpers=(ROOT/'web/input_helpers.js').read_text(encoding='utf-8')
        keys=re.search(r"planKeys=Object.freeze\(\[([^\]]+)\]",helpers).group(1)
        self.assertEqual(re.findall(r"'([a-z_]+)'",keys),list(decision_rules.PLAN_FIELDS))
        columns=re.search(r"tradeLogColumns=Object.freeze\(\[([^\]]+)\]",helpers).group(1)
        self.assertEqual(re.findall(r"'([A-Z ]+)'",columns),list(decision_rules.TRADE_LOG_COLUMNS))
        for key in decision_rules.PLAN_FIELDS:
            self.assertIn('plan-'+key,ids)
            self.assertIn('<label for="plan-'+key+'">',self.html)


if __name__=='__main__':unittest.main()
