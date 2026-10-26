"""Fixed stdlib bridge for explicit isolated WSL test OCR. No shell/DB/env secrets.

Native deployments call Tesseract directly; this bridge does not install a service.
Inputs are PNG bytes only. Resource limits survive loss of the Windows parent.
"""
import os
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    if not sys.platform.startswith('linux'):return 1
    import resource
    resource.setrlimit(resource.RLIMIT_AS,(256*1024*1024,)*2)
    resource.setrlimit(resource.RLIMIT_CPU,(6,6))
    resource.setrlimit(resource.RLIMIT_FSIZE,(2*1024*1024,)*2)
    binary,data,mode=sys.argv[1:]
    if mode=='VERSION':
        r=subprocess.run([binary,'--version'],env={'PATH':'/usr/bin:/bin','LD_LIBRARY_PATH':str(Path(binary).parent.parent/'lib/x86_64-linux-gnu')},capture_output=True,timeout=5)
        match=re.match(rb'tesseract (5\.[0-9]+\.[0-9]+)',r.stdout)
        model=Path(data)/'eng.traineddata'
        if r.returncode or not match or model.stat().st_size>20*1024*1024:return 1
        sys.stdout.write(match[1].decode()+':'+hashlib.sha256(model.read_bytes()).hexdigest()[:12]);return 0
    source=sys.stdin.buffer.read(12*1024*1024+1)
    if len(source)>12*1024*1024:return 1
    with tempfile.TemporaryDirectory(prefix='ap-ocr-') as directory:
        root=Path(directory);(root/'source.png').write_bytes(source)
        env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','OMP_THREAD_LIMIT':'1',
            'TESSDATA_PREFIX':data,'LD_LIBRARY_PATH':str(Path(binary).parent.parent/'lib/x86_64-linux-gnu')}
        with (root/'result').open('wb') as output:
            r=subprocess.run([binary,str(root/'source.png'),'stdout','-l','eng','--psm',mode,'tsv'],
                env=env,stdout=output,stderr=subprocess.DEVNULL,timeout=10)
        result=(root/'result').read_bytes()
        if r.returncode or len(result)>2*1024*1024:return 1
        sys.stdout.buffer.write(result)
    return 0


if __name__=='__main__':raise SystemExit(main())
