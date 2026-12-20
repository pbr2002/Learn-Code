"""Read the active Codex account and usage through the installed CLI protocol."""
from contextlib import contextmanager
import json
import math
import os
import select
import subprocess
import tempfile
import time
from urllib.parse import urlparse
from pathlib import Path
import coach


class RPCError(Exception):
    pass


class RPCTimeout(RPCError):
    pass


def _read(proc, request_id, state, deadline, notification=None, observe=None):
    while time.monotonic() < deadline:
        if b'\n' not in state:
            remain=max(0,deadline-time.monotonic())
            if not select.select([proc.stdout],[],[],remain)[0]:
                break
            chunk=os.read(proc.stdout.fileno(),65536)
            if not chunk:
                raise RPCError()
            state.extend(chunk)
            if len(state)>2_000_000:
                raise RPCError()
            continue
        n=state.index(b'\n')
        raw=bytes(state[:n]);del state[:n+1]
        try:
            result=json.loads(raw)
        except (ValueError,UnicodeError):
            continue
        if not isinstance(result,dict):
            continue
        if notification is not None:
            payload=result.get('params')
            if result.get('method')=='account/login/completed' and isinstance(payload,dict) and payload.get('loginId')==notification:
                return payload
            continue
        if (request_id is None or result.get('id')!=request_id or 'method' in result):
            if observe:
                ready=observe(result)
                if ready is not None:return ready
            continue
        if 'error' in result or not isinstance(result.get('result'),dict):
            raise RPCError()
        return result['result']
    raise RPCTimeout()


def windows(result):
    groups=result.get('rateLimitsByLimitId')
    groups=groups if isinstance(groups,dict) else {}
    snapshot=groups.get('codex') or result.get('rateLimits')
    if not isinstance(snapshot,dict) or snapshot.get('limitId') not in (None,'codex'):
        return {}
    out={}
    for name in ('primary','secondary'):
        w=snapshot.get(name)
        if not isinstance(w,dict):continue
        mins,used,reset=w.get('windowDurationMins'),w.get('usedPercent'),w.get('resetsAt')
        if mins not in (300,10080) or isinstance(used,bool) or not isinstance(used,(int,float)) or not math.isfinite(used) or not 0<=used<=100:
            continue
        out[str(mins)]={'remaining':max(0,100-used),'resets_at':reset if type(reset) is int and 0<reset<32503680000 else None}
    return out


@contextmanager
def session(isolated_home=None, stream=False, dynamic=False, *, persistent_flags=None, persistent_cwd=None):
    if persistent_flags is not None and (isolated_home is None or not dynamic or persistent_cwd is None):
        raise RPCError()
    cli,env=coach.environment()
    if isolated_home is not None:
        # A distinct official sign-in; never consult, copy or link the ordinary credentials.
        env={k:v for k,v in env.items() if k in ('LANG','LC_ALL','LC_CTYPE','TMPDIR')}
        env.update(HOME=str(isolated_home),CODEX_HOME=str(isolated_home),PATH='/usr/bin:/bin:/usr/sbin:/sbin')

    with tempfile.TemporaryDirectory(prefix='study-account-') as scratch:
        command=[cli,'app-server','--listen','stdio://']
        if isolated_home is not None:
            command+=['--log-dir',scratch]
            for feature in ('hooks','shell_tool','unified_exec','shell_snapshot','apps','plugins','remote_plugin',
                            'external_agent_memory_import','memories','browser_use','computer_use','in_app_browser',
                            'image_generation','multi_agent','multi_agent_v2','goals','skill_mcp_dependency_install'):
                command+=['--disable',feature]
            command+=['-c','web_search="disabled"','-c','notify=[]','-c','model_provider="openai"',
                      '-c','approval_policy="never"','-c','cli_auth_credentials_store="file"']
            settings=['mcp_servers={}','sandbox_mode="read-only"'] if persistent_flags is None else persistent_flags
            for setting in settings:command+=['-c',setting]
        with subprocess.Popen(command,cwd=persistent_cwd or scratch,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,start_new_session=isolated_home is not None) as proc:
            state=bytearray()
            def send(message):
                proc.stdin.write(json.dumps(message).encode()+b'\n');proc.stdin.flush()
            def rpc(id,method,params=None,timeout=5,observe=None):
                request=dict(id=id,method=method)
                if params is not None:request['params']=params
                send(request)
                return _read(proc,id,state,time.monotonic()+timeout,observe=observe)
            def login_completed(login_id):
                return _read(proc,None,state,time.monotonic()+120,notification=login_id)
            try:
                hello={'clientInfo':{'name':'study-code','version':'0.1.11'}}
                if dynamic:
                    if isolated_home is None:raise RPCError()
                    hello['capabilities']={'experimentalApi':True,'requestAttestation':False,'explicitGatewayOauth':True}
                rpc(1,'initialize',hello)
                send(dict(method='initialized',params={}))
                if dynamic:
                    yield rpc,lambda observe,timeout: _read(proc,None,state,time.monotonic()+timeout,observe=observe),send
                elif stream:
                    yield rpc,lambda observe,timeout: _read(proc,None,state,time.monotonic()+timeout,observe=observe)
                else:yield rpc,login_completed
            finally:
                if isolated_home is not None:
                    coach._stop_group(proc);proc.wait()
                elif proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill();proc.wait()


def chatgpt_email(rpc=None):
    """A same-account check without opening, reading or moving credential files."""
    if rpc is None:
        with session() as (read,_):
            return chatgpt_email(read)
    account=rpc(2,'account/read',{'refreshToken':False}).get('account')
    email=account.get('email') if isinstance(account,dict) and account.get('type')=='chatgpt' else None
    return email.strip().casefold() if isinstance(email,str) and email.strip() else None


def read_status():
    result={'email':None,'plan':None,'limits':{}}
    try:
        with session() as (rpc,_):
            info=rpc(2,'account/read',{'refreshToken':False}).get('account')
            if not isinstance(info,dict) or info.get('type')!='chatgpt':
                return result
            for field,key in [('email','email'),('planType','plan')]:
                v=info.get(field)
                if isinstance(v,str):result[key]=v[:254]
            result['limits']=windows(rpc(3,'account/rateLimits/read',timeout=8))
    except (RPCError,BrokenPipeError):
        pass
    return result


def allowed_login_url(url):
    if not isinstance(url,str) or len(url)>8192 or any(ord(c)<32 for c in url):
        return False
    try:
        u=urlparse(url)
        return u.scheme=='https' and u.netloc=='auth.openai.com' and u.path=='/oauth/authorize'
    except ValueError:
        return False


def switch_account(isolated_home=None):
    try:
        with (session(isolated_home) if isolated_home is not None else session()) as (rpc,completed):
            login=rpc(2,'account/login/start',{'type':'chatgpt'})
            url,key=login.get('authUrl'),login.get('loginId')
            if not allowed_login_url(url) or not isinstance(key,str) or not key:
                raise ValueError('无法确认官方 Codex 登录入口，未打开浏览器。')
            subprocess.run(['/usr/bin/open',url],check=True,capture_output=True,timeout=5)
            return {'switched':completed(key).get('success') is True}
    except (RPCError,BrokenPipeError,OSError,subprocess.SubprocessError):
        return {'switched':False}
