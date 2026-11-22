"""Produce v1.11 ordinary APK/APKS/module and coexist APK from the verified 1614 inputs."""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import sys
import zipfile

spec = importlib.util.spec_from_file_location('beta', Path(__file__).with_name('package-1614-single-apk.py'))
beta = importlib.util.module_from_spec(spec)
spec.loader.exec_module(beta)
single = beta.single


def run(*args):
    return subprocess.check_output([str(x) for x in args], text=True)


def check_apk(args, path, identity, expected_cert=beta.CERTIFICATE_SHA256, min_sdk=30):
    cert = single.certificate(args.apksigner, path, min_sdk=min_sdk)
    if cert != expected_cert:
        raise RuntimeError(f'Unexpected signer: {path.name}')
    if identity and identity not in run(args.aapt2, 'dump', 'badging', path):
        raise RuntimeError(f'Unexpected identity: {path.name}')


def checksum(path):
    value = single.digest(path)
    Path(str(path)+'.sha256').write_text(f'{value}  {path.name}\n')
    return value


def main():
    release_version, module_code, plugin_version = '1.11', 155, '1.2.1'
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('input','module','coexist-module','output','editor','npatch','aapt2','apksigner','javac'):
        p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--host-1626', action='store_true')
    args = p.parse_args()
    host = beta.HOST_1626 if args.host_1626 else beta.HOST_1614
    if args.host_1626:
        release_version, module_code, plugin_version = '1.12', 156, '1.3.3'
    if args.output.exists() and any(args.output.iterdir()):
        p.error('Refusing to overwrite release artifacts')
    if single.digest(args.input) != host.input_sha256:
        p.error('Wrong pinned host input archive')
    for name, expected in single.TOOLS.items():
        if single.digest(getattr(args,name)) != expected:
            p.error('Unexpected '+name+' tool')
    args.output.mkdir(parents=True, exist_ok=True)
    module = args.output/'AMPP-Lyrics-module.apk'
    shutil.copyfile(args.module, module)
    module_identity = f"name='dev.amenhancer.module.debug' versionCode='{module_code}' versionName='{release_version}'"
    if module_identity not in run(args.aapt2,'dump','badging',module):
        p.error('Wrong ordinary module release identity')
    if f"name='dev.amenhancer.module.coexist' versionCode='{module_code}' versionName='{release_version}-coexist'" not in run(args.aapt2,'dump','badging',args.coexist_module):
        p.error('Wrong coexist module release identity')
    checksum(module)
    apk = args.output/(host.file_stem+'.apk')
    subprocess.run([sys.executable, str(Path(__file__).with_name('package-1614-single-apk.py')),
                    str(args.input), str(module), str(apk),
                    *(['--host-1626'] if args.host_1626 else []),
                    *[item for name in ('editor','npatch','aapt2','apksigner','javac') for item in ('--'+name,str(getattr(args,name)))]],check=True)
    with tempfile.TemporaryDirectory(prefix='ampp-v18-') as folder:
        work = Path(folder)
        security = work/'bc.security'
        security.write_text('security.provider.13=org.bouncycastle.jce.provider.BouncyCastleProvider\n')
        def patch(host, embedded, output):
            subprocess.run(['java',f'-Djava.security.properties={security}','-jar',str(args.npatch),
                            str(host),'-m',str(embedded),'-l','2','-o',str(output)],check=True)
            matches=list(output.glob('*-741-npatched.apk'))
            if len(matches)!=1: raise RuntimeError('Expected one NPatch output')
            return matches[0]
        # The 1012 ABI/density splits are already signed with the project's NPatch certificate.
        # They contain no embedded origin and no module. Keep them byte-identical.
        with zipfile.ZipFile(args.input) as archive:
            splits=[]
            for name in beta.SPLITS:
                path=work/name;path.write_bytes(archive.read(name));splits.append(path)
        original=work/'base-original.apk'
        single.extract_nested(splits[0],'assets/npatch/origin.apk',original)
        if single.digest(original)!=host.origin_sha256:raise RuntimeError('Wrong original base')
        classes=work/'sdk-classes';classes.mkdir()
        subprocess.run([str(args.javac),'-cp',str(args.editor),'-d',str(classes),
                        str(Path(__file__).with_name('RequireAndroid12.java'))],check=True)
        raised=work/'base-android12.apk'
        subprocess.run(['java','-cp',str(classes)+__import__('os').pathsep+str(args.editor),
                        'RequireAndroid12',str(original),str(raised)],check=True)
        with zipfile.ZipFile(original) as before,zipfile.ZipFile(raised) as after:
            for name in before.namelist():
                if re.fullmatch(r'classes\d*\.dex',name) and before.read(name)!=after.read(name):
                    raise RuntimeError('Raising minimum SDK changed host DEX')
        patched_base=patch(raised,module,work/'apks-base')
        check_apk(args,patched_base,host.identity())
        original_check=work/'apks-origin.apk'
        single.extract_nested(patched_base,'assets/npatch/origin.apk',original_check)
        if single.digest(original_check)!=single.digest(raised):raise RuntimeError('Split base DEX/origin changed')
        embedded=work/'apks-module.apk'
        single.extract_nested(patched_base,single.MODULE,embedded)
        if single.digest(embedded)!=single.digest(module):raise RuntimeError('Split module changed')
        for split in splits[1:]:check_apk(args,split,None)
        apks=args.output/(host.file_stem+'.apks')
        with zipfile.ZipFile(apks,'x',compression=zipfile.ZIP_STORED) as archive:
            archive.write(patched_base,'base.apk')
            for split in splits[1:]:archive.write(split,split.name)
        with zipfile.ZipFile(apks) as archive:
            if archive.testzip() is not None or set(archive.namelist())!=set(beta.SPLITS):
                raise RuntimeError('Incomplete or invalid APKS')
            for split in splits[1:]:
                if archive.read(split.name)!=split.read_bytes():raise RuntimeError('ABI/density split changed')
        checksum(apks)
        # Isolate the freshly validated merged origin, retaining its code/resource namespace.
        merged=work/'merged.apk';single.extract_nested(apk,'assets/npatch/origin.apk',merged)
        isolated=work/'isolated.apk'
        java_sources=[Path(__file__).with_name(name) for name in ('CoexistenceManifest.java','VerifyCoexistenceLayouts.java','VivoAtomicManifest.java')]
        classes=work/'classes';classes.mkdir()
        subprocess.run([str(args.javac),'-encoding','UTF-8','-cp',str(args.editor),'-d',str(classes),*map(str,java_sources)],check=True)
        classpath=str(classes)+__import__('os').pathsep+str(args.editor)
        subprocess.run(['java','-cp',classpath,'CoexistenceManifest',str(merged),str(isolated),'AM++ Lyrics 共存版'],check=True)
        # Preserve vivo discovery in the host manifest, not just in a private preview.
        vivo_origin=work/'isolated-vivo.apk'
        subprocess.run(['java','-cp',classpath,'VivoAtomicManifest',str(isolated),str(vivo_origin)],check=True)
        with zipfile.ZipFile(isolated) as before,zipfile.ZipFile(vivo_origin) as after:
            entries=lambda archive:{name for name in archive.namelist() if not name.startswith('META-INF/') and not name.endswith('/')}
            if entries(before)!=entries(after):raise RuntimeError('vivo preparation changed host entries')
            changed=[name for name in entries(before) if before.read(name)!=after.read(name)]
            if changed!=['AndroidManifest.xml']:raise RuntimeError('vivo preparation changed more than the manifest')
        isolated=vivo_origin
        coex=patch(isolated,args.coexist_module,work/'coexist')
        target='com.tcrrry.ampplyrics.coexist'
        check_apk(args,coex,host.identity(target))
        manifest=run(args.aapt2,'dump','xmltree',coex,'--file','AndroidManifest.xml')
        if any(x in manifest for x in ('sharedUserId','BROWSABLE','isSplitRequired=true')):
            raise RuntimeError('Coexist shared UID, external links or split dependency remain')
        if re.search(r'authorities[^\n]*="com\.apple\.android\.music',manifest):
            raise RuntimeError('Original provider authority remains')
        if "application-label:'AM++ Lyrics 共存版'" not in run(args.aapt2,'dump','badging',coex):
            raise RuntimeError('Missing distinct coexist label')
        config=beta.read_npatch_config(coex)
        normal_config=beta.read_npatch_config(apk)
        if config.get('newPackage')!=target or config.get('originalSignature')!=normal_config.get('originalSignature') or config.get('useManager'):
            raise RuntimeError('Unexpected coexist embedding configuration')
        origin=work/'coex-origin.apk';single.extract_nested(coex,'assets/npatch/origin.apk',origin)
        if single.digest(origin)!=single.digest(isolated):raise RuntimeError('Isolated original changed')
        for path in (coex,origin):
            subprocess.run(['java','-cp',classpath,'VivoAtomicManifest','--verify',str(path)],check=True)
        subprocess.run(['java','-cp',classpath,'VerifyCoexistenceLayouts',str(coex),str(origin)],check=True)
        if not single.resources(args.aapt2,merged)<=single.resources(args.aapt2,origin):
            raise RuntimeError('Coexist lost original resource IDs/names')
        with zipfile.ZipFile(merged) as before,zipfile.ZipFile(origin) as after,zipfile.ZipFile(coex) as final:
            for name in before.namelist():
                if re.fullmatch(r'classes\d*\.dex',name) and before.read(name)!=after.read(name):
                    raise RuntimeError('Coexist original DEX changed: '+name)
                if name.startswith('lib/') and not name.endswith('/') and not beta.same_payload(before, final, name):
                    raise RuntimeError('Coexist native library changed: '+name)
        single.extract_nested(coex,'assets/npatch/modules/dev.amenhancer.module.coexist.apk',embedded)
        if single.digest(embedded)!=single.digest(args.coexist_module):raise RuntimeError('Coexist module changed')
        coexist=args.output/(host.file_stem+'-coexist.apk')
        shutil.copyfile(coex,coexist);checksum(coexist)
    report={'release':'v'+release_version,'host':f'{host.version}/{host.code}','staticVerified':True,
            'deviceVerified':False,'upstreamCommit':('8bdf663' if args.host_1626 else 'b112af969789c5d1da04255830d6700062968b95'),
            'portedPlugin':plugin_version, 'minAndroidApi':31,
            'hostAutomaticLyrics':'user-configured host settings preserved; runtime cooperation requires device validation',
            'vivoCoexist':{'discoveryActionVerifiedInFinalAndOrigin':True,
                           'nativePlayerDeviceAcceptanceRequired':True,'atomicIslandSupported':False},
            'updateChannel':'tcrrry/AMPP-Lyrics',
            'offlineTranslation':'bundled SDK translation plugin 1.0.0; companion APK not required',
            'files':{path.name:{'sha256':single.digest(path),'bytes':path.stat().st_size}
                     for path in args.output.iterdir() if path.suffix in ('.apk','.apks')}}
    (args.output/f'v{release_version}-validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(f'PASS: four v{release_version} installation artifacts, signatures, identities and original host contents verified')


if __name__=='__main__':main()
