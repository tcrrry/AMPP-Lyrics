"""Produce v1.15 ordinary APK, coexist APK, APKS splits, and module APK from AM++ 1.7.5 / Apple Music 7.1.0 (1635)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

TOOLS = {
    'editor': 'a9cd40df818845456be6d696de6110c89edf4b0a0580cb83438ed6b25a366e67',
    'npatch': '855c6499ac871663ae6c02dcb3a32cbbdfa88d67a312094249cc54e7f3ec8252',
}
SPLITS = ('base.apk', 'split_config.arm64_v8a.apk', 'split_config.xxxhdpi.apk')
INPUT_SHA256 = '64cf803aa7119360e70d52ca86d8efb596b6805a69a0027b376161bdbd5e7c05'
ORIGIN_SHA256 = '04663f3d5bdedea2d2f939ee12e5ce8ccf606bcfd1299683020f509992736bd2'
CERTIFICATE_SHA256 = '08b00b38cd98762bf261952c2c1014c09208ac2c278fd3085421994a516c3e23'
HOST_VERSION = '7.1.0'
HOST_CODE = 1635
RELEASE_VERSION = '1.15'
MODULE_CODE = 159
PLUGIN_VERSION = '1.5.0'
ORDINARY_MODULE_ENTRY = 'assets/npatch/modules/dev.amenhancer.module.debug.apk'
COEXIST_MODULE_ENTRY = 'assets/npatch/modules/dev.amenhancer.module.coexist.apk'
FILE_STEM = f'AMPP-Lyrics-AppleMusic-{HOST_VERSION}-arm64'


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(*args) -> str:
    return subprocess.check_output(
        [str(x) for x in args],
        text=True,
        encoding='utf-8',
        errors='replace',
    )


def extract_nested(apk: Path, entry: str, target: Path) -> None:
    with target.open('wb') as stream, zipfile.ZipFile(apk) as archive:
        item = archive.getinfo(entry)
        item._end_offset = None
        with archive.open(item) as payload:
            shutil.copyfileobj(payload, stream)


def read_npatch_config(apk: Path) -> dict:
    with zipfile.ZipFile(apk) as archive:
        item = archive.getinfo('assets/npatch/config.json')
        item._end_offset = None
        return json.loads(archive.read(item).decode('utf-8'))


def certificate(apksigner: Path, apk: Path, min_sdk: int | None = 30) -> str:
    cmd = [apksigner, 'verify', '--print-certs']
    if min_sdk is not None:
        cmd.extend(['--min-sdk-version', str(min_sdk)])
    cmd.append(apk)
    output = run(*cmd)
    match = re.search(r'certificate SHA-256 digest: ([0-9a-f]{64})', output)
    if not match:
        raise RuntimeError(f'Unable to read certificate for {apk.name}')
    return match.group(1)


def resources(aapt2: Path, apk: Path) -> set[tuple[str, str]]:
    with zipfile.ZipFile(apk) as archive:
        if 'resources.arsc' not in archive.namelist():
            return set()
    output = run(aapt2, 'dump', 'resources', apk)
    return set(re.findall(r'resource (0x[0-9a-f]+) ([^\s]+)', output))


def same_payload(before: zipfile.ZipFile, after: zipfile.ZipFile, name: str) -> bool:
    left = before.getinfo(name)
    right = after.getinfo(name)
    left._end_offset = None
    right._end_offset = None
    return before.read(left) == after.read(right)


def identity(package: str = 'com.apple.android.music') -> str:
    return f"name='{package}' versionCode='{HOST_CODE}' versionName='{HOST_VERSION}'"


def check_apk(args, path: Path, expected_identity: str | None, expected_cert: str = CERTIFICATE_SHA256) -> None:
    cert = certificate(args.apksigner, path, min_sdk=30)
    if cert != expected_cert:
        raise RuntimeError(f'Unexpected signer for {path.name}: {cert}')
    if expected_identity and expected_identity not in run(args.aapt2, 'dump', 'badging', path):
        raise RuntimeError(f'Unexpected identity for {path.name}')


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('input', 'module', 'coexist-module', 'output', 'editor', 'npatch', 'aapt2', 'apksigner', 'javac'):
        p.add_argument('--' + name, type=Path, required=True)
    args = p.parse_args()

    if args.output.exists() and any(args.output.iterdir()):
        p.error('Refusing to overwrite existing output directory')
    if digest(args.input) != INPUT_SHA256:
        p.error('Wrong pinned 1635 host input archive')
    for name, expected in TOOLS.items():
        if digest(getattr(args, name)) != expected:
            p.error(f'Unexpected {name} tool checksum')

    ordinary_badging = run(args.aapt2, 'dump', 'badging', args.module)
    if f"name='dev.amenhancer.module.debug' versionCode='{MODULE_CODE}' versionName='{RELEASE_VERSION}'" not in ordinary_badging:
        p.error('Wrong ordinary module release identity')
    coexist_badging = run(args.aapt2, 'dump', 'badging', args.coexist_module)
    if f"name='dev.amenhancer.module.coexist' versionCode='{MODULE_CODE}' versionName='{RELEASE_VERSION}-coexist'" not in coexist_badging:
        p.error('Wrong coexist module release identity')
    certificate(args.apksigner, args.module, min_sdk=31)
    certificate(args.apksigner, args.coexist_module, min_sdk=31)

    args.output.mkdir(parents=True, exist_ok=True)
    module_out = args.output / 'AMPP-Lyrics-module.apk'
    shutil.copyfile(args.module, module_out)

    script_dir = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='ampp-v115-1635-') as folder:
        work = Path(folder)
        original = work / 'original'
        original.mkdir()
        splits: list[Path] = []
        with zipfile.ZipFile(args.input) as archive:
            if set(archive.namelist()) != set(SPLITS) or archive.testzip() is not None:
                raise RuntimeError('Expected complete arm64/xxxhdpi 1635 APKS')
            for name in SPLITS:
                path = work / name
                path.write_bytes(archive.read(name))
                splits.append(path)
                with zipfile.ZipFile(path) as apk_zip:
                    nested = 'assets/npatch/origin.apk' in apk_zip.namelist()
                if nested:
                    extract_nested(path, 'assets/npatch/origin.apk', original / name)
                else:
                    shutil.copyfile(path, original / name)

        if digest(original / 'base.apk') != ORIGIN_SHA256:
            raise RuntimeError('Unexpected 1635 original base APK')
        for name in SPLITS:
            certificate(args.apksigner, original / name, min_sdk=30)
        for split in splits[1:]:
            check_apk(args, split, None)

        origin_badging = run(args.aapt2, 'dump', 'badging', original / 'base.apk')
        if identity() not in origin_badging:
            raise RuntimeError('Unexpected 1635 origin badging')
        min_sdk_match = re.search(r"minSdkVersion:'(\d+)'", origin_badging)
        if not min_sdk_match or int(min_sdk_match.group(1)) < 31:
            raise RuntimeError('Expected 1635 origin minSdkVersion >= 31')

        subprocess.run(
            [sys.executable, str(script_dir / 'verify-host-profile.py'), str(original / 'base.apk'), '--glass'],
            check=True,
        )

        security = work / 'bc.security'
        security.write_text('security.provider.13=org.bouncycastle.jce.provider.BouncyCastleProvider\n', encoding='ascii')

        def npatch_embed(host_apk: Path, mod_apk: Path, out_dir: Path) -> Path:
            subprocess.run(
                ['java', f'-Djava.security.properties={security}', '-jar', str(args.npatch),
                 str(host_apk), '-m', str(mod_apk), '-l', '2', '-o', str(out_dir)],
                check=True,
            )
            matches = list(out_dir.glob('*-741-npatched.apk'))
            if len(matches) != 1:
                raise RuntimeError(f'Expected one NPatch output in {out_dir}')
            return matches[0]

        # 1) Ordinary single APK
        merged = work / 'merged.apk'
        subprocess.run(
            ['java', '-jar', str(args.editor), 'm', '-i', str(original), '-o', str(merged), '-validate-modules'],
            check=True,
        )
        expected_res = set().union(*(resources(args.aapt2, original / name) for name in SPLITS))
        expected_res = {item for item in expected_res if item[1] != 'xml/splits0'}
        if not expected_res <= resources(args.aapt2, merged):
            raise RuntimeError('Merged 1635 APK lost host resources')
        with zipfile.ZipFile(merged) as m_zip, zipfile.ZipFile(original / 'base.apk') as b_zip:
            for name in b_zip.namelist():
                if re.fullmatch(r'classes\d*\.dex', name) and m_zip.read(name) != b_zip.read(name):
                    raise RuntimeError(f'Merged APK changed host DEX: {name}')

        ordinary_patched = npatch_embed(merged, module_out, work / 'ordinary')
        check_apk(args, ordinary_patched, identity())
        ord_manifest = run(args.aapt2, 'dump', 'xmltree', ordinary_patched, '--file', 'AndroidManifest.xml')
        if 'isSplitRequired=false' not in ord_manifest or 'isSplitRequired=true' in ord_manifest:
            raise RuntimeError('Ordinary single APK still requires splits')
        ord_mod = work / 'ord-mod.apk'
        extract_nested(ordinary_patched, ORDINARY_MODULE_ENTRY, ord_mod)
        if digest(ord_mod) != digest(module_out):
            raise RuntimeError('Ordinary embedded module mismatch')
        ord_origin = work / 'ord-origin.apk'
        extract_nested(ordinary_patched, 'assets/npatch/origin.apk', ord_origin)
        if digest(ord_origin) != digest(merged):
            raise RuntimeError('Ordinary embedded origin mismatch')
        ord_cfg = read_npatch_config(ordinary_patched)
        if ord_cfg.get('useManager') or ord_cfg.get('newPackage') != 'com.apple.android.music' or ord_cfg.get('sigBypassLevel') != 2:
            raise RuntimeError('Unexpected ordinary NPatch config')
        with zipfile.ZipFile(ordinary_patched) as out_zip, zipfile.ZipFile(original / SPLITS[1]) as nat_zip:
            for name in nat_zip.namelist():
                if name.startswith('lib/') and not name.endswith('/') and not same_payload(out_zip, nat_zip, name):
                    raise RuntimeError(f'Ordinary APK native library changed: {name}')
        ordinary_out = args.output / f'{FILE_STEM}.apk'
        shutil.copyfile(ordinary_patched, ordinary_out)

        # 2) Ordinary APKS splits (re-embed module in base.apk, keep arm64 & xxxhdpi splits byte-identical)
        patched_base = npatch_embed(original / 'base.apk', module_out, work / 'apks-base')
        check_apk(args, patched_base, identity())
        apks_origin = work / 'apks-origin.apk'
        extract_nested(patched_base, 'assets/npatch/origin.apk', apks_origin)
        if digest(apks_origin) != ORIGIN_SHA256:
            raise RuntimeError('APKS base embedded origin changed')
        apks_mod = work / 'apks-mod.apk'
        extract_nested(patched_base, ORDINARY_MODULE_ENTRY, apks_mod)
        if digest(apks_mod) != digest(module_out):
            raise RuntimeError('APKS embedded module mismatch')
        apks_out = args.output / f'{FILE_STEM}.apks'
        with zipfile.ZipFile(apks_out, 'x', compression=zipfile.ZIP_STORED) as archive:
            archive.write(patched_base, 'base.apk')
            for split in splits[1:]:
                archive.write(split, split.name)
        with zipfile.ZipFile(apks_out) as archive:
            if archive.testzip() is not None or set(archive.namelist()) != set(SPLITS):
                raise RuntimeError('APKS integrity verification failed')
            for split in splits[1:]:
                if archive.read(split.name) != split.read_bytes():
                    raise RuntimeError(f'Split modified: {split.name}')

        # 3) Coexist APK
        classes = work / 'classes'
        classes.mkdir()
        java_sources = [script_dir / name for name in ('CoexistenceManifest.java', 'VerifyCoexistenceLayouts.java', 'VivoAtomicManifest.java')]
        subprocess.run(
            [str(args.javac), '-encoding', 'UTF-8', '-cp', str(args.editor), '-d', str(classes), *map(str, java_sources)],
            check=True,
        )
        classpath = str(classes) + os.pathsep + str(args.editor)
        isolated = work / 'isolated.apk'
        subprocess.run(['java', '-cp', classpath, 'CoexistenceManifest', str(merged), str(isolated), 'AM++ Lyrics 共存版'], check=True)
        vivo_isolated = work / 'isolated-vivo.apk'
        subprocess.run(['java', '-cp', classpath, 'VivoAtomicManifest', str(isolated), str(vivo_isolated)], check=True)
        with zipfile.ZipFile(isolated) as before, zipfile.ZipFile(vivo_isolated) as after:
            entries = lambda arc: {n for n in arc.namelist() if not n.startswith('META-INF/') and not n.endswith('/')}
            if entries(before) != entries(after):
                raise RuntimeError('Vivo manifest preparation changed APK entries')
            changed = [n for n in entries(before) if before.read(n) != after.read(n)]
            if changed != ['AndroidManifest.xml']:
                raise RuntimeError(f'Vivo manifest preparation changed unexpected entries: {changed}')

        coex_patched = npatch_embed(vivo_isolated, args.coexist_module, work / 'coexist')
        target_pkg = 'com.tcrrry.ampplyrics.coexist'
        check_apk(args, coex_patched, identity(target_pkg))
        coex_manifest = run(args.aapt2, 'dump', 'xmltree', coex_patched, '--file', 'AndroidManifest.xml')
        if any(bad in coex_manifest for bad in ('sharedUserId', 'BROWSABLE', 'isSplitRequired=true')):
            raise RuntimeError('Coexist APK retained sharedUserId, BROWSABLE, or isSplitRequired=true')
        if re.search(r'authorities[^\n]*="com\.apple\.android\.music', coex_manifest):
            raise RuntimeError('Coexist APK retained original provider authority')
        if "application-label:'AM++ Lyrics 共存版'" not in run(args.aapt2, 'dump', 'badging', coex_patched):
            raise RuntimeError('Coexist APK missing distinct launcher label')
        coex_cfg = read_npatch_config(coex_patched)
        if coex_cfg.get('newPackage') != target_pkg or coex_cfg.get('originalSignature') != ord_cfg.get('originalSignature') or coex_cfg.get('useManager'):
            raise RuntimeError('Unexpected coexist NPatch config')
        coex_origin = work / 'coex-origin.apk'
        extract_nested(coex_patched, 'assets/npatch/origin.apk', coex_origin)
        if digest(coex_origin) != digest(vivo_isolated):
            raise RuntimeError('Coexist embedded origin mismatch')
        for item in (coex_patched, coex_origin):
            subprocess.run(['java', '-cp', classpath, 'VivoAtomicManifest', '--verify', str(item)], check=True)
        subprocess.run(['java', '-cp', classpath, 'VerifyCoexistenceLayouts', str(coex_patched), str(coex_origin)], check=True)
        if not resources(args.aapt2, merged) <= resources(args.aapt2, coex_origin):
            raise RuntimeError('Coexist APK lost original host resources')
        with zipfile.ZipFile(merged) as before, zipfile.ZipFile(coex_origin) as after, zipfile.ZipFile(coex_patched) as final_zip:
            for name in before.namelist():
                if re.fullmatch(r'classes\d*\.dex', name) and before.read(name) != after.read(name):
                    raise RuntimeError(f'Coexist changed host DEX: {name}')
                if name.startswith('lib/') and not name.endswith('/') and not same_payload(before, final_zip, name):
                    raise RuntimeError(f'Coexist changed native library: {name}')
        coex_mod = work / 'coex-mod.apk'
        extract_nested(coex_patched, COEXIST_MODULE_ENTRY, coex_mod)
        if digest(coex_mod) != digest(args.coexist_module):
            raise RuntimeError('Coexist embedded module mismatch')
        coexist_out = args.output / f'{FILE_STEM}-coexist.apk'
        shutil.copyfile(coex_patched, coexist_out)

    files = {
        path.name: {'sha256': digest(path), 'bytes': path.stat().st_size}
        for path in sorted(args.output.iterdir())
        if path.suffix in ('.apk', '.apks')
    }
    if len(files) != 4:
        raise RuntimeError(f'Expected 4 release artifacts, found {len(files)}')
    (args.output / 'SHA256SUMS.txt').write_text(
        ''.join(f"{info['sha256']}  {name}\n" for name, info in sorted(files.items())),
        encoding='utf-8',
    )
    report = {
        'release': f'v{RELEASE_VERSION}',
        'host': f'{HOST_VERSION}/{HOST_CODE}',
        'upstreamAmpp': '1.7.5 (9bd314ba1f042f42f8f41ac5b59ddf3d71f47b73)',
        'staticVerified': True,
        'deviceVerified': False,
        'bundledLyrics': PLUGIN_VERSION,
        'bundledLyricsCode': 196,
        'bundledOfflineTranslation': '1.0.1',
        'minAndroidApi': 31,
        'hostMinAndroidApi': 32,
        'updateChannel': 'tcrrry/AMPP-Lyrics',
        'files': files,
    }
    (args.output / f'v{RELEASE_VERSION}-validation.json').write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + '\n',
        encoding='utf-8',
    )
    print(f'PASS: four v{RELEASE_VERSION} ({HOST_VERSION}/{HOST_CODE}) artifacts statically verified')


if __name__ == '__main__':
    main()
