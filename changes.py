#!/usr/bin/env python3
"""Read local Git changes. No checkout, add, commit, server or network."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time
import webbrowser

BASE = Path(__file__).resolve().parent
CACHE = Path(tempfile.gettempdir()) / ('codetrail-' + str(getattr(os, 'getuid', lambda: 'user')()))
MAX_FILE = 1_000_000
MAX_BYTES = 25_000_000


def git(root, *args, codes=(0,)):
    result = subprocess.run(['git', '--no-optional-locks', '-c', 'core.quotePath=false', *args],
                            cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode not in codes:
        raise ValueError('Git 无法读取该目录或版本，请检查项目路径、提交记录与文件权限。')
    return result.stdout


def changed(root, head):
    # Check both the index and the working tree, plus untracked non-ignored files.
    tracked = git(root, 'diff', '--no-ext-diff', '--no-textconv', '--no-renames',
                  '--name-only', '-z', head, '--')
    new = git(root, 'ls-files', '--others', '--exclude-standard', '-z', '--')
    return set(os.fsdecode(s) for s in (tracked + new).split(b'\0') if s)


def safe_name(name):
    path = Path(name)
    if path.is_absolute() or '..' in path.parts or '.git' in path.parts:
        return False
    leaf = path.name.lower()
    return not (leaf.startswith('.env') or leaf in {'.npmrc', '.netrc', 'id_rsa', 'id_ed25519'}
                or leaf.endswith(('.key', '.pem', '.p12', '.pfx', '.jks', '.keystore')))


class SkipFile(Exception):
    pass


def text_at(root, name, rev=None):
    if not safe_name(name):
        raise SkipFile
    if rev:
        listing = git(root, '--literal-pathspecs', 'ls-tree', '-z', '-l', rev, '--', name)
        if not listing:
            return None
        info = listing.split(b'\t', 1)[0].split()
        if not info[0].startswith(b'100') or int(info[3]) > MAX_FILE:
            raise SkipFile
        raw = git(root, 'cat-file', 'blob', info[2].decode())
    else:
        path = root / name
        if path.resolve() != path:
            raise SkipFile
        if not path.exists():
            return None
        if not path.is_file() or path.stat().st_size > MAX_FILE:
            raise SkipFile
        raw = path.read_bytes()
    if b'\0' in raw:
        raise SkipFile
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        raise SkipFile


def cache_for(root):
    if CACHE.is_symlink():
        raise ValueError('缓存路径异常。')
    CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if hasattr(os, 'getuid') and (CACHE.stat().st_uid != os.getuid() or CACHE.stat().st_mode & 0o077):
        raise ValueError('请使用仅自己能访问的临时目录。')
    folder = CACHE / hashlib.sha256(os.fsencode(root)).hexdigest()[:20]
    if folder.is_symlink():
        raise ValueError('请检查临时目录。')
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.resolve() == root or root in folder.resolve().parents:
        raise ValueError('临时目录必须位于项目外。')
    return folder


def store(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data.encode('utf-8'))
    os.replace(tmp.name, path)


def snapshot(root, head, target):
    saved = {}
    skipped = []
    size = 0
    for name in sorted(changed(root, head)):
        try:
            content = text_at(root, name)
        except SkipFile:
            skipped.append(name)
            continue
        size += len((content or '').encode())
        if size > MAX_BYTES:
            raise ValueError('起点超过 25 MB，请改用导入补丁。')
        saved[name] = content
    data = dict(head=head, files=saved, skipped=skipped, time=time.strftime('%m-%d %H:%M:%S'))
    store(target, json.dumps(data, ensure_ascii=False))
    return data


def make_patch(root, head, saved=None, commit=False):
    previous = saved['head'] if saved else head
    paths = changed(root, previous) if not commit else set(os.fsdecode(p) for p in git(
        root, 'diff', '--no-renames', '--name-only', '-z', previous, 'HEAD', '--').split(b'\0') if p)
    baseline = saved['files'] if saved else {}
    skipped = set(saved['skipped']) if saved else set()
    total = 0
    # Compare private copies of changed text files only. No writes in the source repo.
    with tempfile.TemporaryDirectory(dir=cache_for(root)) as work:
        temp = Path(work)
        for side in ['a', 'b']:
            (temp / side).mkdir()
        for name in sorted((paths | set(baseline)) - skipped):
            try:
                old = baseline[name] if name in baseline else text_at(root, name, previous)
                new = text_at(root, name, 'HEAD' if commit else None)
            except SkipFile:
                skipped.add(name)
                continue
            if old == new:
                continue
            for side, data in [('a', old), ('b', new)]:
                if data is not None:
                    total += len(data.encode())
                    if total > MAX_BYTES:
                        raise ValueError('待比较内容超过 25 MB，请改用小范围补丁。')
                    out = temp / side / name
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(data.encode('utf-8'))
        raw = git(temp, 'diff', '--no-index', '--no-color', '--no-ext-diff', '--no-textconv',
                  '--no-renames', '--no-prefix', '-U0', '--', 'a', 'b', codes=(0, 1))
    if len(raw) > 8_000_000:
        raise ValueError('补丁超过 8 MB，请只导出需要的文件。')
    # Even -U0 can include an unchanged source line in the section header.
    raw = re.sub(rb'(?m)^(@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@)[^\n]*', rb'\1', raw)
    return raw.decode('utf-8'), len(skipped)


def preview(root, patch, label, skipped, focus=None):
    template = (BASE / 'index.html').read_text(encoding='utf-8')
    marker = '/*local-patch*/null'
    if template.count(marker) != 1:
        raise ValueError('请使用同一版本的 index.html 和 changes.py。')
    data = dict(label=label, patch=patch, skipped=skipped)
    if focus:
        file, line = focus.rsplit(':', 1)
        data['focus'] = dict(file=file, line=int(line))
    payload = json.dumps(data, ensure_ascii=True).replace('<', r'\u003c').replace('>', r'\u003e')
    target = cache_for(root) / 'Review.html'
    store(target, template.replace(marker, payload))
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['review', 'start', 'compare', 'last', 'clear', 'menu'])
    parser.add_argument('project', nargs='?', default='.')
    parser.add_argument('--focus', help='File name and new line, e.g. Order.kt:8')
    parser.add_argument('--no-open', action='store_true')
    args = parser.parse_args()
    action, project = args.action, args.project
    if action == 'menu':
        print('Learn Code  ·  只读改动')
        print('直接回车  查看当前未提交改动（包含新增文件）')
        print('1  开始任务前，保存起点（替换上次起点）')
        print('2  任务结束后，只看起点以来的变化')
        print('3  只看最近一次提交    4  清理本工具的起点和对照页')
        selection = input('请选择，再按回车：').strip()
        action = {'': 'review', '1': 'start', '2': 'compare', '3': 'last', '4': 'clear'}.get(selection)
        if not action:
            raise ValueError('无效选项。')
        value = input('把 Git 项目文件夹拖到这里，按回车：').strip()
        if not value:
            raise ValueError('还没有选择项目。')
        project = value if Path(value).is_dir() else shlex.split(value)[0]
    root = Path(os.fsdecode(git(Path(project).expanduser(), 'rev-parse', '--show-toplevel')).rstrip('\n')).resolve()
    folder = cache_for(root)
    snap, report = folder / 'start.json', folder / 'Review.html'
    if action == 'clear':
        for path in [snap, report, folder/'Lesson.html', *folder.glob('ct-*.json')]:
            path.unlink(missing_ok=True)
        print('已清理该项目的本地起点与对照页。已打开的页面请手动关闭。')
        return
    head = git(root, 'rev-parse', '--verify', 'HEAD').decode().strip()
    if action == 'start':
        data = snapshot(root, head, snap)
        print('已记录起点', data['time'], '。完成修改后选 2。跳过', len(data['skipped']), '项。')
        return
    saved = None
    label = '当前未提交 · 相对 ' + head[:8] + '，可能包含多轮修改'
    if action == 'last':
        label = '最近一次提交 · ' + head[:8] + '，与第一父提交比较'
        head = git(root, 'rev-parse', '--verify', 'HEAD^').decode().strip()
    elif action == 'compare':
        if not snap.is_file():
            raise ValueError('还没有任务起点。请在下次修改前选 1，或直接回车查看未提交改动。')
        saved = json.loads(snap.read_text(encoding='utf-8'))
        label = '从 ' + saved['time'] + ' 到现在 · 包含期间所有人的改动'
    patch, skipped = make_patch(root, head, saved, action == 'last')
    if '\n@@ ' not in patch:
        print('当前范围没有可显示的文本行变化。跳过', skipped, '项。')
        return
    target = preview(root, patch, label, skipped, args.focus)
    print('本机私有对照页，请勿分享。跳过', skipped, '项。')
    print(target)
    if not args.no_open:
        webbrowser.open(target.as_uri())


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, EOFError, KeyboardInterrupt) as exc:
        raise SystemExit(str(exc) or '本次操作已取消。')
