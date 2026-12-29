"""Combine the prior dataset with provisional manual boxes for batch 30.

Images and old data are read-only. Batch images are synthetic according to the
adjacent prompts.jsonl; held-out results are not real-disease validation.
"""
from pathlib import Path
import hashlib
import json
import shutil

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / 'datasets' / 'enoki-threeclass-20261123'
BATCH = Path(r'E:\Project\金针菇图片\dataset-batch-30')
DEST = ROOT / 'datasets' / 'enoki-batch30-20261123'

# Each tuple contains the lesion and enoki-cluster normalized xyxy coordinates.
BOXES = {
    'mold-01.png': ((.53,.09,.75,.30),(.17,.02,.87,.71)),
    'mold-02.png': ((.49,.47,.66,.73),(.15,.00,.87,.76)),
    'mold-03.png': ((.62,.29,.81,.48),(.08,.07,.83,.78)),
    'mold-04.png': ((.47,.56,.61,.77),(.11,.01,.90,.88)),
    'mold-05.png': ((.41,.57,.59,.77),(.15,.01,.74,.75)),
    'mold-06.png': ((.50,.09,.71,.39),(.08,.00,.88,.80)),
    'mold-07.png': ((.50,.42,.69,.65),(.12,.00,.86,.80)),
    'mold-08.png': ((.47,.69,.66,.83),(.06,.00,.95,.82)),
    'mold-09.png': ((.44,.34,.60,.51),(.18,.02,.89,.66)),
    'mold-10.png': ((.68,.38,.84,.56),(.21,.03,.89,.89)),
    'mold-11.png': ((.48,.21,.61,.43),(.21,.00,.71,.73)),
    'mold-12.png': ((.60,.61,.72,.78),(.15,.07,.79,.76)),
    'mold-13-a4.png': ((.44,.14,.67,.29),(.18,.11,.79,.58)),
    'mold-14-a4.png': ((.49,.44,.69,.66),(.09,.08,.85,.66)),
    'mold-15-a4.png': ((.64,.21,.83,.35),(.09,.11,.89,.68)),
    'rot-01.png': ((.17,.07,.40,.34),(.15,.01,.89,.81)),
    'rot-02.png': ((.47,.25,.66,.46),(.12,.00,.78,.79)),
    'rot-03.png': ((.67,.36,.84,.56),(.14,.02,.86,.81)),
    'rot-04.png': ((.54,.21,.79,.47),(.07,.06,.89,.81)),
    'rot-05.png': ((.41,.28,.68,.47),(.08,.01,.91,.66)),
    'rot-06.png': ((.11,.23,.41,.57),(.08,.03,.91,.85)),
    'rot-07.png': ((.44,.16,.69,.39),(.14,.03,.85,.81)),
    'rot-08.png': ((.67,.19,.98,.50),(.07,.06,.99,.84)),
    'rot-09.png': ((.61,.36,.82,.61),(.19,.00,.93,.87)),
    'rot-10.png': ((.18,.14,.40,.44),(.15,.00,.91,.79)),
    'rot-11.png': ((.55,.10,.83,.38),(.17,.00,.82,.83)),
    'rot-12.png': ((.37,.18,.64,.44),(.13,.00,.87,.82)),
    'rot-13.png': ((.14,.07,.41,.36),(.11,.01,.87,.75)),
    'rot-14-a4.png': ((.39,.26,.66,.45),(.06,.11,.90,.75)),
    'rot-15-a4.png': ((.65,.28,.89,.47),(.10,.10,.88,.71)),
}
VAL = {'mold-09.png','mold-12.png','rot-09.png','rot-12.png'}
TEST = {'mold-10.png','mold-11.png','rot-10.png','rot-11.png'}


def main():
    if DEST.exists():
        raise SystemExit(f'Refusing to overwrite: {DEST}')
    old = json.loads((OLD / 'manifest.json').read_text(encoding='utf-8'))['items']
    for name in BOXES:
        if not (BATCH / name).is_file():
            raise SystemExit(f'Missing source image: {name}')
    manifest = []

    def add(source, name, split, boxes, origin):
        images, labels = DEST / split / 'images', DEST / split / 'labels'
        images.mkdir(parents=True, exist_ok=True)
        labels.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, images / name)
        lines = []
        for cls,x1,y1,x2,y2 in boxes:
            assert cls in (0,1,2) and 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1
            lines.append(f'{cls} {(x1+x2)/2:.6f} {(y1+y2)/2:.6f} {x2-x1:.6f} {y2-y1:.6f}')
        (labels / (Path(name).stem+'.txt')).write_text('\n'.join(lines)+'\n',encoding='utf-8')
        manifest.append({'file':name,'split':split,'origin':origin,'sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'boxes_xyxy':boxes})

    for item in old:
        add(OLD / item['split'] / 'images' / item['file'], item['file'], item['split'], item['boxes_xyxy'], 'previous')
    for name,(lesion,enoki) in BOXES.items():
        split = 'val' if name in VAL else 'test' if name in TEST else 'train'
        add(BATCH / name, 'batch30-'+name, split, [[0 if name.startswith('mold-') else 1,*lesion],[2,*enoki]], 'batch30-synthetic')
    (DEST / 'data.yaml').write_text(f"path: '{DEST.as_posix()}'\ntrain: train/images\nval: val/images\ntest: test/images\nnames:\n  0: green_mold\n  1: cap_rot\n  2: enoki\n",encoding='utf-8')
    (DEST / 'manifest.json').write_text(json.dumps({'source':str(BATCH),'note':'Batch 30 is synthetic per prompts.jsonl; all boxes provisional; splits may contain correlated images.', 'items':manifest},ensure_ascii=False,indent=2),encoding='utf-8')
    for split in ('train','val','test'):
        print(split,sum(x['split']==split for x in manifest))


if __name__ == '__main__':
    main()
