import asyncio, json, logging, queue, threading, time
from aiortc import (RTCConfiguration, RTCIceServer, RTCPeerConnection,
                    RTCSessionDescription)

try:
    from websockets.asyncio.client import connect
except ImportError:
    from websockets.client import connect

DEBUG = True
logging.basicConfig(level=logging.INFO)
if DEBUG:
    logging.getLogger("aioice").setLevel(logging.INFO)


def log(*args):
    if DEBUG:
        print("[net]", *args, flush=True)


class NetworkMixin:
    SERVER_URL = "ws://5.161.204.169:8765"
    ICE_SERVERS = [RTCIceServer(urls="stun:stun.l.google.com:19302")]
    PING_INTERVAL = 1.0

    # ---------- UI-thread API ----------
    def start_network(self):
        self.net_events = queue.Queue()
        self.net_loop = None
        self.net_out = None
        self.pc = None
        self.channel = None
        self.files_channel = None
        self.my_code = None
        self.peer_code = None
        self.rtt_ms = None
        threading.Thread(target=lambda: asyncio.run(self._net_main()),
                         daemon=True).start()
        self.after(100, self.poll_network)

    def request_connect(self, code):
        if self.net_loop and self.net_out:
            msg = {"type": "connect", "code": code.strip().upper()}
            self.net_loop.call_soon_threadsafe(self.net_out.put_nowait, msg)

    def send_control(self, msg):
        loop = self.net_loop
        if loop is not None:
            loop.call_soon_threadsafe(self._send_control_now, msg)

    def _send_control_now(self, msg):
        ch = self.channel
        if ch is not None and ch.readyState == "open":
            ch.send(json.dumps(msg))

    def set_connected(self, flag):
        self.connected = flag
        if flag:
            if self.is_recording:
                self.stop_recording()
            self.conn_var.set(f"Connected to {self.peer_code}")
        else:
            if self.is_playing or self.play_pending:
                self.stop_playback()
        self.refresh_primary()

    def poll_network(self):
        if self.closing:
            return
        while True:
            try:
                kind, value = self.net_events.get_nowait()
            except queue.Empty:
                break
            if kind == "registered":
                self.code_var.set(value)
                self.conn_var.set("Not connected")
            elif kind == "paired":
                self.peer_code = value
                self.conn_var.set(f"Connecting to {value}...")
                self.connect_button.state(["disabled"])
            elif kind == "p2p_open":
                self.set_connected(True)
            elif kind == "ping":
                self.ping_var.set(f"Ping: {value:.0f} ms")
            elif kind == "peer_left":
                self.peer_code = None
                self.conn_var.set("Not connected")
                self.ping_var.set("Ping: --")
                self.connect_button.state(["!disabled"])
                self.set_connected(False)
            elif kind == "status":
                self.status.set(value)
            elif kind == "error":
                self.status.set(value)
            elif kind == "offline":
                self.peer_code = None
                self.code_var.set("----")
                self.conn_var.set("Server offline")
                self.ping_var.set("Ping: --")
                self.connect_button.state(["!disabled"])
                self.set_connected(False)
            elif kind == "xfer":
                text, fraction = value
                self.transfer_var.set(text)
                self.transfer_bar["value"] = fraction * 100
            elif kind == "xfer_done":
                self.transfer_busy = False
                self.transfer_var.set(value)
                self.transfer_bar["value"] = 100
                self.status.set(value)
                self.refresh_primary()
            elif kind == "xfer_error":
                self.transfer_busy = False
                self.transfer_var.set(value)
                self.status.set(value)
                self.refresh_primary()
            elif kind == "rx_reset":
                self.received_audio = None
                self.received_video = None
                self.received_var.set("Receiving the other user's recording...")
            elif kind == "rx_file":
                role, path = value
                if role == "audio":
                    self.received_audio = path
                else:
                    self.received_video = path
            elif kind == "rx_done":
                self.transfer_var.set("Received.")
                self.transfer_bar["value"] = 100
                self.received_var.set("Received: other user's recording is ready")
                self.status.set("Received the other user's recording. Press Play.")
                self.refresh_primary()
            elif kind == "remote_play":
                self.on_remote_play(value)
            elif kind == "remote_stop":
                if self.is_playing or self.play_pending:
                    self.stop_playback(message="The other user stopped playback.")
                    
            elif kind == "features_ready":
                if self.is_playing:
                    self.start_follower()
            elif kind == "local_expr":
                tempo, db = value
                self.local_expr_var.set(f"You: {tempo:.3f}x  {db:+.1f} dB")
            elif kind == "remote_expr":
                tempo, db = value
                self.remote_expr_var.set(f"Partner: {tempo:.3f}x  {db:+.1f} dB")
                self.apply_remote_expression(tempo, db)
        self.after(100, self.poll_network)

    # ---------- network thread ----------
    async def _net_main(self):
        self.net_loop = asyncio.get_running_loop()
        while not self.closing:
            self.net_out = asyncio.Queue()
            try:
                log("connecting to", self.SERVER_URL)
                async with connect(self.SERVER_URL) as ws:
                    log("server connection open")
                    tasks = [asyncio.create_task(c) for c in
                             (self._reader(ws), self._writer(ws), self._pinger())]
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    for t in tasks:
                        t.cancel()
                    results = await asyncio.gather(*tasks, return_exceptions=True)
                    for r in results:
                        if isinstance(r, Exception) and not isinstance(
                                r, asyncio.CancelledError):
                            log("task error:", repr(r))
            except Exception as exc:
                log("connection error:", repr(exc))
            await self._close_peer()
            self.net_events.put(("offline", None))
            await asyncio.sleep(2)

    async def _writer(self, ws):
        while True:
            await ws.send(json.dumps(await self.net_out.get()))

    async def _pinger(self):
        while True:
            await asyncio.sleep(self.PING_INTERVAL)
            ch = self.channel
            if ch is not None and ch.readyState == "open":
                ch.send(json.dumps({"type": "ping", "t": time.perf_counter()}))

    async def _reader(self, ws):
        async for raw in ws:
            msg = json.loads(raw)
            kind = msg.get("type")
            log("server message:", kind)
            if kind == "registered":
                self.net_events.put(("registered", msg["code"]))
            elif kind == "connected":
                await self._close_peer()
                pc = self._new_peer()
                self.net_events.put(("paired", msg["peer"]))
                if msg.get("initiator"):
                    log("creating offer")
                    self._attach(pc.createDataChannel("ping"))
                    self._attach(pc.createDataChannel("files"))
                    await pc.setLocalDescription(await pc.createOffer())
                    await self._send_description(pc)
            elif kind == "signal":
                pc, data = self.pc, msg.get("data") or {}
                if pc is None or "sdp" not in data:
                    continue
                log("received", data["type"])
                await pc.setRemoteDescription(
                    RTCSessionDescription(sdp=data["sdp"], type=data["type"]))
                if data["type"] == "offer":
                    await pc.setLocalDescription(await pc.createAnswer())
                    await self._send_description(pc)
            elif kind == "peer_left":
                await self._close_peer()
                self.net_events.put(("peer_left", None))
            elif kind == "error":
                self.net_events.put(("error", msg["message"]))

    async def _send_description(self, pc):
        d = pc.localDescription
        log("sending", d.type)
        await self.net_out.put({"type": "signal",
                                "data": {"sdp": d.sdp, "type": d.type}})

    def _new_peer(self):
        pc = RTCPeerConnection(RTCConfiguration(iceServers=self.ICE_SERVERS))
        self.pc = pc

        @pc.on("iceconnectionstatechange")
        def on_ice():
            log("ICE connection:", pc.iceConnectionState)
            if pc is self.pc:
                self.net_events.put(("status", f"ICE: {pc.iceConnectionState}"))

        @pc.on("connectionstatechange")
        def on_state():
            log("connection state:", pc.connectionState)
            if pc is self.pc and pc.connectionState == "failed":
                self.net_events.put(("error", "Direct connection failed (NAT)."))
                self.net_events.put(("peer_left", None))

        @pc.on("datachannel")
        def on_datachannel(ch):
            log("data channel received:", ch.label)
            self._attach(ch)

        return pc

    def _attach(self, ch):
        if ch.label == "files":
            self.files_channel = ch
            self._attach_files(ch)
        else:
            self.channel = ch
            self._attach_control(ch)

    def _attach_files(self, ch):
        @ch.on("message")
        def on_message(raw):
            try:
                self.handle_file_message(raw)
            except Exception as exc:
                log("file receive error:", repr(exc))
                self.net_events.put(("xfer_error", f"Receive failed: {exc}"))

        @ch.on("close")
        def on_close():
            self.rx_close()

    def _attach_control(self, ch):
        @ch.on("open")
        def on_open():
            log("control channel open")
            self.net_events.put(("p2p_open", None))

        @ch.on("close")
        def on_close():
            log("control channel closed")
            if ch is self.channel:
                self.net_events.put(("peer_left", None))

        @ch.on("message")
        def on_message(raw):
            if isinstance(raw, bytes):
                return
            msg = json.loads(raw)
            kind = msg.get("type")
            if kind == "ping":
                ch.send(json.dumps({"type": "pong", "t": msg["t"]}))
            elif kind == "pong":
                rtt = (time.perf_counter() - msg["t"]) * 1000
                self.rtt_ms = rtt if self.rtt_ms is None else 0.8 * self.rtt_ms + 0.2 * rtt
                self.net_events.put(("ping", rtt))
            elif kind == "play":
                self.net_events.put(("remote_play", msg.get("lead", 0.6)))
            elif kind == "stop":
                self.net_events.put(("remote_stop", None))
            elif kind == 'expr':
                self.net_events.put(("remote_expr", (float(msg.get("tempo", 1.0)), float(msg.get("gain_db", 0.0)))))

        if ch.readyState == "open":
            self.net_events.put(("p2p_open", None))

    async def _close_peer(self):
        pc = self.pc
        self.pc = self.channel = self.files_channel = None
        self.rx_close()
        if pc is not None:
            try:
                await pc.close()
            except Exception:
                pass