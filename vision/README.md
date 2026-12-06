# vision/

담당: 김민우 (A. 비전·엣지 성능)

카메라 사진에서 컵·병 개수를 세는 코드가 들어갈 폴더입니다.

## 인터페이스 (A → C, 확정 전)

```python
count_items(frame) -> {"cup": int, "bottle": int}
```

- `frame`: 카메라 한 장 (OpenCV BGR 이미지)
- 반환값은 `inspect_tray`(정한솔)가 무게 값과 함께 guard에 넘깁니다.
