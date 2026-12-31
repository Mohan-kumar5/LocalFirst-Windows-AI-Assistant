# Python code map provenance (Stage 80 candidate)

An independent, original Python standard-library adaptation of the repository-map
strategy documented and implemented in Aider-AI/aider v0.86.0, pinned source:
- https://github.com/Aider-AI/aider/blob/v0.86.0/aider/repomap.py
  (`RepoMap.get_ranked_tags`, `RepoMap.get_ranked_tags_map`)
- https://github.com/Aider-AI/aider/blob/v0.86.0/LICENSE.txt (Apache License 2.0)
- https://aider.chat/docs/repomap.html (description)

Aider's idea is to rank definitions/references and fit important signatures into
a limited model context using a repository graph. This implementation uses our
existing scoped read policy, Python's built-in AST and an approximate capped
reference/import adjacency score instead of Aider's Tree-sitter + NetworkX
PageRank and token estimator. No third-party source lines, dependencies,
executables, branding, or models are included. Hover's original code retains
its MIT license. If source is copied in future, include the Apache-2.0 license,
notices and modification attribution for those files.

`/code-map <Python symbol or question>` reads only selected-project Python source
via existing Workspace permissions and returns bounded path:line signatures.
No auto execution or model access; no file writes or network; not a full
multi-language repository graph, semantic model, or autonomous coding agent.
AST parses source as data only. Existing path protections apply; timestamp/size/
inode checks mitigate concurrent changes but are not a hostile-filesystem
atomic snapshot. No index cache persists. Budget is characters, not model tokens.
