"""Project-scoped Codex threads with a bounded, app-owned read-only MCP broker."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time

import coach
import codex_account
import explain_stream
import project_probe

PROFILE='learn_code_broker_only'
SERVER='learn_code_project'
WIRE_LIMIT=360_000
# A persisted model context can contain old read results. This label represents
# an explicit consent to retain them and use them in the same project chat.
CONSENT='retain-project-context-v1'
THREAD_ID=re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
TERMINAL_STATES=frozenset(('completed','failed','interrupted'))


class PendingProjectRun(ValueError):
    # Last request may have reached Codex; never claim it can safely replay.
    pass


def compact(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))


def private_dir(parent,name):
    path=parent/name
    path.mkdir(mode=0o700,exist_ok=True)
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or path.resolve()!=path:
        raise ValueError('持久会话目录不能安全使用。未发送内容。')
    return path


def account_key(rpc):
    data=rpc(2,'account/read',{'refreshToken':False})
    account=data.get('account')
    if not isinstance(account,dict) or account.get('type')!='chatgpt':
        raise project_probe.ProjectSignInRequired()
    email=account.get('email')
    routing=data.get('workspaceRouting')
    if not isinstance(email,str) or not email.strip():
        raise project_probe.ProjectSignInRequired()
    # Do not compare plan, display names or subscription state.
    if not isinstance(routing,dict):
        # An unverified routing identity cannot be used for persistent resume.
        raise project_probe.ProjectSignInRequired()
    work=routing.get('chatgptAccountId') or routing.get('workspaceId')
    origin=routing.get('backendOrigin')
    override=routing.get('accountRoutingOverride')
    if (not isinstance(work,str) or not work.strip() or not isinstance(origin,str) or not origin.strip()
        or not isinstance(override,(type(None),str,bool,dict))):
        raise project_probe.ProjectSignInRequired()
    identity=[email.strip().casefold(),work,origin,override]
    for label in ('accountId','userId'):
        field=account.get(label)
        if field is not None and (not isinstance(field,str) or not field):
            raise project_probe.ProjectSignInRequired()
        identity.append(field)
    return hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def verify_optimization_binding(db,work,root):
    row=db.execute('SELECT identity,pending,root_identity FROM codex_persistent_threads WHERE work=?',(work,)).fetchone()
    if row is None:
        return
    info=root.stat()
    if row['pending'] or row['root_identity']!=f'{info.st_dev}:{info.st_ino}':
        raise ValueError('原持久会话的项目或上次执行状态无法核对。未发送对话，请另开新对话。')
    try:
        with codex_account.session() as (rpc,_):
            if account_key(rpc)!=row['identity']:
                raise ValueError('当前账号不是原持久会话的账号。未发送对话，请另开新对话。')
    except (project_probe.ProjectSignInRequired,codex_account.RPCError,OSError,subprocess.SubprocessError):
        raise ValueError('无法核对原持久会话所属账号，未发送对话。') from None


@contextlib.contextmanager
def serve(project,progress,armed):
    with tempfile.TemporaryDirectory(prefix='lc-persist-',dir='/tmp') as directory:
        address=str(Path(directory)/'reader.sock')
        class Reader(socketserver.StreamRequestHandler):
            def handle(self):
                self.request.settimeout(3)
                try:
                    raw=self.rfile.readline(32769)
                    if not raw.endswith(b'\n') or len(raw)>32768:
                        return
                    if not armed.is_set():
                        raise project_probe.SourceBlocked('本轮尚未开放文件读取。')
                    q=json.loads(raw)
                    tool,args=q.get('name'),q.get('arguments')
                    if tool not in project_probe.TOOL_NAMES or not isinstance(args,dict):
                        raise project_probe.SourceBlocked('此操作不在项目查阅权限内。')
                    progress({'project_list_files':'project_list','project_search_sources':'project_search',
                              'project_read_file':'project_read','project_read_files':'project_read'}[tool])
                    before=len(project.reads)
                    try:
                        output=project.call(tool,args)
                    except project_probe.SourceBlocked as e:
                        project.failure(tool,args,str(e));raise
                    if len(project.reads)>before:
                        progress('project_sources_delivered')
                    result={'content':[{'type':'text','text':output}]}
                except project_probe.SourceBlocked as e:
                    result={'isError':True,'content':[{'type':'text','text':str(e)}]}
                except (OSError,UnicodeError,ValueError,TypeError,AttributeError):
                    result={'isError':True,'content':[{'type':'text','text':'未能安全读取该项目内容。'}]}
                try:
                    self.wfile.write((compact(result)+'\n').encode())
                except OSError:
                    pass
        with socketserver.UnixStreamServer(address,Reader) as server:
            thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True)
            thread.start()
            try:
                yield address
            finally:
                server.shutdown()
                thread.join()


def mcp_message(q,address):
    method=q.get('method')
    params=q.get('params') or {}
    if method=='initialize':
        return {'protocolVersion':params.get('protocolVersion','2024-11-05'),'capabilities':{'tools':{}},
                'serverInfo':{'name':SERVER,'version':'1'}}
    if method=='ping':
        return {}
    if method=='tools/list':
        return {'tools':[{**{k:v for k,v in tool.items() if k!='type'},
                          'annotations':{'readOnlyHint':True,'destructiveHint':False,
                                         'openWorldHint':False,'idempotentHint':True}}
                         for tool in project_probe.TOOLS]}
    if method!='tools/call':
        return None
    name,args=params.get('name'),params.get('arguments',{})
    if name not in project_probe.TOOL_NAMES or not isinstance(args,dict):
        return {'isError':True,'content':[{'type':'text','text':'不允许使用此工具。'}]}
    try:
        payload=(compact({'name':name,'arguments':args})+'\n').encode()
        if len(payload)>32768:
            raise ValueError()
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(30)
            client.connect(address)
            client.sendall(payload)
            with client.makefile('rb') as data:
                result=data.readline(WIRE_LIMIT+1)
                if len(result)>WIRE_LIMIT or not result.endswith(b'\n'):
                    raise ValueError()
                return json.loads(result)
    except (OSError,ValueError):
        return {'isError':True,'content':[{'type':'text','text':'本轮项目读取服务不可用。'}]}


def mcp_main(address):
    for line in sys.stdin.buffer:
        if len(line)>65_536:
            continue
        try:
            q=json.loads(line)
            if 'id' not in q:
                continue
            result=mcp_message(q,address)
            response={'jsonrpc':'2.0','id':q['id']}
            if result is None:
                response['error']={'code':-32601,'message':'Tool operation not supported'}
            else:
                response['result']=result
            print(compact(response),flush=True)
        except (ValueError,TypeError,AttributeError):
            continue


def verify(config,neutral, *, check_empty=True):
    thread=config.get('thread')
    profile=config.get('activePermissionProfile')
    if (not isinstance(thread,dict) or thread.get('ephemeral') is not False or
        (check_empty and thread.get('environments')!=[]) or not isinstance(profile,dict) or profile.get('id')!=PROFILE
        or config.get('approvalPolicy')!='never' or config.get('modelProvider')!='openai'
        or config.get('sandbox')!={'type':'readOnly','networkAccess':False}
        or config.get('instructionSources')!=[] or config.get('runtimeWorkspaceRoots')!=[]
        or thread.get('cwd')!=str(neutral)):
        raise ValueError('无法核对持久会话的只读隔离，未发送内容。')
    identifier=thread.get('id')
    if not isinstance(identifier,str) or not THREAD_ID.fullmatch(identifier):
        raise ValueError('持久会话标识异常，未发送内容。')
    return identifier


def neutral_dir(directory):
    neutral=private_dir(directory,'learn-code-neutral')
    if any(neutral.iterdir()):
        raise ValueError('持久会话的隔离工作目录不为空，未发送内容。')
    return neutral


def flags(address):
    launch=[f'{SERVER}.command={compact(sys.executable)}',
            f'{SERVER}.args={compact([str(Path(__file__).resolve()),address])}',
            f'{SERVER}.required=true',
            f'{SERVER}.enabled_tools={compact(sorted(project_probe.TOOL_NAMES))}']
    return [*('mcp_servers.'+value for value in launch),f'default_permissions="{PROFILE}"',
            f'permissions.{PROFILE}.filesystem={{":root"="deny",":minimal"="read"}}',
            f'permissions.{PROFILE}.network.enabled=false']


def verify_catalog(rpc,thread):
    rows=rpc(7,'mcpServerStatus/list',{'threadId':thread}).get('data')
    if not isinstance(rows,list) or len(rows)!=1 or rows[0].get('name')!=SERVER or set(rows[0].get('tools',{}))!=project_probe.TOOL_NAMES:
        raise ValueError('无法核对持久会话的项目只读工具，未发送内容。')


def verify_rollout(config,directory,thread):
    path=config.get('thread',{}).get('path')
    if not isinstance(path,str):
        raise ValueError('持久会话未生成本机记录，未发送内容。')
    path=Path(path)
    root=directory/'sessions'
    if (not path.is_absolute() or path.resolve()!=path or root not in path.parents
        or thread not in path.name or path.suffix!='.jsonl'):
        raise ValueError('持久会话本机记录位置不匹配，未发送内容。')


def invoke(home,db,key,project,prompt,values,schema,model,effort,*,progress,extended_wait=False):
    """A local thread ID authorizes resume only under the same account and project chat."""
    sent=False
    timer=0
    timeout=project_probe.EXTENDED_TIMEOUT if extended_wait else project_probe.DEFAULT_TIMEOUT
    started=False
    terminal=None
    try:
        directory=explain_stream.isolated(home)
        neutral=neutral_dir(directory)
        coach.model_options(model,effort)
        progress('connecting')
        with codex_account.session() as (read,_):
            active=account_key(read)
        armed=threading.Event()
        root_stat=os.fstat(project.fd)
        root_identity=f'{root_stat.st_dev}:{root_stat.st_ino}'
        with serve(project,progress,armed) as address, codex_account.session(directory,dynamic=True,
                persistent_flags=flags(address),persistent_cwd=neutral) as (rpc,listen,respond):
            if account_key(rpc)!=active:
                raise project_probe.ProjectSignInRequired()
            row=db.execute('SELECT identity,thread,pending,root_identity,reads FROM codex_persistent_threads WHERE work=?',(key,)).fetchone()
            known=[]
            if row is not None:
                if row['identity']!=active or row['pending'] or row['root_identity']!=root_identity:
                    raise ValueError('持久会话的账号、项目或上次执行状态无法核对。未继续；可在原项目另开新对话。')
                known=json.loads(row['reads'])
                if (not isinstance(known,list) or len(known)>256 or
                    not all(isinstance(name,str) and name in project.names for name in known)):
                    raise ValueError('本轮权限已缩小，不能继续携带旧源码的会话。请在本项目开启新对话。')
            options={'cwd':str(neutral),'runtimeWorkspaceRoots':[],'permissions':PROFILE,'approvalPolicy':'never',
                     'baseInstructions':project_probe.BASE,'developerInstructions':project_probe.DEVELOPER}
            if model: options['model']=model
            if row:
                config=rpc(3,'thread/resume',{'threadId':row['thread'],**options},timeout=15)
                thread=verify(config,neutral,check_empty=False)
                if thread!=row['thread']:
                    raise ValueError('Codex 恢复了不匹配的会话，未发送内容。')
                rpc(4,'thread/settings/update',{'threadId':thread,'environments':[]})
                view=rpc(5,'thread/read',{'threadId':thread,'includeTurns':False})['thread']
                if view.get('id')!=thread or view.get('environments')!=[]:
                    raise ValueError('恢复后无法确认关闭本地执行环境，未发送内容。')
            else:
                config=rpc(3,'thread/start',{'ephemeral':False,'environments':[],**options},timeout=15)
                thread=verify(config,neutral)
            verify_rollout(config,directory,thread)
            verify_catalog(rpc,thread)
            turn=None
            answer=None
            early=[]
            def receive(frame):
                nonlocal started,terminal,answer
                method,params=frame.get('method'),frame.get('params')
                if 'id' in frame and isinstance(method,str):
                    # Never grant permissions or execute client-provided tools on this path.
                    identifier=frame['id']
                    if type(identifier) is int or isinstance(identifier,str):
                        respond({'id':identifier,'error':{'code':-32601,'message':'Tool operation not authorized'}})
                    return None
                if not isinstance(params,dict) or params.get('threadId')!=thread:
                    return None
                if method not in ('turn/started','turn/completed','item/completed'):
                    return None
                if turn is None:
                    if len(early)<32:early.append(frame)
                    return None
                if method in ('turn/started','turn/completed'):
                    item=params.get('turn')
                    if not isinstance(item,dict) or item.get('id')!=turn:
                        return None
                    if method=='turn/started':
                        if not started:progress('running')
                        started=True
                    else:
                        status=item.get('status')
                        if not isinstance(status,str) or status not in TERMINAL_STATES:return None
                        terminal=status
                        progress('turn_finished')
                        return True
                elif params.get('turnId')==turn:
                    item=params.get('item')
                    if isinstance(item,dict) and item.get('type')=='agentMessage' and item.get('phase') in (None,'final_answer') and not item.get('moderation'):
                        raw=item.get('text')
                        if isinstance(raw,str) and len(raw.encode())<=500_000:
                            try:answer=json.loads(raw)
                            except ValueError: pass
                return None
            clean={k:v for k,v in values.items() if k!='conversation_context'}
            text=prompt+'\n'+compact(clean)
            cfg={'threadId':thread,'input':[{'type':'text','text':text,'text_elements':[]}],
                 'approvalPolicy':'never','permissions':PROFILE,'environments':[],'runtimeWorkspaceRoots':[],
                 'outputSchema':schema}
            if effort:cfg['effort']=effort
            with db:
                current=db.execute('SELECT identity,thread,pending,root_identity,reads FROM codex_persistent_threads WHERE work=?',(key,)).fetchone()
                if row is None and current is not None or row is not None and (current is None or tuple(current)!=tuple(row)):
                    raise ValueError('另一请求已使用此会话，未重发。')
                if row is None:
                    db.execute('INSERT INTO codex_persistent_threads VALUES (?,?,?,1,?,?)',(key,active,thread,root_identity,'[]'))
                elif db.execute('UPDATE codex_persistent_threads SET pending=1 WHERE work=? AND identity=? AND thread=? AND pending=0',
                                (key,active,thread)).rowcount!=1:
                    raise ValueError('另一请求已使用此会话，未重发。')
            progress('waiting')
            sent=True
            timer=time.monotonic()+timeout
            armed.set()
            try:
                turn=rpc(8,'turn/start',cfg,timeout=timeout,observe=receive).get('turn',{}).get('id')
                if not isinstance(turn,str) or not turn:
                    raise PendingProjectRun('无法确认 Codex 是否接收了上一轮。没有应用文件改动；请不要重复执行。')
                for frame in early:
                    if receive(frame):break
                if not terminal:listen(receive,max(0,timer-time.monotonic()))
            finally:
                armed.clear()
        if terminal is None:
            raise PendingProjectRun('无法确认 Codex 的最终结果。没有应用文件改动；请不要重复执行。')
        # A correlated terminal event may unlock this conversation. The App
        # Server and broker are closed, so all authorized reads are included.
        with db:
            db.execute('UPDATE codex_persistent_threads SET pending=0,reads=? WHERE work=? AND identity=? AND thread=?',
                       (compact(sorted(set(known)|set(project.reads))),key,active,thread))
        if terminal!='completed':
            raise ValueError('Codex 已确认上一轮失败或中断，没有应用文件改动。需要时可手动重试。')
        if not isinstance(answer,dict):
            raise ValueError('Codex 已结束，但没有可用的完整建议，也未应用改动。需要时可手动重试。')
        progress('validating')
        return answer
    except KeyboardInterrupt:
        if sent and not terminal:
            raise PendingProjectRun('已停止等待，但 Codex 的最终状态未确认。没有应用文件改动；请不要重复执行。') from None
        raise
    except explain_stream.StreamUnavailable:
        raise project_probe.ProjectSignInRequired() from None
    except codex_account.RPCTimeout:
        if sent:
            raise PendingProjectRun(f'等待超过 {timeout//60} 分钟，仍未确认 Codex 的最终状态。没有应用文件改动；请不要重复执行。') from None
        raise ValueError('未能确认持久会话安全设置，未发送内容。') from None
    except (codex_account.RPCError,BrokenPipeError,OSError,subprocess.SubprocessError):
        if sent and not terminal:
            raise PendingProjectRun('请求发出后连接中断，未确认 Codex 的最终状态。没有应用文件改动；请不要重复执行。') from None
        raise ValueError('持久会话连接失败。未切回临时模式或自动重发。') from None


if __name__=='__main__':
    mcp_main(sys.argv[1])
