"""Offline tests for sanitizing the actual Codex CLI NDJSON process stream."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import coach


class ChatProgressTests(TestCase):
    def test_only_verified_turn_start_is_reported(self):
        code = """
import sys,time
assert sys.stdin.buffer.read()==b'fixture input'
sys.stdout.write('{"type":"item.updated","item":{"type":"reasoning","text":"private raw content"}}\\n')
sys.stdout.write('{"type":"turn.star')
sys.stdout.flush()
time.sleep(.05)
sys.stdout.write('ted"}\\n{"type":"turn.started"}\\n')
sys.stdout.write('{"type":"turn.completed"}\\n')
sys.stdout.flush()
"""
        stages = []
        with TemporaryDirectory() as path:
            p = coach.run_chat_command([sys.executable, '-c', code], input=b'fixture input',
                                       timeout=3, cwd=path, env=None, progress=stages.append)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, b'')
        self.assertEqual(stages, ['running', 'turn_finished'])

    def test_invoke_uses_connection_real_start_and_validation_stages(self):
        fake = """
#!/usr/bin/env python3
import sys,json
from pathlib import Path
args=sys.argv[1:]
if args[:2]==['login','status']:
 print('Logged in using ChatGPT')
 sys.exit(0)
assert args[:2]==['exec','--json']
assert '--ignore-user-config' in args and '--output-last-message' in args
data=json.loads(sys.stdin.read().splitlines()[-1])
assert data['question']=='fixture'
print(json.dumps(dict(type='turn.started')),flush=True)
Path(args[args.index('--output-last-message')+1]).write_text(json.dumps(dict(answer='answer')))
print(json.dumps(dict(type='turn.completed')),flush=True)
""".lstrip()
        with TemporaryDirectory() as td:
            launcher = Path(td)/'transport'
            launcher.write_text(fake)
            launcher.chmod(0o700)
            stages = []
            with patch.object(coach,'environment',return_value=(str(launcher),dict(PATH='/usr/bin:/bin'))):
                result=coach.invoke('prompt',{'question':'fixture'},{},progress=stages.append)
        self.assertEqual(result,{'answer':'answer'})
        self.assertEqual(stages,['connecting','waiting','running','turn_finished','validating'])

    def test_only_allowlisted_typed_tool_metadata_is_reported(self):
        private='PRIVATE_REASONING_OR_TOOL_CONTENT'
        cli=(
            {'type':'item.completed','item':{'type':'command_execution','status':'completed','command':'cat before.py'}},
            {'type':'turn.started'},
            {'type':'item.completed','item':{'type':'reasoning','text':private,'status':'completed',
                                             'command':'cat counterfeit.py', 'tool':'read_file'}},
            {'type':'item.completed','item':{'type':'agent_message','text':private}},
            {'type':'item.started','item':{'type':'command_execution','status':'in_progress','command':'cat src/only.py'}},
            {'type':'item.completed','item':{'type':'command_execution','status':'completed','command':'cat src/only.py','aggregated_output':private}},
            {'type':'item.started','item':{'type':'mcp_tool_call','status':'in_progress','tool':private,'arguments':{private:3}}},
            {'type':'item.updated','item':{'type':'mcp_tool_call','status':'in_progress','progress':private}},
            {'type':'item.completed','item':{'type':'mcp_tool_call','status':'failed','error':{'message':private}}},
            {'type':'item.completed','item':{'type':'command_execution','status':'supposedly','command':'cat fake.py'}},
            {'type':'turn.completed'},
            {'type':'item.completed','item':{'type':'command_execution','status':'completed','command':'cat after.py'}})
        raw=''.join(json.dumps(event)+'\n' for event in cli)
        script='print('+repr(raw)+',end="",flush=True)'
        with TemporaryDirectory() as td:
            stages=[]
            result=coach.run_chat_command([sys.executable,'-c',script],input=b'',timeout=3,
                                          cwd=td,env=None,progress=stages.append,announce_dispatch=True)
        self.assertEqual(stages,['waiting','running','read_started','read_finished','tool_started','tool_failed','turn_finished'])
        self.assertNotIn(private,repr(stages))
        self.assertEqual(result.stdout,b'')
        self.assertIsNone(coach.chat_tool_progress({'type':'item.started','item':{'type':'reasoning','text':private}}))
        self.assertEqual(coach.chat_tool_progress({'type':'item.started','item':{'type':'command_execution','command':'cat a.py > b.py',
                                                                                'status':'in_progress'}}),'tool_started')

    def test_chat_deadline_reports_observed_phase_not_a_network_diagnosis(self):
        with TemporaryDirectory() as td:
            for payload,stage,text in [
                ('','waiting','还没有收到 Codex 开始'),
                ('{"type":"turn.started"}','running','Codex 已开始'),
                ('{"type":"turn.started"}\n{"type":"turn.completed"}','exporting','Codex 已报告本轮结束'),
            ]:
                script='import time;print('+repr(payload)+',flush=True);time.sleep(2)'
                with self.assertRaises(coach.ChatDeadline) as caught:
                    coach.run_chat_command([sys.executable,'-c',script],input=b'',timeout=.24,cwd=td,env=None,progress=lambda _:None)
                self.assertEqual(caught.exception.stage,stage)
                message=caught.exception.user_message(edits=True)
                self.assertIn(text,message)
                self.assertIn('没有写入任何文件',message)
                self.assertNotIn('网络',message)

    def test_no_started_signal_stays_honest(self):
        with TemporaryDirectory() as td:
            stages=[]
            with self.assertRaises(subprocess.TimeoutExpired):
                coach.run_chat_command([sys.executable,'-c','import time;time.sleep(2)'],input=b'',
                                       timeout=.13,cwd=td,env=None,progress=stages.append)
        self.assertEqual(stages,[])
