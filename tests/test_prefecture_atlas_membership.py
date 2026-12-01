import copy
import importlib.util
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
spec = importlib.util.spec_from_file_location('classification', Path(__file__).resolve().parents[1] / 'scripts/classify_prefecture_members.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class MembershipClassificationTests(unittest.TestCase):
    def document(self):
        return {'version':1, 'tag':module.TAG, 'articles':[{'key':'n1','author':{'handle':'writer'}}, {'key':'n2','author':{'handle':'other'}}]}
    def request(self, result):
        calls=[]
        def run(request):
            calls.append(request)
            return {'value':'test-only-token'} if len(calls)==1 else result
        return run
    def result(self):
        return {'version':1,'complete':True,'checkedAt':'2026-11-29T00:00:00Z','source':{'snapshotId':'test','capturedAt':1795000000000},'creators':[{'handle':'writer','isMember':True},{'handle':'other','isMember':False}]}
    def classify(self, doc, result):
        return module.classify_members(doc,self.request(result),{'ACTIONS_ID_TOKEN_REQUEST_URL':'https://oidc.test/token','ACTIONS_ID_TOKEN_REQUEST_TOKEN':'test-only-token'})
    def test_applies_only_complete_confirmed_flags_without_mutating_input(self):
        doc=self.document(); before=copy.deepcopy(doc)
        updated=self.classify(doc,self.result())
        self.assertEqual([True,False],[a['isMember'] for a in updated['articles']]);self.assertEqual(doc,before)
    def test_missing_duplicate_and_nonboolean_flags_fail(self):
        for creators in [[{'handle':'writer','isMember':True}],[{'handle':'writer','isMember':True}]*2,[{'handle':'writer','isMember':'true'},{'handle':'other','isMember':False}]]:
            r=self.result();r['creators']=creators
            with self.assertRaises(ValueError):self.classify(self.document(),r)
    def test_preview_data_cannot_be_classified_as_real_data(self):
        with self.assertRaises(ValueError):self.classify({**self.document(),'previewOnly':True},self.result())
    def test_authentication_is_required(self):
        with self.assertRaises(ValueError):module.classify_members(self.document(),environ={})
    def test_membership_refresh_preserves_collection_times_and_map_history(self):
        doc=self.document()
        doc['firstCollectedAtByKey']={'n1':'2026-12-01T12:00:00Z','n2':None,'n3':'2026-12-01T00:00:00Z'}
        doc['history']=[{'at':'2026-12-01T12:00:00Z','counts':{'13':2}}]
        for article in doc['articles']:
            article['firstCollectedAt']=doc['firstCollectedAtByKey'][article['key']]
        original=copy.deepcopy(doc)
        for flags in [(True,False),(False,True),(True,False)]:
            result=self.result()
            for row,flag in zip(result['creators'],flags):row['isMember']=flag
            doc=self.classify(doc,result)
            self.assertEqual(original['firstCollectedAtByKey'],doc['firstCollectedAtByKey'])
            self.assertEqual(original['history'],doc['history'])
            self.assertEqual([a['firstCollectedAt'] for a in original['articles']],[a['firstCollectedAt'] for a in doc['articles']])
