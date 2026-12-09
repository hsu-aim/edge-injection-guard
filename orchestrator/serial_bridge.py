"""Jetson <-> Arduino 시리얼 브리지 및 --mock-hardware 가상 브리지.

firmware/tray_controller/tray_controller.ino 프로토콜(115200 baud, 개행 구분):
  PING        -> PONG
  TARE        -> OK TARE | ERR SCALE_TIMEOUT
  READ        -> WEIGHT <grams> | ERR SCALE_TIMEOUT | ERR UNSTABLE
  IND <STATE> -> OK IND <STATE>   (PASS | MISSING | EXTRA | OFF)
  BEEP <PAT>  -> OK BEEP <PAT>    (OK | ALERT)
  STATUS      -> STATUS READY=<0|1> SCALE_FACTOR=<val>
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any

VALID_INDICATOR_STATES = ("pass", "missing", "extra", "off")
VALID_BEEP_PATTERNS = ("ok", "alert")


def parse_weight_response(line: str) -> float:
    """Arduino의 'WEIGHT 905.2' 응답을 float(g)로 파싱한다."""
    text = line.strip()
    if text.startswith("WEIGHT "):
        try:
            return round(float(text.split(maxsplit=1)[1]), 1)
        except ValueError as exc:
            raise RuntimeError(f"잘못된 무게 응답 형식: {text!r}") from exc
    if text.startswith("ERR "):
        raise RuntimeError(f"Arduino 로드셀 오류: {text}")
    raise RuntimeError(f"예상치 못한 Arduino 응답: {text!r}")


class HardwareBridge(ABC):
    """Arduino(로드셀·LED·부저) 추상 인터페이스."""

    @abstractmethod
    def ping(self) -> bool:
        """연결 상태를 확인한다."""

    @abstractmethod
    def tare(self) -> bool:
        """로드셀 영점을 맞춘다."""

    @abstractmethod
    def read_weight_g(self) -> float:
        """안정화된 로드셀 무게(g)를 읽는다."""

    @abstractmethod
    def set_indicator(self, state: str) -> None:
        """LED 표시등을 설정한다 (pass / missing / extra / off)."""

    @abstractmethod
    def beep(self, pattern: str) -> None:
        """부저를 울린다 (ok / alert)."""

    def close(self) -> None:
        """연결을 닫는다."""


class ArduinoSerialBridge(HardwareBridge):
    """실물 Arduino Uno와 pyserial로 통신하는 브리지."""

    def __init__(
        self,
        port: str,
        *,
        baudrate: int = 115200,
        timeout: float = 3.0,
        boot_wait_sec: float = 2.0,
    ) -> None:
        try:
            import serial  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "pyserial이 설치되지 않았습니다. 'pip install pyserial' 후 다시 실행하거나 --mock-hardware를 사용하세요."
            ) from exc

        self.port = port
        self.baudrate = baudrate
        self._ser = serial.Serial(port, baudrate=baudrate, timeout=timeout)
        if boot_wait_sec > 0:
            time.sleep(boot_wait_sec)
        # 부팅 직후 READY 배너 비우기
        self._ser.reset_input_buffer()

    def _send_and_readline(self, command: str) -> str:
        payload = f"{command.strip()}\n".encode("ascii")
        self._ser.write(payload)
        self._ser.flush()

        # EVENT 라인이 끼어 있으면 건너뛰고 실제 명령 응답을 읽는다.
        deadline = time.monotonic() + (self._ser.timeout or 3.0)
        while time.monotonic() < deadline:
            raw = self._ser.readline()
            if not raw:
                break
            line = raw.decode("ascii", errors="replace").strip()
            if not line or line.startswith("EVENT "):
                continue
            return line
        raise TimeoutError(f"Arduino 응답 시간 초과: command={command!r}")

    def ping(self) -> bool:
        return self._send_and_readline("PING") == "PONG"

    def tare(self) -> bool:
        return self._send_and_readline("TARE") == "OK TARE"

    def read_weight_g(self) -> float:
        return parse_weight_response(self._send_and_readline("READ"))

    def set_indicator(self, state: str) -> None:
        norm = state.strip().lower()
        if norm not in VALID_INDICATOR_STATES:
            raise ValueError(f"지원하지 않는 LED 상태: {state!r}")
        cmd = f"IND {norm.upper()}"
        resp = self._send_and_readline(cmd)
        if not resp.startswith("OK IND"):
            raise RuntimeError(f"LED 제어 실패: {resp!r}")

    def beep(self, pattern: str) -> None:
        norm = pattern.strip().lower()
        if norm not in VALID_BEEP_PATTERNS:
            raise ValueError(f"지원하지 않는 부저 패턴: {pattern!r}")
        cmd = f"BEEP {norm.upper()}"
        resp = self._send_and_readline(cmd)
        if not resp.startswith("OK BEEP"):
            raise RuntimeError(f"부저 제어 실패: {resp!r}")

    def close(self) -> None:
        if getattr(self, "_ser", None) is not None and self._ser.is_open:
            self._ser.close()


class MockHardwareBridge(HardwareBridge):
    """아두이노·로드셀 없이 전체 파이프라인을 테스트하기 위한 가상 브리지."""

    def __init__(self, weight_g: float = 900.0) -> None:
        self.weight_g = float(weight_g)
        self.indicator_state: str = "off"
        self.beep_history: list[str] = []
        self.command_log: list[dict[str, Any]] = []

    def ping(self) -> bool:
        self.command_log.append({"cmd": "PING", "resp": "PONG"})
        return True

    def tare(self) -> bool:
        self.weight_g = 0.0
        self.command_log.append({"cmd": "TARE", "resp": "OK TARE"})
        return True

    def read_weight_g(self) -> float:
        val = round(float(self.weight_g), 1)
        self.command_log.append({"cmd": "READ", "weight_g": val})
        return val

    def set_indicator(self, state: str) -> None:
        norm = state.strip().lower()
        if norm not in VALID_INDICATOR_STATES:
            raise ValueError(f"지원하지 않는 LED 상태: {state!r}")
        self.indicator_state = norm
        self.command_log.append({"cmd": f"IND {norm.upper()}", "state": norm})

    def beep(self, pattern: str) -> None:
        norm = pattern.strip().lower()
        if norm not in VALID_BEEP_PATTERNS:
            raise ValueError(f"지원하지 않는 부저 패턴: {pattern!r}")
        self.beep_history.append(norm)
        self.command_log.append({"cmd": f"BEEP {norm.upper()}", "pattern": norm})
