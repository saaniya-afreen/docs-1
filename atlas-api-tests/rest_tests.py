import os, json, io, struct, wave, subprocess, requests, sys
K = os.environ["ATLAS_API_KEY"]
B = "https://atlas.oneinbox.ai"
H = {"Authorization": "Bearer " + K}
R = []  # results


def snip(r):
    ct = r.headers.get("content-type", "")
    if ct.startswith(("audio/", "application/octet")):
        return f"[{ct}, {len(r.content)} bytes]"
    t = r.text.replace("\n", "\\n")
    return t[:150]


def run(area, name, sent, fn, expect, check):
    try:
        r = fn()
        ok, note = check(r)
        R.append(dict(area=area, name=name, sent=sent, expect=expect, status=r.status_code,
                      got=snip(r), ok=ok, note=note))
    except Exception as e:
        R.append(dict(area=area, name=name, sent=sent, expect=expect, status="ERR", got=str(e)[:150], ok=False, note="exception"))


def errc(code, status=None):
    def c(r):
        try:
            j = r.json()
        except Exception:
            return False, "body is not JSON"
        got = j.get("error", {}).get("code")
        if got != code:
            return False, f"code {got} != {code}"
        if status and r.status_code != status:
            return False, f"status {r.status_code} != {status}"
        return True, ""
    return c


def st(n):
    return lambda r: (r.status_code == n, "" if r.status_code == n else f"status {r.status_code} != {n}")


def get(p, h=H, **kw): return lambda: requests.get(B + p, headers=h, timeout=60, **kw)
def post_json(p, body, h=H, **kw): return lambda: requests.post(B + p, headers={**h, "Content-Type": "application/json"}, data=body if isinstance(body, (str, bytes)) else json.dumps(body), timeout=90, **kw)
def post_form(p, data, files, h=H): return lambda: requests.post(B + p, headers=h, data=data, files=files, timeout=120)


# ---------- audio assets ----------
wav24 = open("audio/hello.wav", "rb").read()
w = wave.open("audio/hello.wav"); pcm24 = w.readframes(w.getnframes()); w.close()


def mkwav(frames, rate, ch=1):
    b = io.BytesIO(); x = wave.open(b, "wb"); x.setnchannels(ch); x.setsampwidth(2); x.setframerate(rate); x.writeframes(frames); x.close(); return b.getvalue()


import array
a = array.array("h"); a.frombytes(pcm24)
wav8 = mkwav(array.array("h", a[::3]).tobytes(), 8000)
a48 = array.array("h")
for s in a: a48.extend([s, s])
wav48 = mkwav(a48.tobytes(), 48000)
stereo = mkwav(array.array("h", [v for s in a for v in (s, s)]).tobytes(), 24000, 2)


def ulaw(s):
    BIAS, CLIP = 0x84, 32635
    sign = 0x80 if s < 0 else 0
    s = min(abs(s), CLIP) + BIAS
    e = 7
    m = 0x4000
    while e > 0 and not (s & m):
        e -= 1; m >>= 1
    return ~(sign | (e << 4) | ((s >> (e + 3)) & 0x0F)) & 0xFF


ul = bytes(ulaw(s) for s in a[::3])
hdr = b"RIFF" + struct.pack("<I", 4 + 26 + 8 + len(ul)) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHHH", 18, 7, 1, 8000, 8000, 1, 8, 0) + b"data" + struct.pack("<I", len(ul))
wav_ulaw = hdr + ul
mp3 = subprocess.run(["ffmpeg", "-loglevel", "quiet", "-i", "audio/hello.wav", "-f", "mp3", "-"], capture_output=True).stdout
ogg = subprocess.run(["ffmpeg", "-loglevel", "quiet", "-i", "audio/hello.wav", "-c:a", "libopus", "-f", "ogg", "-"], capture_output=True).stdout
flac = subprocess.run(["ffmpeg", "-loglevel", "quiet", "-i", "audio/hello.wav", "-f", "flac", "-"], capture_output=True).stdout
big = mkwav(b"\0" * (25 * 1024 * 1024 + 1000), 24000)

SP = {"model": "atlas-speak", "voice": "souta", "input": "テストです。"}
def sp(**kw):
    d = dict(SP); d.update(kw)
    for k in [k for k, v in d.items() if v is None]: del d[k]
    return d

# ======================= GENERAL / AUTH / MODELS =======================
A = "General"
run(A, "Health", "GET /healthz (no key)", get("/healthz", h={}), "200 {ok:true}", lambda r: (r.status_code == 200 and r.json() == {"ok": True}, ""))
run(A, "Health POST", "POST /healthz", lambda: requests.post(B + "/healthz", timeout=30), "not 200 (no doc)", lambda r: (True, f"status {r.status_code}"))
run(A, "List models", "GET /v1/models", get("/v1/models"), "200 list of 4 documented models", lambda r: (r.status_code == 200 and len(r.json()["data"]) == 4, f"returns {[m['id'] for m in r.json().get('data', [])]}" if r.status_code == 200 else ""))
for m in ["atlas-listen", "atlas-speak", "atlas-llm-junior", "atlas-llm-senior"]:
    run(A, f"Get model {m}", f"GET /v1/models/{m}", get(f"/v1/models/{m}"), "200 model object", lambda r, m=m: (r.status_code == 200 and r.json().get("id") == m, ""))
run(A, "Get undocumented model", "GET /v1/models/atlas-realtime", get("/v1/models/atlas-realtime"), "404 model_not_found (not documented)", lambda r: (r.status_code == 404, "model exists but is not in docs" if r.status_code == 200 else ""))
run(A, "Get unknown model", "GET /v1/models/gpt-4", get("/v1/models/gpt-4"), "404 model_not_found", errc("model_not_found", 404))
run(A, "Unknown path", "GET /v1/nope", get("/v1/nope"), "404 JSON error code not_found", errc("not_found", 404))
run(A, "Unknown path, no key", "GET /v1/nope (no key)", get("/v1/nope", h={}), "404 not_found", errc("not_found", 404))
run(A, "No key", "GET /v1/models, no header", get("/v1/models", h={}), "401 missing_api_key", errc("missing_api_key", 401))
run(A, "Bad key", "Bearer atlas_test_000...", get("/v1/models", h={"Authorization": "Bearer atlas_test_" + "0" * 32}), "401 invalid_api_key", errc("invalid_api_key", 401))
run(A, "Key in query string", "GET /v1/models?api_key=<key>", get("/v1/models?api_key=" + K, h={}), "401 missing_api_key", errc("missing_api_key", 401))
run(A, "Wrong prefix", "Bearer atlas_live_<same 32 chars>", get("/v1/models", h={"Authorization": "Bearer " + K.replace("atlas_test_", "atlas_live_")}), "401 invalid_api_key", errc("invalid_api_key", 401))
run(A, "Basic auth", "Authorization: Basic ...", get("/v1/models", h={"Authorization": "Basic YTpi"}), "401 (not documented)", lambda r: (r.status_code == 401, ""))
run(A, "Lowercase scheme", "Authorization: bearer <key>", get("/v1/models", h={"Authorization": "bearer " + K}), "200 (not documented)", lambda r: (True, f"status {r.status_code}"))
run(A, "x-api-key header", "x-api-key: <key>", get("/v1/models", h={"x-api-key": K}), "401 missing_api_key ('only way is Bearer')", errc("missing_api_key", 401))
run(A, "CORS preflight", "OPTIONS /v1/audio/speech Origin:example.com", lambda: requests.options(B + "/v1/audio/speech", headers={"Origin": "https://example.com", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"}, timeout=30), "2xx, allow-origin *", lambda r: (r.status_code in (200, 204) and r.headers.get("access-control-allow-origin") == "*", ""))
run(A, "Method not allowed", "GET /v1/audio/speech", get("/v1/audio/speech"), "405/404 (not documented)", lambda r: (True, f"status {r.status_code}"))

# ======================= SPEAK =======================
A = "Speak"
def aud(ct, minb=1000, hdrs=True):
    def c(r):
        if r.status_code != 200: return False, f"status {r.status_code}"
        if not r.headers.get("content-type", "").startswith(ct): return False, "content-type " + r.headers.get("content-type", "")
        if len(r.content) < minb: return False, "audio too small"
        if hdrs and not all(r.headers.get(h) for h in ["x-atlas-model", "x-atlas-voice", "x-atlas-speed", "x-atlas-first-audio-ms"]): return False, "missing X-Atlas-* header"
        return True, f"first-audio {r.headers.get('x-atlas-first-audio-ms')} ms, voice {r.headers.get('x-atlas-voice')}"
    return c
run(A, "Default format", "voice souta, no response_format", post_json("/v1/audio/speech", sp()), "200 audio/mpeg", aud("audio/mpeg"))
run(A, "wav", "response_format wav", post_json("/v1/audio/speech", sp(response_format="wav")), "200 audio/wav", aud("audio/wav"))
run(A, "pcm", "response_format pcm", post_json("/v1/audio/speech", sp(response_format="pcm")), "200 audio/pcm", aud("audio/pcm"))
run(A, "opus", "response_format opus", post_json("/v1/audio/speech", sp(response_format="opus")), "200 audio/ogg", aud("audio/ogg"))
run(A, "aac refused", "response_format aac", post_json("/v1/audio/speech", sp(response_format="aac")), "400 invalid_value", errc("invalid_value", 400))
run(A, "flac refused", "response_format flac", post_json("/v1/audio/speech", sp(response_format="flac")), "400 invalid_value", errc("invalid_value", 400))
for rate in [8000, 16000, 32000, 44100]:
    run(A, f"pcm sample_rate {rate}", f"pcm + sample_rate {rate}", post_json("/v1/audio/speech", sp(response_format="pcm", sample_rate=rate)), "200", aud("audio/pcm"))
run(A, "wav sample_rate 8000", "wav + sample_rate 8000", post_json("/v1/audio/speech", sp(response_format="wav", sample_rate=8000)), "200", aud("audio/wav"))
run(A, "mp3 + sample_rate 16000", "mp3 + sample_rate 16000", post_json("/v1/audio/speech", sp(response_format="mp3", sample_rate=16000)), "400 invalid_value", errc("invalid_value", 400))
run(A, "opus + sample_rate 24000", "opus + sample_rate 24000", post_json("/v1/audio/speech", sp(response_format="opus", sample_rate=24000)), "400 invalid_value", errc("invalid_value", 400))
run(A, "bad sample_rate", "pcm + sample_rate 12345", post_json("/v1/audio/speech", sp(response_format="pcm", sample_rate=12345)), "400 invalid_value", errc("invalid_value", 400))
run(A, "sample_rate string", "sample_rate \"24000\"", post_json("/v1/audio/speech", sp(response_format="pcm", sample_rate="24000")), "400 invalid_type", errc("invalid_type", 400))
for sv, label in [(0.25, "0.25"), (4.0, "4.0")]:
    run(A, f"speed {label}", f"speed {label}", post_json("/v1/audio/speech", sp(speed=sv)), "200, X-Atlas-Speed clamped to 0.5-2.0", lambda r: (r.status_code == 200 and r.headers.get("x-atlas-speed") in ("0.5", "2"), "x-atlas-speed=" + str(r.headers.get("x-atlas-speed"))))
run(A, "speed 1.5", "speed 1.5", post_json("/v1/audio/speech", sp(speed=1.5)), "200 speed 1.5", lambda r: (r.status_code == 200 and r.headers.get("x-atlas-speed") == "1.5", "x-atlas-speed=" + str(r.headers.get("x-atlas-speed"))))
run(A, "speed 0.1", "speed 0.1", post_json("/v1/audio/speech", sp(speed=0.1)), "400 invalid_value", errc("invalid_value", 400))
run(A, "speed 5", "speed 5", post_json("/v1/audio/speech", sp(speed=5)), "400 invalid_value", errc("invalid_value", 400))
run(A, "speed string", "speed \"fast\"", post_json("/v1/audio/speech", sp(speed="fast")), "400 invalid_type", errc("invalid_type", 400))
run(A, "voice object", "voice {\"id\":\"souta\"}", post_json("/v1/audio/speech", sp(voice={"id": "souta"})), "200", aud("audio/mpeg"))
run(A, "voice nanami", "voice nanami", post_json("/v1/audio/speech", sp(voice="nanami")), "200 voice nanami", lambda r: (r.status_code == 200 and r.headers.get("x-atlas-voice") == "nanami", "voice=" + str(r.headers.get("x-atlas-voice"))))
run(A, "OpenAI voice alloy", "voice alloy", post_json("/v1/audio/speech", sp(voice="alloy")), "200, plays key's voice", aud("audio/mpeg"))
run(A, "Unknown voice", "voice zzz", post_json("/v1/audio/speech", sp(voice="zzz")), "400 unknown_voice", errc("unknown_voice", 400))
run(A, "Voice wrong type", "voice 123", post_json("/v1/audio/speech", sp(voice=123)), "400 invalid_type", errc("invalid_type", 400))
run(A, "Voice missing", "no voice", post_json("/v1/audio/speech", sp(voice=None)), "400 missing_required_parameter (voice is 'required')", errc("missing_required_parameter", 400))
run(A, "Input missing", "no input", post_json("/v1/audio/speech", sp(input=None)), "400 missing_required_parameter", errc("missing_required_parameter", 400))
run(A, "Input empty", "input \"\"", post_json("/v1/audio/speech", sp(input="")), "400 invalid_value", errc("invalid_value", 400))
run(A, "Input 4097 chars", "input = 4097 x 'あ'", post_json("/v1/audio/speech", sp(input="あ" * 4097)), "400 too_long", errc("too_long", 400))
run(A, "Input wrong type", "input 123", post_json("/v1/audio/speech", sp(input=123)), "400 invalid_type", errc("invalid_type", 400))
run(A, "English text", "input English sentence", post_json("/v1/audio/speech", sp(input="Thank you for calling.")), "200", aud("audio/mpeg"))
run(A, "Model missing", "no model", post_json("/v1/audio/speech", sp(model=None)), "400 missing_required_parameter", errc("missing_required_parameter", 400))
run(A, "Model unknown", "model gpt-4", post_json("/v1/audio/speech", sp(model="gpt-4")), "404 model_not_found", errc("model_not_found", 404))
run(A, "OpenAI model tts-1", "model tts-1", post_json("/v1/audio/speech", sp(model="tts-1")), "200 (mapped), X-Atlas-Model atlas-speak", lambda r: (r.status_code == 200 and r.headers.get("x-atlas-model") == "atlas-speak", ""))
run(A, "Unknown parameter", "extra field foo", post_json("/v1/audio/speech", sp(foo=1)), "400 unknown_parameter", errc("unknown_parameter", 400))
run(A, "instructions ok", "instructions 'calm'", post_json("/v1/audio/speech", sp(instructions="calm")), "200 (ignored)", aud("audio/mpeg"))
run(A, "instructions too long", "instructions 4097 chars", post_json("/v1/audio/speech", sp(instructions="x" * 4097)), "400 too_long", errc("too_long", 400))
run(A, "Bad stream_format", "stream_format foo", post_json("/v1/audio/speech", sp(stream_format="foo")), "400 invalid_value", errc("invalid_value", 400))
run(A, "SSE", "stream_format sse, pcm", post_json("/v1/audio/speech", sp(stream_format="sse", response_format="pcm")), "text/event-stream, deltas then speech.audio.done", lambda r: (r.status_code == 200 and "speech.audio.delta" in r.text and "speech.audio.done" in r.text, "content-type " + r.headers.get("content-type", "")))
run(A, "Invalid JSON", "body '{bad'", post_json("/v1/audio/speech", "{bad"), "400 invalid_json", errc("invalid_json", 400))
run(A, "Body not an object", "body '[1]'", post_json("/v1/audio/speech", "[1]"), "400 invalid_json/invalid_type", lambda r: (r.status_code == 400, "code " + str(r.json().get("error", {}).get("code")) if r.status_code == 400 else ""))
run(A, "Body > 64 KiB", "70 KB JSON body", post_json("/v1/audio/speech", sp(input="a" * 70000)), "413 message_too_large", errc("message_too_large", 413))
run(A, "Wrong content-type", "form-encoded body", lambda: requests.post(B + "/v1/audio/speech", headers=H, data={"model": "atlas-speak"}, timeout=30), "400 (not documented)", lambda r: (r.status_code == 400, ""))

# ======================= LISTEN (HTTP) =======================
A = "Listen"
def F(b, name="a.wav", ct="audio/wav"): return {"file": (name, b, ct)}
def tr(extra=None, files=None, model="atlas-listen"):
    d = {"model": model} if model else {}
    d.update(extra or {})
    return post_form("/v1/audio/transcriptions", d, files if files is not None else F(wav24))
J = lambda r: (r.status_code == 200 and "お電話" in r.json().get("text", ""), "text=" + r.text[:60]) if r.status_code == 200 else (False, "status %d" % r.status_code)
run(A, "Basic json", "wav 24k, language ja", tr({"language": "ja"}), "200 {text, usage}", J)
run(A, "No language (default ja)", "wav 24k, no language", tr(), "200 Japanese text", J)
run(A, "language en", "language en on Japanese audio", tr({"language": "en"}), "200 (English mode)", lambda r: (r.status_code == 200, "text=" + r.text[:70]))
run(A, "language auto", "language auto", tr({"language": "auto"}), "200", J)
run(A, "language invalid", "language xx", tr({"language": "xx"}), "400 invalid_value", errc("invalid_value", 400))
run(A, "response_format text", "response_format text", tr({"response_format": "text"}), "200 text/plain + newline", lambda r: (r.status_code == 200 and r.headers.get("content-type", "").startswith("text/plain"), "ct " + r.headers.get("content-type", "")))
run(A, "response_format verbose_json", "verbose_json", tr({"response_format": "verbose_json"}), "200 segments, language, duration", lambda r: (r.status_code == 200 and "segments" in r.json(), ""))
run(A, "verbose + word timestamps", "verbose_json + timestamp_granularities[]=word", post_form("/v1/audio/transcriptions", [("model", "atlas-listen"), ("response_format", "verbose_json"), ("timestamp_granularities[]", "word")], F(wav24)), "200 with words[]", lambda r: (r.status_code == 200 and len(r.json().get("words", [])) > 0, ""))
run(A, "srt refused", "response_format srt", tr({"response_format": "srt"}), "400 invalid_value", errc("invalid_value", 400))
run(A, "vtt refused", "response_format vtt", tr({"response_format": "vtt"}), "400 invalid_value", errc("invalid_value", 400))
run(A, "diarized_json refused", "response_format diarized_json", tr({"response_format": "diarized_json"}), "400 invalid_value", errc("invalid_value", 400))
run(A, "stream=true", "stream true", tr({"stream": "true"}), "SSE transcript.text.delta/done", lambda r: (r.status_code == 200 and "transcript.text.done" in r.text, "ct " + r.headers.get("content-type", "")))
run(A, "stream + verbose_json", "stream true + verbose_json", tr({"stream": "true", "response_format": "verbose_json"}), "400 invalid_value", errc("invalid_value", 400))
run(A, "prompt vocabulary", "prompt '予約番号、折り返し、担当者名'", tr({"prompt": "予約番号、折り返し、担当者名"}), "200", J)
run(A, "prompt 501 terms", "prompt with 501 terms", tr({"prompt": ",".join(f"w{i}" for i in range(501))}), "400 too_many", errc("too_many", 400))
run(A, "prompt term 51 chars", "one 51-char term", tr({"prompt": "a" * 51}), "400 too_long", errc("too_long", 400))
run(A, "keywords[]", "keywords[]=予約番号", post_form("/v1/audio/transcriptions", [("model", "atlas-listen"), ("keywords[]", "予約番号")], F(wav24)), "200", J)
run(A, "languages[]", "languages[]=ja, languages[]=en", post_form("/v1/audio/transcriptions", [("model", "atlas-listen"), ("languages[]", "ja"), ("languages[]", "en")], F(wav24)), "200", J)
run(A, "temperature", "temperature 0.5", tr({"temperature": "0.5"}), "200 (ignored)", J)
run(A, "include logprobs", "include[]=logprobs", post_form("/v1/audio/transcriptions", [("model", "atlas-listen"), ("include[]", "logprobs")], F(wav24)), "200 (ignored)", J)
run(A, "chunking_strategy", "chunking_strategy auto", tr({"chunking_strategy": "auto"}), "200 (ignored)", J)
run(A, "unknown param", "foo=1", tr({"foo": "1"}), "400 unknown_parameter", errc("unknown_parameter", 400))
run(A, "known_speaker_names[]", "known_speaker_names[]=a", post_form("/v1/audio/transcriptions", [("model", "atlas-listen"), ("known_speaker_names[]", "a")], F(wav24)), "400 unknown_parameter", errc("unknown_parameter", 400))
run(A, "file missing", "no file part", tr(files={}), "400 missing_required_parameter", errc("missing_required_parameter", 400))
run(A, "model missing", "no model", tr(model=None), "400 missing_required_parameter", errc("missing_required_parameter", 400))
run(A, "model unknown", "model gpt-4", tr(model="gpt-4"), "404 model_not_found", errc("model_not_found", 404))
for om in ["whisper-1", "gpt-4o-transcribe", "gpt-4o-mini-transcribe"]:
    run(A, f"OpenAI model {om}", f"model {om}", tr(model=om), "200 mapped", J)
run(A, "WAV 8 kHz", "16-bit mono 8 kHz WAV", tr(files=F(wav8)), "200", lambda r: (r.status_code == 200, "text=" + r.text[:70]))
run(A, "WAV 48 kHz", "16-bit mono 48 kHz WAV", tr(files=F(wav48)), "200", J)
run(A, "WAV mu-law 8 kHz", "G.711 mu-law WAV", tr(files=F(wav_ulaw)), "200", lambda r: (r.status_code == 200, "text=" + r.text[:70]))
run(A, "MP3", "MP3 file", tr(files=F(mp3, "a.mp3", "audio/mpeg")), "200", J)
run(A, "Ogg Opus", "Ogg Opus file", tr(files=F(ogg, "a.ogg", "audio/ogg")), "200", J)
run(A, "Raw PCM typed", "audio/pcm;rate=24000", tr(files=F(pcm24, "a.pcm", "audio/pcm;rate=24000")), "200", J)
run(A, "Raw PCM no type", ".pcm name, octet-stream", tr(files=F(pcm24, "a.pcm", "application/octet-stream")), "200 read as 24 kHz", J)
run(A, "Raw PCM 16k typed (wrong rate)", "pcm 24k data declared 16000", tr(files=F(pcm24, "a.pcm", "audio/pcm;rate=16000")), "200 (garbled text expected)", lambda r: (r.status_code == 200, "text=" + r.text[:70]))
run(A, "Stereo WAV refused", "stereo 24k WAV", tr(files=F(stereo)), "400 invalid_value param file", errc("invalid_value", 400))
run(A, "FLAC refused", "FLAC file", tr(files=F(flac, "a.flac", "audio/flac")), "400 invalid_value", errc("invalid_value", 400))
run(A, "Not audio", "text file as audio", tr(files=F(b"hello world" * 100, "a.txt", "text/plain")), "400 invalid_value", errc("invalid_value", 400))
run(A, "Empty file", "0-byte file", tr(files=F(b"")), "400", lambda r: (r.status_code == 400, "code " + str(r.json().get("error", {}).get("code")) if r.headers.get("content-type", "").startswith("application/json") else "non-JSON"))
run(A, "File > 25 MB", "25 MB + 1000 byte WAV", tr(files=F(big)), "413 too_long", errc("too_long", 413))
run(A, "Wrong content-type", "JSON body on transcriptions", post_json("/v1/audio/transcriptions", {"model": "atlas-listen"}), "400 (not documented)", lambda r: (r.status_code == 400, "code " + str(r.json().get("error", {}).get("code")) if r.headers.get("content-type", "").startswith("application/json") else ""))

# ======================= LLM =======================
A = "LLM"
M = [{"role": "user", "content": "こんにちは"}]
def ch(**kw):
    d = {"model": "atlas-llm-junior", "messages": M}; d.update(kw)
    for k in [k for k, v in d.items() if v is None]: del d[k]
    return d
C = lambda r: (r.status_code == 200 and r.json()["choices"][0]["message"].get("content") is not None and r.json()["model"], "model=" + (r.json().get("model", "") if r.status_code == 200 else "") + f" tokens={r.json().get('usage', {}).get('total_tokens') if r.status_code == 200 else ''}")
def C2(want):
    def c(r):
        if r.status_code != 200: return False, f"status {r.status_code}"
        j = r.json(); return j["model"] == want and bool(j["choices"][0]["message"]["content"]), "model=" + j["model"]
    return c
run(A, "junior basic", "atlas-llm-junior, 1 user msg", post_json("/v1/chat/completions", ch()), "200 chat.completion", C2("atlas-llm-junior"))
run(A, "senior basic", "atlas-llm-senior", post_json("/v1/chat/completions", ch(model="atlas-llm-senior")), "200", C2("atlas-llm-senior"))
run(A, "system + user", "system 'short answers' + user", post_json("/v1/chat/completions", ch(messages=[{"role": "system", "content": "一文で答えてください。"}, {"role": "user", "content": "自己紹介して"}])), "200 short", C2("atlas-llm-junior"))
run(A, "multi-turn", "user/assistant/user", post_json("/v1/chat/completions", ch(messages=[{"role": "user", "content": "私の名前は田中です"}, {"role": "assistant", "content": "田中様、こんにちは"}, {"role": "user", "content": "私の名前は？"}])), "200 mentions 田中", lambda r: (r.status_code == 200 and "田中" in r.json()["choices"][0]["message"]["content"], ""))
run(A, "max_tokens 5", "max_tokens 5, ask for long reply", post_json("/v1/chat/completions", ch(max_tokens=5, messages=[{"role": "user", "content": "日本の歴史を詳しく説明して"}])), "raised to minimum (docs don't give it)", lambda r: (True, "completion_tokens=" + str(r.json().get("usage", {}).get("completion_tokens"))))
run(A, "max_completion_tokens 1", "max_completion_tokens 1", post_json("/v1/chat/completions", ch(max_completion_tokens=1)), "200 raised to minimum", lambda r: (r.status_code == 200, "completion_tokens=" + str(r.json().get("usage", {}).get("completion_tokens"))))
run(A, "temperature", "temperature 0", post_json("/v1/chat/completions", ch(temperature=0)), "200", C2("atlas-llm-junior"))
run(A, "unknown field", "foo:1", post_json("/v1/chat/completions", ch(foo=1)), "200 (accepted, ignored)", C2("atlas-llm-junior"))
run(A, "model missing", "no model", post_json("/v1/chat/completions", ch(model=None)), "400 model_not_found / missing", lambda r: (r.status_code == 400, "code " + str(r.json().get("error", {}).get("code"))))
run(A, "model OpenAI name", "model gpt-4o", post_json("/v1/chat/completions", ch(model="gpt-4o")), "400 model_not_found", errc("model_not_found", 400))
run(A, "model atlas-speak", "model atlas-speak", post_json("/v1/chat/completions", ch(model="atlas-speak")), "400 model_not_found", errc("model_not_found", 400))
run(A, "messages missing", "no messages", post_json("/v1/chat/completions", ch(messages=None)), "4xx saying why", lambda r: (400 <= r.status_code < 500, "code " + str(r.json().get("error", {}).get("code"))))
run(A, "messages empty", "messages []", post_json("/v1/chat/completions", ch(messages=[])), "4xx saying why", lambda r: (400 <= r.status_code < 500, "code " + str(r.json().get("error", {}).get("code")) if r.status_code != 200 else "accepted with 200"))
run(A, "messages wrong type", "messages 'hi'", post_json("/v1/chat/completions", ch(messages="hi")), "4xx", lambda r: (400 <= r.status_code < 500, "code " + str(r.json().get("error", {}).get("code")) if r.status_code != 200 else "accepted with 200"))
run(A, "Invalid JSON", "body '{bad'", post_json("/v1/chat/completions", "{bad"), "400 invalid_json", errc("invalid_json", 400))
run(A, "Body not object", "body '[1]'", post_json("/v1/chat/completions", "[1]"), "400 invalid_json", errc("invalid_json", 400))
run(A, "Body > 8 MiB", "9 MB message", post_json("/v1/chat/completions", ch(messages=[{"role": "user", "content": "a" * 9_000_000}])), "413 message_too_large", errc("message_too_large", 413))
TOOLS = [{"type": "function", "function": {"name": "lookup_order", "description": "注文番号から注文状況を取得する", "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}},
         {"type": "function", "function": {"name": "transfer_to_human", "description": "お客様をオペレーターにおつなぎする", "parameters": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}}}]
TM = [{"role": "system", "content": "あなたは通販サイトの電話窓口の担当者です。必要ならツールを使ってください。"}, {"role": "user", "content": "注文番号A-1042の荷物がまだ届きません。"}]
def tc(r):
    if r.status_code != 200: return False, f"status {r.status_code}"
    m = r.json()["choices"][0]
    return m["finish_reason"] == "tool_calls" and bool(m["message"].get("tool_calls")), "finish=" + m["finish_reason"] + " calls=" + json.dumps([c["function"] for c in m["message"].get("tool_calls") or []], ensure_ascii=False)
run(A, "tool call (junior)", "tools=[lookup_order,transfer_to_human]", post_json("/v1/chat/completions", ch(messages=TM, tools=TOOLS)), "finish_reason tool_calls", tc)
run(A, "tool call (senior)", "same, senior", post_json("/v1/chat/completions", ch(model="atlas-llm-senior", messages=TM, tools=TOOLS)), "tool_calls", tc)
run(A, "tool_choice none", "tool_choice none", post_json("/v1/chat/completions", ch(messages=TM, tools=TOOLS, tool_choice="none")), "text only, finish stop", lambda r: (r.status_code == 200 and not r.json()["choices"][0]["message"].get("tool_calls"), "finish=" + r.json()["choices"][0]["finish_reason"] if r.status_code == 200 else ""))
run(A, "tool_choice required", "tool_choice required, chit-chat prompt", post_json("/v1/chat/completions", ch(messages=[{"role": "user", "content": "こんにちは"}], tools=TOOLS, tool_choice="required")), "at least one tool call", tc)
run(A, "tool_choice named", "tool_choice transfer_to_human", post_json("/v1/chat/completions", ch(messages=TM, tools=TOOLS, tool_choice={"type": "function", "function": {"name": "transfer_to_human"}})), "calls transfer_to_human", lambda r: (r.status_code == 200 and r.json()["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "transfer_to_human", tc(r)[1]))
def loop():
    r1 = requests.post(B + "/v1/chat/completions", headers=H, json=ch(messages=TM, tools=TOOLS), timeout=60).json()
    am = r1["choices"][0]["message"]; call = am["tool_calls"][0]
    m2 = TM + [{"role": "assistant", "content": am.get("content"), "tool_calls": am["tool_calls"]}, {"role": "tool", "tool_call_id": call["id"], "content": json.dumps({"status": "配送中", "eta": "明日"}, ensure_ascii=False)}]
    return requests.post(B + "/v1/chat/completions", headers={**H, "Content-Type": "application/json"}, data=json.dumps(ch(messages=m2, tools=TOOLS)), timeout=60)
run(A, "tool loop (result sent back)", "assistant tool_calls + tool message", loop, "200 final text using result", lambda r: (r.status_code == 200 and r.json()["choices"][0]["finish_reason"] == "stop", "text=" + (r.json()["choices"][0]["message"].get("content") or "")[:60] if r.status_code == 200 else ""))
run(A, "bad tool schema", "tools=[{'type':'function'}]", post_json("/v1/chat/completions", ch(tools=[{"type": "function"}])), "4xx saying why", lambda r: (400 <= r.status_code < 500, "code " + str(r.json().get("error", {}).get("code")) if r.status_code != 200 else "accepted with 200"))
def sse(extra):
    def f():
        return requests.post(B + "/v1/chat/completions", headers={**H, "Content-Type": "application/json"}, data=json.dumps(ch(stream=True, **extra)), timeout=60, stream=True)
    return f
def read_sse(r):
    txt = "".join(c.decode("utf8", "ignore") for c in r.iter_content(None))
    r._content = txt.encode(); return txt
def sse_check(want_usage):
    def c(r):
        t = read_sse(r)
        done = t.strip().endswith("[DONE]")
        usage = '"usage":{' in t.replace(" ", "") and '"choices":[]' in t.replace(" ", "")
        ok = r.status_code == 200 and done and (usage == want_usage)
        return ok, f"ct={r.headers.get('content-type')} done={done} usage_chunk={usage}"
    return c
run(A, "stream", "stream true", sse({}), "SSE ends [DONE], no usage chunk", sse_check(False))
run(A, "stream + include_usage", "stream_options.include_usage", sse({"stream_options": {"include_usage": True}}), "usage chunk then [DONE]", sse_check(True))
run(A, "stream + tools", "stream true + tools", sse({"messages": TM, "tools": TOOLS}), "delta.tool_calls pieces, finish tool_calls", lambda r: (lambda t: (r.status_code == 200 and "tool_calls" in t and t.strip().endswith("[DONE]"), "has tool_calls=" + str("tool_calls" in t)))(read_sse(r)))
run(A, "stream bad model", "stream true, model gpt-4o", sse({"model": "gpt-4o"}), "400 model_not_found before stream", errc("model_not_found", 400))
run(A, "GET on chat endpoint", "GET /v1/chat/completions", get("/v1/chat/completions"), "405/404 (not documented)", lambda r: (True, f"status {r.status_code}"))

json.dump(R, open("rest_results.json", "w"), ensure_ascii=False, indent=1)
print(len(R), "tests;", sum(1 for x in R if not x["ok"]), "flagged")
