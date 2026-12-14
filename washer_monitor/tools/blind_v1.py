"""Run from the repository root with a new output directory."""
import argparse
import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from python.vibration import predict

def digest(data):
    return hashlib.sha256(data).hexdigest()

def run(source, out):
    release = Path('releases/vibration-v1.zip')
    expected = '7bf683db4f8ae94883b2e8773ef2c92f6bb319ef26d687f6e1cdff0630dfc095'
    if digest(release.read_bytes()) != expected:
        raise ValueError('release digest')
    manifest = 'docs/vibration-v1.sha256.json'
    with zipfile.ZipFile(release) as frozen:
        if frozen.read(manifest) != Path(manifest).read_bytes() or frozen.testzip():
            raise ValueError('manifest or CRC')
        for name, sha in json.loads(frozen.read(manifest))['files'].items():
            if digest(frozen.read(name)) != sha or digest(Path(name).read_bytes()) != sha:
                raise ValueError(name)
    out.mkdir(parents=True, exist_ok=False)
    isolated = out / 'input'
    isolated.mkdir()
    with zipfile.ZipFile(source) as archive:
        raw, = [name for name in archive.namelist() if Path(name).name == 'raw_data.csv']
        with archive.open(raw) as stream, (isolated/'raw_data.csv').open('wb') as dest:
            shutil.copyfileobj(stream, dest)
    predict(isolated, out/'prediction')
    hashes = {p.relative_to(out).as_posix():digest(p.read_bytes()) for p in (out/'prediction').iterdir()}
    hashes.update(archive_sha256=digest(source.read_bytes()), release_sha256=expected)
    seal = out/'sealed.json'
    seal.write_text(json.dumps(hashes,indent=2),encoding='utf8')
    print(digest(seal.read_bytes()))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    run(args.source,args.output)
