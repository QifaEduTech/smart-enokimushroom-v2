"""Create deterministic label-contract examples; never mushroom training data.

Run with the project Python. Existing files must match exactly; unknown files
or changed contents stop the operation before any write. No training runs.
"""
from pathlib import Path
from io import BytesIO
import hashlib
import json
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]


def geometric_image(split: str) -> bytes:
    colors = {'train': (222, 238, 242), 'val': (240, 225, 211), 'test': (224, 232, 217)}
    image = Image.new('RGB', (128, 128), colors[split])
    draw = ImageDraw.Draw(image)
    draw.rectangle((32, 32, 95, 95), fill=(38, 91, 116))
    draw.text((4, 4), 'SYNTHETIC ' + split.upper(), fill=(10, 10, 10))
    output = BytesIO()
    image.save(output, format='PNG')
    return output.getvalue()


def content(invalid: bool) -> dict[str, bytes]:
    name = 'contract-invalid' if invalid else 'contract-valid'
    files: dict[str, bytes] = {}
    for split in ('train', 'val', 'test'):
        image_split = 'train' if invalid and split == 'val' else split
        files[f'{split}/images/{split}.png'] = geometric_image(image_split)
        label = '0 1.1 0.5 0.5 0.5\n' if invalid and split == 'test' else '0 0.5 0.5 0.5 0.5\n'
        files[f'{split}/labels/{split}.txt'] = label.encode('utf-8')
    description = (
        '# Synthetic label contract fixture\n\n'
        '接口/标签校验演示专用合成几何图片，不是金针菇图像或训练数据。\n'
        'Only class: demo_target. No training, model accuracy or disease claim.\n'
        '本样例不做训练，不产生评估指标，不能用于展示金针菇识别效果。\n\n'
        + ('预期：valid=false；train与val包含完全相同图片；test标签越界。\n'
           if invalid else '预期：valid=true；每个分区一张不同图片，标签框范围合法。\n')
        + '\n在视觉与模型页面的数据集校验中填 datasets/' + name
        + '，有序类别填 demo_target。\n'
        '结构校验通过不证明样本质量、近重复安全或检测模型有效。\n'
    )
    files['README.md'] = description.encode('utf-8')
    files['data.yaml'] = (
        'path: datasets/' + name + '\ntrain: train/images\nval: val/images\ntest: test/images\n'
        'names:\n  0: demo_target\n'
    ).encode('utf-8')
    files['fixture_manifest.json'] = json.dumps({
        'purpose': 'synthetic_contract_fixture_not_training_data',
        'generator': 'scripts/create_contract_fixtures.py',
        'expected_valid': not invalid,
        'sha256': {k: hashlib.sha256(v).hexdigest() for k, v in files.items()},
    }, ensure_ascii=False, indent=2).encode('utf-8') + b'\n'
    return files


def main() -> None:
    planned = {ROOT / 'datasets' / name: content(invalid) for name, invalid in
               [('contract-valid', False), ('contract-invalid', True)]}
    # Complete preflight before writing either example.
    for folder, files in planned.items():
        if folder.exists():
            existing = {p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()}
            unknown = existing - files.keys()
            if unknown:
                raise SystemExit(f'Refusing unknown files in {folder}: {sorted(unknown)}')
        for relative, data in files.items():
            target = folder / relative
            if target.exists() and (not target.is_file() or target.read_bytes() != data):
                raise SystemExit(f'Refusing to overwrite changed content: {target}')
    for folder, files in planned.items():
        for relative, data in files.items():
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                with target.open('xb') as stream:
                    stream.write(data)
        print(f'{folder.relative_to(ROOT)}: verified {len(files)} files; synthetic contract only')


if __name__ == '__main__':
    main()
