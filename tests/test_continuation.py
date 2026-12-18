import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import continuation
import runner


class Rotation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root/'state').mkdir()
        (self.root/'config.json').write_text(json.dumps({'rotation': [
            {'topic':'Lists','tags':['linked-list'],'count':2},
            {'topic':'Arrays','tags':['array'],'count':1}]}))
        self.client = Mock()

    def page(self, tag, slug, total=1, **attrs):
        row = dict(slug=slug, number='100', topicTags=[{'slug':tag}],
                   status=None, paid=False, difficulty='Easy')
        row.update(attrs)
        return {'problemsetQuestionList':{'total':total, 'questions':[row]}}

    def test_thousands_of_days_and_wraparound(self):
        for pos, tag in [(3002,'array'), (3003,'linked-list')]:
            (self.root/'state/2038-01-01.json').write_text(json.dumps({'rotation_next':pos}))
            self.client.graphql.return_value = self.page(tag,'fresh')
            problem = next(continuation.candidates(self.client,self.root,set(),98))
            self.assertEqual(problem['day'],99+pos)
            self.assertEqual(problem['rotation_next'],pos+1)
            self.assertEqual(self.client.graphql.call_args.args[1]['filters']['tags'],[tag])

    def test_exhausted_topic_skips_to_next(self):
        self.client.graphql.side_effect = [
            self.page('linked-list','attempted',3),
            self.page('linked-list','paid',3,paid=True),
            self.page('linked-list','solved',3,status='ac'),
            self.page('array','fresh')]
        problems = list(continuation.candidates(self.client,self.root,{'attempted'},98))
        self.assertEqual([p['slug'] for p in problems],['fresh'])
        self.assertEqual(problems[0]['rotation_next'],3)

    def test_queue_has_priority_then_catalog(self):
        client = runner.LeetCode('test','test')
        client.ongoing = True
        plan = runner.load_plan()
        extra = dict(slug='fresh', day=len(plan)+1, rotation_next=1)
        with patch.object(client,'submission_history',return_value=(set(),False)), patch.object(
                client,'question_details',return_value={'status':None}), patch.object(
                continuation,'candidates',return_value=[extra]):
            self.assertEqual(client.next_problem('user',plan,None,set())[0],plan[0])
            self.assertEqual(client.next_problem('user',plan,None,{p['slug'] for p in plan})[0],extra)

