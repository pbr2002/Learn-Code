from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import os
import stat
from uuid import uuid4

import desk


class AutomaticSourceBatch(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base=Path(self.tmp.name).resolve()
        self.root=base/'project'
        self.root.mkdir()
        self.common=dict(root=str(self.root),workspace=desk.project_id(self.root),conversation=uuid4().hex)
        self.names=['a.py','b.py']
        for name in self.names:
            (self.root/name).write_bytes(b'def value():\r\n    return 1\r\n')
        overrides=patch.multiple(desk,HOME=base/'state')
        overrides.start()
        self.addCleanup(overrides.stop)
        self.native=uuid4().hex
        self.original=self.disk()

    def disk(self):
        return {n:(self.root/n).read_bytes() for n in self.names}

    def send(self,action,**kwargs):
        return desk.run(dict(self.common,action=action,**kwargs))

    def proposal(self,names=None,*,policy=True,request='将函数的业务返回值改成 2。',native=True,interfere=None):
        names=names or self.names
        optimize=lambda *_a,**_k:dict(kind='proposal',message='确认正常修改。',optimized_prompt=request)
        with patch.object(desk.coach,'optimize',optimize):
            card=self.send('chat_optimize',mode='propose',question=request,workflow_attempt=uuid4().hex)['workflow']
        self.attempt=uuid4().hex
        opt=dict(question='满意，执行',chat_workflow_required=True,approve_workflow=True,
                 approved_workflow=card['id'],workflow_attempt=self.attempt,
                 persistent_consent=desk.project_persistent.CONSENT)
        if policy:opt['auto_write_policy']='ordinary-source-v1'
        if native:opt['native_change_session']=self.native
        def fixture(_home,_db,_key,broker,*_a,**_k):
            edits=[]
            for name in names:
                broker.call('project_read_file',{'path':name})
                source=broker.reads[name]['text']
                revised=source.replace('return 1','return 2').replace('v: 1','v: 2')
                edits.append(dict(name=name,revised=revised,notes=[]))
            if interfere:interfere()
            return dict(answer='已给出差异。',edits=edits,pending_files=[])
        with patch.object(desk.project_persistent,'invoke',fixture):
            return self.send('project_propose_auto',**opt)

    def act(self,bid,undo=False,**overrides):
        args=dict(batch=bid,receipt_attempt=self.attempt,native_change_session=self.native)
        args.update(overrides)
        return self.send('undo_auto_batch' if undo else 'apply_auto_ticket',**args)

    def test_two_file_write_only_after_native_ticket_and_undo(self):
        result=self.proposal()
        ticket=result['autoTicket']
        self.assertEqual(self.disk(),self.original)
        with self.assertRaises(ValueError):
            self.act(ticket,native_change_session=uuid4().hex)
        with self.assertRaises(ValueError):
            desk.run(dict(self.common,action='apply_auto_ticket',conversation='base',batch=ticket,
                          receipt_attempt=self.attempt,native_change_session=self.native))
        saved=self.act(ticket)['saved']
        self.assertEqual(self.disk(),{n:v.replace(b'return 1',b'return 2') for n,v in self.original.items()})
        self.assertEqual(len(saved),2)
        with self.assertRaises(ValueError):self.act(ticket)
        with self.assertRaises(ValueError):self.act(ticket,undo=True)
        for item in saved:
            receipt=self.send('codex_edit_receipt',receipt=item['receipt'],receipt_attempt=self.attempt)
            self.assertEqual(receipt['testStatus'],'not_run')
        self.assertEqual(self.send('history'),[])
        self.assertEqual(len(self.act(ticket,undo=True,approved=True,native_change_session=uuid4().hex)['undone']),2)
        self.assertEqual(self.disk(),self.original)
        self.assertEqual(self.send('history'),[])
        self.assertEqual(self.send('codex_edit_receipt',receipt=saved[0]['receipt'],receipt_attempt=self.attempt)['kind'],'saved')

    def test_protected_config_and_old_approval_whole_batch_not_written(self):
        (self.root/'settings.yml').write_text('v: 1\n')
        mixed=self.proposal(['a.py','settings.yml'])
        self.assertIn('autoDeferred',mixed)
        self.assertNotIn('autoTicket',mixed)
        self.assertEqual(len(mixed['edits']),2)
        self.assertEqual(self.disk(),self.original)
        for kwargs in (dict(policy=False),dict(native=False),dict(request='只检查，不要修改代码')):
            not_auto=self.proposal(**kwargs)
            self.assertNotIn('autoTicket',not_auto)
        self.assertEqual(self.disk(),self.original)

    def test_same_bytes_externally_replaced_after_read_and_after_offer(self):
        target=self.root/'b.py'
        alternate=self.root/'tmp.py'
        def replace():
            alternate.write_bytes(target.read_bytes())
            alternate.replace(target)
        changed=self.proposal(interfere=replace)
        self.assertIn('autoDeferred',changed)
        self.assertEqual(self.disk(),self.original)
        result=self.proposal()
        replace()
        self.assertFalse(self.act(result['autoTicket'])['saved'])
        self.assertEqual(self.disk(),self.original)

    def test_stale_member_denies_entire_undo(self):
        result=self.proposal()
        self.assertEqual(len(self.act(result['autoTicket'])['saved']),2)
        (self.root/'b.py').write_bytes(b'new user data\n')
        now=self.disk()
        self.assertFalse(self.act(result['autoTicket'],undo=True,approved=True)['undone'])
        self.assertEqual(self.disk(),now)

    def test_compensates_mid_commit_error_no_partial_writes(self):
        answer=self.proposal()
        real=os.replace
        calls=0
        def replace(src,tgt,**kwargs):
            nonlocal calls
            calls+=1
            if calls==2:
                raise OSError('injected single native rename failure')
            return real(src,tgt,**kwargs)
        with patch.object(desk.os,'replace',replace):
            self.assertFalse(self.act(answer['autoTicket'])['saved'])
        self.assertEqual(calls,3)
        self.assertEqual(self.disk(),self.original)
        self.assertFalse(list(self.root.glob('.learn-code-*')))
        with desk.connect() as db:
            self.assertEqual(db.execute("select count(*) from codex_edit_receipts where kind='saved'").fetchone()[0],0)
