"""Prepare the small, manually boxed 2026-11-23 pilot dataset; never alters source images.

Boxes are provisional normalized xyxy bounds based on visual inspection. Related
print/straight variants are kept together. Unknown provenance means even the
held-out split cannot establish real-world generalization.
"""
from pathlib import Path
import hashlib
import json
import shutil

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(r'E:\Project\金针菇图片')
DEST = ROOT / 'datasets' / 'enoki-pilot-20261123'

# filename: (split, [(class, x1, y1, x2, y2), ...]); class 0 = green mold,
# class 1 = cap rot. Empty boxes are explicit healthy/negative examples.
ITEMS = {
    'a4-photo-mold-01.png': ('train', [(0, .39, .25, .58, .40)]),
    'a4-straight-mold-01.png': ('train', [(0, .39, .25, .60, .40)]),
    'a4-photo-mold-02.png': ('train', [(0, .61, .27, .75, .40)]),
    'a4-straight-mold-02.png': ('train', [(0, .59, .24, .75, .41)]),
    'a4-photo-rot-01.png': ('train', [(1, .25, .27, .41, .40)]),
    'a4-straight-rot-01.png': ('train', [(1, .25, .26, .42, .41)]),
    'a4-photo-rot-02.png': ('train', [(1, .47, .23, .64, .34)]),
    'a4-straight-rot-02.png': ('train', [(1, .44, .21, .64, .32)]),
    'mold-01.png': ('train', [(0, .49, .55, .61, .64)]),
    'mold-02.png': ('train', [(0, .49, .56, .61, .64)]),
    'mold-04.png': ('train', [(0, .50, .45, .59, .52)]),
    'mold-caps-01.png': ('train', [(0, .50, .12, .62, .27)]),
    'mold-caps-02.png': ('train', [(0, .58, .10, .73, .24)]),
    'mold-stems-02.png': ('train', [(0, .50, .38, .57, .46)]),
    'print-mold-01.png': ('train', [(0, .39, .16, .60, .35)]),
    'isolated-cap-rot-01.png': ('train', [(1, .29, .10, .41, .21)]),
    'isolated-cap-rot-03.png': ('train', [(1, .61, .14, .75, .25)]),
    'print-cap-rot-01.png': ('train', [(1, .58, .08, .73, .21)]),
    'print-cap-rot-02.png': ('train', [(1, .18, .18, .37, .35)]),
    'print-cap-rot-03.png': ('train', [(1, .41, .08, .61, .22)]),
    'normal-03.png': ('train', []),
    'mold-03.png': ('val', [(0, .29, .49, .63, .63)]),
    'isolated-cap-rot-02.png': ('val', [(1, .41, .095, .59, .20)]),
    'normal-02.png': ('val', []),
    'green-mold-02.png': ('test', [(0, .49, .60, .60, .68)]),
    'cap-rot-01.png': ('test', [(1, .21, .46, .40, .62)]),
    'normal-01.png': ('test', []),
}


def main():
    if DEST.exists():
        raise SystemExit(f'Refusing to overwrite existing dataset: {DEST}')
    for name in ITEMS:
        if not (SOURCE / name).is_file():
            raise SystemExit(f'Missing source image: {name}')
    manifest = []
    for name, (split, boxes) in ITEMS.items():
        images = DEST / split / 'images'
        labels = DEST / split / 'labels'
        images.mkdir(parents=True, exist_ok=True)
        labels.mkdir(parents=True, exist_ok=True)
        src = SOURCE / name
        shutil.copy2(src, images / name)
        lines = []
        for cls, x1, y1, x2, y2 in boxes:
            assert cls in (0, 1) and 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1
            lines.append(f'{cls} {(x1+x2)/2:.6f} {(y1+y2)/2:.6f} {x2-x1:.6f} {y2-y1:.6f}')
        (labels / f'{Path(name).stem}.txt').write_text('\n'.join(lines) + ('\n' if lines else ''), encoding='utf-8')
        manifest.append({'file': name, 'split': split, 'sha256': hashlib.sha256(src.read_bytes()).hexdigest(), 'boxes_xyxy': boxes})
    (DEST / 'data.yaml').write_text(
        f"path: '{DEST.as_posix()}'\ntrain: train/images\nval: val/images\ntest: test/images\nnames:\n  0: green_mold\n  1: cap_rot\n", encoding='utf-8')
    (DEST / 'manifest.json').write_text(json.dumps({'source': str(SOURCE), 'annotations': 'provisional visual inspection; not expert reviewed', 'items': manifest}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Prepared {len(manifest)} images at {DEST}')
    for split in ('train', 'val', 'test'):
        print(split, sum(item['split'] == split for item in manifest))


if __name__ == '__main__':
    main()
