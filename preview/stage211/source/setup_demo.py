"""Create a public sample workspace on first launch without overwriting user data."""
from pathlib import Path
def ensure_demo(app_dir: Path, root: Path):
    if root != app_dir / 'workspaces' or root.exists():
        return
    project=root/'demo'
    (project/'notes').mkdir(parents=True,exist_ok=True)
    with (project/'demo.md').open('x',encoding='utf-8') as f:
        f.write((app_dir/'sample_project.md').read_text(encoding='utf-8'))