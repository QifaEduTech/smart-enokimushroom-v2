"""Evaluate the pilot on its reserved test split and export an ONNX candidate."""
import argparse
from pathlib import Path
import hashlib
import json
import os

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('YOLO_CONFIG_DIR', str(ROOT / 'runtime' / 'cache' / 'ultralytics'))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', required=True, help='Dataset directory containing data.yaml and test/images')
    parser.add_argument('--run', required=True, help='Training run directory containing weights/best.pt')
    args = parser.parse_args()
    data = (ROOT / args.data).resolve()
    run = (ROOT / args.run).resolve()
    from ultralytics import YOLO
    model = YOLO(str(run / 'weights' / 'best.pt'))
    metrics = model.val(data=str(data / 'data.yaml'), split='test', imgsz=640, batch=4,
                        device=0, workers=0, project=str(run), name='test-evaluation', exist_ok=False)
    predictions = model.predict(source=str(data / 'test' / 'images'), imgsz=640, conf=.25,
                                iou=.45, device=0, save=True, project=str(run), name='test-predictions', exist_ok=False)
    report = {
        'data': str(data), 'split': 'test', 'confidence_threshold': .25,
        'metrics': {str(k): float(v) for k, v in metrics.results_dict.items()},
        'predictions': [
            {'image': Path(result.path).name, 'detections': [
                {'class_id': int(box.cls[0]), 'class_name': result.names[int(box.cls[0])],
                 'confidence': round(float(box.conf[0]), 6),
                 'xyxyn': [round(float(x), 6) for x in box.xyxyn[0].tolist()]}
                for box in result.boxes]}
            for result in predictions],
        'limitations': 'Evaluate only on an independent, reviewed test set; small or related images do not establish real-world performance.',
    }
    report['weights_sha256'] = hashlib.sha256((run / 'weights' / 'best.pt').read_bytes()).hexdigest()
    (run / 'test-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print('ONNX:', model.export(format='onnx', imgsz=640, simplify=False, dynamic=False, device='cpu'))


if __name__ == '__main__':
    main()
