"""Fixed-threshold holdout check and ONNX export for the three-class pilot."""
import argparse
from pathlib import Path
import hashlib
import json
import os

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('YOLO_CONFIG_DIR', str(ROOT / 'runtime' / 'cache' / 'ultralytics'))
DATA = None
RUN = None


def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0, x2-x1)*max(0, y2-y1)
    area_a = (a[2]-a[0])*(a[3]-a[1])
    area_b = (b[2]-b[0])*(b[3]-b[1])
    return intersection/(area_a+area_b-intersection) if area_a+area_b > intersection else 0


def main():
    global DATA, RUN
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', required=True, help='Dataset directory containing manifest.json and test/images')
    parser.add_argument('--run', required=True, help='Training run directory containing weights/best.pt')
    args = parser.parse_args()
    DATA = (ROOT / args.data).resolve()
    RUN = (ROOT / args.run).resolve()
    from ultralytics import YOLO
    model = YOLO(str(RUN / 'weights' / 'best.pt'))
    images = DATA / 'test' / 'images'
    items = json.loads((DATA / 'manifest.json').read_text(encoding='utf-8'))['items']
    expected = {item['file']: item['boxes_xyxy'] for item in items if item['split'] == 'test'}
    results = model.predict(source=str(images), imgsz=640, conf=.25, iou=.45, device=0,
                            save=True, project=str(RUN), name='test-predictions', exist_ok=False)
    counts = {name: {'ground_truth': 0, 'matched': 0, 'false_positive': 0} for name in model.names.values()}
    per_image = []
    for result in results:
        name = Path(result.path).name
        truth = expected[name]
        matched = set()
        detections = []
        for cls, *_ in truth:
            counts[model.names[cls]]['ground_truth'] += 1
        for box in result.boxes:
            cls = int(box.cls[0]); coords = [float(x) for x in box.xyxyn[0].tolist()]
            candidates = [(iou(coords, truth_box[1:]), index) for index, truth_box in enumerate(truth)
                          if truth_box[0] == cls and index not in matched]
            best = max(candidates, default=(0, -1))
            is_match = best[0] >= .5
            if is_match:
                matched.add(best[1]); counts[model.names[cls]]['matched'] += 1
            else:
                counts[model.names[cls]]['false_positive'] += 1
            detections.append({'class': model.names[cls], 'confidence': round(float(box.conf[0]), 4),
                               'xyxyn': [round(x, 4) for x in coords], 'matches_at_iou_0_5': is_match})
        per_image.append({'image': name, 'detections': detections,
                          'unmatched_ground_truth': [model.names[box[0]] for i, box in enumerate(truth) if i not in matched]})
    path = RUN / 'weights' / 'best.pt'
    report = {'confidence_threshold': .25, 'nms_iou': .45, 'match_iou': .5,
              'images': len(results), 'classes': counts, 'per_image': per_image,
              'weights_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
              'limitations': 'Three images only. Some appeared in previous pilot training; provenance and independence unverified.'}
    (RUN / 'test-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print('ONNX:', model.export(format='onnx', imgsz=640, simplify=False, dynamic=False, device='cpu'))


if __name__ == '__main__':
    main()
