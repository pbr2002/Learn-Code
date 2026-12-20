"""Offline App Server gate, authentication boundaries and fail-safe transport tests."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import codex_account
import explain_stream as stream
import desk


class ExplainPilotTests(TestCase):
    def test_preview_is_decoded_from_explicit_final_answer_only(self):
        p=stream.ExplainPreview('thread','turn',approved=True)
        def event(method,**params):
            return p.on_notification(dict(method=method,params=dict(threadId='thread',turnId='turn',**params)))
        for item in (dict(type='reasoning',id='private',phase='final_answer'),
                     dict(type='agentMessage',id='comment',phase='commentary'),
                     dict(type='agentMessage',id='partial',phase='partial_answer'),
                     dict(type='agentMessage',id='unknown',phase=None),
                     dict(type='agentMessage',id='moderated',phase='final_answer',moderation={'moderated':True})):
            event('item/started',item=item)
            self.assertEqual(event('item/agentMessage/delta',itemId=item['id'],delta='{"answer":"MUST_NOT_SHOW."}'),'')
        event('item/started',item=dict(type='agentMessage',id='final',phase='final_answer'))
        self.assertEqual(p.on_notification(dict(method='item/agentMessage/delta',params=dict(
            threadId='thread',turnId='other-turn',itemId='final',delta='No.'))),'')
        self.assertEqual(event('item/agentMessage/delta',itemId='final',delta='{"answ'),'')
        self.assertEqual(event('item/agentMessage/delta',itemId='final',delta=r'er":"第一句\u300'),'')
        self.assertEqual(event('item/agentMessage/delta',itemId='final',delta='2第二句'),'第一句。')
        self.assertEqual(event('item/agentMessage/delta',itemId='final',delta='。","example":"UNVALIDATED_OTHER_FIELD。"}'),'第二句。')
        self.assertEqual(event('item/reasoning/summaryTextDelta',itemId='final',delta='MUST_NOT_SHOW.'),'')
        event('item/started',item=dict(type='agentMessage',id='secret',phase='final_answer'))
        self.assertEqual(event('item/agentMessage/delta',itemId='secret',delta='{"answer":"sk-1234'),'')
        self.assertEqual(event('item/agentMessage/delta',itemId='secret',delta='5678901234。'),'')
        event('turn/completed',turn=dict(id='turn'))
        self.assertEqual(event('item/agentMessage/delta',itemId='final',delta='结束。'),'')
        self.assertFalse(stream.ExplainPreview('thread','turn',approved=False).enabled)

    def test_no_untrusted_home_or_auth_aliases(self):
        with TemporaryDirectory() as b:
            base=Path(b).resolve()
            root=stream.isolated(base,create=True)
            self.assertEqual(root.stat().st_mode&0o777,0o700)
            fake=base/'not-a-real-secret';fake.write_text('MOCK')
            (root/'auth.json').symlink_to(fake)
            with self.assertRaises(stream.StreamUnavailable):stream.isolated(base)
            (root/'auth.json').unlink()
            os.link(fake,root/'auth.json')
            (root/'auth.json').chmod(0o600)
            with self.assertRaises(stream.StreamUnavailable):stream.isolated(base)
            (root/'auth.json').unlink()
            (root/'config.toml').symlink_to(base/'absent-config')
            with self.assertRaises(stream.StreamUnavailable):stream.isolated(base)
            (root/'config.toml').unlink()
            root.rmdir();root.symlink_to(base)
            with self.assertRaises(stream.StreamUnavailable):stream.isolated(base)

    def test_recognizes_official_system_bootstrap_without_allowing_user_skills(self):
        with TemporaryDirectory() as b:
            base=Path(b).resolve()
            root=stream.isolated(base,create=True)
            canonical=root/'skills'/'.system'
            canonical.mkdir(parents=True)
            (canonical/'stock-metadata').write_text('synthetic bootstrap')
            self.assertEqual(stream.isolated(base),root)
            (root/'skills'/'custom').mkdir()
            with self.assertRaises(stream.StreamUnavailable):stream.isolated(base)
            (root/'skills'/'custom').rmdir()
            (canonical/'unsafe').symlink_to(base)
            with self.assertRaises(stream.StreamUnavailable):stream.isolated(base)

    def test_preflight_vs_post_dispatch(self):
        with TemporaryDirectory() as b:
            home=Path(b).resolve();stream.isolated(home,create=True)
            calls=[]
            def mock_session(*args,account='same@example.invalid',safe=True,after=False,**kw):
                @contextmanager
                def session():
                    def rpc(id,method,params,**opts):
                        calls.append((method,params))
                        if method=='account/read':return {'account':{'type':'chatgpt','email':account}}
                        if method=='thread/start':return dict(thread=dict(id='t',ephemeral=True,environments=[]),cwd='/tmp/isolate',
                            runtimeWorkspaceRoots=[],instructionSources=[],modelProvider='openai',
                            approvalPolicy='never',sandbox={'type':'readOnly','networkAccess':not safe})
                        assert params['input'][0]['text_elements']==[] and params['effort']=='high'
                        assert params['sandboxPolicy']=={'type':'readOnly','networkAccess':False}
                        assert params['approvalPolicy']=='never'
                        if after:raise codex_account.RPCError()
                        return {'turn':{'id':'turn'}}
                    def listen(receive,timeout):
                        def step(method,**params):return receive(dict(method=method,params=dict(threadId='t',**params)))
                        step('turn/started',turn={'id':'turn'})
                        step('item/started',turnId='turn',item={'type':'agentMessage','phase':'final_answer','id':'a'})
                        step('item/agentMessage/delta',turnId='turn',itemId='a',delta='{"answer":"回复已到。')
                        answer=dict(answer='回复已到。完整。',steps=[],example='',check='',follow_up='')
                        step('item/completed',turnId='turn',item={'type':'agentMessage','phase':'final_answer','id':'a','text':json.dumps(answer)})
                        self.assertTrue(step('turn/completed',turn={'id':'turn','status':'completed'}))
                    yield rpc,listen,lambda _frame:None
                return session()
            real_read=codex_account.chatgpt_email
            def email(rpc=None):return 'same@example.invalid' if rpc is None else real_read(rpc)
            previews=[]
            def accept():return stream.invoke(home,'approved',{},'','high',progress=lambda _:None,preview=previews.append)
            with mock.patch('coach.model_options'),mock.patch('codex_account.chatgpt_email',side_effect=email):
                for flags in ({'safe':False},{'account':'wrong@example.invalid'}):
                    calls.clear()
                    with mock.patch('codex_account.session',side_effect=lambda *a,**k:mock_session(*a,**k,**flags)):
                        with self.assertRaises(stream.StreamUnavailable):accept()
                    self.assertNotIn('turn/start',[m for m,_ in calls])
                with mock.patch('codex_account.session',side_effect=lambda *a,**k:mock_session(*a,**k,after=True)):
                    with self.assertRaisesRegex(ValueError,'未自动重发'):accept()
                with mock.patch('codex_account.session',side_effect=mock_session):
                    self.assertEqual(accept()['answer'],'回复已到。完整。')
                self.assertEqual(previews,['回复已到。'])

    def test_browser_never_opened_without_consent(self):
        with sqlite3.connect(':memory:') as db,mock.patch('explain_stream.ensure_login') as login:
            db.execute('CREATE TABLE preferences (key TEXT PRIMARY KEY,value TEXT)')
            self.assertFalse(desk.explain_settings(db,{'action':'stream_status'})['enabled'])
            with self.assertRaises(ValueError):desk.explain_settings(db,{'action':'stream_login'})
            login.assert_not_called()
            login.return_value=True
            self.assertTrue(desk.explain_settings(db,{'action':'stream_login','approved':True})['enabled'])
            login.assert_called_once()
            self.assertFalse(desk.explain_settings(db,{'action':'stream_disable'})['enabled'])
