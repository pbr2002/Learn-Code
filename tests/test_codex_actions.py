"""Local fixtures for scoped request retries and selected-file writes."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desk


class CodexActionTests(TestCase):
    def test_separate_prompt_state_and_only_retry_original_attempt(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp).resolve()
            root=base/'project'
            root.mkdir()
            (root/'app.py').write_text('x = 1\n')
            calls=[]
            def mock(prompt,payload,schema,*_,**__):
                if 'optimized_prompt' in schema['properties']:
                    calls.append('optimize')
                    return dict(kind='proposal',message='满意吗？',optimized_prompt='请检查 app.py。')
                calls.append('execute')
                if calls.count('execute')==1:raise ValueError('test failure')
                return dict(answer='checked',edits=[])
            with patch.object(desk,'HOME',base/'state'),patch.object(desk.coach,'invoke',mock):
                workspace=desk.project_id(root)
                first,second='a'*32,'b'*32
                first_try,second_try,new_try='0'*32,'1'*32,'2'*32
                def run(action,conversation,**kw):
                    return desk.run(dict(action=action,root=str(root),workspace=workspace,conversation=conversation,**kw))
                def optimize(thread,attempt):
                    return run('chat_optimize',thread,mode='propose',question='Inspect',workflow_attempt=attempt)['workflow']
                origin=optimize(first,first_try)
                self.assertEqual(optimize(first,first_try),origin)
                another=optimize(second,second_try)
                self.assertNotEqual(origin['id'],another['id'])
                self.assertEqual(calls,['optimize','optimize'])
                def execute(thread,token,attempt,retry=False):
                    return run('project_propose_auto',thread,question='满意',approved_workflow=token,approve_workflow=True,
                               retry_workflow=retry,workflow_attempt=attempt)
                with self.assertRaisesRegex(ValueError,'被新一轮替代'):
                    execute(second,origin['id'],first_try)
                with self.assertRaisesRegex(ValueError,'test failure'):
                    execute(first,origin['id'],first_try)
                with self.assertRaisesRegex(ValueError,'不会重复'):
                    execute(first,origin['id'],new_try,True)
                with self.assertRaisesRegex(ValueError,'不会重复'):
                    execute(first,origin['id'],first_try)
                self.assertEqual(execute(first,origin['id'],first_try,True)['answer'],'checked')
                with self.assertRaisesRegex(ValueError,'不会重复'):
                    execute(first,origin['id'],first_try,True)
                self.assertEqual(calls,['optimize','optimize','execute','execute'])

    def test_write_only_selected_and_preflight_old_hashes(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp).resolve()
            root=base/'project'
            root.mkdir()
            for name in ('a.py','b.py','c.py'):(root/name).write_text('x = 1\n')
            workspace=desk.project_id(root)
            rows=[dict(name=name,sha=desk.read(root,name)['sha'],text='x = 2\n',workspace=workspace)
                  for name in ('a.py','b.py')]
            expected=['x = 1\n']*3
            names=('a.py','b.py','c.py')
            contents=lambda: [(root/name).read_text() for name in names]
            def apply(selected,approved=True):
                return desk.run(dict(action='apply_selected',root=str(root),workspace=workspace,rows=selected,approved=approved))
            with patch.object(desk,'HOME',base/'state'):
                with self.assertRaisesRegex(ValueError,'确认'):
                    apply(rows,False)
                with self.assertRaisesRegex(ValueError,'其他程序修改'):
                    apply([rows[0],dict(rows[1],sha='wrong')])
                self.assertEqual(contents(),expected)
                saved=apply(rows)
                self.assertEqual([x['file']['name'] for x in saved['saved']],list(names[:2]))
                self.assertEqual(contents(),['x = 2\n','x = 2\n','x = 1\n'])
