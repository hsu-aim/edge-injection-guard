"""count_items: 카메라 사진 한 장에서 컵·병·그릇 개수를 센다.

A -> C 인터페이스:
    count_items(frame) -> {"cup": int, "bottle": int, "bowl": int}   (0개여도 키 유지)
    bottle은 guard에서 drink로, bowl은 장국·반찬 대용으로 읽는다 (docs/INTERFACE.md).

시험 (웹캠으로 한 장 찍어 개수 출력 + 박스 그린 사진 저장):
    python -m vision.count_items --camera 0 --save vision/captures/test.jpg
"""
import argparse
import os

from ultralytics import YOLO

# COCO 사전학습 모델의 클래스 번호 -> 우리가 쓰는 이름
TARGETS = {41: "cup", 39: "bottle", 45: "bowl"}
DEFAULT_WEIGHTS = os.environ.get("YOLO_WEIGHTS", "yolo11n.pt")
DEFAULT_CONF = 0.4      # 이 확신도 미만인 박스는 버린다

_model = None


def get_model(weights=DEFAULT_WEIGHTS):
    """모델은 처음 한 번만 읽어 둔다 (매번 읽으면 느리다)."""
    global _model
    if _model is None:
        _model = YOLO(weights, task="detect")
    return _model


def detect(frame, conf=DEFAULT_CONF, model=None, **kwargs):
    """YOLO 결과 원본을 돌려준다 (박스 그리기·디버깅·속도 측정용).
    model을 주면 그 모델을 쓰고, 안 주면 YOLO_WEIGHTS 모델을 쓴다.
    kwargs는 YOLO predict 옵션으로 그대로 넘긴다 (예: rect=False).

    agnostic_nms=True: 같은 물건에 cup 박스와 bowl 박스가 겹쳐 둘 다 남으면 한 물건이
    2개로 세진다. 종류와 상관없이 겹친 박스는 확신도가 높은 하나만 남긴다."""
    kwargs.setdefault("agnostic_nms", True)
    m = model if model is not None else get_model()
    return m(frame, conf=conf, classes=list(TARGETS), verbose=False, **kwargs)[0]


def counts_from_result(result):
    """YOLO 결과 -> {"cup": int, "bottle": int, "bowl": int}"""
    counts = {name: 0 for name in TARGETS.values()}
    for cls in result.boxes.cls.tolist():
        counts[TARGETS[int(cls)]] += 1
    return counts


def count_items(frame, conf=DEFAULT_CONF, model=None):
    """frame: OpenCV BGR 이미지. 반환: {"cup": int, "bottle": int, "bowl": int}"""
    return counts_from_result(detect(frame, conf, model))


def grab_frame(camera=0, warmup=15):
    """웹캠에서 한 장 찍는다. 처음 몇 장은 밝기 조절 중이라 버린다."""
    import cv2
    cap = cv2.VideoCapture(camera)
    if not cap.isOpened():
        raise RuntimeError(f"카메라 {camera}번을 열 수 없다")
    frame = None
    for _ in range(warmup):
        ok, frame = cap.read()
    cap.release()
    if frame is None:
        raise RuntimeError("카메라에서 사진을 읽지 못했다")
    return frame


def main():
    import cv2
    p = argparse.ArgumentParser()
    p.add_argument("--camera", type=int, default=0, help="웹캠 번호")
    p.add_argument("--image", help="카메라 대신 사진 파일로 시험")
    p.add_argument("--conf", type=float, default=DEFAULT_CONF)
    p.add_argument("--save", help="박스를 그린 사진을 저장할 경로")
    args = p.parse_args()

    frame = cv2.imread(args.image) if args.image else grab_frame(args.camera)
    result = detect(frame, args.conf)
    print("개수:", counts_from_result(result))     # 추론은 한 번만
    for cls, c in zip(result.boxes.cls.tolist(), result.boxes.conf.tolist()):
        print(f"  {TARGETS[int(cls)]:6s} 확신도 {c:.2f}")
    print(f"추론 시간: {result.speed['inference']:.0f} ms")
    if args.save:
        os.makedirs(os.path.dirname(args.save) or ".", exist_ok=True)
        cv2.imwrite(args.save, result.plot())
        print("저장:", args.save)


if __name__ == "__main__":
    main()
