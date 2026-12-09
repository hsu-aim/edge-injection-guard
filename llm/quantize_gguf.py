"""llama.dll 의 llama_model_quantize() 를 직접 불러 GGUF 를 양자화한다.

llama-quantize 실행 파일이 있으면 그걸 쓰면 된다 (`llama-quantize 입력.gguf 출력.gguf Q4_K_M`).
이 스크립트는 LM Studio 처럼 llama.dll 과 llama-server 만 들어 있는 설치본에서 쓰려고 만들었다.
구조체의 앞 두 필드(nthread, ftype)만 바꾸고 나머지는 llama.cpp 기본값을 그대로 쓴다.

    python llm/quantize_gguf.py <llama.dll 이 있는 폴더> <입력 f32.gguf> <출력.gguf> [ftype 번호]

ftype 번호는 llama.h 의 enum llama_ftype: 15 = Q4_K_M(기본), 17 = Q5_K_M, 7 = Q8_0.
"""

from __future__ import annotations

import ctypes
import os
import sys


class Params(ctypes.Structure):
    # llama_model_quantize_params 의 앞 두 필드만 이름 붙이고, 나머지는 넉넉한 바이트 배열로 둔다
    _fields_ = [("nthread", ctypes.c_int32), ("ftype", ctypes.c_int32), ("rest", ctypes.c_ubyte * 1016)]


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    backend, src, dst = sys.argv[1], sys.argv[2], sys.argv[3]
    ftype = int(sys.argv[4]) if len(sys.argv) > 4 else 15
    os.add_dll_directory(os.path.abspath(backend))
    vendor = os.path.join(os.path.dirname(os.path.abspath(backend)), "vendor")  # LM Studio: CUDA DLL 위치
    if os.path.isdir(vendor):
        for d in os.listdir(vendor):
            if os.path.isdir(os.path.join(vendor, d)):
                os.add_dll_directory(os.path.join(vendor, d))
    lib = ctypes.CDLL(os.path.join(backend, "llama.dll"))
    lib.llama_model_quantize_default_params.restype = Params
    lib.llama_model_quantize.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(Params)]
    lib.llama_model_quantize.restype = ctypes.c_uint32
    lib.llama_backend_init.restype = None
    lib.llama_backend_init()
    params = lib.llama_model_quantize_default_params()
    params.nthread = max(1, (os.cpu_count() or 8) - 2)
    params.ftype = ftype
    rc = int(lib.llama_model_quantize(src.encode("utf-8"), dst.encode("utf-8"), ctypes.byref(params)))
    print("quantize rc", rc, flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
