"""Create consistent local backup of the derived index, including reviewed tags."""
import argparse,sqlite3
from pathlib import Path
from contextlib import closing
from datetime import datetime
import collections_index as C
import labyrinth as L

def backup(index):
    index=Path(index).resolve()
    if not index.exists():print('No existing collection index to back up.');return None
    out=index.parent/'backups'/('collections_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.sqlite3');out.parent.mkdir(parents=True,exist_ok=True)
    with closing(L.rodb(index)) as d,closing(sqlite3.connect(out)) as w:
        d.backup(w,pages=1024,sleep=.05)
        if w.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Backup integrity check failed')
    print('Index backup:',out);return out
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--index',type=Path,default=C.DEFAULT_INDEX);backup(p.parse_args().index)
