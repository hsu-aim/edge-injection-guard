"""GGUF 파일을 llama.cpp 표준 분할 형식(-00001-of-0000N.gguf)으로 나눈다.

GitHub Release 는 파일 하나당 2 GiB 까지만 올릴 수 있어서, Q4_K_M(약 2.8 GB) 같은 모델은
나눠서 올려야 한다. 이 스크립트가 만든 조각은 llama.cpp 의 `llama-gguf-split --split` 결과와
같은 형식(split.no / split.count / split.tensors.count 메타데이터)이라, 합치지 않고
첫 조각 경로만 넘겨도 llama-server / llama-cli 가 나머지 조각을 알아서 읽는다.

    python llm/split_gguf.py <llama.cpp 의 gguf-py 폴더> <입력.gguf> <출력 접두 경로> [조각 최대 바이트=1900000000]

예) python llm/split_gguf.py ../_tools/llama.cpp/gguf-py model-Q4_K_M.gguf release/model-Q4_K_M.gguf
    → release/model-Q4_K_M-00001-of-00002.gguf, release/model-Q4_K_M-00002-of-00002.gguf

한 파일로 되돌리려면 llama.cpp 의 `llama-gguf-split --merge <첫 조각> <출력.gguf>` 를 쓴다.
"""
import sys
from pathlib import Path


def main() -> None:
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    sys.path.insert(0, sys.argv[1])
    import gguf  # noqa: E402

    src, out = Path(sys.argv[2]), Path(sys.argv[3])
    max_bytes = int(sys.argv[4]) if len(sys.argv) > 4 else 1_900_000_000
    out.parent.mkdir(parents=True, exist_ok=True)

    reader = gguf.GGUFReader(src, "r")
    arch_field = reader.get_field(gguf.Keys.General.ARCHITECTURE)
    writer = gguf.GGUFWriter(out, arch=arch_field.contents(), endianess=reader.endianess,
                             split_max_size=max_bytes)

    alignment = reader.get_field(gguf.Keys.General.ALIGNMENT)
    if alignment is not None:
        writer.data_alignment = alignment.contents()

    for field in reader.fields.values():
        # 아키텍처는 생성자가 넣고, GGUF.* 는 파일 헤더 값, split.* 는 writer 가 새로 쓴다
        if (field.name == gguf.Keys.General.ARCHITECTURE or field.name.startswith("GGUF.")
                or field.name.startswith("split.")):
            continue
        vtype = field.types[0]
        sub_type = field.types[-1] if vtype == gguf.GGUFValueType.ARRAY else None
        writer.add_key_value(field.name, field.contents(), vtype, sub_type=sub_type)

    for t in reader.tensors:
        writer.add_tensor_info(t.name, t.data.shape, t.data.dtype, t.data.nbytes, t.tensor_type)

    shards = writer.format_shard_names(out)
    print(f"{src.name}: 텐서 {len(reader.tensors)}개 → 조각 {len(shards)}개")

    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_ti_data_to_file()
    for t in reader.tensors:
        writer.write_tensor_data(t.data, tensor_endianess=reader.endianess)
    writer.close()

    for p in shards:
        print(f"  {p}  {p.stat().st_size:,} B")


if __name__ == "__main__":
    main()
