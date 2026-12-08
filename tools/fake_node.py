#!/usr/bin/env python3
"""Simulated ESP32 relay node: test the whole hub without hardware.

  python tools/fake_node.py esp32-01 --user esp32 --password change-me

Behaves like the firmware: listens on home/<node>/relay/N/set, publishes
retained state, LWT 'offline'. Type a channel number + Enter to simulate a
wall switch flip.
"""
import argparse
import asyncio
import json
import sys

import aiomqtt


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("node", nargs="?", default="esp32-01")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--user", default="esp32")
    p.add_argument("--password", default="change-me")
    p.add_argument("--channels", type=int, default=8)
    p.add_argument("--base", default="home")
    a = p.parse_args()

    base = f"{a.base}/{a.node}"
    state = {ch: False for ch in range(1, a.channels + 1)}

    async with aiomqtt.Client(a.host, a.port, username=a.user, password=a.password,
                              identifier=f"fake-{a.node}",
                              will=aiomqtt.Will(f"{base}/status", "offline", qos=1, retain=True)) as c:

        async def publish(ch: int) -> None:
            await c.publish(f"{base}/relay/{ch}/state", "ON" if state[ch] else "OFF", qos=1, retain=True)

        def show() -> None:
            print("  " + "  ".join(f"{ch}:{'■' if on else '□'}" for ch, on in state.items()), flush=True)

        await c.publish(f"{base}/status", "online", qos=1, retain=True)
        await c.publish(f"{base}/info", json.dumps({"node": a.node, "fw": "sim", "ip": "127.0.0.1",
                                                    "rssi": -50, "uptime_s": 0, "channels": a.channels}))
        await c.subscribe(f"{base}/relay/+/set", qos=1)
        await c.subscribe(f"{base}/cmd")
        for ch in state:
            await publish(ch)
        print(f"fake node '{a.node}' online. Type a channel number + Enter to flip a wall switch.")
        show()

        async def keyboard() -> None:
            loop = asyncio.get_running_loop()
            while True:
                line = await loop.run_in_executor(None, sys.stdin.readline)
                if not line:
                    return
                if line.strip().isdigit() and int(line) in state:
                    ch = int(line)
                    state[ch] = not state[ch]
                    await publish(ch)
                    print(f"wall switch {ch} flipped")
                    show()

        if sys.stdin.isatty():
            asyncio.create_task(keyboard())

        async for msg in c.messages:
            topic = str(msg.topic)
            payload = bytes(msg.payload or b"").decode().strip().upper()
            if topic == f"{base}/cmd":
                for ch in state:
                    await publish(ch)
                continue
            ch = int(topic.split("/")[-2])
            if ch not in state:
                continue
            if payload == "ON":
                state[ch] = True
            elif payload == "OFF":
                state[ch] = False
            elif payload == "TOGGLE":
                state[ch] = not state[ch]
            await publish(ch)
            print(f"relay {ch} -> {payload}")
            show()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
