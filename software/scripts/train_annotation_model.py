import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', required=True)
    parser.add_argument('--project', required=True)
    parser.add_argument('--name', required=True)
    parser.add_argument('--epochs', type=int, required=True)
    parser.add_argument('--batch', type=int, required=True)
    parser.add_argument('--imgsz', type=int, required=True)
    parser.add_argument('--device', required=True)
    args = parser.parse_args()

    from ultralytics import YOLO

    model = YOLO(str(ROOT / 'models' / 'pretrained' / 'yolo11s.pt'))
    model.train(data=args.data, project=args.project, name=args.name, exist_ok=False,
                epochs=args.epochs, patience=max(10, args.epochs // 3), imgsz=args.imgsz,
                batch=args.batch, device=args.device, workers=0, seed=42,
                deterministic=True, amp=False, hsv_h=0.0, hsv_s=0.0, hsv_v=0.0, plots=True)
    best = Path(args.project) / args.name / 'weights' / 'best.pt'
    if not best.is_file():
        raise RuntimeError('未生成best.pt')
    try:
        YOLO(str(best)).export(format='onnx', imgsz=args.imgsz)
    except Exception as exc:
        print(f'ONNX export failed: {exc}', flush=True)


if __name__ == '__main__':
    main()
