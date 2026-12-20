"""Build an ad-hoc signed Mac app with locally installed Apple developer tools."""
from pathlib import Path
import tempfile
import subprocess
import shutil
import plistlib
import sys

root=Path(__file__).resolve().parent
ui=root/'desktop'
dest=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else root/'dist'
dest.mkdir(exist_ok=True,parents=True)
target=dest/'Learn Code.app'

def run(*args):
    subprocess.run([str(x) for x in args],check=True)

def read(file):return file.read_text(encoding='utf-8')

with tempfile.TemporaryDirectory(dir=dest) as d:
    tmp=Path(d)
    app=tmp/target.name
    contents=app/'Contents'
    resources=contents/'Resources'
    binary=contents/'MacOS'
    resources.mkdir(parents=True)
    binary.mkdir()
    with (contents/'Info.plist').open('wb') as out:
        plistlib.dump(dict(CFBundleIdentifier='io.github.pbr2002.CodeTrail',CFBundleName='Learn Code', CFBundleDisplayName='Learn Code',
            CFBundleExecutable='CodeTrail',CFBundleIconFile='AppIcon',CFBundlePackageType='APPL',
            NSHighResolutionCapable=True,NSPrincipalClass='NSApplication',LSMinimumSystemVersion='13.0',
            LSMultipleInstancesProhibited=True,CFBundleVersion='119',CFBundleShortVersionString='0.7.27'),out)
    for f in ['desk.py','atlas.py','analysis_jobs.py','analysis_scope.py','source_flow.py','function_impact.py','local_checks.py','coach.py','codex_account.py','explain_stream.py','project_probe.py','project_persistent.py','changes.py','LICENSE']:shutil.copyfile(root/f,resources/f)
    for license_name in ('Acorn-LICENSE','Babel-Parser-LICENSE'):
        shutil.copyfile(ui/'vendor'/license_name,resources/license_name)
    js='\n'.join(read(path) for path in [ui/'vendor/acorn.js',ui/'vendor/babel-parser.js',root/'src/diff-core.js',root/'src/analysis.js',ui/'study.js',ui/'journey.js',ui/'controlflow.js',ui/'javascript-flow.js',ui/'javascript-impact.js',ui/'branch-links.js',ui/'atlas.js',ui/'route.js',ui/'workflow.js',ui/'course.js',ui/'source-groups.js',ui/'mindmap.js',ui/'workbench.js'])
    html=read(ui/'workbench.html').replace('/*css*/',read(ui/'workbench.css')+'\n'+read(ui/'study.css')+'\n'+read(ui/'mindmap.css')).replace('/*js*/',js)
    (resources/'desk.html').write_text(html,encoding='utf-8')
    opts=['/usr/bin/swiftc','-module-cache-path',str(Path(tempfile.gettempdir())/'ct-swift-modules')]
    run(*opts,ui/'main.swift','-o',binary/'CodeTrail')
    icons=tmp/'AppIcon.iconset'
    icons.mkdir()
    run(*opts,ui/'icon.swift','-o',tmp/'icon')
    run(tmp/'icon',icons)
    def chunk(tag,raw):
        return tag.encode('ascii')+(len(raw)+8).to_bytes(4,'big')+raw
    entries=[]
    for size,one,two in [(16,'icp4','ic11'),(32,'icp5','ic12'),(128,'ic07','ic13'),
                         (256,'ic08','ic14'),(512,'ic09','ic10')]:
        for tag,suffix in [(one,''),(two,'@2x')]:
            entries.append(chunk(tag,(icons/f'icon_{size}x{size}{suffix}.png').read_bytes()))
    (resources/'AppIcon.icns').write_bytes(chunk('icns',b''.join(entries)))
    run('/usr/bin/codesign','--force','--sign','-',app)
    run('/usr/bin/codesign','--verify','--strict',app)
    if target.exists():
        meta=target/'Contents'/'Info.plist'
        if target.is_symlink() or not meta.is_file() or plistlib.loads(meta.read_bytes())['CFBundleIdentifier']!='io.github.pbr2002.CodeTrail':
            raise SystemExit('目标已有其他应用，请改用空目录。')
        target.rename(tmp/'previous.app')
    app.rename(target)
    print(target)
