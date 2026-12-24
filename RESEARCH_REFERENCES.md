# Research references and design influence

Full source and pinned revisions: [REFERENCES.md](REFERENCES.md). These references inform research directions; no claim is made that all upstream projects were executed, integrated or copied.

| Direction | Relevant upstream work | Prototype decision |
|---|---|---|
| Light voice and live context | [freefall](https://github.com/walidboulanouar/freefall), [Web Screen Capture API](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getDisplayMedia) | Browser-native permission picker and real live preview, explicit local sampling |
| Local language/vision runtime | [Ollama](https://github.com/ollama/ollama), [llama.cpp](https://github.com/ggml-org/llama.cpp) | Fixed local endpoint; operator-disabled cloud, no automatic downloads |
| Inference and model evaluation | [gpt-oss](https://github.com/openai/gpt-oss), [Gemma](https://github.com/google-deepmind/gemma) | Separate actual benchmark for each model; no frontier-model equivalence claim |
| Agent user interface and route selection | [LibreChat](https://github.com/LibreChat-AI/LibreChat), [LangGraph](https://github.com/langchain-ai/langgraph) | Small independent UI and explicit one-time proposals |
| Desktop action grounding | [Agent-S](https://github.com/simular-ai/Agent-S), [Microsoft OmniParser](https://github.com/microsoft/OmniParser) | Future experiments in synthetic windows; no broad OS autonomy in alpha |
| Local documents | [MarkItDown](https://github.com/microsoft/markitdown), [Model Context Protocol Python SDK](https://github.com/modelcontextprotocol/python-sdk) | Bounded stdlib lexical retrieval now; optional parsers and typed connectors later |
| Local speech | [Kokoro](https://github.com/hexgrad/kokoro), [Web Speech API](https://developer.mozilla.org/en-US/docs/Web/API/Web_Speech_API) | Local-only speech controls first, measure English/Tamil support separately |

Upstream licenses and model/asset terms differ. Verify licensing and security before integrating code. The prototype's original source is MIT; no weights are distributed.