"""Fixed isolated provider worker. No application configuration or DB imports."""
import csv
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

# -I excludes cwd/user modules. Only this trusted installed source tree is added.
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from app.understanding.limits import _resource_limits


def ocr(image,config,root):
    data=io.BytesIO();image.save(data,format='PNG')
    bridge=Path(__file__).with_name('tesseract_bridge.py')
    if config['wsl_distribution']:
        # Drive path conversion is deterministic; never a shell command.
        resolved=bridge.resolve();linux='/mnt/'+resolved.drive[0].lower()+resolved.as_posix()[2:]
        command=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d',config['wsl_distribution'],'--exec','/usr/bin/python3',linux,
            config['tesseract'],config['tessdata'],'6']
    else:
        command=[config['tesseract'],str(root/'page.png'),'stdout','--tessdata-dir',config['tessdata'],
            '-l','eng','--psm','6','tsv']
    (root/'page.png').write_bytes(data.getvalue())
    with (root/'page.png').open('rb') as source, (root/'ocr.tsv').open('wb') as destination:
        process=subprocess.Popen(command,stdin=source,
            stdout=destination,stderr=subprocess.DEVNULL,env={**os.environ,'OMP_THREAD_LIMIT':'1'})
        try:
            deadline=time.monotonic()+12
            while process.poll() is None:
                if time.monotonic()>deadline:raise TimeoutError
                if (root/'ocr.tsv').stat().st_size>2*1024*1024:raise ValueError('OCR_SIZE')
                time.sleep(.02)
        finally:
            if process.poll() is None:process.kill();process.wait()
    if process.returncode or (root/'ocr.tsv').stat().st_size>2*1024*1024:raise ValueError('OCR_RESULT')
    # Tesseract TSV has literal text, not CSV quoting. A recognized quote must
    # never absorb later records and inflate orientation/quality scoring.
    rows=list(csv.DictReader(io.StringIO((root/'ocr.tsv').read_text(encoding='utf-8')),delimiter='\t',quoting=csv.QUOTE_NONE))
    if any(None in r or any(v is None for v in r.values()) for r in rows):raise ValueError('OCR_TSV')
    return [r for r in rows if r.get('level')=='5' and r.get('text','').strip()]


def provenance(config):
    import hashlib
    from importlib.metadata import version
    if config['wsl_distribution']:
        bridge=Path(__file__).with_name('tesseract_bridge.py').resolve()
        linux='/mnt/'+bridge.drive[0].lower()+bridge.as_posix()[2:]
        cmd=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d',config['wsl_distribution'],'--exec','/usr/bin/python3',linux,config['tesseract'],config['tessdata'],'VERSION']
        result=subprocess.run(cmd,capture_output=True,timeout=7,check=True).stdout.decode('ascii')
    else:
        raw=subprocess.run([config['tesseract'],'--version'],capture_output=True,timeout=5,check=True).stdout
        match=re.match(rb'tesseract (5\.[0-9]+\.[0-9]+)',raw)
        model=Path(config['tessdata'])/'eng.traineddata'
        if not match or model.stat().st_size>20*1024*1024:raise ValueError('OCR_PROVENANCE')
        result=match[1].decode()+':'+hashlib.sha256(model.read_bytes()).hexdigest()[:12]
    if not re.fullmatch(r'5\.\d+\.\d+:[a-f0-9]{12}',result):raise ValueError('OCR_PROVENANCE')
    return 'PDFIUM'+version('pypdfium2')+'-TESS'+result+'-P1'


def source_box(box,width,height,rotation,skew):
    # PIL rotation is counterclockwise, expand=False for deskew. Invert both
    # transforms; clip to canonical page viewport, never derivative coordinates.
    import math
    rw,rh=(height,width) if rotation in (90,270) else (width,height)
    points=[]
    for x,y in ((box[0],box[1]),(box[2],box[1]),(box[2],box[3]),(box[0],box[3])):
        a=math.radians(-skew);dx=x-rw/2;dy=y-rh/2
        x=math.cos(a)*dx+math.sin(a)*dy+rw/2;y=-math.sin(a)*dx+math.cos(a)*dy+rh/2
        if rotation==90:x,y=width-y,x
        elif rotation==180:x,y=width-x,height-y
        elif rotation==270:x,y=y,height-x
        points.append((min(1,max(0,x/width)),min(1,max(0,y/height))))
    return min(x for x,y in points),min(y for x,y in points),max(x for x,y in points),max(y for x,y in points)


def image_lines(image,number,config,root,deadline):
    from PIL import Image,ImageOps
    from app.understanding.extraction import TextLine
    from app.understanding.contract import Page
    width,height=image.size
    if width*height>25_000_000 or max(width,height)>20_000:raise MemoryError
    image.thumbnail((2400,2400))
    image=ImageOps.exif_transpose(image).convert('RGB')
    scale=min(1,2400/max(image.size))
    if scale<1:image=image.resize((max(1,int(image.width*scale)),max(1,int(image.height*scale))))
    # Source normalized coordinates remain invariant under uniform downsampling.
    width,height=image.size
    best=None
    for rotation in (0,90,180,270):
        if time.monotonic()>deadline:raise TimeoutError
        rotated=image.rotate(rotation,expand=True)
        rows=ocr(rotated,config,root)
        score=sum(len(r['text'])*max(0,float(r['conf'])) for r in rows if re.search('[A-Za-z0-9]',r['text']))
        if best is None or score>best[0]:best=(score,rotation,rows,rotated)
    _,rotation,rows,rotated=best
    # Small bounded projection search corrects common skew without provider
    # commands. Only accept improvement; retain the inverse transform.
    small=ImageOps.autocontrast(rotated.convert('L'));small.thumbnail((500,500))
    def alignment(im):
        pix=im.load();w,h=im.size;return sum(sum(pix[x,y]<150 for x in range(w))**2 for y in range(h))
    scores=[(alignment(small.rotate(a/2,fillcolor=255)),a/2) for a in range(-12,13)]
    skew=max(scores)[1]
    if skew:
        rows=ocr(rotated.rotate(skew,resample=Image.Resampling.BICUBIC,fillcolor='white'),config,root)
    groups={}
    for r in rows:groups.setdefault((r['block_num'],r['par_num'],r['line_num']),[]).append(r)
    lines=[]
    for group in groups.values():
        words=[];scores=[];source_boxes=[]
        for r in group:
            x,y,w,h=(int(r[k]) for k in ('left','top','width','height'))
            box=source_box((x,y,x+w,y+h),width,height,rotation,skew)
            if box[0]>=box[2] or box[1]>=box[3]:continue
            rw,rh=rotated.size
            words.append((r['text'],(x/rw,y/rh,(x+w)/rw,(y+h)/rh)))
            source_boxes.append(box);scores.append(max(0,float(r['conf']))/100)
        if words:
            box=(min(b[0] for b in source_boxes),min(b[1] for b in source_boxes),max(b[2] for b in source_boxes),max(b[3] for b in source_boxes))
            flow=(min(b[0] for t,b in words),min(b[1] for t,b in words),max(b[2] for t,b in words),max(b[3] for t,b in words))
            lines.append(TextLine(number,' '.join(t for t,b in words),box,sum(scores)/len(scores),tuple(words),tuple(scores),flow))
    problem='UNREADABLE' if not lines else 'PARTIALLY_UNREADABLE' if any(l.score<.65 for l in lines) else 'NONE'
    return lines,Page(number=number,method='OCR',rotation=rotation,skew=skew,problem=problem)


def pdf_lines(page,number):
    from app.understanding.extraction import TextLine
    width,height=page.get_size()
    # Character boxes use PDF canvas coordinates. Nonzero crop/media origins
    # require a view transform; render that viewport instead of returning
    # incorrectly shifted/clipped embedded-text evidence.
    if any(abs(a-b)>0.001 for a,b in zip(page.get_bbox(),(0,0,width,height))):return []
    text=page.get_textpage();groups=[];current=[]
    try:
        count=text.count_chars()
        if count>100_000:raise MemoryError
        for i in range(count):
            char=text.get_text_range(i,1)
            if char in ('\r','\n'):
                if current:groups.append(current);current=[]
            elif char:
                x,y,r,b=text.get_charbox(i);current.append((char,(x/width,1-b/height,r/width,1-y/height)))
        if current:groups.append(current)
    finally:text.close()
    result=[]
    for group in groups:
        value=''.join(c for c,b in group).strip()
        if not value:continue
        box=(max(0,min(b[0] for c,b in group)),max(0,min(b[1] for c,b in group)),min(1,max(b[2] for c,b in group)),min(1,max(b[3] for c,b in group)))
        words=[];full=''.join(c for c,b in group)
        for m in re.finditer(r'\S+',full):
            bs=[b for c,b in group[m.start():m.end()]]
            words.append((m[0],(min(b[0] for b in bs),min(b[1] for b in bs),max(b[2] for b in bs),max(b[3] for b in bs))))
        if box[0]<box[2] and box[1]<box[3]:result.append(TextLine(number,value,box,1,tuple(words)))
    return result


def main():
    _resource_limits()
    from PIL import Image,ImageFile
    Image.MAX_IMAGE_PIXELS=25_000_000;ImageFile.LOAD_TRUNCATED_IMAGES=False
    from app.understanding.contract import Page,failure
    from app.understanding.extraction import extract
    root=Path(sys.argv[1]);mime=sys.argv[2];config=json.loads((root/'config.json').read_text())
    deadline=time.monotonic()+min(110,config['wall_seconds']-1)
    lines=[];pages=[]
    try:
        if mime=='application/pdf':
            import pypdfium2 as pdfium
            document=pdfium.PdfDocument(str(root/'source'))
            try:
                if not 1<=len(document)<=20:raise MemoryError
                for i in range(len(document)):
                    page=document[i]
                    try:
                        digital=pdf_lines(page,i+1)
                        if sum(len(l.text) for l in digital)>50 and page.get_rotation()==0:
                            lines.extend(digital);pages.append(Page(number=i+1,method='DIGITAL_TEXT'))
                        else:
                            width,height=page.get_size();scale=min(2, (8_000_000/(width*height))**.5)
                            bitmap=page.render(scale=scale)
                            try:l,p=image_lines(bitmap.to_pil(),i+1,config,root,deadline)
                            finally:bitmap.close()
                            lines.extend(l);pages.append(p)
                    finally:page.close()
            finally:document.close()
        elif mime in ('image/png','image/jpeg'):
            with Image.open(root/'source') as image:l,p=image_lines(image,1,config,root,deadline)
            lines.extend(l);pages.append(p)
        else:
            raise ValueError('UNSUPPORTED')
        result=extract(lines,pages,provider=provenance(config))
    except MemoryError:result=failure('RESOURCE_LIMIT',outcome='NEEDS_REVIEW')
    except TimeoutError:result=failure('PROVIDER_TIMEOUT')
    except Exception:result=failure('PROVIDER_ERROR')
    (root/'result.json').write_text(result.model_dump_json(),encoding='utf-8')
    return 0


if __name__=='__main__':raise SystemExit(main())
