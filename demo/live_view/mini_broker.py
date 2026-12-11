#!/usr/bin/env python3
"""테스트용 최소 MQTT 3.1.1 브로커 (mosquitto를 설치할 수 없을 때의 임시 대체).

127.0.0.1 전용, 인증 없음. QoS 0/1/2 수신, 구독자에게는 QoS 0으로 전달, 와일드카드 + / # 지원.
retain, will, 세션 유지는 지원하지 않는다. 시연·테스트 외 용도로 쓰지 말 것.

사용: python3 demo/live_view/mini_broker.py [포트=1883]
"""
import asyncio, sys, time

def enc_len(n):
    out = bytearray()
    while True:
        b = n % 128; n //= 128
        if n: b |= 0x80
        out.append(b)
        if not n: return bytes(out)

async def read_packet(r):
    h = (await r.readexactly(1))[0]
    mult, n = 1, 0
    while True:
        b = (await r.readexactly(1))[0]
        n += (b & 0x7F) * mult
        if not b & 0x80: break
        mult *= 128
    body = await r.readexactly(n) if n else b""
    return h >> 4, h & 0x0F, body

def match(filt, topic):
    f, t = filt.split("/"), topic.split("/")
    for i, p in enumerate(f):
        if p == "#": return True
        if i >= len(t): return False
        if p != "+" and p != t[i]: return False
    return len(f) == len(t)

clients = {}

def log(*a): print(time.strftime("[%H:%M:%S]"), *a, flush=True)

async def handle(r, w):
    info = {"id": "?", "subs": set()}
    try:
        t, fl, body = await read_packet(r)
        if t != 1: return
        plen = int.from_bytes(body[0:2], "big"); level = body[2 + plen]
        if level not in (3, 4):
            w.write(b"\x20\x02\x00\x01"); await w.drain(); return
        pos = 2 + plen + 1 + 1 + 2
        cl = int.from_bytes(body[pos:pos + 2], "big")
        info["id"] = body[pos + 2:pos + 2 + cl].decode("utf-8", "replace") or "(anon)"
        w.write(b"\x20\x02\x00\x00"); await w.drain()
        clients[w] = info; log("CONNECT", info["id"])
        while True:
            t, fl, body = await read_packet(r)
            if t == 3:
                qos = (fl >> 1) & 3
                tl = int.from_bytes(body[0:2], "big"); topic = body[2:2 + tl].decode(); pos = 2 + tl
                pid = b""
                if qos: pid = body[pos:pos + 2]; pos += 2
                payload = body[pos:]
                log("PUBLISH", info["id"], topic, payload.decode("utf-8", "replace")[:600])
                if qos == 1: w.write(b"\x40\x02" + pid)
                elif qos == 2: w.write(b"\x50\x02" + pid)
                out = body[0:2 + tl] + payload
                pkt = b"\x30" + enc_len(len(out)) + out
                for cw, ci in list(clients.items()):
                    if any(match(f, topic) for f in ci["subs"]):
                        try: cw.write(pkt)
                        except Exception: pass
                await w.drain()
            elif t == 6:
                w.write(b"\x70\x02" + body[0:2]); await w.drain()
            elif t == 8:
                pid = body[0:2]; pos = 2; codes = bytearray()
                while pos < len(body):
                    n = int.from_bytes(body[pos:pos + 2], "big"); f = body[pos + 2:pos + 2 + n].decode(); pos += 2 + n + 1
                    info["subs"].add(f); codes.append(0); log("SUBSCRIBE", info["id"], f)
                w.write(b"\x90" + enc_len(2 + len(codes)) + pid + bytes(codes)); await w.drain()
            elif t == 10:
                pid = body[0:2]; pos = 2
                while pos < len(body):
                    n = int.from_bytes(body[pos:pos + 2], "big"); info["subs"].discard(body[pos + 2:pos + 2 + n].decode()); pos += 2 + n
                w.write(b"\xb0\x02" + pid); await w.drain()
            elif t == 12:
                w.write(b"\xd0\x00"); await w.drain()
            elif t == 14:
                break
    except (asyncio.IncompleteReadError, ConnectionError):
        pass
    finally:
        if w in clients:
            log("DISCONNECT", info["id"]); del clients[w]
        w.close()

async def main(port=1883):
    srv = await asyncio.start_server(handle, "127.0.0.1", port)
    log(f"mini MQTT broker listening on 127.0.0.1:{port}")
    async with srv: await srv.serve_forever()

if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 1883))
