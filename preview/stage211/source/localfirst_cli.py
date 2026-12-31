"""Cross-platform CLI for local-first project tools. No background capture."""
import argparse,json,sys
from pathlib import Path
from localfirst_core import LocalFirst
from setup_demo import ensure_demo


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('prompt',nargs='?')
    p.add_argument('--project',default='demo')
    p.add_argument('--workspace-root',type=Path,default=Path(__file__).resolve().parent/'workspaces')
    p.add_argument('--mode',choices=['offline','local','gateway'],default='offline')
    p.add_argument('--allow-remote',action='store_true',help='Explicitly authorize the typed prompt only; gateway may use remote providers')
    p.add_argument('--status',action='store_true')
    args=p.parse_args()
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    ensure_demo(Path(__file__).resolve().parent,args.workspace_root)
    a=LocalFirst(args.workspace_root)
    if args.status:out=a.status()
    elif args.prompt:out=a.chat(args.project,args.prompt,args.mode,args.allow_remote)
    else:p.error('Supply a prompt or --status')
    print(json.dumps(out,ensure_ascii=False,indent=2))
    if 'ok' in out and not out['ok']:sys.exit(2)
    if 'proposal' in out:print("Approval proposals must be reviewed in the live UI session; CLI does not execute them.")
if __name__=='__main__':main()

