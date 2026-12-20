"""Change Code receipts are private to the original conversation, not lessons."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desk


class CodexReceiptBacklog(TestCase):
    def test_diff_preview_and_save_stay_in_conversation_with_test_status(self):
        with TemporaryDirectory() as td:
            base=Path(td).resolve();root=base/'project';root.mkdir()
            f=root/'app.py';f.write_text('value = 1\n')
            ws=desk.project_id(root)
            conv='a'*32
            attempt='b'*32
            def run(action,**kw):
                return desk.run(dict(action=action,root=str(root),workspace=ws,**kw))
            q=dict(name='app.py',sha=desk.read(root,'app.py')['sha'],text='value = 2\n',source='Codex 项目建议',
                   conversation=conv,receipt_attempt=attempt,summary='变更说明',request='只改 app.py。')
            with patch.object(desk,'HOME',base/'db'):
                with desk.connect() as db:
                    legacy=desk.save(db,'project','早期旧记录','Codex 项目建议',{'patch':'old'})
                pre=run('preview',**q)
                self.assertEqual(f.read_text(),'value = 1\n')
                self.assertEqual([h['id'] for h in run('history')],[legacy])
                row=run('codex_edit_receipt',conversation=conv,receipt_attempt=attempt,receipt=pre['receipt'])
                self.assertEqual(row['patch'],pre['patch'])
                self.assertEqual(row['kind'],'preview')
                self.assertEqual(row['testStatus'],'not_run')
                for query in ({'conversation':'c'*32,'receipt_attempt':attempt},{'conversation':conv,'receipt_attempt':'d'*32}):
                    with self.assertRaisesRegex(ValueError,'找不到'):
                        run('codex_edit_receipt',receipt=pre['receipt'],**query)
                with self.assertRaisesRegex(ValueError,'编号'):
                    run('apply',**{**q,'receipt_attempt':''})
                self.assertEqual(f.read_text(),'value = 1\n')
                with self.assertRaisesRegex(ValueError,'确认'):
                    run('apply_selected',rows=[dict(q,workspace=ws,test_status='pass')])
                save=run('apply_selected',approved=True,rows=[dict(q,workspace=ws,test_status='pass')])['saved'][0]
                self.assertEqual(f.read_text(),'value = 2\n')
                archived=run('codex_edit_receipt',conversation=conv,receipt_attempt=attempt,receipt=save['receipt'])
                self.assertEqual(archived['patch'],pre['patch'])
                self.assertEqual(archived['kind'],'saved')
                self.assertEqual(archived['testStatus'],'pass')
                self.assertFalse(archived['comboTested'])
                self.assertEqual([h['id'] for h in run('history')],[legacy])
                self.assertEqual(run('load',id=legacy)['patch'],'old')

    def test_restore_requires_same_attempt_and_full_unchanged_snapshot(self):
        import json
        with TemporaryDirectory() as td:
            base=Path(td).resolve();root=base/'project';root.mkdir()
            a,b,c=[root/f'{n}.py' for n in 'abc']
            a.write_bytes(b'value = 1\r\n\r\n')
            b.write_text('value = 1\nkeep = True\n')
            c.write_text('value = 1')
            ws=desk.project_id(root); conversation='a'*32; attempt='b'*32
            def run(action,**kw):
                return desk.run(dict(action=action,root=str(root),workspace=ws,**kw))
            scope=dict(conversation=conversation,receipt_attempt=attempt)
            with patch.object(desk,'HOME',base/'db'):
                records=[]
                for file,text in [(a,'value = 2\n\n'),(b,'value = 2\nkeep = True\n'),(c,'value = 2')]:
                    preview=run('preview',name=file.name,sha=desk.read(root,file.name)['sha'],text=text,
                                source='Codex 项目建议',**scope)
                    self.assertTrue(preview['restorable'])
                    records.append(preview['receipt'])
                run('set_codex_thread',mode='propose',conversation=conversation,state=dict(draft='',turns=[
                    dict(status='done',attempt=attempt,edits=[
                        dict(name=f.name,previewReceipt=i,applied=False,test=dict(status='fail') if f==a else {})
                        for f,i in zip((a,b,c),records)])]))
                with self.assertRaisesRegex(ValueError,'确认'):
                    run('apply_restored',**scope,receipts=records)
                missing=run('preview_restored',conversation='c'*32,receipt_attempt=attempt,receipts=records)
                self.assertFalse(missing['previews'])
                ready=run('preview_restored',**scope,receipts=records)
                self.assertEqual([r['name'] for r in ready['previews']],['a.py','b.py','c.py'])
                self.assertEqual(ready['previews'][0]['test_status'],'fail')
                self.assertEqual(a.read_bytes(),b'value = 1\r\n\r\n')
                # Changed line outside the 0-context diff invalidates the whole snapshot.
                b.write_text('value = 1\nkeep = False\n')
                insufficient=run('apply_restored',**scope,approved=True,receipts=records[:2])
                self.assertEqual(insufficient['saved'],[])
                self.assertEqual(a.read_bytes(),b'value = 1\r\n\r\n')
                self.assertEqual([r['name'] for r in insufficient['unavailable']],['b.py'])
                # Exact same file bytes under a new inode are not a reusable candidate.
                old_c=c.with_name('old.py');c.rename(old_c);c.write_bytes(old_c.read_bytes())
                self.assertFalse(run('preview_restored',**scope,receipts=records[2:])['previews'])
                with desk.connect() as db:
                    raw=db.execute('select data from codex_edit_receipts where id=?',(records[2],)).fetchone()[0]
                    record=json.loads(raw);record.pop('restoreVersion')
                    db.execute('update codex_edit_receipts set data=? where id=?',(json.dumps(record),records[2]))
                old=run('preview_restored',**scope,receipts=records[2:])
                self.assertIn('旧记录',old['unavailable'][0]['message'])
                result=run('apply_restored',**scope,approved=True,receipts=records[:1],text='untrusted body')
                self.assertEqual(a.read_bytes(),b'value = 2\r\n\r\n')
                self.assertEqual(len(result['saved']),1)
                saved=run('codex_edit_receipt',receipt=result['saved'][0]['receipt'],**scope)
                self.assertEqual(saved['testStatus'],'fail')
                self.assertFalse(run('preview_restored',**scope,receipts=records[:1])['previews'])
                self.assertEqual(run('history'),[])
