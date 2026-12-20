import json
import sqlite3
import tempfile
from contextlib import contextmanager
import sys
from pathlib import Path
from threading import Event
from unittest import TestCase,mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desk
import project_persistent as transport


class PersistentProject(TestCase):
    def test_mcp_armed_only_for_turn_preserves_safe_broker(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d).resolve()
            root=base/'project';root.mkdir()
            (root/'ok.py').write_text('x = 1\n')
            (root/'secret.py').write_text('secret_noise = 0\n')
            (base/'other.py').write_text('outside = 3\n')
            (root/'alias.py').symlink_to(base/'other.py')
            armed=Event()
            with desk.project_probe.ProjectSources(root,['ok.py','secret.py','alias.py'],valid=desk.valid,
              blocked=desk.BLOCKED_NAME.search,protected=desk.protected_source,excluded=['secret.py']) as broker:
                with transport.serve(broker,lambda _x:None,armed) as address:
                    catalog=transport.mcp_message({'method':'tools/list'},address)['tools']
                    self.assertEqual({x['name'] for x in catalog},desk.project_probe.TOOL_NAMES)
                    self.assertTrue(all(t['annotations']['readOnlyHint'] and not t['annotations']['destructiveHint'] for t in catalog))
                    def call(name,path):
                        return transport.mcp_message({'method':'tools/call','params':{
                          'name':name,'arguments':{'path':path}}},address)
                    self.assertTrue(call('project_read_file','ok.py')['isError'])
                    armed.set()
                    self.assertIn('x = 1',call('project_read_file','ok.py')['content'][0]['text'])
                    denied=[call('project_read_file',name) for name in ('../other.py','secret.py','alias.py')]
                    self.assertTrue(all(r['isError'] for r in denied))
                    self.assertNotIn('outside = 3',str(denied))
                    self.assertTrue(call('execute_command','ok.py')['isError'])
                    armed.clear()
                    self.assertTrue(call('project_read_file','ok.py')['isError'])
                    self.assertEqual(list(broker.reads),['ok.py'])

    def test_identity_uses_account_and_routed_workspace_not_plan_tier(self):
        def read(work,*,plan='plus',email='person@example.invalid'):
            return lambda *_:dict(account=dict(type='chatgpt',email=email,planType=plan),
                                  workspaceRouting=dict(chatgptAccountId=work,backendOrigin='official'))
        one=transport.account_key(read('A'))
        self.assertEqual(one,transport.account_key(read('A',plan='pro',email='Person@example.invalid')))
        self.assertNotEqual(one,transport.account_key(read('B')))
        self.assertNotEqual(one,transport.account_key(read('A',email='else@example.invalid')))
        with self.assertRaises(transport.project_probe.ProjectSignInRequired):
            transport.account_key(lambda *_:dict(account=dict(type='chatgpt',email='person@example.invalid')))

    def test_optimizer_does_not_send_old_project_chat_to_switched_account(self):
        with tempfile.TemporaryDirectory() as t, sqlite3.connect(':memory:') as db:
            root=Path(t)
            db.row_factory=sqlite3.Row
            db.execute('CREATE TABLE codex_persistent_threads(work,identity,pending,root_identity)')
            info=root.stat()
            db.execute('INSERT INTO codex_persistent_threads VALUES (?,?,?,?)',
                       ('local-chat','former-account',0,f'{info.st_dev}:{info.st_ino}'))
            @contextmanager
            def session():
                yield None,None
            with mock.patch.object(transport.codex_account,'session',session), \
                 mock.patch.object(transport,'account_key',return_value='other-account') as guard:
                transport.verify_optimization_binding(db,'new-chat',root)
                guard.assert_not_called()
                with self.assertRaisesRegex(ValueError,'未发送对话'):
                    transport.verify_optimization_binding(db,'local-chat',root)
                guard.assert_called_once()

    def test_only_confirmed_terminal_events_unlock_durable_turn(self):
        for outcome in ('timeout','closed','cancelled','wrong-turn','failed','interrupted','malformed','completed'):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as t, sqlite3.connect(':memory:') as db:
                base=Path(t).resolve()
                home=base/'separate';home.mkdir()
                root=base/'project';root.mkdir()
                (root/'test.py').write_text('v = 1\n')
                db.row_factory=sqlite3.Row
                db.execute('CREATE TABLE codex_persistent_threads(work TEXT PRIMARY KEY,identity,thread,pending,root_identity,reads)')
                ident='00000000-0000-0000-0000-000000000001'
                calls=[]
                @contextmanager
                def launch(folder=None,**opts):
                    def rpc(_rid,name,params,**_kwargs):
                        calls.append(name)
                        if name=='thread/start':
                            return dict(thread=dict(id=ident,ephemeral=False,environments=[],cwd=str(opts['persistent_cwd']),
                                                    path=str(home/'sessions'/f'rollout-{ident}.jsonl')),
                              activePermissionProfile=dict(id=transport.PROFILE),
                              approvalPolicy='never',modelProvider='openai',sandbox=dict(type='readOnly',networkAccess=False),
                              instructionSources=[],runtimeWorkspaceRoots=[])
                        if name=='mcpServerStatus/list':
                            return dict(data=[dict(name=transport.SERVER,tools=dict.fromkeys(desk.project_probe.TOOL_NAMES,True))])
                        if name=='turn/start':
                            return dict(turn={'id':'approved-active-turn'})
                        raise AssertionError(name)
                    def events(observe,_limit):
                        if outcome=='timeout':raise transport.codex_account.RPCTimeout()
                        if outcome=='closed':raise transport.codex_account.RPCError()
                        if outcome=='cancelled':raise KeyboardInterrupt()
                        if outcome=='wrong-turn':
                            observe(dict(method='turn/completed',params=dict(threadId=ident,turn={'id':'unrelated-turn','status':'completed'})))
                            return
                        broker.call('project_read_file',{'path':'test.py'})
                        final='completed' if outcome in ('completed','malformed') else outcome
                        if outcome=='completed':
                            observe(dict(method='item/completed',params=dict(threadId=ident,turnId='approved-active-turn',
                                item=dict(type='agentMessage',phase='final_answer',text='{"answer":"ok","edits":[]}'))))
                        observe(dict(method='turn/completed',params=dict(threadId=ident,turn={'id':'approved-active-turn','status':final})))
                    if folder is None:yield rpc,None
                    else:yield rpc,events,lambda _:None
                with desk.project_probe.ProjectSources(root,['test.py'],valid=desk.valid,blocked=desk.BLOCKED_NAME.search,
                     protected=desk.protected_source) as broker, mock.patch.object(transport,'account_key',return_value='owner'), \
                     mock.patch.object(transport.explain_stream,'isolated',return_value=home), \
                     mock.patch.object(transport.codex_account,'session',side_effect=launch):
                    def perform():
                        return transport.invoke(base,db,'task',broker,'synthetic',{}, {},'','',progress=lambda _:None)
                    uncertain=outcome in ('timeout','closed','cancelled','wrong-turn')
                    if uncertain:
                        with self.assertRaisesRegex(transport.PendingProjectRun,'不要重复执行'):perform()
                        with self.assertRaisesRegex(ValueError,'上次执行状态无法核对'):perform()
                    elif outcome!='completed':
                        with self.assertRaisesRegex(ValueError,'手动重试'):perform()
                    else:
                        self.assertEqual(perform()['answer'],'ok')
                    saved=db.execute('SELECT pending,reads FROM codex_persistent_threads WHERE work=?',('task',)).fetchone()
                    self.assertEqual(saved['pending'],int(uncertain))
                    self.assertEqual(json.loads(saved['reads']),[] if uncertain else ['test.py'])
                    self.assertEqual(calls.count('turn/start'),1)
                    self.assertEqual((root/'test.py').read_text(),'v = 1\n')

    def test_permission_check_stops_legacy_broader_process(self):
        neutral=Path('/private/tmp/mock')
        cfg=dict(
          thread=dict(id='00000000-0000-0000-0000-000000000001',ephemeral=False,environments=[],cwd=str(neutral)),
          activePermissionProfile=dict(id=transport.PROFILE),
          approvalPolicy='never',modelProvider='openai',sandbox=dict(type='readOnly',networkAccess=False),
          instructionSources=[],runtimeWorkspaceRoots=[])
        self.assertEqual(transport.verify(cfg,neutral),cfg['thread']['id'])
        for mutation in ({'activePermissionProfile':None},{'runtimeWorkspaceRoots':['/']},
                         {'sandbox':dict(type='readOnly',networkAccess=True)},{'instructionSources':['AGENTS.md']}):
            with self.assertRaisesRegex(ValueError,'隔离'):transport.verify({**cfg,**mutation},neutral)
