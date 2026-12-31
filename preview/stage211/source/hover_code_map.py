"""Read-only Python symbol map; no model, imports of project code, shell or network.

Independent stdlib adaptation of the definition/reference ranking and bounded-map
design in Aider v0.86.0 RepoMap.get_ranked_tags/get_ranked_tags_map (Apache-2.0):
https://github.com/Aider-AI/aider/blob/v0.86.0/aider/repomap.py
No upstream source lines copied; see CODE_MAP_PROVENANCE.md.
"""
import ast
from collections import Counter, defaultdict
from pathlib import PurePosixPath
import re
from localfirst_policy import PolicyError, validate_file, sensitive
from localfirst_workspace import tokens

MAX_DISCOVERED=120
MAX_PYTHON_FILES=40
MAX_NODES=10_000
MAX_SYMBOLS=24
MAX_OUTPUT=4000

def _stamp(workspace, rel):
    p=validate_file(workspace.root,rel)
    s=p.stat()
    if s.st_nlink!=1:raise PolicyError('Linked file denied')
    return s.st_mtime_ns,s.st_size,getattr(s,'st_ino',0),getattr(s,'st_dev',0)

def _ids(value):
    # Match both complete identifiers and underscore/camel components.
    return set(tokens(value)) | set(tokens(re.sub(r'([a-z0-9])([A-Z])',r'\1 \2',value)))

def _signature(node):
    if isinstance(node,ast.ClassDef):
        return 'class '+node.name
    args=node.args
    names=[a.arg for a in args.posonlyargs]
    if names:names+=['/']
    names += [a.arg for a in args.args]
    if args.vararg:names+=['*'+args.vararg.arg]
    elif args.kwonlyargs:names+=['*']
    names += [a.arg for a in args.kwonlyargs]
    if args.kwarg:names+=['**'+args.kwarg.arg]
    if len(names)>16:names=names[:16]+['…']
    # No default expressions, comments, strings, decorators or function bodies.
    prefix='async def ' if isinstance(node,ast.AsyncFunctionDef) else 'def '
    return prefix+node.name+'('+', '.join(names)+')'

def _public_symbols(tree):
    for node in tree.body:
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            yield node,_signature(node),node.name
            if isinstance(node,ast.ClassDef):
                for sub in node.body:
                    if isinstance(sub,(ast.FunctionDef,ast.AsyncFunctionDef)):
                        yield sub,_signature(sub),node.name+'.'+sub.name

def build_code_map(workspace,query,*,should_continue=lambda: True):
    if not isinstance(query,str) or not query.strip() or len(query)>300 or sensitive(query):
        raise PolicyError('Use /code-map followed by a short Python symbol or code question')
    q=_ids(query)
    if not q:raise PolicyError('Enter a Python symbol or code question')
    def check():
        if not should_continue():raise PolicyError('Code map stopped; results discarded')
    check()
    found=workspace.files(max_files=MAX_DISCOVERED)
    check()
    paths=[p for p in found if PurePosixPath(p).suffix.casefold()=='.py']
    data={}
    skipped=0
    for rel in paths[:MAX_PYTHON_FILES]:
        check()
        # File paths are not content and may contain controls or secret-like names.
        # Skip them entirely rather than sanitize potentially misleading paths.
        if sensitive(rel) or any(not c.isprintable() for c in rel):
            skipped+=1
            continue
        try:
            stamp=_stamp(workspace,rel)
            source=workspace.read(rel)
            if stamp!=_stamp(workspace,rel):raise PolicyError('File changed')
            tree=ast.parse(source)
            nodes=[]
            for n in ast.walk(tree):
                nodes.append(n)
                if len(nodes)>MAX_NODES:raise PolicyError('AST limit')
            refs=Counter(n.id for n in nodes if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load))
            refs.update(n.attr for n in nodes if isinstance(n,ast.Attribute) and isinstance(n.ctx,ast.Load))
            imports=set()
            for n in nodes:
                if isinstance(n,ast.Import):imports.update(a.name for a in n.names)
                elif isinstance(n,ast.ImportFrom):
                    if n.module:imports.add(n.module)
                    imports.update(a.name for a in n.names)
            defs=[]
            for node,label,name in _public_symbols(tree):
                if len(label)>350 or len(name)>200 or sensitive(label):continue
                if '.' in name:label=label.replace(node.name+'(',name+'(',1)
                defs.append((node.lineno,label,name,node.name))
            data[rel]=(stamp,refs,imports,defs)
        except (OSError,PolicyError,SyntaxError,ValueError,RecursionError,MemoryError):
            skipped+=1
        check()
    # Drop changed or replaced inputs before ranking; no reusable index/cache.
    for rel in list(data):
        check()
        try:
            if _stamp(workspace,rel)!=data[rel][0]:raise PolicyError('File changed')
        except (OSError,PolicyError):
            del data[rel];skipped+=1
    # Similar to Aider, references provide graph evidence; this small variant
    # uses capped cross-file counts, not the upstream NetworkX PageRank.
    owners=defaultdict(set)
    for rel,(_,_,_,defs) in data.items():
        for _,_,_,name in defs:owners[name].add(rel)
    edges=Counter()
    for rel,(_,refs,imports,_) in data.items():
        check()
        for name,n in refs.items():
            for target in owners.get(name,()):
                if rel!=target:edges[(rel,target)]+=min(n,3)
        for target in data:
            module=PurePosixPath(target).with_suffix('').as_posix().replace('/','.')
            package=module[:-9] if module.endswith('.__init__') else module
            if rel!=target and (module in imports or package in imports):
                edges[(rel,target)]+=3
    direct={rel:len(q&_ids(rel)) for rel in data}
    for rel,(_,_,_,defs) in data.items():
        direct[rel]+=max((len(q&_ids(name)) for _,_,name,_ in defs),default=0)
    ranked=[]
    for rel,(_,refs,_,defs) in data.items():
        check()
        adjacency=min(8,sum(min(4,count) for (src,dst),count in edges.items() if (dst==rel and direct.get(src,0)) or (src==rel and direct.get(dst,0))))
        for line,label,name,leaf in defs:
            overlap=len(q&_ids(name))
            path_match=len(q&_ids(rel))
            incoming=min(5,sum(min(2,other[1].get(leaf,0)) for src,other in data.items() if src!=rel))
            score=10*overlap+4*path_match+adjacency+incoming
            if overlap or path_match or adjacency:
                ranked.append((-score,rel,line,label))
    ranked.sort()
    # Revalidate the complete input set before exposing any results, including
    # referenced files that influenced ranking. Conservative cancellation on race.
    for rel in data:
        check()
        if _stamp(workspace,rel)!=data[rel][0]:raise PolicyError('Code changed during scan; run /code-map again')
    header=f'Python code map (read-only signatures, no code executed; {len(data)} files parsed, {skipped} skipped).'
    if len(found)>=MAX_DISCOVERED or len(paths)>MAX_PYTHON_FILES:header+=' Scan limit reached; map may be incomplete.'
    if not ranked:return header+'\nNo matching Python definitions; other languages and nested functions are not mapped.'
    lines=[header,'Relative paths and line numbers; defaults, bodies and types omitted.']
    for _,rel,line,label in ranked[:MAX_SYMBOLS]:
        item=f'{rel}:{line}  {label}'
        if len('\n'.join(lines))+1+len(item)>MAX_OUTPUT:break
        lines.append(item)
    if len(lines)-2<len(ranked):
        footer='[Additional symbols omitted by map budget.]'
        if len('\n'.join(lines))+1+len(footer)<=MAX_OUTPUT:lines.append(footer)
    check()
    return '\n'.join(lines)
