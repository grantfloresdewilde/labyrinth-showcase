"""Bounded, opt-in text evidence for a narrowly scoped local classification pilot."""
import os, stat
from pathlib import Path
import labyrinth as L
TEXT_TYPES={'txt','md','csv','log'}
MAX_BYTES=8192
MAX_FILES=3

def excerpts(root,folder,sample):
    result=[]
    for name in sample:
        if len(result)>=MAX_FILES:break
        if L.ext(name) not in TEXT_TYPES or not L.allowed(name):continue
        # Defensive name filter, not a guarantee that the text is non-sensitive.
        if any(x in name.casefold() for x in ('password','credential','secret','token','private','license','personal')):continue
        rel=folder+'/'+name if folder else name
        try:
            p=L.safe(Path(root),rel);s=p.lstat()
            if not stat.S_ISREG(s.st_mode) or L.linked(s):continue
            with p.open('rb') as f:
                before=os.fstat(f.fileno())
                if before.st_size!=s.st_size or before.st_mtime_ns!=s.st_mtime_ns:continue
                raw=f.read(MAX_BYTES);after=os.fstat(f.fileno())
            end=p.lstat()
            if L.linked(end) or (s.st_size,s.st_mtime_ns)!=(after.st_size,after.st_mtime_ns) or (s.st_size,s.st_mtime_ns,s.st_ctime_ns)!=(end.st_size,end.st_mtime_ns,end.st_ctime_ns):continue
            if b'\x00' in raw:continue
            text=raw.decode('utf-8-sig',errors='replace')
            if text.count('\ufffd')>max(1,len(text)//100):continue
            result.append({'name':name,'excerpt':text[:4000]})
        except (OSError,ValueError):continue
    return result
