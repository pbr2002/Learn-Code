"""Offline regression for prompt optimization, approval and unchanged write safeguards."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import desk


class PromptWorkflow(TestCase):
    def test_scoped_refinement_and_execution(self):
        with TemporaryDirectory() as td:
            base=Path(td).resolve()
            root=base/'project'
            root.mkdir()
            backend=base/'state'
            alternate=base/'other'
            alternate.mkdir()
            for name in ('a.py','b.py'):
                (root/name).write_text('x = 1\n')
            calls=[]
            prefix=desk.coach.WORKFLOW_PREFIX

            def mock(prompt,payload,schema,*_,**__):
                calls.append((prompt,payload))
                wire=payload['user_workflow']
                self.assertEqual(wire.count(prefix),1)
                if 'optimized_prompt' in schema['properties']:
                    self.assertNotIn('files',payload)
                    self.assertNotIn('snippet',payload)
                    self.assertNotIn('conversation_context',payload)
                    if wire.endswith('check this'):
                        return dict(kind='clarify',message='需要比对哪两个版本？',optimized_prompt='')
                    if wire.endswith('仅需求本身'):
                        return dict(kind='proposal',message='这样满意吗？',optimized_prompt='只检查当前代码。')
                    return dict(kind='proposal',message='这样满意吗？',optimized_prompt='只修改 a.py，建议如下。')
                self.assertIn('已通过此应用内的明确确认',prompt)
                self.assertEqual(wire,prefix+'满意，执行')
                if 'edits' in schema['properties']:
                    return dict(answer='review',edits=[
                        dict(name=row['name'],revised='x = 2\n',notes=[]) for row in payload['files']])
                return dict(answer='execution',steps=[],example='',check='',follow_up='')

            def request(action,question='',where=root,**extra):
                return desk.run(dict(action=action,root=str(where),workspace=desk.project_id(where),
                                     question=question,**extra))

            def optimize(question,mode='propose',**kwargs):
                return request('chat_optimize',question,mode=mode,**kwargs)['workflow']

            def execute(token,action='project_propose_auto',**kwargs):
                return request(action,'满意，执行',approved_workflow=token,approve_workflow=True,**kwargs)

            with patch.object(desk,'HOME',backend),patch.object(desk.coach,'invoke',mock):
                with self.assertRaisesRegex(ValueError,'确认优化'):
                    request('project_propose_auto','马上执行',chat_workflow_required=True,
                            persistent_consent=desk.project_persistent.CONSENT)
                self.assertEqual(calls,[])
                needs=optimize('check this',history=[dict(question='same mode only',answer='do not send this private answer')])
                self.assertEqual(needs['kind'],'clarify')
                self.assertEqual(calls[-1][1]['prior_questions'],['same mode only'])
                with self.assertRaisesRegex(ValueError,'还没有'):
                    execute(needs['id'])
                plan=optimize('只修改 a.py，先不用改。',refine_workflow=needs['id'])
                self.assertEqual(calls[-1][1]['prior_requirements'],['check this'])
                self.assertEqual(calls[-1][1]['last_draft_or_question'],'需要比对哪两个版本？')
                revised=optimize('先检查调用原因',refine_workflow=plan['id'])
                with self.assertRaisesRegex(ValueError,'被新一轮替代'):
                    execute(plan['id'])
                with self.assertRaisesRegex(ValueError,'被新一轮替代'):
                    execute(revised['id'],where=alternate)
                with self.assertRaisesRegex(ValueError,'被新一轮替代'):
                    execute(revised['id'],action='project_ask')
                self.assertEqual(len(calls),3)
                result=execute(revised['id'])
                self.assertEqual([f['name'] for f in calls[-1][1]['files']],['a.py'])
                self.assertEqual(result['edits'],[],'original no-write wording must survive optimization')
                self.assertEqual((root/'a.py').read_text(),'x = 1\n')
                with self.assertRaisesRegex(ValueError,'不会重复'):
                    execute(revised['id'])
                ask=optimize('仅需求本身','ask')
                candidates=execute(ask['id'],action='candidates')
                self.assertEqual(len(calls),5,'selecting candidates must not yet send source to Codex')
                file=candidates['files'][0]
                answer=execute(ask['id'],action='project_ask',selected={file['name']:file['sha']})
                self.assertEqual(answer['answer'],'execution')
                self.assertEqual(calls[-1][1]['approved_prompt'],'只检查当前代码。')
                self.assertEqual((root/'a.py').read_text(),'x = 1\n')
