Atlas test UI
=============
A one-file web app to try Atlas Listen, Speak and LLM, and a voice agent that chains all three.

Run locally:   python3 atlas_ui.py     then open http://localhost:8765
Hosted:        deployed on Render (see render.yaml); open the service URL.

How it works: the page calls this server, and this server forwards /v1/* and /healthz to
https://atlas.oneinbox.ai. The LLM endpoint does not allow direct browser calls (no CORS),
so a forwarder is needed. Your key is typed into the page, kept only in that browser tab,
and sent in the Authorization header. The server does not store or log it.

Use a test key. Anyone with the URL can use the page, but only with their own Atlas key.
