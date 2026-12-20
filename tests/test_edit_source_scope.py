"""Source review prioritizes full named files and fails safe without disclosure."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desk


class EditSources(TestCase):
    def test_ruoyi_shape_explicit_complete_and_coverage(self):
        self.maxDiff=None
        with TemporaryDirectory() as td:
            base=Path(td).resolve();root=base/'fixture';root.mkdir()
            files={
                'ruoyi-ui/src/views/monitor/cache/index.vue':'<template><div>cache body</div></template>',
                'ruoyi-ui/src/plugins/modal.js':'export const modal = 1\n',
                'ruoyi-ui/src/views/tool/gen/genInfoForm.vue':'<template><div>form body</div></template>',
                'ruoyi-ui/src/components/TopNav/index.vue':'<template><div>nav body</div></template>',
                'ruoyi-ui/src/components/Editor/index.vue':'<template><div>editor body</div></template>',
                'ruoyi-ui/package.json':'{"name":"demo"}',
                'ruoyi-ui/vue.config.js':'module.exports = {lintOnSave:false}',
                'ruoyi-ui/src/config/dev.properties':'password=short',
                'ruoyi-ui/src/dup1/ambiguous.js':'export const a = 0',
                'ruoyi-ui/src/dup2/ambiguous.js':'export const b = 0',
                'ruoyi-ui/src/huge.js':'x'*(desk.AUTO_FILE_BYTES+1),
            }
            for i in range(1,15):files[f'mention{i}.js']=f'export const x{i} = {i}\n'
            for i in range(25):files[f'unrelated{i}.js']='// modal nav config cache config author\n'
            for name,body in files.items():
                f=root/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(body)
            foreign=base/'outside.py';foreign.write_text('NEVER_SEND')
            (root/'alias.js').symlink_to(foreign)
            extra='、'.join(f'mention{i}.js' for i in range(1,15))
            text='检查 monitor/cache/index.vue、@/plugins/modal.js、genInfoForm.vue、TopNav/Editor、package.json 和构建配置。'+extra+'；alias.js、../outside.py、ambiguous.js、dev.properties、huge.js。'
            plan,chosen,_=desk.edit_source_scope(root,text,[],set())
            self.assertEqual(len(chosen),21)
            self.assertEqual(list(chosen)[0],'ruoyi-ui/src/views/monitor/cache/index.vue')
            self.assertEqual(list(chosen)[1],'ruoyi-ui/src/plugins/modal.js')
            self.assertTrue({k for k in files if '/components/' in k or k.endswith('package.json') or k.endswith('vue.config.js')}<=set(chosen))
            self.assertTrue(all(row['text']==files[n] for n,row in chosen.items()))
            self.assertEqual(set(x['ref'] for x in plan['missing']),{'alias.js','../outside.py','ambiguous.js','dev.properties','huge.js'})
            self.assertFalse(any('unrelated' in n for n in chosen))
            self.assertTrue(plan['wholeFiles'] and plan['truncated'])

    def test_aggregate_budget_keeps_first_full_named_files(self):
        with TemporaryDirectory() as td:
            root=Path(td).resolve()
            for n in ('a.js','b.js','c.js'):(root/n).write_text('/*'+'a'*70000+'*/')
            plan,selected,_=desk.edit_source_scope(root,'a.js、b.js、c.js',[],set())
            self.assertEqual(list(selected),['a.js','b.js'])
            self.assertEqual(plan['missing'][0]['ref'],'c.js')
            self.assertGreater(sum(v['bytes'] for v in plan['files']),140000)
            self.assertLessEqual(sum(v['bytes'] for v in plan['files']),desk.AUTO_CONTEXT_BYTES)

    def test_only_checked_unchanged_scope_is_sent_and_blocker_not_magic(self):
        with TemporaryDirectory() as td:
            base=Path(td).resolve();root=base/'project';root.mkdir()
            (root/'a.py').write_text('a = 1\n')
            (root/'b.py').write_text('b = 1\n')
            (root/'c.py').write_text('c = 1\n')
            ws=desk.project_id(root)
            calls=[]
            def transport(prompt,payload,schema,*a,**kw):
                calls.append(payload)
                if 'optimized_prompt' in schema['properties']:
                    self.assertNotIn('files',payload)
                    return dict(kind='proposal',message='范围确认',optimized_prompt='仅限 a.py、b.py、c.py、missing.py。')
                self.assertNotIn('c.py',[f['name'] for f in payload['files']])
                self.assertEqual([f['name'] for f in payload['files']],['a.py'])
                return dict(answer='可以先处理一个文件。',blocked_items=['上限规则未确认，先不改此规则。'],
                            pending_files=[],edits=[dict(name='a.py',revised='a = 2\n',notes=[])])
            with mock.patch('desk.HOME',base/'db'),mock.patch('coach.invoke',side_effect=transport):
                draft=desk.run(dict(action='chat_optimize',workspace=ws,root=str(root),mode='propose',question='检查 a.py 和 b.py'))
                plan=draft['workflow']['source_plan']
                self.assertEqual([x['name'] for x in plan['files']],['a.py','b.py','c.py'])
                self.assertIn('missing.py',[x['ref'] for x in plan['missing']])
                self.assertEqual(len(calls),1)
                (root/'b.py').write_text('b = 9\n')
                result=desk.run(dict(action='project_propose_auto',workspace=ws,root=str(root),question='满意，执行',
                    approved_workflow=draft['workflow']['id'],approve_workflow=True,source_files=['a.py','b.py']))
                self.assertEqual(result['sourceCoverage']['completeFiles'],1)
                self.assertEqual({x['ref'] for x in result['sourceCoverage']['missing']},{'b.py','c.py','missing.py'})
                self.assertEqual(result['blockedItems'],['上限规则未确认，先不改此规则。'])
                self.assertEqual((root/'a.py').read_text(),'a = 1\n')

    def test_continuation_recovered_names_require_review_before_disclosure(self):
        with TemporaryDirectory() as td:
            base=Path(td).resolve();root=base/'fixture';root.mkdir()
            for name in ('done.py','monitor/cache/index.vue','modal.js','else.py'):
                f=root/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text('original\n')
            saved=root/'done.py';saved.write_text('saved\n')
            ws=desk.project_id(root)
            original='核对 done.py，继续 monitor/cache/index.vue 和 modal.js。'
            token='a'*32
            with mock.patch('desk.HOME',base/'db'),mock.patch('coach.invoke') as codex:
                with desk.connect() as db:
                    diff=desk.diff('done.py','original\n','saved\n',[])
                    desk.save(db,root.name,original,'Codex 项目建议',{**diff,'workspace':ws,'request':original,'resultSha':desk.read(root,'done.py')['sha']})
                turns=[dict(status='proposal',question=original,workflow=dict(id=token,kind='proposal',optimized_prompt=original),workflowClosed=True),
                       dict(status='done',question='满意，执行',approvedWorkflow=token,approvedPrompt=original,
                            files=['done.py'],reply=dict(answer='只能静态检查，另外两份源码未覆盖。'),edits=[dict(name='done.py',applied=True)])]
                desk.run(dict(action='set_codex_thread',workspace=ws,root=str(root),mode='propose',state=dict(draft='',turns=turns)))
                result=desk.run(dict(action='continue_project',workspace=ws,root=str(root),question='继续未完成项',workflow_attempt='b'*32))
                plan=result['workflow']['source_plan']
                self.assertEqual({x['name'] for x in plan['files']},{'monitor/cache/index.vue','modal.js'})
                self.assertNotIn('done.py',[x['name'] for x in plan['files']])
                self.assertNotIn('else.py',[x['name'] for x in plan['files']])
                codex.assert_not_called()
