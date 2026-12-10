import os, json, asyncio, base64, wave, array, websockets, time
K = os.environ["ATLAS_API_KEY"]
URL = "wss://atlas.oneinbox.ai/v1/realtime?intent=transcription"
HA = {"Authorization": "Bearer " + K}
R = []
w = wave.open("audio/hello.wav"); rate = w.getframerate(); pcm = w.readframes(w.getnframes()); w.close()
a = array.array("h"); a.frombytes(pcm)
pcm8 = array.array("h", a[::3]).tobytes()


def ulaw(s):
    BIAS, CLIP = 0x84, 32635
    sign = 0x80 if s < 0 else 0
    s = min(abs(s), CLIP) + BIAS
    e = 7; m = 0x4000
    while e > 0 and not (s & m): e -= 1; m >>= 1
    return ~(sign | (e << 4) | ((s >> (e + 3)) & 0x0F)) & 0xFF
ul = bytes(ulaw(s) for s in a[::3])
b64 = lambda b: base64.b64encode(b).decode()
SIL = b"\0" * (rate * 2 * 2)  # 2 s silence at 24k


def rec(name, sent, expect, got, ok, note=""):
    R.append(dict(area="WebSocket", name=name, sent=sent, expect=expect, status="", got=got[:240], ok=ok, note=note))


def ga(fmt=None, lang="ja", extra=None):
    inp = {"transcription": {"model": "atlas-listen", "language": lang}}
    if fmt: inp["format"] = fmt
    if extra: inp.update(extra)
    return {"type": "session.update", "session": {"type": "transcription", "audio": {"input": inp}}}


async def collect(ws, secs, stop=None):
    ev = []
    end = time.time() + secs
    while time.time() < end:
        try:
            m = await asyncio.wait_for(ws.recv(), timeout=max(0.05, end - time.time()))
        except asyncio.TimeoutError:
            break
        except websockets.ConnectionClosed as e:
            ev.append({"type": f"<closed {e.rcvd.code if e.rcvd else None}>"}); break
        try: e = json.loads(m)
        except Exception: e = {"type": "<non-json>", "raw": str(m)[:80]}
        ev.append(e)
        if stop and stop(e): break
    return ev


def types(ev): return [e["type"] + (":" + e["error"]["code"] if e["type"] == "error" else "") for e in ev]
async def stream_audio(ws, data, step_ms=100, r=24000, width=2):
    step = r * width * step_ms // 1000
    for i in range(0, len(data), step):
        await ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": b64(data[i:i + step])}))
        await asyncio.sleep(0.03)


async def connect(url=URL, headers=HA, **kw):
    return await websockets.connect(url, additional_headers=headers, open_timeout=20, **kw)


async def main():
    # 1 no key
    try:
        await websockets.connect(URL, open_timeout=20); rec("Handshake without key", "no Authorization", "401 missing_api_key", "connected", False)
    except websockets.InvalidStatus as e:
        body = e.response.body.decode()[:150]; rec("Handshake without key", "no Authorization", "HTTP 401 missing_api_key", f"HTTP {e.response.status_code} {body}", e.response.status_code == 401 and "missing_api_key" in body)
    try:
        await websockets.connect(URL, additional_headers={"Authorization": "Bearer atlas_test_" + "0" * 32}, open_timeout=20); rec("Handshake bad key", "invalid key", "401 invalid_api_key", "connected", False)
    except websockets.InvalidStatus as e:
        body = e.response.body.decode()[:150]; rec("Handshake bad key", "invalid key", "HTTP 401 invalid_api_key", f"HTTP {e.response.status_code} {body}", e.response.status_code == 401 and "invalid_api_key" in body)
    try:
        await websockets.connect(URL + "&api_key=" + K, open_timeout=20); rec("Key in query string", "?api_key=<key>", "401 missing_api_key", "connected", False)
    except websockets.InvalidStatus as e:
        rec("Key in query string", "?api_key=<key>", "HTTP 401 missing_api_key", f"HTTP {e.response.status_code} {e.response.body.decode()[:100]}", e.response.status_code == 401)

    # subprotocol auth
    try:
        ws = await websockets.connect(URL, subprotocols=["realtime", "openai-insecure-api-key." + K], open_timeout=20)
        ev = await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated"); await ws.close()
        rec("Subprotocol auth (browser)", "openai-insecure-api-key.<key>", "connects, session.created", ", ".join(types(ev)), "session.created" in types(ev))
    except Exception as e:
        rec("Subprotocol auth (browser)", "openai-insecure-api-key.<key>", "connects", str(e)[:150], False)

    # GA happy path with commit
    ws = await connect()
    ev = await collect(ws, 3, lambda e: e["type"] == "rate_limits.updated")
    rl = [e for e in ev if e["type"] == "rate_limits.updated"]
    rec("GA connect", "connect", "session.created then rate_limits.updated", ", ".join(types(ev)) + (" | limits " + json.dumps(rl[0]["rate_limits"]) if rl else ""), types(ev)[:2] == ["session.created", "rate_limits.updated"])
    await ws.send(json.dumps(ga({"type": "audio/pcm", "rate": rate})))
    ev = await collect(ws, 3, lambda e: e["type"] == "session.updated")
    rec("GA session.update", "pcm 24k, ja", "session.updated", ", ".join(types(ev)), "session.updated" in types(ev))
    await stream_audio(ws, pcm)
    await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
    ev = await collect(ws, 10, lambda e: e["type"].endswith("transcription.completed"))
    done = [e for e in ev if e["type"].endswith("completed")]
    rec("GA stream + commit", "100ms pcm chunks then commit", "delta*, committed, completed with transcript", ", ".join(types(ev)) + (" | " + done[0]["transcript"] if done else ""), bool(done) and "お電話" in done[0]["transcript"])
    # update after audio
    await ws.send(json.dumps(ga({"type": "audio/pcm", "rate": rate}, lang="en")))
    ev = await collect(ws, 3, lambda e: e["type"] in ("error", "session.updated"))
    rec("Update after audio", "session.update language en after audio", "error cannot_update_after_open", ", ".join(types(ev)), "error:cannot_update_after_open" in types(ev))
    # empty commit + event_id echo
    await ws.send(json.dumps({"type": "input_audio_buffer.commit", "event_id": "evt_mine_1"}))
    ev = await collect(ws, 3, lambda e: e["type"] == "error")
    er = [e for e in ev if e["type"] == "error"]
    rec("Empty commit", "commit with no audio, event_id=evt_mine_1", "error input_audio_buffer_commit_empty, error.event_id echoes", json.dumps(er[0])[:200] if er else ", ".join(types(ev)), bool(er) and er[0]["error"]["code"] == "input_audio_buffer_commit_empty" and er[0]["error"].get("event_id") == "evt_mine_1")
    # invalid json
    await ws.send("{bad")
    ev = await collect(ws, 3, lambda e: e["type"] == "error")
    rec("Invalid JSON message", "text frame '{bad'", "error invalid_json, session continues", ", ".join(types(ev)), "error:invalid_json" in types(ev))
    # binary frame
    await ws.send(b"\x00\x01\x02")
    ev = await collect(ws, 3, lambda e: e["type"] == "error")
    rec("Binary frame", "binary frame", "error binary_frame", ", ".join(types(ev)), "error:binary_frame" in types(ev))
    # unknown event
    await ws.send(json.dumps({"type": "foo.bar"}))
    ev = await collect(ws, 2, lambda e: e["type"] == "error")
    rec("Unknown event type", "{type: foo.bar}", "error (code not documented)", ", ".join(types(ev)) or "no response", True, "no documented code")
    # message too large
    try:
        await ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": "A" * 300000}))
        ev = await collect(ws, 4, lambda e: e["type"] == "error" or e["type"].startswith("<closed"))
        rec("Message > 256 KiB", "300 KB append", "error message_too_large", ", ".join(types(ev)) or "no response", any("message_too_large" in t or t.startswith("<closed") for t in types(ev)))
    except Exception as e:
        rec("Message > 256 KiB", "300 KB append", "error message_too_large", "exception " + str(e)[:100], False)
    try: await ws.close()
    except Exception: pass

    # bad field in session.update
    ws = await connect(); await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated")
    await ws.send(json.dumps(ga(lang="xx")))
    ev = await collect(ws, 3, lambda e: e["type"] == "session.updated")
    rec("Bad language in session", "language xx", "error invalid_value, rest applied, session.updated", ", ".join(types(ev)), "error:invalid_value" in types(ev))
    await ws.send(json.dumps(ga(extra={"turn_detection": {"type": "server_vad", "silence_duration_ms": 100}})))
    ev = await collect(ws, 3, lambda e: e["type"] == "session.updated")
    rec("silence_duration_ms 100", "below 500 minimum", "error invalid_value", ", ".join(types(ev)), "error:invalid_value" in types(ev))
    await ws.send(json.dumps(ga(extra={"turn_detection": {"type": "bogus"}})))
    ev = await collect(ws, 3, lambda e: e["type"] == "session.updated")
    rec("turn_detection.type bogus", "type bogus", "error invalid_value", ", ".join(types(ev)), "error:invalid_value" in types(ev))
    await ws.send(json.dumps(ga(extra={"transcription": {"model": "gpt-4"}})))
    ev = await collect(ws, 3, lambda e: e["type"] in ("session.updated",))
    rec("Bad transcription model", "model gpt-4 in session", "error invalid_value", ", ".join(types(ev)), "error:invalid_value" in types(ev))
    # too many prompt terms
    await ws.send(json.dumps({"type": "session.update", "session": {"type": "transcription", "audio": {"input": {"transcription": {"model": "atlas-listen", "prompt": ",".join(f"w{i}" for i in range(501))}}}}}))
    ev = await collect(ws, 3, lambda e: e["type"] == "session.updated")
    rec("Prompt 501 terms", "501 terms", "error too_many", ", ".join(types(ev)), "error:too_many" in types(ev))
    await ws.close()

    # server_vad
    ws = await connect(); await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated")
    await ws.send(json.dumps(ga({"type": "audio/pcm", "rate": rate}, extra={"turn_detection": {"type": "server_vad", "silence_duration_ms": 500}})))
    await collect(ws, 2, lambda e: e["type"] == "session.updated")
    await stream_audio(ws, pcm + SIL)
    ev = await collect(ws, 8, lambda e: e["type"].endswith("transcription.completed"))
    rec("server_vad turn", "audio + 2s silence, silence_duration_ms 500, no commit", "speech_started, delta, speech_stopped, committed, completed", ", ".join(types(ev)), all(t in types(ev) for t in ["input_audio_buffer.speech_started", "input_audio_buffer.speech_stopped", "input_audio_buffer.committed"]) and any(t.endswith("completed") for t in types(ev)))
    await ws.close()

    # no commit, no VAD
    ws = await connect(); await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated")
    await ws.send(json.dumps(ga({"type": "audio/pcm", "rate": rate})))
    await collect(ws, 2, lambda e: e["type"] == "session.updated")
    await stream_audio(ws, pcm + SIL)
    ev = await collect(ws, 4)
    rec("No commit, no VAD", "audio then silence, never commit", "deltas only, no completed", ", ".join(types(ev)), any("delta" in t for t in types(ev)) and not any(t.endswith("completed") for t in types(ev)))
    await ws.close()

    # interim
    ws = await connect(); await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated")
    await ws.send(json.dumps({"type": "session.update", "session": {"type": "transcription", "atlas": {"interim": True}, "audio": {"input": {"format": {"type": "audio/pcm", "rate": rate}, "transcription": {"model": "atlas-listen", "language": "ja"}}}}}))
    ev0 = await collect(ws, 3, lambda e: e["type"] in ("session.updated", "error"))
    await stream_audio(ws, pcm); await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
    ev = await collect(ws, 8, lambda e: e["type"].endswith("completed"))
    rec("atlas.interim", "session.atlas.interim true", "provisional deltas then completed", ", ".join(types(ev0) + types(ev))[:230], any(t.endswith("completed") for t in types(ev)), "placement of 'atlas' key is my reading of the docs")
    await ws.close()

    # g711 ulaw 8k
    ws = await connect(); await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated")
    await ws.send(json.dumps(ga({"type": "audio/pcmu"})))
    await collect(ws, 2, lambda e: e["type"] == "session.updated")
    await stream_audio(ws, ul, r=8000, width=1); await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
    ev = await collect(ws, 8, lambda e: e["type"].endswith("completed"))
    d = [e for e in ev if e["type"].endswith("completed")]
    rec("audio/pcmu 8 kHz", "G.711 mu-law frames", "completed transcript", (d[0]["transcript"] if d else ", ".join(types(ev))), bool(d) and "お電話" in d[0]["transcript"])
    await ws.close()
    # pcm 8k
    ws = await connect(); await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated")
    await ws.send(json.dumps(ga({"type": "audio/pcm", "rate": 8000})))
    await collect(ws, 2, lambda e: e["type"] == "session.updated")
    await stream_audio(ws, pcm8, r=8000); await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
    ev = await collect(ws, 8, lambda e: e["type"].endswith("completed"))
    d = [e for e in ev if e["type"].endswith("completed")]
    rec("pcm 8 kHz", "audio/pcm rate 8000", "completed transcript", (d[0]["transcript"] if d else ", ".join(types(ev))), bool(d))
    await ws.close()
    # bad rate
    ws = await connect(); await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated")
    await ws.send(json.dumps(ga({"type": "audio/pcm", "rate": 12345})))
    ev = await collect(ws, 3, lambda e: e["type"] in ("session.updated", "error"))
    rec("Bad pcm rate", "rate 12345", "error invalid_value", ", ".join(types(ev)), "error:invalid_value" in types(ev)); await ws.close()

    # beta via header
    ws = await connect(headers={**HA, "OpenAI-Beta": "realtime=v1"})
    ev = await collect(ws, 3, lambda e: e["type"] == "rate_limits.updated")
    rec("Beta shape via header", "OpenAI-Beta: realtime=v1", "transcription_session.created", ", ".join(types(ev)), "transcription_session.created" in types(ev))
    await ws.send(json.dumps({"type": "transcription_session.update", "session": {"input_audio_format": "pcm16", "input_audio_transcription": {"model": "atlas-listen", "language": "ja"}}}))
    ev = await collect(ws, 3, lambda e: e["type"] in ("transcription_session.updated", "error"))
    rec("Beta transcription_session.update", "pcm16, ja", "transcription_session.updated", ", ".join(types(ev)), "transcription_session.updated" in types(ev))
    await stream_audio(ws, pcm); await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
    ev = await collect(ws, 8, lambda e: e["type"].endswith("completed"))
    d = [e for e in ev if e["type"].endswith("completed")]
    rec("Beta stream + commit", "pcm16 24k", "completed transcript", (d[0]["transcript"] if d else ", ".join(types(ev))), bool(d)); await ws.close()
    # beta via first message
    ws = await connect(); await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated")
    await ws.send(json.dumps({"type": "transcription_session.update", "session": {"input_audio_format": "pcm16"}}))
    ev = await collect(ws, 3, lambda e: e["type"] in ("transcription_session.updated", "error"))
    rec("Beta via first message", "first msg transcription_session.update on a GA socket", "switches to beta shape", ", ".join(types(ev)), "transcription_session.updated" in types(ev)); await ws.close()

    # model query
    for q, exp in [("&model=atlas-listen", True), ("&model=gpt-4o-transcribe", True), ("&model=gpt-4", False)]:
        try:
            ws = await connect(URL + q)
            ev = await collect(ws, 3, lambda e: e["type"] == "rate_limits.updated" or e["type"] == "error" or e["type"].startswith("<closed"))
            t = types(ev)
            if exp: rec("Model query " + q[7:], q, "connects", ", ".join(t), "session.created" in t)
            else:
                ev += await collect(ws, 2); t = types(ev)
                rec("Model query " + q[7:], q, "error model_not_found then close 1008", ", ".join(t), "error:model_not_found" in t and any("1008" in x for x in t))
            await ws.close()
        except Exception as e:
            rec("Model query " + q[7:], q, "see expectation", "exception " + str(e)[:120], False)

    # client event rate limit
    ws = await connect(); await collect(ws, 2, lambda e: e["type"] == "rate_limits.updated")
    for i in range(700): await ws.send(json.dumps({"type": "input_audio_buffer.clear"}))
    ev = await collect(ws, 4)
    t = types(ev)
    rec("Client event rate limit", "700 events in a burst", "error rate_limited (limit 100/s, burst 500)", f"{len(ev)} events; rate_limited x{t.count('error:rate_limited')}; others {sorted(set(t))[:4]}", "error:rate_limited" in t)
    await ws.close()

    # concurrency
    socks = []; outcome = []
    for i in range(12):
        try:
            s = await websockets.connect(URL, additional_headers=HA, open_timeout=20)
            socks.append(s); outcome.append("ok")
        except websockets.InvalidStatus as e:
            try: code = json.loads(e.response.body)["error"]["code"]
            except Exception: code = "?"
            outcome.append(f"HTTP {e.response.status_code} {code}")
        except Exception as e:
            outcome.append("exc " + str(e)[:40])
    rec("Concurrent sessions", "open 12 sockets, hold all", "6th? channel_limit (workspace 6), key limit 10 session_limit", " ".join(f"#{i+1}:{o}" for i, o in enumerate(outcome) if o != "ok") + f" | {outcome.count('ok')} opened", True, "documented limits are workspace=6 channels, key=10 sessions")
    if socks:
        ev = await collect(socks[0], 2)
    for s in socks:
        try: await s.close()
        except Exception: pass

asyncio.run(main())
json.dump(R, open("ws_results.json", "w"), ensure_ascii=False, indent=1)
print(len(R), "ws tests;", sum(1 for x in R if not x["ok"]), "flagged")
