"""Offline broker tests: no path/link leaks, no phantom or unauthorized edits."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desk
import project_probe as probe


class ProjectProbeTests(TestCase):
    def test_descriptor_source_broker_and_real_limits(self):
        with TemporaryDirectory() as t:
            base=Path(t).resolve();root=base/'tree';root.mkdir()
            (root/'safe').mkdir()
            (root/'safe'/'main.js').write_text('export const name = "fixture key";\n')
            (root/'credential.json').write_text('{"name":"bad","password":"root"}')
            outside=base/'nono.js';outside.write_text('NEVER_READ')
            (root/'escape.js').symlink_to(outside)
            (root/'foreign').symlink_to(base)
            os.link(outside,root/'hard.js')
            inventory=desk.scan(root)
            with probe.ProjectSources(root,[*inventory,'escape.js','hard.js','foreign/nono.js'],valid=desk.valid,
                   blocked=desk.BLOCKED_NAME.search,protected=desk.protected_source) as tool:
                listed=json.loads(tool.call('project_list_files',{}))['files']
                self.assertIn('safe/main.js',listed)
                self.assertTrue(set(['escape.js','hard.js','foreign/nono.js']).isdisjoint(listed))
                hits=json.loads(tool.call('project_search_sources',{'query':'fixture key'}))['matches']
                self.assertEqual(hits,[{'path':'safe/main.js','line':1,'match':'contents'}])
                for n in ('../nono.js','escape.js','foreign/nono.js','hard.js','credential.json','/etc/passwd'):
                    with self.assertRaises(probe.SourceBlocked):tool.call('project_read_file',{'path':n})
                with self.assertRaises(probe.SourceBlocked):tool.call('exec',{'cmd':'cat /etc/passwd'})
                fetched=json.loads(tool.call('project_read_file',{'path':'safe/main.js'}))
                self.assertTrue(fetched['complete'])
                self.assertEqual(list(tool.reads),['safe/main.js'])
                (root/'safe'/'main.js').write_text('changed after lookup\n')
                with self.assertRaisesRegex(probe.SourceBlocked,'变化'):tool.call('project_read_file',{'path':'safe/main.js'})
                self.assertIn('fixture key',tool.reads['safe/main.js']['text'])

    def test_opt_in_and_discovery_do_not_authorize_edits_outside_scope(self):
        with TemporaryDirectory() as t:
            base=Path(t).resolve();root=base/'tree';root.mkdir()
            (root/'a.py').write_text('a = 1\n')
            (root/'b.py').write_text('b = 1\n')
            ws=desk.project_id(root)
            q='仅修改 a.py。可以查阅关联文件。'
            def run(action,**kw):return desk.run(dict(action=action,root=str(root),workspace=ws,**kw))
            def invoke(_home,_db,_key,broker,_prompt,payload,_schema,_model,_effort,**_):
                self.assertEqual(payload['files'],[])
                self.assertEqual(payload['allowed_edit_files'],['a.py'])
                self.assertIn('b.py',json.loads(broker.call('project_list_files',{}))['files'])
                broker.call('project_read_file',{'path':'b.py'})
                return dict(answer='out of bounds',edits=[dict(name='b.py',notes=[],revised='b = 2\n')])
            with mock.patch('desk.HOME',base/'state'),mock.patch('coach.invoke',return_value=dict(kind='proposal',message='ok',optimized_prompt=q)) as ordinary:
                plan=run('chat_optimize',mode='propose',question=q)['workflow']
                flags=dict(question='满意，执行',approved_workflow=plan['id'],approve_workflow=True,chat_workflow_required=True)
                with self.assertRaisesRegex(ValueError,'在本机保留会话'):
                    run('project_propose_auto',**flags)
                flags['persistent_consent']=desk.project_persistent.CONSENT
                with mock.patch('project_persistent.invoke',side_effect=probe.ProbeUnavailable()) as unavailable:
                    with self.assertRaisesRegex(ValueError,'没有连接'):
                        run('project_propose_auto',**flags)
                unavailable.assert_called_once()
                assert ordinary.call_count==1,'unavailable broker must not call the ordinary model'
                replacement=run('chat_optimize',mode='propose',question=q)['workflow']
                with mock.patch('project_persistent.invoke',side_effect=invoke):
                    with self.assertRaisesRegex(ValueError,'未提供'):
                        run('project_propose_auto',**{**flags,'approved_workflow':replacement['id']})
                self.assertEqual((root/'b.py').read_text(),'b = 1\n')

    def test_old_unexecuted_approval_recovers_local_plan_before_any_send(self):
        with TemporaryDirectory() as t:
            base=Path(t).resolve();root=base/'tree';root.mkdir()
            (root/'only.py').write_text('value = 1\n')
            question='只修改 only.py 的正常返回值。'
            workspace=desk.project_id(root)
            with mock.patch('desk.HOME',base/'state'),mock.patch('project_persistent.invoke') as model:
                with desk.connect() as db:
                    token='b'*32
                    db.execute('INSERT INTO codex_prompt_workflows VALUES (?,?,?,?,0)',
                               (workspace,'propose',token,json.dumps(dict(requirements=[question],prompt=question))))
                result=desk.run(dict(action='project_propose_auto',root=str(root),workspace=workspace,
                                     question='满意，执行',approved_workflow=token,approve_workflow=True,
                                     chat_workflow_required=True))
                self.assertIn('source_plan',result['workflow'])
                self.assertNotEqual(result['workflow']['id'],token)
                model.assert_not_called()

    def test_discovery_quota_cannot_starve_reading_and_batch_is_partial(self):
        with TemporaryDirectory() as t:
            root=Path(t).resolve()
            (root/'read.js').write_text('const covered = 1;\n')
            (root/'small.js').write_text('const safe = 2;\n')
            (root/'excluded.js').write_text('DO NOT DISCLOSE\n')
            (root/'large.js').write_text('//'+'z'*15000+'\n')
            (root/'forbidden.json').write_text('{"password":"DO_NOT_DISCLOSE"}\n')
            with probe.ProjectSources(root,desk.scan(root),valid=desk.valid,blocked=desk.BLOCKED_NAME.search,
                                       protected=desk.protected_source,excluded=['excluded.js']) as broker:
                for _ in range(probe.DISCOVERY_BUDGET):broker.call('project_list_files',{})
                for _ in range(10):
                    with self.assertRaisesRegex(probe.SourceBlocked,'发现额度'):
                        broker.call('project_list_files',{})
                self.assertEqual(broker.calls,probe.DISCOVERY_BUDGET)
                with mock.patch('project_probe.BYTE_BUDGET',broker.bytes+5000):
                    raw=broker.call('project_read_files',{'paths':['read.js','large.js','excluded.js','forbidden.json','../other.js','small.js']})
                self.assertNotIn('DISCLOSE',raw)
                self.assertEqual(list(broker.reads),['read.js','small.js'])
                self.assertEqual([row['index'] for row in json.loads(raw)['blocked']],[1,2,3,4])
                self.assertEqual(broker.limit_reasons,{'discovery','bytes'})
                self.assertEqual(broker.calls,probe.DISCOVERY_BUDGET+1)

    def test_project_deadline_only_counts_delivered_sources_and_keeps_retry_bounded(self):
        from contextlib import contextmanager
        with TemporaryDirectory() as t:
            root=Path(t).resolve()
            (root/'app.py').write_text('ready = True\n')
            seen=[]
            for extended,limit in [(False,180),(True,360)]:
                progress=[]
                @contextmanager
                def fake_session(*args,**kwargs):
                    def rpc(_rid,method,_params,**kw):
                        if method=='thread/start':
                            return dict(thread=dict(id='fixture-thread',ephemeral=True,environments=[]),
                                approvalPolicy='never',modelProvider='openai',
                                sandbox=dict(type='readOnly',networkAccess=False),
                                instructionSources=[],runtimeWorkspaceRoots=[])
                        self.assertEqual(method,'turn/start')
                        self.assertEqual(kw['timeout'],limit)
                        return {'turn':{'id':'fixture-turn'}}
                    def listen(observe,left):
                        self.assertTrue(0<left<=limit)
                        observe(dict(method='turn/started',params=dict(threadId='fixture-thread',turn={'id':'fixture-turn'})))
                        observe(dict(id='one',method='item/tool/call',params=dict(threadId='fixture-thread',turnId='fixture-turn',
                            callId='one',tool='project_read_files',arguments={'paths':['app.py','missing.py']})))
                        raise probe.codex_account.RPCTimeout()
                    yield rpc,listen,seen.append
                with probe.ProjectSources(root,desk.scan(root),valid=desk.valid,blocked=desk.BLOCKED_NAME.search,
                                           protected=desk.protected_source) as tool, \
                     mock.patch.object(probe.codex_account,'chatgpt_email',return_value='fixture@example.invalid'), \
                     mock.patch.object(probe.explain_stream,'isolated',return_value=root), \
                     mock.patch.object(probe.codex_account,'session',side_effect=fake_session):
                    with self.assertRaises(probe.ProjectDeadline) as caught:
                        probe.invoke(root,tool,'fixture',{},desk.PROJECT_SCHEMA,'','',progress=progress.append,extended_wait=extended)
                    exc=caught.exception
                    self.assertEqual((exc.timeout,exc.stage,exc.files,exc.calls),(limit,'running',1,1))
                    self.assertEqual(progress[-2:],['project_read','project_sources_delivered'])
                    self.assertIn('已向本轮交付 1 个完整文件',exc.user_message())
            self.assertEqual(len(seen),2,'exactly one dispatch for each explicit attempt')

    def test_large_project_prefix_does_not_spend_pages_and_broad_scan_has_reserve(self):
        with TemporaryDirectory() as td:
            root=Path(td).resolve()
            for module in range(9):
                folder=root/f'a{module:02d}-unrelated'/'src'
                folder.mkdir(parents=True)
                for i in range(240):
                    (folder/f'Unused{i:03d}.java').write_text('class Unrelated {}\n//'+('irrelevant filler '*270))
            name='z-target/backend/src/StockService.java'
            path=root/name;path.parent.mkdir(parents=True)
            path.write_text('public class StockService { boolean LINKED_STOCK_RULE = true; }\n')
            options=dict(valid=desk.valid,blocked=desk.BLOCKED_NAME.search,protected=desk.protected_source)
            with probe.ProjectSources(root,desk.scan(root),**options) as project:
                listed=json.loads(project.call('project_list_files',dict(prefix='z-target/backend')))
                self.assertEqual(listed,dict(files=[name],nextCursor=None))
                self.assertEqual(project.calls,1)
                for _ in range(3):
                    broad=json.loads(project.call('project_search_sources',dict(query='LINKED_STOCK_RULE')))
                    self.assertTrue(broad['truncated'])
                    self.assertIn('narrower',broad['next'])
                self.assertLessEqual(project.scanned,probe.SCAN_BUDGET-probe.SCOPED_SCAN_RESERVE)
                scoped=json.loads(project.call('project_search_sources',dict(query='LINKED_STOCK_RULE',prefix='z-target/backend')))
                self.assertEqual([row['path'] for row in scoped['matches']],[name])
                self.assertFalse(scoped['truncated'])
                self.assertEqual(scoped['scanned'],1)
                self.assertLessEqual(project.scanned,probe.SCAN_BUDGET)
                self.assertEqual(list(project.reads),[],'discovery must not send file contents')
