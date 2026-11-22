"""Build only the ordinary 7.0.0/1614 arm64 single APK from pinned inputs."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import sys
import zipfile

from importlib.util import spec_from_file_location, module_from_spec
_spec = spec_from_file_location('single', Path(__file__).with_name('package-single-apk.py'))
single = module_from_spec(_spec)
_spec.loader.exec_module(single)

INPUT_SHA256 = '24321fe5af9f24c4476614a5af8268848cc7855473c3b2fe0491e1ec6b197239'
BASE_SHA256 = '0b063d70fc55b8a7a1f304ef8a1e8a60b59aa22cd18ab911034d8852a2278bbc'
CERTIFICATE_SHA256 = '08b00b38cd98762bf261952c2c1014c09208ac2c278fd3085421994a516c3e23'
SPLITS = ('base.apk', 'split_config.arm64_v8a.apk', 'split_config.xxxhdpi.apk')
@dataclass(frozen=True)
class HostRelease:
    version: str
    code: int
    input_sha256: str
    origin_sha256: str

    def identity(self, package='com.apple.android.music'):
        return f"name='{package}' versionCode='{self.code}' versionName='{self.version}'"

    @property
    def file_stem(self):
        return f'AMPP-Lyrics-AppleMusic-{self.version}-arm64'


HOST_1614 = HostRelease('7.0.0', 1614, INPUT_SHA256, BASE_SHA256)
HOST_1626 = HostRelease('7.0.3', 1626,
    'a4dafbc6ddab3fb999d4bb5fc4ff54e00463a7bbb36a07ae2645f8a86b24e1cc',
    'd56b8cfbda542474e77bdc3d7f7a037714e143a27107123fda824ab352541518')
IDENTITY = HOST_1614.identity()


def read_npatch_config(apk):
    with zipfile.ZipFile(apk) as archive:
        item = archive.getinfo('assets/npatch/config.json')
        item._end_offset = None
        return json.loads(archive.read(item))


def run(*args):
    return subprocess.check_output([str(x) for x in args], text=True)


def same_payload(before, after, name):
    left = before.getinfo(name)
    right = after.getinfo(name)
    # The outer NPatch native entries can share storage with the embedded origin.
    left._end_offset = None
    right._end_offset = None
    return before.read(left) == after.read(right)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('module', type=Path)
    parser.add_argument('output', type=Path)
    for name in (*single.TOOLS, 'aapt2', 'apksigner', 'javac'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--host-1626', action='store_true')
    args = parser.parse_args()
    host = HOST_1626 if args.host_1626 else HOST_1614
    if args.output.exists():
        parser.error('Refusing to overwrite an existing APK')
    if single.digest(args.input) != host.input_sha256:
        parser.error('Input differs from pinned upstream embedded release')
    for name, expected in single.TOOLS.items():
        if single.digest(getattr(args, name)) != expected:
            parser.error(f'Unexpected {name} checksum')
    if "name='dev.amenhancer.module.debug'" not in run(args.aapt2, 'dump', 'badging', args.module):
        parser.error('Expected the ordinary debug module, never the coexist module')
    single.certificate(args.apksigner, args.module)
    report = {'host': f'com.apple.android.music/{host.version}/{host.code}',
              'inputSha256': host.input_sha256, 'baseSha256': host.origin_sha256,
              'moduleSha256': single.digest(args.module), 'tools': single.TOOLS,
              'deviceVerified': False}
    with tempfile.TemporaryDirectory(prefix='ampp-700-single-') as folder:
        work = Path(folder)
        original = work/'original'
        original.mkdir()
        with zipfile.ZipFile(args.input) as archive:
            if set(archive.namelist()) != set(SPLITS) or archive.testzip() is not None:
                parser.error('Expected complete arm64/xxhdpi APKS')
            for name in SPLITS:
                patched = work/name
                patched.write_bytes(archive.read(name))
                with zipfile.ZipFile(patched) as apk:
                    nested = 'assets/npatch/origin.apk' in apk.namelist()
                if nested:
                    single.extract_nested(patched, 'assets/npatch/origin.apk', original/name)
                else:
                    shutil.copyfile(patched, original/name)
        if single.digest(original/'base.apk') != host.origin_sha256:
            parser.error('Unexpected original base APK')
        # Original signatures rotate from Apple (API30–32) to Play (API33+).
        # Verify every original split rather than trusting its archive filename.
        for name in SPLITS:
            single.certificate(args.apksigner, original/name, min_sdk=30)
        subprocess.run([sys.executable, str(Path(__file__).with_name('verify-host-profile.py')),
                        str(original/'base.apk'), '--glass'], check=True)
        merged = work/'merged.apk'
        subprocess.run(['java', '-jar', str(args.editor), 'm', '-i', str(original),
                        '-o', str(merged), '-validate-modules'], check=True)
        classes = work/'classes'
        classes.mkdir()
        subprocess.run([str(args.javac), '-cp', str(args.editor), '-d', str(classes),
                        str(Path(__file__).with_name('RequireAndroid12.java'))], check=True)
        raised = work/'merged-android12.apk'
        subprocess.run(['java', '-cp', str(classes)+__import__('os').pathsep+str(args.editor),
                        'RequireAndroid12', str(merged), str(raised)], check=True)
        merged = raised
        expected = set().union(*(single.resources(args.aapt2, original/name) for name in SPLITS))
        expected = {x for x in expected if x[1] != 'xml/splits0'}
        if not expected <= single.resources(args.aapt2, merged):
            raise RuntimeError('Merged APK lost host resources')
        with zipfile.ZipFile(merged) as apk, zipfile.ZipFile(original/'base.apk') as base:
            for name in base.namelist():
                if re.fullmatch(r'classes\d*\.dex', name) and apk.read(name) != base.read(name):
                    raise RuntimeError(f'Host DEX changed: {name}')
        security = work/'bc.security'
        security.write_text('security.provider.13=org.bouncycastle.jce.provider.BouncyCastleProvider\n')
        subprocess.run(['java', f'-Djava.security.properties={security}', '-jar', str(args.npatch),
                        str(merged), '-m', str(args.module), '-l', '2', '-o', str(work/'single')], check=True)
        result = work/'single'/f'{merged.stem}-741-npatched.apk'
        report['certificateSha256'] = single.certificate(args.apksigner, result)
        if report['certificateSha256'] != CERTIFICATE_SHA256:
            raise RuntimeError('Signature differs from the existing project APKs')
        if host.identity() not in run(args.aapt2, 'dump', 'badging', result):
            raise RuntimeError('Unexpected final host identity')
        manifest = run(args.aapt2, 'dump', 'xmltree', result, '--file', 'AndroidManifest.xml')
        if 'isSplitRequired=false' not in manifest or 'isSplitRequired=true' in manifest:
            raise RuntimeError('Single APK still requires splits')
        module = work/'embedded-module.apk'
        single.extract_nested(result, single.MODULE, module)
        if single.digest(module) != single.digest(args.module):
            raise RuntimeError('Embedded module changed')
        origin = work/'embedded-origin.apk'
        single.extract_nested(result, 'assets/npatch/origin.apk', origin)
        if single.digest(origin) != single.digest(merged):
            raise RuntimeError('Embedded original changed')
        config = read_npatch_config(result)
        if config.get('useManager') or config.get('newPackage') != 'com.apple.android.music' or config.get('sigBypassLevel') != 2:
            raise RuntimeError('Unexpected embedding configuration')
        with zipfile.ZipFile(result) as apk, zipfile.ZipFile(original/SPLITS[1]) as native:
            for name in native.namelist():
                if name.startswith('lib/') and not name.endswith('/') and not same_payload(apk, native, name):
                    raise RuntimeError(f'Native library changed: {name}')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(result, args.output)
    checksum = single.digest(args.output)
    Path(str(args.output)+'.sha256').write_text(f'{checksum}  {args.output.name}\n')
    report.update(apkSha256=checksum, staticVerified=True)
    Path(str(args.output)+'.validation.json').write_text(json.dumps(report, indent=2)+'\n')
    print(f'PASS: {args.output.name} sha256={checksum}; device validation pending')


if __name__ == '__main__':
    main()
