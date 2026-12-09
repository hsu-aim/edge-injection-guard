"""count_items: 카메라 사진 한 장에서 트레이 위 품목 개수를 센다.

A -> C 인터페이스:
    count_items(frame) -> dict[str, int]   (모든 대상 키 포함, 0개여도 키 유지)

모델에 따라 대상 품목이 정해진다 (YOLO_WEIGHTS로 가중치만 바꾸면 된다):
    1단계 COCO 사전학습 (yolo11n.pt 등, 클래스 80개 이상)
        -> {"cup", "bottle", "bowl"}. bottle은 guard에서 drink로, bowl은 장국·반찬 대용으로 읽는다
    2단계 우리 소품으로 전이학습한 모델 (클래스 80개 미만)
        -> 모델에 저장된 이름 전부. 예: {"main", "drink", "cup", "soup", "side_dish"}
    (docs/INTERFACE.md)

시험 (웹캠으로 한 장 찍어 개수 출력 + 박스 그린 사진 저장):
    python -m vision.count_items --camera 0 --save vision/captures/test.jpg
"""
import argparse
import os

from ultralytics import YOLO

# COCO 사전학습 모델의 클래스 번호 -> 우리가 쓰는 이름
COCO_TARGETS = {41: "cup", 39: "bottle", 45: "bowl"}
TARGETS = COCO_TARGETS          # 예전 이름 (호환용)
DEFAULT_WEIGHTS = os.environ.get("YOLO_WEIGHTS", "yolo11n.pt")
DEFAULT_CONF = 0.4      # 이 확신도 미만인 박스는 버린다

_model = None


def get_model(weights=DEFAULT_WEIGHTS):
    """모델은 처음 한 번만 읽어 둔다 (매번 읽으면 느리다)."""
    global _model
    if _model is None:
        _model = YOLO(weights, task="detect")
    return _model


def targets_of(names):
    """모델(또는 결과)의 클래스 이름표 -> 셀 대상 {클래스 번호: 이름}.

    클래스가 80개 이상이면 COCO 모델로 본다. trtexec로 만든 엔진은 이름표가 없어
    YOLO가 class0, class1 ...을 999개 붙이는데, 이것도 COCO 모델로 본다.
    80개 미만이면 우리가 학습한 모델이므로 저장된 이름을 전부 센다.
    (우리 모델의 엔진은 yolo export로 만들어 이름표가 함께 저장된다)
    """
    if len(names) >= 80:
        return COCO_TARGETS
    return {int(i): str(n) for i, n in names.items()}


def detect(frame, conf=DEFAULT_CONF, model=None, **kwargs):
    """YOLO 결과 원본을 돌려준다 (박스 그리기·디버깅·속도 측정용).
    model을 주면 그 모델을 쓰고, 안 주면 YOLO_WEIGHTS 모델을 쓴다.
    kwargs는 YOLO predict 옵션으로 그대로 넘긴다 (예: rect=False).

    agnostic_nms=True: 같은 물건에 cup 박스와 bowl 박스가 겹쳐 둘 다 남으면 한 물건이
    2개로 세진다. 종류와 상관없이 겹친 박스는 확신도가 높은 하나만 남긴다."""
    kwargs.setdefault("agnostic_nms", True)
    m = model if model is not None else get_model()
    targets = targets_of(m.names)
    return m(frame, conf=conf, classes=list(targets), verbose=False, **kwargs)[0]


def counts_from_result(result):
    """YOLO 결과 -> {이름: 개수} (대상 품목은 0개여도 키 유지)"""
    targets = targets_of(result.names)
    counts = {name: 0 for name in targets.values()}
    for cls in result.boxes.cls.tolist():
        name = targets.get(int(cls))
        if name is not None:
            counts[name] += 1
    return counts


def count_items(frame, conf=DEFAULT_CONF, model=None):
    """frame: OpenCV BGR 이미지. 반환: {이름: 개수}. COCO 모델이면 {"cup", "bottle", "bowl"}"""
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
    targets = targets_of(result.names)
    print("개수:", counts_from_result(result))     # 추론은 한 번만
    for cls, c in zip(result.boxes.cls.tolist(), result.boxes.conf.tolist()):
        print(f"  {targets.get(int(cls), int(cls))!s:9s} 확신도 {c:.2f}")
    print(f"추론 시간: {result.speed['inference']:.0f} ms")
    if args.save:
        os.makedirs(os.path.dirname(args.save) or ".", exist_ok=True)
        cv2.imwrite(args.save, result.plot())
        print("저장:", args.save)


if __name__ == "__main__":
    main()
