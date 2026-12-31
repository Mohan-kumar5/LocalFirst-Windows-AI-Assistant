"""Bounded, scoped project-file search. No external embeddings or network."""
from dataclasses import dataclass
from pathlib import Path
import math
import os
import time
import unicodedata
from collections import Counter
from localfirst_policy import PolicyError, ALLOWED_EXT, is_link, safe_path, project_name, read_text, safe_segments, validate_file

STOP={'the','a','an','and','or','in','to','is','of','for','on','what','where','how','please','tell','me','about'}
def tokens(text):
    word=''
    out=[]
    for c in unicodedata.normalize('NFKC',text).casefold():
        if unicodedata.category(c)[0] in 'LNM':
            word+=c
        elif word:
            if word not in STOP: out.append(word)
            word=''
    if word and word not in STOP:out.append(word)
    return out

@dataclass(frozen=True)
class Hit:
    path: str
    start: int
    end: int
    text: str
    score: float
    def as_dict(self): return {'path':self.path,'lines':f'{self.start}-{self.end}','text':self.text,'score':round(self.score,4)}

class Workspace:
    def __init__(self,root):
        self.root=Path(root)
        self._cache={}
        if not self.root.is_dir() or is_link(self.root): raise PolicyError("Project folder unavailable")
    def files(self,max_files=120):
        out=[]
        for folder,dirs,files in os.walk(self.root,followlinks=False):
            fp=Path(folder)
            dirs[:]=sorted(d for d in dirs if not is_link(fp/d) and self._eligible((fp/d).relative_to(self.root).as_posix(),is_dir=True))
            for name in sorted(files):
                p=fp/name
                rel=p.relative_to(self.root).as_posix()
                if self._eligible(rel) and not is_link(p):
                    out.append(rel)
                    if len(out)>=max_files:return out
        return out
    @staticmethod
    def _eligible(rel,is_dir=False):
        try:safe_segments(rel)
        except PolicyError:return False
        return is_dir or Path(rel).suffix.casefold() in ALLOWED_EXT
    def read(self,rel): return read_text(self.root,rel)
    def search(self,query,limit=5):
        q=set(tokens(query))
        if not q:return []
        hits=[]
        current=set(self.files())
        self._cache={k:v for k,v in self._cache.items() if k in current}
        for rel in sorted(current):
            try:
                f=validate_file(self.root,rel); info=f.stat()
                sig=(info.st_mtime_ns,info.st_size,getattr(info,'st_ino',0))
                cached=self._cache.get(rel)
                if cached and cached[0]==sig and time.monotonic()-cached[1]<30:
                    chunks=cached[2]
                else:
                    content=self.read(rel);lines=content.splitlines();chunks=[]
                    for start in range(0,min(len(lines),600),8):
                        chunk='\n'.join(lines[start:start+12])[:1600]
                        chunks.append((start+1,min(start+12,len(lines)),chunk,Counter(tokens(chunk))))
                    self._cache[rel]=(sig,time.monotonic(),chunks)
            except (PolicyError,OSError):continue
            label=Counter(tokens(rel))
            for begin,end,chunk,words in chunks:
                overlap=q & set(words)
                if not overlap:continue
                score=sum(1+math.log1p(words[t]) for t in overlap)+0.4*sum(label[t]>0 for t in q)
                hits.append(Hit(rel,begin,end,chunk,score))
        hits.sort(key=lambda h:(-h.score,h.path,h.start))
        return hits[:min(max(1,limit),8)]

class Registry:
    def __init__(self,root):
        self.root=Path(root)
        self._cache={}
        if not self.root.is_dir() or is_link(self.root): raise PolicyError("Workspace registry unavailable")
    def projects(self):
        out=[]
        for p in sorted(self.root.iterdir()):
            try:
                project_name(p.name)
                if p.is_dir() and not is_link(p):out.append(p.name)
            except PolicyError:pass
        return out[:30]
    def get(self,name):
        project_name(name)
        p=safe_path(self.root,name)
        if not p.is_dir():raise PolicyError("Unknown project")
        previous=self._cache.get(name)
        if previous is None or previous.root!=p: self._cache[name]=Workspace(p)
        return self._cache[name]


