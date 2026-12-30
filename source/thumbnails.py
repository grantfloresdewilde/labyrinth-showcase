"""Optional bounded in-memory thumbnails. No persistent thumbnail copies or source archive writes."""
import io, os, threading, warnings
from collections import OrderedDict
from pathlib import Path
try:
    from PIL import Image, ImageOps
except ImportError:
    Image=ImageOps=None
MAX_SOURCE=20_000_000
MAX_PIXELS=24_000_000
MAX_CACHE=32_000_000
MAX_ENTRIES=512
FORMATS={'JPEG','PNG','GIF','WEBP'}
class Busy(Exception):pass

def available():return Image is not None

class Cache:
    def __init__(self,max_bytes=MAX_CACHE,max_entries=MAX_ENTRIES):
        self.max_bytes=max_bytes;self.max_entries=max_entries;self.data=OrderedDict();self.bytes=0;self.lock=threading.Lock();self.slots=threading.BoundedSemaphore(2)
    def get(self,p,s):
        if not available() or s.st_size>MAX_SOURCE:raise ValueError('Thumbnail unavailable')
        key=(str(p),s.st_size,s.st_mtime_ns,s.st_ctime_ns)
        with self.lock:
            if key in self.data:self.data.move_to_end(key);return self.data[key]
        if not self.slots.acquire(blocking=False):raise Busy('Thumbnail workers busy')
        try:
            with Path(p).open('rb') as f:
                before=os.fstat(f.fileno())
                if before.st_size!=s.st_size or before.st_mtime_ns!=s.st_mtime_ns:raise ValueError('File changed')
                # Read only the bounded file. Avoid repeated network seeks during decoding.
                raw=f.read(MAX_SOURCE+1)
                after=os.fstat(f.fileno())
                if len(raw)!=s.st_size or after.st_mtime_ns!=before.st_mtime_ns or after.st_size!=before.st_size:raise ValueError('File changed')
            with warnings.catch_warnings():
                warnings.simplefilter('error',Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw),formats=list(FORMATS)) as im:
                    if im.width*im.height>MAX_PIXELS:raise ValueError('Image too large to decode safely')
                    # First frame only, remove metadata and correct camera orientation.
                    im.thumbnail((480,480));im=ImageOps.exif_transpose(im).convert('RGB');out=io.BytesIO();im.save(out,format='JPEG',quality=78);data=out.getvalue()
            check=Path(p).lstat()
            if (check.st_size,check.st_mtime_ns,check.st_ctime_ns)!=(s.st_size,s.st_mtime_ns,s.st_ctime_ns):raise ValueError('File changed')
            with self.lock:
                if len(data)<=self.max_bytes and self.max_entries>0:
                    old=self.data.pop(key,None)
                    if old is not None:self.bytes-=len(old)
                    self.data[key]=data;self.bytes+=len(data)
                    while self.bytes>self.max_bytes or len(self.data)>self.max_entries:
                        _,v=self.data.popitem(last=False);self.bytes-=len(v)
            return data
        finally:self.slots.release()
