import asyncio, json, secrets

try:
    from websockets.asyncio.server import serve
except ImportError:
    from websockets.server import serve

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
clients = {}   # code -> websocket
peers = {}     # code -> paired code

def new_code():
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(6))
        if code not in clients:
            return code

async def send(ws, msg):
    try:
        await ws.send(json.dumps(msg))
    except Exception:
        pass

async def handler(ws):
    code = new_code()
    clients[code] = ws
    await send(ws, {"type": "registered", "code": code})
    try:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            kind = msg.get("type")
            if kind == "connect":
                target = str(msg.get("code", "")).strip().upper()
                if target == code or target not in clients:
                    await send(ws, {"type": "error", "message": "Code not found"})
                elif code in peers or target in peers:
                    await send(ws, {"type": "error", "message": "User is busy"})
                else:
                    peers[code], peers[target] = target, code
                    await send(ws, {"type": "connected", "peer": target, "initiator": True})
                    await send(clients[target], {"type": "connected", "peer": code, "initiator": False})
            elif kind == "signal":
                peer = peers.get(code)
                if peer in clients:
                    await send(clients[peer], {"type": "signal", "data": msg.get("data")})
    finally:
        clients.pop(code, None)
        peer = peers.pop(code, None)
        if peer:
            peers.pop(peer, None)
            if peer in clients:
                await send(clients[peer], {"type": "peer_left"})

async def main():
    async with serve(handler, "domis.blue", 8765):
        print("Signaling server listening on port 8765")
        await asyncio.Future()

if __name__ == "__main__":
    asyncio.run(main())