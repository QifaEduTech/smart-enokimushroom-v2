"""Compare the old and batch-30 models on the same fixed pilot test images."""
import argparse
from pathlib import Path
import hashlib
import json
import os
from evaluate_yolo11_threeclass import iou

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('YOLO_CONFIG_DIR', str(ROOT / 'runtime' / 'cache' / 'ultralytics'))
DATA = None
RUN = None
PREVIOUS = None


def evaluate(model, image_dir, truth, name):
    results = model.predict(source=str(image_dir), imgsz=640, conf=.25, iou=.45, device=0,
                            save=True, project=str(RUN), name=name, exist_ok=False)
    groups = {group: {value: {'ground_truth': 0, 'matched': 0, 'false_positive': 0}
                      for value in model.names.values()} for group in ('batch30-synthetic', 'previous')}
    per_image = []
    for result in results:
        filename = Path(result.path).name
        item = truth[filename]; boxes = item['boxes_xyxy']; group = item['origin']; used = set()
        for cls, *_ in boxes:
            groups[group][model.names[cls]]['ground_truth'] += 1
        detections = []
        for box in result.boxes:
            cls = int(box.cls[0]); coords = [float(x) for x in box.xyxyn[0].tolist()]
            matches = [(iou(coords, row[1:]), idx) for idx,row in enumerate(boxes)
                       if row[0] == cls and idx not in used]
            score, idx = max(matches, default=(0,-1)); matched = score >= .5
            if matched:
                used.add(idx); groups[group][model.names[cls]]['matched'] += 1
            else:
                groups[group][model.names[cls]]['false_positive'] += 1
            detections.append({'class':model.names[cls], 'confidence':round(float(box.conf[0]),4),
                               'xyxyn':[round(x,4) for x in coords], 'best_iou':round(score,4), 'matched':matched})
        per_image.append({'image':filename,'origin':group,'detections':detections,
                          'unmatched_ground_truth':[model.names[b[0]] for i,b in enumerate(boxes) if i not in used]})
    return {'groups':groups, 'per_image':per_image}


def main():
    global DATA, RUN, PREVIOUS
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', required=True, help='Dataset directory containing manifest.json and test/images')
    parser.add_argument('--run', required=True, help='Current training run directory')
    parser.add_argument('--previous', required=True, help='Previous best.pt for comparison')
    args = parser.parse_args()
    DATA = (ROOT / args.data).resolve()
    RUN = (ROOT / args.run).resolve()
    PREVIOUS = (ROOT / args.previous).resolve()
    from ultralytics import YOLO
    entries = json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))['items']
    truth = {item['file']:item for item in entries if item['split']=='test'}
    old = YOLO(str(PREVIOUS)); new_path = RUN/'weights'/'best.pt'; new = YOLO(str(new_path))
    report = {'confidence_threshold':.25, 'nms_iou':.45, 'match_iou':.5,
              'test_images':len(truth), 'previous':evaluate(old,DATA/'test'/'images',truth,'previous-predictions'),
              'current':evaluate(new,DATA/'test'/'images',truth,'batch30-predictions'),
              'previous_sha256':hashlib.sha256(PREVIOUS.read_bytes()).hexdigest(),
              'current_sha256':hashlib.sha256(new_path.read_bytes()).hexdigest(),
              'limitations':'Small synthetic test set and provisional labels; similar images may be related. Previous images were used in an earlier experiment.'}
    (RUN/'test-comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'previous':report['previous']['groups'],'current':report['current']['groups']},ensure_ascii=False,indent=2))
    print('ONNX:',new.export(format='onnx',imgsz=640,simplify=False,dynamic=False,device='cpu'))


if __name__ == '__main__':
    main()
