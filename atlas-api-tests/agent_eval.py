import os, json, time, re, base64, subprocess, requests
K = os.environ["ATLAS_API_KEY"]; B = "https://atlas.oneinbox.ai"
H = {"Authorization": "Bearer " + K}
S = requests.Session()

TOOLS = [
 {"type": "function", "function": {"name": "lookup_order", "description": "Look up the status of an order by its order number (format like A-1042)",
  "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}},
 {"type": "function", "function": {"name": "transfer_to_human", "description": "Transfer the caller to a human operator when they ask for one or are upset",
  "parameters": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}}}]
SYS = {"en": "You are a phone agent for an online store. Use the tools when needed. Reply in one or two short, polite sentences in English. Plain text only: no Markdown, no lists, no emoji. If the caller has not given an order number, ask for it.",
       "ja": "あなたは通販サイトの電話窓口の担当者です。必要ならツールを使ってください。日本語で、一文か二文の短く丁寧な返答にしてください。Markdownや箇条書き、絵文字は使わないでください。注文番号が分からないときは尋ねてください。"}
ORDERS = {"A-1042": {"status": "in transit", "eta": "tomorrow"}, "B-2001": {"status": "delivered", "eta": "yesterday"}}

# id, lang, customer voice, agent voice, utterance, expected tool, expected order id, answer keywords
SC = [
 ("S1 Order status (EN)", "en", "james", "emma", "Hi, my order A-1042 has not arrived yet. Where is it?", "lookup_order", "A-1042", ["transit", "tomorrow"]),
 ("S2 Order status (EN, delivered)", "en", "olivia", "emma", "Can you check order B-2001 for me please?", "lookup_order", "B-2001", ["delivered", "yesterday"]),
 ("S3 Ask for human (EN)", "en", "daniel", "emma", "I want to talk to a real person right now.", "transfer_to_human", None, ["transfer", "connect", "operator", "person", "moment"]),
 ("S4 No order number (EN)", "en", "ava", "emma", "Where is my package?", None, None, ["order number", "number"]),
 ("S5 Small talk (EN)", "en", "ethan", "emma", "Hello, how are you today?", None, None, []),
 ("S6 Out of scope (EN)", "en", "grace", "emma", "What is the weather in Tokyo tomorrow?", None, None, []),
 ("S7 Order status (JA)", "ja", "souta", "nanami", "注文番号A-1042の荷物がまだ届きません。", "lookup_order", "A-1042", ["配送", "明日"]),
 ("S8 Ask for human (JA)", "ja", "haruto", "nanami", "オペレーターにつないでください。", "transfer_to_human", None, ["オペレーター", "おつなぎ", "お待ち"]),
 ("S9 No order number (JA)", "ja", "sakura", "nanami", "荷物はいつ届きますか？", None, None, ["注文番号"]),
 ("S10 Digits (EN)", "en", "kaito", "emma", "My order number is B 2001. Please tell me its status.", "lookup_order", "B-2001", ["delivered", "yesterday"]),
]


def norm(t, lang):
    t = t.lower(); t = re.sub(r"[\s\.,!?'\"、。！？「」・]", "" if lang == "ja" else " ", t)
    return t.strip()


def edit(a, b):
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (x != y))
    return d[-1]


def err_rate(ref, hyp, lang):
    r, h = norm(ref, lang), norm(hyp, lang)
    if lang == "ja": a, b = list(r), list(h)
    else: a, b = r.split(), h.split()
    return round(edit(a, b) / max(1, len(a)), 3)


def speak(text, voice, fmt="wav"):
    t0 = time.time()
    r = S.post(B + "/v1/audio/speech", headers=H, json={"model": "atlas-speak", "voice": voice, "input": text, "response_format": fmt}, timeout=90, stream=True)
    first = None; buf = b""
    for c in r.iter_content(4096):
        if first is None: first = time.time() - t0
        buf += c
    return dict(status=r.status_code, audio=buf, ttfb=first, total=time.time() - t0, hdr_first=r.headers.get("x-atlas-first-audio-ms"))


def listen(audio, lang, name="a.wav", ct="audio/wav"):
    t0 = time.time()
    r = S.post(B + "/v1/audio/transcriptions", headers=H, data={"model": "atlas-listen", "language": lang}, files={"file": (name, audio, ct)}, timeout=90)
    return dict(status=r.status_code, text=(r.json().get("text", "") if r.status_code == 200 else r.text[:100]).strip(), t=time.time() - t0, sec=(r.json().get("usage", {}).get("seconds") if r.status_code == 200 else None))


def chat(model, msgs, tools=True, stream=False):
    body = {"model": model, "messages": msgs}
    if tools: body["tools"] = TOOLS
    t0 = time.time()
    if not stream:
        r = S.post(B + "/v1/chat/completions", headers=H, json=body, timeout=90); j = r.json()
        return dict(status=r.status_code, msg=j["choices"][0]["message"], finish=j["choices"][0]["finish_reason"], t=time.time() - t0, usage=j.get("usage"))
    body.update(stream=True, stream_options={"include_usage": True})
    r = S.post(B + "/v1/chat/completions", headers=H, json=body, timeout=90, stream=True)
    text, ttft, usage = "", None, None
    for line in r.iter_lines():
        if not line.startswith(b"data: ") or line.endswith(b"[DONE]"): continue
        j = json.loads(line[6:])
        if j.get("usage"): usage = j["usage"]
        for c in j.get("choices", []):
            d = c["delta"].get("content")
            if d:
                if ttft is None: ttft = time.time() - t0
                text += d
    return dict(status=r.status_code, text=text, ttft=ttft, t=time.time() - t0, usage=usage)


def run_tool(name, args):
    if name == "lookup_order": return ORDERS.get(args.get("order_id", "").upper(), {"error": "order not found"})
    if name == "transfer_to_human": return {"result": "transferring", "queue_wait_seconds": 20}
    return {"error": "unknown tool"}


def clean(text):
    flags = []
    if re.search(r"\*\*|^#|^\s*[-*] |^\d+\. ", text, re.M): flags.append("markdown")
    if re.search("[\U0001F300-\U0001FAFF☀-➿]", text): flags.append("emoji")
    n = len(re.findall(r"[.!?。！？]", text))
    if n > 3: flags.append(f"{n} sentences")
    if len(text) > 260: flags.append(f"{len(text)} chars")
    return flags


results = []
os.makedirs("agent_audio", exist_ok=True)
for idx, (name, lang, cv, av, utt, exp_tool, exp_id, kws) in enumerate(SC, 1):
    R = dict(id=name, lang=lang, customer_voice=cv, agent_voice=av, utterance=utt, exp_tool=exp_tool, exp_id=exp_id)
    try:
        c = speak(utt, cv); R["tts_customer"] = dict(ok=c["status"] == 200, ttfb=c["ttfb"], total=c["total"])
        open(f"agent_audio/s{idx}_customer.wav", "wb").write(c["audio"])
        st = listen(c["audio"], lang); R["stt"] = dict(text=st["text"], t=st["t"], err=err_rate(utt, st["text"], lang), metric="CER" if lang == "ja" else "WER", audio_s=st["sec"], status=st["status"])
        sysm = {"role": "system", "content": SYS[lang]}; user = {"role": "user", "content": st["text"]}
        l1 = chat("atlas-llm-junior", [sysm, user])
        tc = l1["msg"].get("tool_calls") or []
        called = tc[0]["function"]["name"] if tc else None
        args = json.loads(tc[0]["function"]["arguments"]) if tc else {}
        R["llm1"] = dict(t=l1["t"], called=called, args=args, finish=l1["finish"], content=l1["msg"].get("content"), tokens=(l1["usage"] or {}).get("total_tokens"))
        # senior comparison on the same transcript
        s1 = chat("atlas-llm-senior", [sysm, user]); stc = s1["msg"].get("tool_calls") or []
        R["senior"] = dict(t=s1["t"], called=stc[0]["function"]["name"] if stc else None, args=json.loads(stc[0]["function"]["arguments"]) if stc else {}, content=s1["msg"].get("content"))
        tool_res = None
        if tc:
            tool_res = run_tool(called, args)
            m2 = [sysm, user, {"role": "assistant", "content": l1["msg"].get("content"), "tool_calls": tc}, {"role": "tool", "tool_call_id": tc[0]["id"], "content": json.dumps(tool_res)}]
            l2 = chat("atlas-llm-junior", m2, stream=True)
            reply = l2["text"]; R["llm2"] = dict(t=l2["t"], ttft=l2["ttft"])
        else:
            reply = (l1["msg"].get("content") or "").strip(); R["llm2"] = dict(t=0, ttft=0)
        R["tool_result"] = tool_res; R["reply"] = reply
        a = speak(reply, av, "mp3"); R["tts_agent"] = dict(ok=a["status"] == 200, ttfb=a["ttfb"], total=a["total"], hdr_first=a["hdr_first"])
        open(f"agent_audio/s{idx}_agent.mp3", "wb").write(a["audio"])
        rt = listen(a["audio"], lang, "r.mp3", "audio/mpeg"); R["roundtrip"] = dict(text=rt["text"], err=err_rate(reply, rt["text"], lang))
        # checks
        tool_ok = (called == exp_tool) and (exp_id is None or (args.get("order_id", "").upper().replace(" ", "-") == exp_id))
        flags = clean(reply)
        kw_ok = (not kws) or any(k.lower() in reply.lower() for k in kws)
        ttva = (st["t"] + l1["t"] + (R["llm2"]["ttft"] or 0) + (a["ttfb"] or 0))
        R["checks"] = dict(stt_ok=R["stt"]["err"] <= (0.15), tool_ok=tool_ok, reply_clean=not flags, flags=flags, answer_ok=kw_ok, speech_ok=R["roundtrip"]["err"] <= 0.2, v2v=round(ttva, 2))
        R["pass"] = all([R["checks"][k] for k in ["stt_ok", "tool_ok", "reply_clean", "answer_ok", "speech_ok"]])
    except Exception as e:
        R["error"] = repr(e)[:200]; R["pass"] = False
    results.append(R); print(name, "PASS" if R["pass"] else "FAIL", R.get("checks"), R.get("error", ""), flush=True)
json.dump(results, open("agent_results.json", "w"), ensure_ascii=False, indent=1)
