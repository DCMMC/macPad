"""Publish a verified, prebuilt Host/broker/optional-game input transaction.

Run as root on a prepared device, with a staging directory containing a
manifest and the three already signed artifacts. Every existing target must
match its inventoried baseline. This does not build code or replace the GPU
driver; a separate launch/visible-output acceptance is required afterwards.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

TARGETS = {
    'MacWSHost': ['/var/jb/Applications/MacWSHost.app/MacWSHost'],
    'macwsinputd': ['/var/jb/usr/macOS/bin/macwsinputd',
                   '/var/mnt/rootfs/usr/local/bin/macwsinputd'],
    'game-hook.dylib': ['/var/mnt/rootfs/usr/local/share/macws/cs2/libmachook_arm64.dylib'],
}
GPU = '/var/mnt/rootfs/usr/local/share/macws/cs2/libMoltenVK.dylib'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()



def publish_file(source, target, expected, owner=(0,0)):
    """Verify a fresh same-directory inode before replacing a signed image."""
    fd,fresh=tempfile.mkstemp(prefix=Path(target).name+'.next.',dir=Path(target).parent)
    try:
        with os.fdopen(fd,'wb') as stream: stream.write(Path(source).read_bytes())
        os.chmod(fresh,0o755)
        if owner is not None: os.chown(fresh,*owner)
        if sha(fresh)!=expected: raise RuntimeError('copy mismatch: '+str(target))
        os.replace(fresh,target)
    finally:
        if os.path.exists(fresh): os.unlink(fresh)


def main():
    if len(sys.argv) != 2 or os.geteuid() != 0:
        raise SystemExit('usage (root): python3 install_game_input_artifacts.py STAGE')
    stage = Path(sys.argv[1]).resolve()
    manifest = json.loads((stage/'manifest.json').read_text())
    if manifest['schema'] != 1 or set(manifest['artifacts']) != set(TARGETS):
        raise SystemExit('unknown artifact manifest')
    required = ['/bin/ps','/var/jb/usr/bin/lipo',
                '/var/jb/usr/bin/ldid','/var/jb/usr/bin/jbctl',
                '/var/jb/usr/bin/launchctl','/var/jb/usr/bin/killall']
    if any(not os.access(path,os.X_OK) for path in required):
        raise SystemExit('required deployment command is missing')
    verifier = stage/'macws_verify_code_signature.py'
    if sha(verifier) != manifest['verifier_sha256']:
        raise SystemExit('signature verifier mismatch')
    spec=importlib.util.spec_from_file_location('macws_signature',verifier)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    targets = {path for paths in TARGETS.values() for path in paths}
    if set(manifest['baseline']) != targets or sha(GPU) != manifest['gpu_sha256']:
        raise SystemExit('baseline or GPU profile mismatch')
    for path, expected in manifest['baseline'].items():
        if not stat.S_ISREG(os.lstat(path).st_mode) or sha(path) != expected:
            raise SystemExit('installed baseline mismatch: '+path)
    processes = subprocess.check_output(['/bin/ps','-axo','comm='],text=True)
    if '/usr/local/share/macws/cs2/CS2.app/Contents/MacOS/cs2' in processes.splitlines():
        raise SystemExit('quit the optional game before publishing its mapped hook')
    for name, expected in manifest['artifacts'].items():
        path=stage/name
        if not path.is_file() or sha(path) != expected or not module.verify_file(path):
            raise SystemExit('staged artifact mismatch: '+name)
        arches=subprocess.check_output(['/var/jb/usr/bin/lipo','-archs',str(path)],text=True).strip()
        if arches != 'arm64': raise SystemExit('requires thin arm64: '+name)
        result=subprocess.check_output(['/var/jb/usr/bin/ldid','-arch','arm64','-h',str(path)],
                                       text=True,stderr=subprocess.DEVNULL)
        hashes=[line[7:] for line in result.splitlines() if line.startswith('CDHash=')]
        if len(hashes)!=1 or len(hashes[0])!=40: raise SystemExit('missing CDHash: '+name)
        subprocess.run(['/var/jb/usr/bin/jbctl','trustcache','add',hashes[0]],check=True)
    # All content/signing/baseline checks precede the first publication.
    rollback=Path(tempfile.mkdtemp(prefix='macws-game-input-rollback-',dir='/var/mobile'))
    backups={}
    # Rootless /var/jb and /var/mobile can be different APFS mounts. Copy and
    # hash every baseline first; a cross-volume hardlink is not a valid backup.
    for name,paths in TARGETS.items():
        for index,target in enumerate(paths):
            backup=rollback/(name+'.'+str(index))
            shutil.copy2(target,backup)
            if sha(backup)!=manifest['baseline'][target]:
                raise RuntimeError('backup mismatch: '+target)
            backups[target]=backup
    launch=['/var/jb/usr/bin/launchctl']
    job='/var/jb/usr/macOS/LaunchDaemons/com.macwsguide.input.plist'
    try:
        for name,paths in TARGETS.items():
            for target in paths:
                publish_file(stage/name,target,manifest['artifacts'][name])
        subprocess.run(launch+['unload',job],check=False)
        subprocess.run(launch+['load',job],check=True)
        for name,paths in TARGETS.items():
            for path in paths:
                if sha(path)!=manifest['artifacts'][name]:raise RuntimeError('installed hash mismatch')
        if sha(GPU)!=manifest['gpu_sha256']:raise RuntimeError('GPU artifact changed')
    except BaseException:
        for target,backup in backups.items():
            publish_file(backup,target,manifest['baseline'][target])
        subprocess.run(launch+['unload',job],check=False)
        subprocess.run(launch+['load',job],check=False)
        raise
    subprocess.run(['/var/jb/usr/bin/killall','MacWSHost'],check=False)
    print(json.dumps({'installed':manifest['artifacts'],'rollback':str(rollback),
                      'gpu_unchanged':True},sort_keys=True))


if __name__=='__main__': main()
