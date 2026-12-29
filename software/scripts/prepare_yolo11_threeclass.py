"""Add provisional enoki-cluster boxes to the previously prepared pilot dataset.

An enoki box encloses the visible fruiting body, not the jar or each individual
stem. Busy multi-bottle scenes are excluded pending complete per-cluster labels.
The previous dataset is only read, and its provisional disease boxes are retained.
"""
from pathlib import Path
import hashlib
import json
import shutil

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / 'datasets' / 'enoki-pilot-20261123'
DEST = ROOT / 'datasets' / 'enoki-threeclass-20261123'

# Normalized xyxy, visually marked on the original image, including A4 images.
ENOKI = {
    'a4-photo-mold-01.png': (.24, .19, .76, .57),
    'a4-straight-mold-01.png': (.23, .16, .77, .57),
    'a4-photo-mold-02.png': (.22, .17, .81, .60),
    'a4-straight-mold-02.png': (.21, .15, .82, .57),
    'a4-photo-rot-01.png': (.22, .15, .83, .56),
    'a4-straight-rot-01.png': (.21, .15, .83, .57),
    'a4-photo-rot-02.png': (.31, .17, .76, .56),
    'a4-straight-rot-02.png': (.30, .15, .77, .54),
    'mold-01.png': (.23, .02, .77, .61),
    'mold-02.png': (.18, .01, .82, .61),
    'mold-04.png': (.29, .02, .71, .51),
    'mold-caps-01.png': (.13, .03, .82, .61),
    'mold-caps-02.png': (.13, .03, .82, .61),
    'mold-stems-02.png': (.25, .02, .76, .52),
    'print-mold-01.png': (.27, .02, .75, .61),
    'isolated-cap-rot-01.png': (.23, .02, .78, .61),
    'isolated-cap-rot-03.png': (.25, .02, .76, .53),
    'print-cap-rot-01.png': (.21, .03, .78, .61),
    'print-cap-rot-02.png': (.14, .02, .83, .61),
    'print-cap-rot-03.png': (.24, .02, .77, .53),
    'normal-03.png': (.24, .02, .77, .52),
    'mold-03.png': (.15, .00, .80, .62),
    'isolated-cap-rot-02.png': (.14, .02, .84, .61),
    'normal-02.png': (.12, .02, .84, .61),
}
TEST = {'mold-04.png', 'isolated-cap-rot-03.png', 'normal-03.png'}


def main():
    if DEST.exists():
        raise SystemExit(f'Refusing to overwrite existing dataset: {DEST}')
    old_items = json.loads((OLD / 'manifest.json').read_text(encoding='utf-8'))['items']
    by_name = {item['file']: item for item in old_items}
    if set(ENOKI) - set(by_name):
        raise SystemExit('One or more annotated images are absent from the pilot dataset')
    manifest = []
    for name, coords in ENOKI.items():
        item = by_name[name]
        split = 'test' if name in TEST else item['split']
        source = OLD / item['split'] / 'images' / name
        image_dir, label_dir = DEST / split / 'images', DEST / split / 'labels'
        image_dir.mkdir(parents=True, exist_ok=True)
        label_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, image_dir / name)
        boxes = [*item['boxes_xyxy'], [2, *coords]]
        lines = []
        for cls, x1, y1, x2, y2 in boxes:
            assert cls in (0, 1, 2) and 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1
            lines.append(f'{cls} {(x1+x2)/2:.6f} {(y1+y2)/2:.6f} {x2-x1:.6f} {y2-y1:.6f}')
        (label_dir / f'{Path(name).stem}.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        manifest.append({'file': name, 'split': split, 'previous_split': item['split'],
                         'sha256': hashlib.sha256(source.read_bytes()).hexdigest(), 'boxes_xyxy': boxes})
    (DEST / 'data.yaml').write_text(
        f"path: '{DEST.as_posix()}'\ntrain: train/images\nval: val/images\ntest: test/images\n"
        'names:\n  0: green_mold\n  1: cap_rot\n  2: enoki\n', encoding='utf-8')
    (DEST / 'manifest.json').write_text(json.dumps({
        'source': str(OLD), 'annotation': 'provisional visual inspection; enoki cluster, not individual stems',
        'limitations': 'Image provenance and independence are unverified; some test images were used in an earlier pilot.',
        'items': manifest}, ensure_ascii=False, indent=2), encoding='utf-8')
    for split in ('train', 'val', 'test'):
        print(split, sum(item['split'] == split for item in manifest))


if __name__ == '__main__':
    main()
