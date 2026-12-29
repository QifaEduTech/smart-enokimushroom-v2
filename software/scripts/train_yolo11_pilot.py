"""Train a YOLO11s pilot from an explicitly selected dataset."""
import argparse
from datetime import datetime
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('YOLO_CONFIG_DIR', str(ROOT / 'runtime' / 'cache' / 'ultralytics'))
os.environ.setdefault('YOLO_OFFLINE', 'true')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', required=True, help='Dataset directory containing data.yaml')
    parser.add_argument('--name', default=None, help='Run name; defaults to a timestamped name')
    parser.add_argument('--epochs', type=int, default=100)
    parser.add_argument('--device', default='0')
    args = parser.parse_args()
    from ultralytics import YOLO
    name = args.name or f'yolo11s-pilot-{datetime.now():%Y%m%d-%H%M%S}'
    model = YOLO(str(ROOT / 'models' / 'pretrained' / 'yolo11s.pt'))
    model.train(data=str((ROOT / args.data).resolve()), project=str(ROOT / 'models' / 'training-runs'),
                name=name, exist_ok=False, epochs=args.epochs, patience=30, imgsz=640, batch=4,
                device=args.device, workers=0, seed=42, deterministic=True, amp=False,
                hsv_h=0.0, hsv_s=0.0, hsv_v=0.0, plots=True)


if __name__ == '__main__':
    main()
