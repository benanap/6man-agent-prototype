import sqlite3
import unittest
from history_query import history_page


class HistoryQueryTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE runs(id TEXT,created TEXT,status TEXT,prompt TEXT,workflow TEXT)')
        for index in range(7):self.db.execute('INSERT INTO runs VALUES(?,?,?,?,?)',(str(index),'2026-10-27T20:00:00Z','completed' if index%2 else 'needs_input','SPY test '+str(index),'full_research'))
    def tearDown(self):self.db.close()
    def test_stable_tied_timestamp_paging_has_no_duplicates_or_omissions(self):
        ids=[];cursor=''
        while True:
            page=history_page(self.db,cursor=cursor,limit=2)
            ids.extend(row['id'] for row in page['items'])
            if not page['has_more']:break
            cursor=page['next_cursor']
        self.assertEqual(ids,list('6543210'))
    def test_filters_and_literal_percent_underscore_search(self):
        self.assertEqual(history_page(self.db,status='completed')['total'],3)
        self.assertEqual(history_page(self.db,query='SPY',workflow='researcher')['total'],0)
        self.assertEqual(history_page(self.db,query="' OR 1=1 --")['total'],0)
        self.db.execute('INSERT INTO runs VALUES(?,?,?,?,?)',('special','later','error','literal 100%_sample','researcher'))
        self.assertEqual(history_page(self.db,query='%_')['total'],1)
    def test_cursor_cannot_be_reused_for_changed_filters(self):
        cursor=history_page(self.db,limit=1)['next_cursor']
        with self.assertRaises(ValueError):history_page(self.db,query='changed',cursor=cursor)
        for bad in ('not base64','W10','e30'):
            with self.assertRaises(ValueError):history_page(self.db,cursor=bad)
    def test_filter_and_page_size_limits_are_bounded(self):
        for args in ({'limit':0},{'limit':51},{'query':'x'*201},{'status':'approved'},{'workflow':'execute'}):
            with self.assertRaises(ValueError):history_page(self.db,**args)
