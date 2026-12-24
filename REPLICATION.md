# Reproduce the alpha

## Offline tests

Use Python 3.10+ and Node.js (optional, for the JS syntax check).

```sh
python -B -m unittest discover -v
python -B validate_references.py
python -B benchmark_local.py
node --check app.js
```

On Windows, symlink creation may be restricted; that individual regression test reports a skip rather than success. No microphone, private files, model weights, account credentials or real app launches are used by these tests. The benchmark uses 60 synthetic documents and mocked action execution.

## UI smoke

In a first terminal run `python -B localfirst_server.py --port 8765`. In a second terminal run `python -B smoke_local_ui.py`. This uses only loopback and the synthetic demo workspace. The optional `--gateway` flag sends one public synthetic prompt through the existing authorized configured gateway.

## Optional local model

Install [Ollama](https://ollama.com/) using the official distribution, configure it to bind 127.0.0.1 and disable cloud features using its documented `OLLAMA_NO_CLOUD=1` setting. Choose an installed non-cloud model from the official model library. Model size, license and hardware support must be checked before download.

An example small vision model for investigation is [MiniCPM-V 4.6](https://ollama.com/library/minicpm-v4.6), tag `minicpm-v4.6:1b`. The project specifies no bundled model or implicit download. With the offline server explicitly configured and the exact model installed, set these environment variables in the app process:

```powershell
$env:LOCALFIRST_OLLAMA_OFFLINE="1"
$env:LOCALFIRST_OLLAMA_MODEL="minicpm-v4.6:1b"
$env:LOCALFIRST_VISION_MODEL="minicpm-v4.6:1b"
python -B localfirst_server.py --open-browser
```

To test the adapter on public synthetic images, install Pillow from its official Python package and run `python -B benchmark_vision.py --offline-confirmed`. It generates only colored geometric images locally; no user screen or audio is collected.

The optional free gateway adapter expects an explicitly provisioned key whose scope exposes exactly the `maus-free` alias at http://127.0.0.1:20128/v1. Set LOCALFIRST_GATEWAY_KEY in the process environment only. Do not paste or commit a key. Endpoint status and provider availability vary. Run `python -B gateway_benchmark.py` only when you intend to send three synthetic public prompts using that authorized route.

## Interpretation

Benchmarks use Python 3.13.7 on one Windows machine, 12 logical CPU cores. Timing depends on hardware, provider and cache state. No GPU, paid frontier model or physical computer action is implied. Voice capability and stream playback were inspected separately in a browser. A third party should report local runtime/model version, OS, latency and correctness separately. A visual preview does not demonstrate model inference. The checked-in live stream evidence records a separate browser-to-local-model test. The vision adapter uses Ollama's documented think=false parameter to request final output. See https://docs.ollama.com/capabilities/thinking.