"""Continue the approved thread from durable saves without repeating the optimizer."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desk


class ContinueProjectTest(TestCase):
    def test_verified_scope_reused_once_and_writes_wait_for_batch_confirmation(self):
        with TemporaryDirectory() as td:
            base=Path(td).resolve()
            root=base/'project';root.mkdir()
            for name in ('a.py','b.py','c.py','outside.py'):(root/name).write_text('x = 1\n')
            calls=[]
            question='只修改 a.py、b.py、c.py，各文件把 x 调整为 2。'
            saved_file='x = 2\n'
            attempt='f'*32
            def invoke(_prompt,payload,schema,*_,**__):
                calls.append(payload)
                if 'optimized_prompt' in schema['properties']:
                    return dict(kind='proposal',message='满意吗？',optimized_prompt=question)
                if payload.get('confirmed_continuation'):
                    meta=payload['confirmed_continuation']
                    self.assertEqual(meta['applied'],['a.py'])
                    self.assertEqual(meta['pending'],['b.py','c.py'])
                    self.assertIn('a.py 已建议',meta['previous'])
                    self.assertEqual(next(f['text'] for f in payload['files'] if f['name']=='a.py'),saved_file)
                    return dict(answer='两项改动。',pending_files=[],edits=[dict(name=x,revised=saved_file,notes=[]) for x in meta['pending']])
                return dict(answer='a.py 已建议。下一步：b.py、c.py。',pending_files=['b.py','c.py'],
                    edits=[dict(name='a.py',revised=saved_file,notes=[])])
            def run(action,q='',**kw):
                return desk.run(dict(action=action,question=q,root=str(root),workspace=desk.project_id(root),**kw))
            def persist(turns,conversation='base'):
                run('set_codex_thread',mode='propose',conversation=conversation,state=dict(draft='',turns=turns))
            with patch.object(desk,'HOME',base/'data'),patch.object(desk.coach,'invoke',invoke):
                plan=run('chat_optimize',question,mode='propose')['workflow']
                result=run('project_propose_auto','满意，执行',approved_workflow=plan['id'],approve_workflow=True)
                edit=result['edits'][0]
                saved=run('apply',name='a.py',text=saved_file,sha=edit['source']['sha'],source='Codex 项目建议',summary=result['answer'],request=question,receipt_attempt='0'*32)
                self.assertTrue(saved['receipt'])
                self.assertEqual(run('history'),[])
                past=[dict(question=question,status='proposal',workflow=plan,workflowClosed=True),
                      dict(question='满意，执行',status='done',approvedWorkflow=plan['id'],approvedPrompt=question,
                        files=result['files'],snapshots=result['snapshots'],pendingFiles=result['pendingFiles'],
                        reply=dict(answer=result['answer']),edits=[dict(name='a.py',applied=True)])]
                persist(past)
                with self.assertRaisesRegex(ValueError,'新'):
                    run('continue_project','继续，把 outside.py 也改了',workflow_attempt=attempt)
                with self.assertRaisesRegex(ValueError,'确认'):
                    run('continue_project','继续',conversation='e'*32,workflow_attempt=attempt)
                (root/'b.py').write_text('x = 9\n')
                with self.assertRaisesRegex(ValueError,'发生了变化'):
                    run('continue_project','继续',workflow_attempt=attempt)
                (root/'b.py').write_text('x = 1\n')
                (root/'a.py').write_text('x = 8\n')
                with self.assertRaisesRegex(ValueError,'保存记录'):
                    run('continue_project','继续',workflow_attempt=attempt)
                (root/'a.py').write_text(saved_file)
                resumed=run('continue_project','OK，你把刚才没做完的继续吧',workflow_attempt=attempt)
                self.assertEqual([e['source']['name'] for e in resumed['edits']],['b.py','c.py'])
                self.assertEqual(set(f['name'] for f in calls[-1]['files']),{'a.py','b.py','c.py'})
                self.assertEqual(len(calls),3)
                self.assertEqual((root/'b.py').read_text(),'x = 1\n')
                self.assertEqual((root/'c.py').read_text(),'x = 1\n')
                self.assertEqual((root/'outside.py').read_text(),'x = 1\n')
                with self.assertRaisesRegex(ValueError,'不会自动重发'):
                    run('continue_project','继续',workflow_attempt=attempt)
                # A native continuation from an already-approved project read
                # keeps the on-demand tool route and the pending edit boundary.
                past[-1]['sourceCoverage']={'completeFiles':3,'toolCalls':4,'projectProbe':True}
                persist(past)
                def dynamic_resume(_home,_db,_key,broker,_prompt,payload,_schema,_model,_effort,**_):
                    self.assertEqual(payload['files'],[])
                    self.assertEqual(set(payload['allowed_edit_files']),{'b.py','c.py'})
                    self.assertEqual(payload['confirmed_continuation']['applied'],['a.py'])
                    for name in ('b.py','c.py'):broker.call('project_read_file',{'path':name})
                    return dict(answer='Reviewed pending files',edits=[
                        dict(name=name,revised=saved_file,notes=[]) for name in ('b.py','c.py')])
                with patch.object(desk,'project_connection_ready',return_value=True),patch('project_persistent.invoke',side_effect=dynamic_resume) as dynamic:
                    # An old dynamic plan without persistence approval only recovers a local card.
                    with desk.connect() as database:
                        prior_rows=database.execute('SELECT * FROM codex_prompt_workflows').fetchall()
                    offer=run('continue_project','继续未完成项',workflow_attempt='8'*32,chat_workflow_required=True)
                    self.assertIn('source_plan',offer['workflow'])
                    dynamic.assert_not_called()
                    with desk.connect() as database:
                        database.executemany('INSERT OR REPLACE INTO codex_prompt_workflows VALUES (?,?,?,?,?)',
                                             [tuple(row) for row in prior_rows])
                    direct=run('continue_project','继续未完成项',workflow_attempt='9'*32,chat_workflow_required=True,persistent_consent=desk.project_persistent.CONSENT)
                    dynamic.assert_called_once()
                self.assertTrue(direct['sourceCoverage']['projectProbe'])
                self.assertEqual(len(calls),3)
                rows=[dict(name=e['source']['name'],sha=e['source']['sha'],text=e['revised'],workspace=desk.project_id(root)) for e in direct['edits']]
                with self.assertRaisesRegex(ValueError,'确认'):
                    run('apply_selected',rows=rows)
                self.assertEqual((root/'b.py').read_text(),'x = 1\n')
                self.assertEqual(len(run('apply_selected',rows=rows,approved=True)['saved']),2)

    def test_legacy_clarification_does_not_erase_last_verified_plan(self):
        with TemporaryDirectory() as td:
            base=Path(td).resolve();root=base/'project';root.mkdir()
            for name in ('src.py','pending.py','outside.py'):(root/name).write_text('x = 1\n')
            ws=desk.project_id(root)
            with patch.object(desk,'HOME',base/'data'),patch.object(desk.coach,'invoke') as transport:
                def run(action,**kw):return desk.run(dict(action=action,root=str(root),workspace=ws,**kw))
                q='调整 src.py 和 pending.py'
                # Legacy versions put these saves in lessons; seed one without invoking today's writer.
                src=root/'src.py'
                before=src.read_text()
                src.write_text('x = 2\n')
                with desk.connect() as db:
                    data=desk.diff('src.py',before,src.read_text(),[])
                    desk.save(db,root.name,q,'Codex 项目建议',dict(data,workspace=ws,request=q,resultSha=desk.read(root,'src.py')['sha']))
                turns=[dict(status='proposal',question=q,workflow=dict(id='a'*32,kind='proposal',optimized_prompt=q),workflowClosed=True),
                      dict(status='done',question='满意，执行',approvedWorkflow='a'*32,approvedPrompt=q,
                        files=['src.py','pending.py'],reply=dict(answer='以下待处理：\n- pending.py\n- outside.py'),
                        edits=[dict(name='src.py',applied=True)]),
                      dict(status='clarify',question='继续吧',workflow=dict(id='b'*32,kind='clarify',message='请贴原计划'))]
                run('set_codex_thread',mode='propose',state=dict(draft='',turns=turns))
                answer=run('continue_project',question='那接下来你继续弄吧',workflow_attempt='c'*32)
                restored=answer['workflow']
                self.assertIn('仅限 pending.py。',restored['optimized_prompt'])
                self.assertNotIn('outside.py',restored['optimized_prompt'])
                self.assertIn(q,restored['optimized_prompt'])
                transport.assert_not_called()
                self.assertEqual((root/'pending.py').read_text(),'x = 1\n')

    def test_repeated_fixed_noop_is_local_recovery_and_dynamic_noop_stops(self):
        with TemporaryDirectory() as td:
            base=Path(td).resolve();root=base/'project';root.mkdir()
            for name,text in {
                'src/utils/request.js':'const x = 1\n','src/views/index.vue':'<template>Home</template>\n',
                'src/views/monitor/cache/index.vue':'<template>Cache</template>\n','src/plugins/modal.js':'const m = 1\n',
                'src/tool/genInfoForm.vue':'<template>Form</template>\n',
                'src/components/TopNav/index.vue':'<template>Nav</template>\n',
                'src/components/Editor/index.vue':'<template>Editor</template>\n',
                'package.json':'{"name":"fixture"}','pom.xml':'<project></project>\n'
            }.items():
                f=root/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(text)
            ws=desk.project_id(root)
            token='d'*32
            previous='在原批准范围继续核对之前留下的事项；没有业务规则的不要猜。'
            files=['src/utils/request.js','src/views/index.vue']
            stages=['缓存监控缺少 monitor/cache/index.vue 完整源码。','尚未读取 modal.js 和 genInfoForm.vue。',
                    '缺少 TopNav、Editor 当前完整源码。','没有 package.json 和后端构建配置。','首页业务规则未确定。']
            prior=dict(status='proposal',question='继续',workflow=dict(id=token,kind='proposal',optimized_prompt=previous),workflowClosed=True)
            finished=dict(status='done',question='继续未完成项',approvedWorkflow=token,approvedPrompt=previous,
                          files=files,edits=[],pendingFiles=files,blockedItems=stages,
                          snapshots={p:desk.read(root,p)['sha'] for p in files},sourceCoverage=dict(completeFiles=2,truncated=True))
            with patch.object(desk,'HOME',base/'state'),patch.object(desk.coach,'invoke') as ordinary,patch('project_persistent.invoke') as dynamic:
                def run(action,**q):return desk.run(dict(action=action,root=str(root),workspace=ws,**q))
                run('set_codex_thread',mode='propose',state=dict(draft='',turns=[prior,*[finished]*4]))
                recovery=run('continue_project',question='继续未完成项',workflow_attempt='b'*32,chat_workflow_required=True)['workflow']
                self.assertTrue(recovery['source_plan']['requires_probe'])
                self.assertEqual(recovery['source_plan']['recovered_count'],7)
                self.assertTrue({'src/views/monitor/cache/index.vue','src/plugins/modal.js','src/components/Editor/index.vue','package.json','pom.xml'}<=
                                {r['name'] for r in recovery['source_plan']['files']})
                self.assertNotIn('首页业务规则未确定',recovery['optimized_prompt'],'unverified blocked prose must not become a fresh instruction')
                ordinary.assert_not_called();dynamic.assert_not_called()
                finished['sourceCoverage']={'completeFiles':3,'toolCalls':7,'projectProbe':True}
                run('set_codex_thread',mode='propose',state=dict(draft='',turns=[prior,finished]))
                stop=run('continue_project',question='继续未完成项',workflow_attempt='c'*32,chat_workflow_required=True)['continuation_stop']
                self.assertIn('不会用同一份资料再次请求',stop['message'])
                self.assertIn('首页业务规则未确定。',stop['blocked_items'])
                ordinary.assert_not_called();dynamic.assert_not_called()

    def test_budget_exhausted_dynamic_recovers_only_literal_unread_sources_once(self):
        with TemporaryDirectory() as td:
            base=Path(td).resolve();root=base/'project';root.mkdir()
            known=['ui/src/request.js','pom.xml']
            unread=['ui/package.json','ui/src/views/monitor/cache/index.vue','ui/src/plugins/modal.js']
            withheld='ui/src/components/Editor/index.vue'
            for path in [*known,*unread,withheld,'ui/src/unrelated.py']:
                f=root/path;f.parent.mkdir(parents=True,exist_ok=True);f.write_text('Project fixture\n')
            fixed='在原批准的范围内完成有明确要求的修改。业务口径无法核对时单列。'
            token='e'*32
            prior=dict(status='proposal',question='继续未完成项',workflowClosed=True,selectedSources=known,
                       workflow=dict(id=token,kind='proposal',optimized_prompt=fixed,
                                     source_plan=dict(files=[dict(name=n) for n in [*known,withheld]])))
            latest=dict(status='done',approvedWorkflow=token,approvedPrompt=fixed,files=known,edits=[],pendingFiles=[],
                        sourceCoverage=dict(completeFiles=2,projectProbe=True,toolCalls=20,missing=[
                            dict(ref=unread[0],reason='已达到本轮项目查询上限。'),dict(ref=unread[1],reason='已达到本轮项目查询上限。')]),
                        reply=dict(answer='**历史待办源码定位**\n| 待办 | 路径 |\n'
                          '| 弹窗 | `plugins/modal.js` |\n| 编辑器 | `components/Editor/index.vue` |\n'
                          '### 验证结果\n不要把 unrelated.py 当作候选'),blockedItems=['业务口径未确定。'])
            diagnostic=dict(status='done',question='这个项目有没有运行错误？',reply=dict(answer=
                '## 可能出现的运行错误\n| 高 | `monitor/cache/index.vue` | 请求失败后应关闭加载状态 | 卡住 |\n'
                '| 中 | `plugins/modal.js` | 缺少实例时应安全退出 | 报错 |\n'
                '| 中 | `components/Editor/index.vue` | 应判断选区是否为空 | 报错 |\n'
                '## 与本次批准无关\n| 中 | `package.json` | 不要把这个当成授权修改 | 可读 |'))
            adoption=dict(status='done',question='OK，采取你的建议',edits=[dict(name=known[0],applied=True)])
            with patch.object(desk,'HOME',base/'data'),patch.object(desk.coach,'invoke') as ordinary,patch('project_persistent.invoke') as dynamic:
                def run(action,**kw):
                    return desk.run(dict(action=action,root=str(root),workspace=desk.project_id(root),**kw))
                run('set_codex_thread',mode='propose',state=dict(draft='',turns=[diagnostic,adoption,prior,latest]))
                card=run('continue_project',question='继续未完成项',workflow_attempt='b'*32,chat_workflow_required=True)['workflow']
                assert card['source_plan']['coverage_recovery']
                ordered=unread[1:]+unread[:1]
                self.assertEqual(card['source_plan']['priority_sources'],ordered)
                self.assertEqual(card['source_plan']['reconfirmed_edit_candidates'],unread[1:])
                self.assertIn('请求失败后应关闭加载状态',card['optimized_prompt'])
                self.assertNotIn('不把这个当成授权修改',card['optimized_prompt'])
                self.assertEqual(card['source_plan']['inherited_exclusions'],[withheld])
                self.assertNotIn('unrelated.py',card['optimized_prompt'])
                self.assertNotIn('编辑器',card['optimized_prompt'])
                ordinary.assert_not_called();dynamic.assert_not_called()
                def execute(_home,_db,_key,broker,_prompt,payload,_schema,_model,_effort,**opts):
                    self.assertEqual(payload['priority_unread_hints'],unread[1:])
                    self.assertEqual(payload['allowed_edit_files'],sorted(unread[1:]))
                    self.assertEqual(set(broker.names),set(unread[1:]))
                    self.assertEqual(payload['files'],[])
                    broker.call('project_read_files',{'paths':unread})
                    return dict(answer='业务口径未确定，没有授权改动。',edits=[])
                dynamic.side_effect=execute
                result=run('project_propose_auto',question='满意，执行',approved_workflow=card['id'],
                           approve_workflow=True,chat_workflow_required=True,persistent_consent=desk.project_persistent.CONSENT)
                self.assertEqual(result['files'],unread[1:])
                self.assertEqual(result['sourceCoverage']['toolCalls'],1)
                self.assertEqual(result['edits'],[])
                self.assertTrue(result['sourceCoverage']['coverageRecovery'])
                # A second exhausted result cannot keep offering repeated turns.
                run('set_codex_thread',mode='propose',state=dict(draft='',turns=[prior,latest,
                    dict(status='proposal',workflow=card,question='继续未完成项',workflowClosed=True),
                    {**latest,'approvedWorkflow':card['id'],'approvedPrompt':card['optimized_prompt']}]))
                stopped=run('continue_project',question='继续未完成项',workflow_attempt='c'*32,chat_workflow_required=True)
                self.assertIn('不会用同一份资料再次请求',stopped['continuation_stop']['message'])
                dynamic.assert_called_once();ordinary.assert_not_called()
