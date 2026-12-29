"""Explicitly download and verify the approved pretrained Chinese embedding model.

This does not train YOLO or any model. Normal HTTP requests never invoke it.
All downloads, temporary files and model metadata stay in this project.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MODEL_NAME = 'BAAI/bge-small-zh-v1.5'
REPOSITORY = 'Qdrant/bge-small-zh-v1.5'
REVISION = '46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59'
MODEL_DIR = ROOT / 'models' / 'embedding' / 'bge-small-zh-v1.5'
CACHE = ROOT / 'runtime' / 'cache' / 'embedding'
# 支持通过 HF_ENDPOINT 环境变量切换镜像源（如 https://hf-mirror.com），默认仍为官方源。
HF_BASE = os.environ.get('HF_ENDPOINT', 'https://huggingface.co').rstrip('/')
FILES = ('config.json', 'model_optimized.onnx', 'special_tokens_map.json',
         'tokenizer.json', 'tokenizer_config.json', 'vocab.txt')
EXPECTED_SHA256 = {
    'config.json': '9088751d39abbf86ec3d19ffca92ad62ad19075f7e59712e6c71217fa125d1d3',
    'model_optimized.onnx': '1294ea4b6331115a353d81f96b85e8c8d7fdcc284453d5b2fab5b016230aad38',
    'special_tokens_map.json': 'b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3',
    'tokenizer.json': '48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26',
    'tokenizer_config.json': 'e6f3b96db926a37d4039995fbf5ad17de158dfb8f6343d607e4dbaad18d75f5a',
    'vocab.txt': '45bbac6b341c319adc98a532532882e91a9cefc0329aa57bac9ae761c27b291c',
}
SOURCES = ('https://hf-mirror.com', 'https://huggingface.co')


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def part_directory(url: str) -> Path:
    return CACHE / 'download-parts' / REVISION / hashlib.sha256(url.encode()).hexdigest()[:16]


def download_large_file(url: str, target: Path, size: int) -> None:
    """Bounded parallel HTTP ranges; each part is verified, then the whole SHA.

    HuggingFace's public model CDN can be slow per connection on this network.
    Range downloads preserve the pinned official source and allow safe retries.
    """
    import httpx
    chunk_size = 1024 * 1024
    part_dir = part_directory(url)
    part_dir.mkdir(parents=True, exist_ok=True)
    ranges = [(start, min(size - 1, start + chunk_size - 1)) for start in range(0, size, chunk_size)]

    def download(span):
        start, end = span
        part = part_dir / f'{start:012d}.bin'
        if part.is_file() and part.stat().st_size == end - start + 1:
            return part
        for attempt in range(3):
            try:
                with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(180, connect=20)) as connection:
                    response = connection.get(url, headers={'Range': f'bytes={start}-{end}'})
                    response.raise_for_status()
                    if response.status_code != 206 or response.headers.get('content-range') != f'bytes {start}-{end}/{size}':
                        raise RuntimeError('The public model server did not honor the requested range')
                    if len(response.content) != end - start + 1:
                        raise RuntimeError('Incomplete model range')
                    part.write_bytes(response.content)
                    return part
            except (httpx.HTTPError, RuntimeError):
                if attempt == 2:
                    raise
                time.sleep(2)

    with ThreadPoolExecutor(max_workers=16) as pool:
        completed = 0
        for future in as_completed([pool.submit(download, span) for span in ranges]):
            future.result()
            completed += 1
            if completed % 8 == 0 or completed == len(ranges):
                print(f'Model download: {completed}/{len(ranges)} verified ranges', flush=True)
    with target.open('wb') as output:
        for start, _ in ranges:
            with (part_dir / f'{start:012d}.bin').open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    output.write(block)


def download_from_source(source: str) -> dict:
    import httpx
    with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(90, connect=20)) as client:
        tree_response = client.get(f'{source}/api/models/{REPOSITORY}/tree/{REVISION}')
        tree_response.raise_for_status()
        tree = {row['path']: row for row in tree_response.json() if row.get('type') == 'file'}
        files = {}
        for name in FILES:
            metadata = tree.get(name)
            if not metadata:
                raise RuntimeError(f'Expected model file absent from pinned repository: {name}')
            target = MODEL_DIR / name
            expected_sha = EXPECTED_SHA256[name]
            size = metadata.get('size')
            if not isinstance(size, int) or size <= 0:
                raise RuntimeError(f'Invalid model file size: {name}')
            cached = target.is_file() and target.stat().st_size == size and digest(target) == expected_sha
            if not cached:
                partial = target.with_suffix(target.suffix + '.part')
                print(f'Downloading {name} ({size} bytes) from {source}', flush=True)
                url = f'{source}/{REPOSITORY}/resolve/{REVISION}/{name}?download=true'
                if size > 16 * 1024 * 1024:
                    download_large_file(url, partial, size)
                else:
                    with client.stream('GET', url) as response:
                        response.raise_for_status()
                        with partial.open('wb') as output:
                            for chunk in response.iter_bytes(1024 * 1024):
                                output.write(chunk)
                if partial.stat().st_size != size:
                    raise RuntimeError(f'Incomplete download: {name}')
                if digest(partial) != expected_sha:
                    if size > 16 * 1024 * 1024:
                        for part in part_directory(url).glob('*.bin'):
                            part.unlink()
                    raise RuntimeError(f'SHA-256 mismatch: {name}')
                partial.replace(target)
            files[name] = {'sha256': expected_sha, 'size': target.stat().st_size}
    return files


def download_from_sources() -> dict:
    import httpx
    for source in SOURCES:
        try:
            print(f'Trying embedding source: {source}', flush=True)
            return download_from_source(source)
        except (httpx.HTTPError, RuntimeError, OSError, ValueError) as exc:
            print(f'Embedding source failed: {source}: {exc}', flush=True)
    raise RuntimeError('All embedding sources failed. Check network and rerun setup.cmd.')


def main() -> None:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    os.environ['HF_HOME'] = str(CACHE / 'huggingface')
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    manifest_path = MODEL_DIR / 'manifest.json'
    manifest = json.loads(manifest_path.read_text('utf-8')) if manifest_path.exists() else {}
    if manifest.get('revision') == REVISION and all(
        (MODEL_DIR / name).is_file() and digest(MODEL_DIR / name) == EXPECTED_SHA256[name]
        for name in FILES
    ):
        print('Embedding model already downloaded and hashes verified.')
        return

    files = download_from_sources()

    # Actual CPU inference proves that these ONNX/tokenizer files form a usable model.
    from llama_index.embeddings.fastembed import FastEmbedEmbedding
    model = FastEmbedEmbedding(model_name=MODEL_NAME, cache_dir=str(CACHE), threads=2,
                              providers=['CPUExecutionProvider'], specific_model_path=str(MODEL_DIR),
                              local_files_only=True)
    vector = model.get_text_embedding('金针菇菌房二氧化碳偏高时需要检查通风设备。')
    if len(vector) != 512 or not all(isinstance(x, float) for x in vector):
        raise RuntimeError('Embedding probe failed')
    manifest = {'model': MODEL_NAME, 'repository': REPOSITORY, 'revision': REVISION,
                'license': 'MIT', 'dimension': len(vector), 'provider': 'fastembed-onnx-cpu',
                'files': files, 'prepared_at': time.time(), 'probe': 'actual_local_embedding_passed'}
    temporary = manifest_path.with_suffix('.tmp')
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), 'utf-8')
    temporary.replace(manifest_path)
    print(json.dumps({'ready': True, 'model': MODEL_NAME, 'dimension': len(vector),
                      'directory': str(MODEL_DIR.relative_to(ROOT))}, ensure_ascii=False))


if __name__ == '__main__':
    main()
