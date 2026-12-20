import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desk


class FollowupAdvice(TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve()
        self.project=self.base/'test-project';self.project.mkdir()
        self.workspace=desk.project_id(self.project)
        patch=mock.patch.object(desk,'HOME',self.base/'state')
        patch.start();self.addCleanup(patch.stop)

    def bind(self,conversation='base'):
        key=self.workspace if conversation=='base' else self.workspace+':'+conversation
        info=self.project.stat()
        with desk.connect() as db:
            db.execute('INSERT INTO codex_persistent_threads VALUES (?,?,?,0,?,?)',
                    (key,'owner-test','00000000-0000-0000-0000-000000000000',f'{info.st_dev}:{info.st_ino}','[]'))

    def save(self,*turns,conversation='base'):
        desk.run(dict(action='set_codex_thread',workspace=self.workspace,mode='propose',conversation=conversation,
                      state=dict(draft='',turns=list(turns))))

    def ask(self,question='那咋办',**kwargs):
        return desk.run(dict(action='project_advice',workspace=self.workspace,root=str(self.project),question=question,**kwargs))['answer']

    def test_exact_phrase_after_reopen_uses_structured_status_and_not_raw_reply(self):
        self.bind()
        self.save({'status':'done','sourceCoverage':{'completeFiles':14,'projectProbe':True,'persistentCodex':True},
                   'reply':{'answer':'Do not relay old body, private source: SYNTHETIC_ONLY.'},'edits':[],
                   'blockedItems':['request.js 的运行测试需要单独验证。']},
                  {'status':'clarify','question':'那咋办','workflow':{'message':'Paste old model reply'}},
                  {'status':'working','question':'那咋办','localAdvice':True,'attempt':'1'*32})
        with mock.patch.object(desk.project_persistent,'verify_optimization_binding') as guard, \
             mock.patch.object(desk.coach,'optimize') as optimizer, \
             mock.patch.object(desk.project_persistent,'invoke') as model:
            result=self.ask(workflow_attempt='1'*32,history=[dict(question='intruder',answer='TRAP')])
        self.assertIn('14 个文件',result)
        self.assertIn('没有保存新改动',result)
        self.assertIn('request.js',result)
        self.assertIn('没有调用 Codex',result)
        for hidden in ('SYNTHETIC_ONLY','Paste old','TRAP'):
            self.assertNotIn(hidden,result)
        guard.assert_called_once();optimizer.assert_not_called();model.assert_not_called()
        self.assertEqual(list(self.project.iterdir()),[])

    def test_protected_text_is_not_echoed_or_used_as_specific_target(self):
        self.bind()
        self.save({'status':'done','sourceCoverage':{'completeFiles':3},'pendingFiles':['src/private.py'],
                   'blockedItems':['request.js 需要验证 secret=private-token123456','other file URL https://private.example/secret']})
        with mock.patch.object(desk.project_persistent,'verify_optimization_binding'):
            result=self.ask('那怎么办？')
        self.assertIn('继续未完成项',result)
        for hidden in ('request.js','private-token','private.example','private.py'):
            self.assertNotIn(hidden,result)

    def test_missing_legacy_wrong_account_or_other_thread_does_not_recover_details(self):
        self.save({'status':'done','sourceCoverage':{'completeFiles':14},'blockedItems':['request.js 需要单独测试。']})
        self.assertNotIn('14 个文件',self.ask())  # Unbound legacy history.
        self.bind()
        with mock.patch.object(desk.project_persistent,'verify_optimization_binding',side_effect=ValueError('account mismatch')):
            denied=self.ask()
        self.assertIn('不能核对',denied)
        self.assertNotIn('14 个文件',denied)
        self.assertNotIn('request.js',denied)
        with mock.patch.object(desk.project_persistent,'verify_optimization_binding'):
            self.assertNotIn('14 个文件',self.ask(conversation='2'*32))
            self.bind(conversation='2'*32)
            self.assertIn('没找到',self.ask(conversation='2'*32))
        other=self.base/'another';other.mkdir()
        with self.assertRaisesRegex(ValueError,'项目已切换'):
            desk.run(dict(action='project_advice',workspace=self.workspace,root=str(other),question='那咋办'))

    def test_extra_new_instructions_are_never_local_advice(self):
        with self.assertRaisesRegex(ValueError,'不是仅询问'):
            self.ask('那咋办，执行并改 request.js')
