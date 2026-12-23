"""Same-origin reader for JSProBasket. Uploaded documents are temporary only."""
import reader_universal
import os, json, re, subprocess, tempfile, threading, time, gzip
from functools import lru_cache
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from reader_guard import MAX_BYTES, MAX_OUTPUT, READER_SECONDS, Rejected, Limiter, client_key, read_length, read_body, validate_file, prepare_image
from reader_formats import normalize_document, deskew, perspective_rows, photographed_table_retry
ROOT=Path(__file__).resolve().parent
BUILD='60-free-memory'
COMMIT=os.getenv('RENDER_GIT_COMMIT','local')[:7]
MAX=MAX_BYTES
SLOTS=threading.BoundedSemaphore(1)
LIMITER=Limiter()
CLOCK=threading.local()
HOSTED=os.getenv('RENDER','').lower()=='true'
os.environ.setdefault('OMP_THREAD_LIMIT','1')
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
os.environ.setdefault('OPENCV_IO_MAX_IMAGE_PIXELS','24000000')

def run(args, timeout=40):
    left=getattr(CLOCK,'deadline',time.monotonic()+timeout)-time.monotonic()
    if left<=0:raise subprocess.TimeoutExpired(args,timeout)
    p=subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=min(timeout,left), env={**os.environ,'OMP_THREAD_LIMIT':'1','OPENBLAS_NUM_THREADS':'1'})
    if len(p.stdout)>MAX_OUTPUT:raise ValueError('Extracted document is too large.')
    if p.returncode: raise ValueError('Document reader could not process this file. Check its format and try again.')
    return p.stdout.decode('utf-8','replace')

@lru_cache(maxsize=3)
def compressed_shell(data):
    return gzip.compress(data, compresslevel=5, mtime=0)

def accepts_gzip(header):
    for part in header.lower().split(','):
        name,*params=part.strip().split(';')
        if name.strip()!='gzip':continue
        quality=1.0
        for p in params:
            if p.strip().startswith('q='):
                try:quality=float(p.strip()[2:])
                except ValueError:quality=0
        return quality>0
    return False

def ocr_candidate_rank(text):
    """Prefer whole, internally reconciled candidates; never merge guesses across reads."""
    normalized=normalize_document(text)
    if normalized.startswith('JSP_GAME44 '):
        try:
            model=json.loads(normalized.split('\n',1)[0][11:])
            if model.get('importFormat')=='college':
                teams=model['teams']
                keys=('m2','a2','m3','a3','mf','af')
                complete=all(all(t['total'].get(k) is not None and all(p.get(k) is not None for p in t['players']) and sum(p[k] for p in t['players'])==t['total'][k] for k in keys) and all(p.get('pts') is not None for p in t['players']) and sum(p['pts'] for p in t['players'])==t['score'] for t in teams)
                if complete and model.get('quarters'):
                    n=2 if model.get('periodType')=='halves' else 4
                    target=200+25*max(0,len(model['quarters'])-n)
                    for t in teams:
                        minutes=[p.get('min','') for p in t['players']]
                        if all(re.fullmatch(r'\d{1,2}:00',v) for v in minutes):
                            active=[int(v.split(':')[0]) for v in minutes if v!='00:00']
                            if abs(sum(active)-target)>max(1,(len(active)+1)/2):complete=False
                return (3 if complete else 2,sum(len(t['players']) for t in teams),sum(v is not None for t in teams for p in t['players'] for v in p.values()))
            return (3,sum(len(t['players']) for t in model['teams']),0)
        except (ValueError,KeyError,TypeError):return (0,0,0)
    if normalized.startswith('JSP_WARNING44 '):return (0,0,0)
    pattern=re.compile(r'^\s*(.*?)\s+(\d{1,3}:[0-5]\d)\s+(\d+)\s+(\d+)\s*/\s*(\d+)\s+[\d.,]+%?\s+(\d+)\s*/\s*(\d+)\s+[\d.,]+%?\s+(\d+)\s*/\s*(\d+)\s+[\d.,]+%?',re.M)
    valid=0;bad=0;totals=[];partial=[];groups=[]
    for m in pattern.finditer(normalized):
        label=m[1].strip()
        pts,m2,a2,m3,a3,mf,af=map(int,m.groups()[2:])
        if m2>a2 or m3>a3 or mf>af or pts!=2*m2+3*m3+mf:bad+=1;continue
        if re.search(r'\btotal(?:es|s)?\b',label,re.I):
            if int(m[2].split(':')[0])>=200:
                totals.append((pts,m2,a2,m3,a3,mf,af));groups.append(partial);partial=[]
        elif re.match(r'^\d+\s',label):
            valid+=1;partial.append((pts,m2,a2,m3,a3,mf,af))
    if len(totals)==2 and len(groups)==2 and not partial and all(len(g)>=5 for g in groups):
        matched=all(tuple(map(sum,zip(*g)))==t for g,t in zip(groups,totals))
        return (3 if matched and not bad else 2,valid,-bad)
    return (1 if valid else 0,valid,-bad)

def photo_ocr(path, original_jpeg=None, source_image=None):
    # Remove printed table borders only when long horizontal AND vertical rules exist.
    # Keeps original file unmodified; no guessing or filling missing cells.
    import cv2
    im=cv2.imread(str(path),cv2.IMREAD_GRAYSCALE)
    if im is None: raise ValueError('Image format not supported. Use JPG or PNG.')
    h,w=im.shape
    scale=min(1,3600/max(w,h))
    if scale<1: im=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    cv2.setNumThreads(1)
    perspective_candidate=None
    started=time.monotonic()
    try:
        corrected=perspective_rows(im)
        if corrected is not None:
            corrected_path=path.parent/(path.stem+'-perspective.png')
            cv2.imwrite(str(corrected_path),corrected)
            perspective_candidate=run(['tesseract',str(corrected_path),'stdout','-l','eng','--psm','6','-c','preserve_interword_spaces=1'],26)
            if ocr_candidate_rank(perspective_candidate)[0]>=3:return perspective_candidate
    except (subprocess.TimeoutExpired,ValueError,OSError,cv2.error):
        pass
    table_candidates=[]
    # Alternative photographed-table pass, budgeted separately from general/grid OCR.
    paper_im=im
    if original_jpeg is not None:
        # A JPEG's luminance channel retains the printed glyph edges without RGB conversion.
        native_path=path.parent/(path.stem+'-luma.png')
        prepare_image(original_jpeg,native_path,native_luma=True)
        native=cv2.imread(str(native_path),cv2.IMREAD_GRAYSCALE)
        if native is not None:paper_im=native
    # Try locally normalized luminance on oblique paper tables before spending
    # the remaining OCR budget on other variants. Retain imperfect candidates.
    if getattr(CLOCK,'deadline',started+READER_SECONDS)-time.monotonic()>24:
        try:
            improved=photographed_table_retry(im,illumination=True)
            if improved is not None:
                retry_path=path.parent/(path.stem+'-paper-illumination.png')
                cv2.imwrite(str(retry_path),improved)
                candidate=run(['tesseract',str(retry_path),'stdout','-l','eng','--psm','6','-c','preserve_interword_spaces=1'],20)
                if normalize_document(candidate).startswith('JSP_GAME44 '):
                    table_candidates.append(candidate)
                    if ocr_candidate_rank(candidate)[0]>=3:return candidate
        except (subprocess.TimeoutExpired,ValueError,OSError,cv2.error):
            pass
    if source_image is not None and getattr(CLOCK,'deadline',started+READER_SECONDS)-time.monotonic()>25:
        # Preserve color contrast before converting raster exports to grayscale.
        # Only photographed tables with the expected paper geometry use this retry.
        from PIL import Image, ImageOps, ImageEnhance
        import io, numpy as np
        try:
            with Image.open(io.BytesIO(source_image)) as img:
                rgb=ImageOps.exif_transpose(img)
                rgb.thumbnail((3600,3600),Image.Resampling.LANCZOS)
                rgba=rgb.convert('RGBA')
                base=Image.new('RGBA',rgba.size,'white')
                base.alpha_composite(rgba)
                contrast=np.asarray(ImageEnhance.Contrast(base.convert('RGB')).enhance(1.45).convert('L'))
            improved=photographed_table_retry(contrast,1.5,False)
            if improved is not None:
                retry_path=path.parent/(path.stem+'-paper-contrast.png')
                cv2.imwrite(str(retry_path),improved)
                candidate=run(['tesseract',str(retry_path),'stdout','-l','eng','--psm','6','-c','preserve_interword_spaces=1'],20)
                if ocr_candidate_rank(candidate)[0]>=3:return candidate
        except (subprocess.TimeoutExpired,ValueError,OSError,cv2.error):
            pass
    for scale,wide in ((1.75,False),(1.5,False),(1.8,True)):
        left=getattr(CLOCK,'deadline',started+READER_SECONDS)-time.monotonic()
        if left<12:break
        try:
            photo=photographed_table_retry(paper_im,scale,wide)
            if photo is None:break
            retry_path=path.parent/(path.stem+f'-paper-{scale}.png')
            cv2.imwrite(str(retry_path),photo)
            body=run(['tesseract',str(retry_path),'stdout','-l','eng','--psm','6','-c','preserve_interword_spaces=1'],min(19,left-2))
            if normalize_document(body).startswith('JSP_GAME44 '):
                table_candidates.append(body)
                if ocr_candidate_rank(body)[0]>=3:return body
        except (subprocess.TimeoutExpired,ValueError,OSError,cv2.error):
            pass
    # Grid-based university tables need an unaltered candidate too: a generic
    # line-removal pass can erase minus signs and shot separators.
    if getattr(CLOCK,'deadline',started+READER_SECONDS)-time.monotonic()>18:
        try:
            import numpy as np
            hh,ww=im.shape
            ink=cv2.adaptiveThreshold(im,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,31,11)
            vertical=cv2.morphologyEx(ink,cv2.MORPH_OPEN,np.ones((max(24,hh//30),1),np.uint8))
            horizontal=cv2.morphologyEx(ink,cv2.MORPH_OPEN,np.ones((1,max(35,ww//16)),np.uint8))
            if cv2.countNonZero(vertical)>hh*3 and cv2.countNonZero(horizontal)>ww*3:
                scale=min(2.,3000/max(im.shape))
                enhanced=cv2.divide(im,cv2.GaussianBlur(im,(0,0),25),scale=240)
                if scale>1:enhanced=cv2.resize(enhanced,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
                retry_path=path.parent/(path.stem+'-grid-original.png')
                cv2.imwrite(str(retry_path),enhanced)
                candidate=run(['tesseract',str(retry_path),'stdout','-l','eng','--psm','6','-c','preserve_interword_spaces=1'],16)
                if normalize_document(candidate).startswith('JSP_GAME44 '):
                    table_candidates.append(candidate)
                    if ocr_candidate_rank(candidate)[0]>=3:return candidate
        except (subprocess.TimeoutExpired,ValueError,OSError,cv2.error):
            pass
    if table_candidates and time.monotonic()-started>35:
        return max(table_candidates,key=ocr_candidate_rank)
    im=deskew(im)
    normalized=path.parent/(path.stem+'-normalized.png');cv2.imwrite(str(normalized),im);path=normalized
    h,w=im.shape
    # Prefer the grid-aware reader for FEB screenshots; bound its wall-clock budget.
    def grid_run(args, timeout=40):
        left=65-(time.monotonic()-started)
        if left<=0:raise subprocess.TimeoutExpired(args,65)
        return run(args,max(1,min(timeout,left)))
    grid_candidate=None
    try:
        from reader_grid import grid_text
        text=grid_text(im,path.parent,grid_run)
        if text:
            if ocr_candidate_rank(text)[0]>=3:return text
            grid_candidate=text
    except (subprocess.TimeoutExpired,ValueError,OSError,cv2.error):
        pass
    bw=cv2.threshold(im,0,255,cv2.THRESH_BINARY_INV|cv2.THRESH_OTSU)[1]
    horiz=cv2.morphologyEx(bw,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(max(35,w//35),1)))
    vert=cv2.morphologyEx(bw,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,max(35,h//65))))
    if cv2.countNonZero(horiz)>w*4 and cv2.countNonZero(vert)>h:
        bw=cv2.bitwise_and(bw,cv2.bitwise_not(cv2.bitwise_or(horiz,vert)))
        cleaned=path.parent/(path.stem+'-clean.png');cv2.imwrite(str(cleaned),cv2.bitwise_not(bw));path=cleaned
    candidates=[c for c in (perspective_candidate,grid_candidate,*table_candidates) if c]
    try:
        candidates.append(run(['tesseract',str(path),'stdout','-l','eng','--psm','6','-c','preserve_interword_spaces=1'],max(8,min(24,70-int(time.monotonic()-started)))))
    except (subprocess.TimeoutExpired,ValueError):
        if not candidates:raise
    best=max(candidates,key=ocr_candidate_rank)
    left=getattr(CLOCK,'deadline',time.monotonic()+15)-time.monotonic()
    if ocr_candidate_rank(best)[0]<3 and left>15:
        try:
            alternate=run(['tesseract',str(normalized),'stdout','-l','eng','--psm','4','-c','preserve_interword_spaces=1'],min(18,left-2))
            if ocr_candidate_rank(alternate)>ocr_candidate_rank(best):best=alternate
        except (subprocess.TimeoutExpired,ValueError):pass
    return best

def fallback(text,get_words):
    """Run the universal reader only when no existing reader found rows."""
    if text.startswith(('JSP_GAME44 ','JSP_WARNING44 PARTIAL','JSP_WARNING44 MULTIPLE')) or ocr_candidate_rank(text)[0]>0:return text
    try:return reader_universal.apply(text,get_words()) or text
    except (subprocess.TimeoutExpired,ValueError,OSError,KeyError):return text

def image_words(path,page=0):
    return reader_universal.tsv_words(run(['tesseract',str(path),'stdout','-l','eng+spa','--psm','6','tsv'],20),page)

def recognize(data,ctype):
    with tempfile.TemporaryDirectory(prefix='jsp-') as td:
        folder=Path(td)
        kind=validate_file(data,ctype)
        if kind=='pdf':
            path=folder/'box.pdf';path.write_bytes(data)
            info=run(['pdfinfo',str(path)],8);m=re.search(r'^Pages:\s+(\d+)',info,re.M)
            if not m: raise ValueError('Could not determine PDF page count.')
            pages=int(m.group(1))
            if pages<1 or pages>10: raise ValueError('PDF contains more than 10 pages. Upload the pages for one match only.')
            full=run(['pdftotext','-layout',str(path),'-'],12)
            texts=full.split('\f')[:pages];texts+=['']*(pages-len(texts))
            scanned=[i for i,t in enumerate(texts,1) if len(re.findall(r'\w+',t))<15 or (len(re.findall(r'\w+',t))<90 and re.search(r'\b(?:box\s*score|estad[ií]sticas\s+del\s+partido|game\s+statistics)\b',t,re.I) and not re.search(r'\b\d{1,3}:[0-5]\d\b',t))]
            # Blank pages can appear after a digitally generated box score. Never OCR them.
            used_ocr=0
            for i in scanned:
                stem=folder/f'page{i}'
                run(['pdftoppm','-f',str(i),'-l',str(i),'-scale-to','3400','-png','-singlefile',str(path),str(stem)],15)
                import cv2
                image=cv2.imread(str(stem.with_suffix('.png')),cv2.IMREAD_GRAYSCALE)
                if image is None: raise ValueError('Could not render PDF page.')
                if cv2.countNonZero(cv2.threshold(image,234,255,cv2.THRESH_BINARY_INV)[1])<=8: continue
                if used_ocr>=2: raise ValueError('More than two scanned pages. Upload one or two pages at a time.')
                texts[i-1]=photo_ocr(stem.with_suffix('.png'));used_ocr+=1
            raw='\f'.join(texts)
            if len(raw.encode('utf-8'))>MAX_OUTPUT:raise ValueError('Extracted document is too large.')
            def words():
                if not used_ocr:return reader_universal.pdf_words(run(['pdftotext','-bbox',str(path),'-'],12))
                return [w for i in scanned[:2] if (folder/f'page{i}.png').exists() for w in image_words(folder/f'page{i}.png',i)]
            return {'text':fallback(normalize_document(raw),words),'method':'ocr' if used_ocr else 'digital_pdf'}
        path=folder/'image.png';prepare_image(data,path)
        try:
            model=json.loads(run(['python3',str(ROOT/'ncaa_photo.py'),str(path)],75))
            if model:return {'text':'JSP_GAME44 '+json.dumps(model,ensure_ascii=False),'method':'ocr'}
        except Exception:pass  # previous readers still run
        text=normalize_document(photo_ocr(path, data if kind=='jpeg' else None, data))
        return {'text':fallback(text,lambda:image_words(path)),'method':'ocr'}

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        super().setup()
    def log_message(self,format,*args): pass # no filenames/content or IPs logged
    def reply(self,status,data,ctype='application/json'):
        if isinstance(data,dict): data=json.dumps(data,ensure_ascii=False).encode()
        compressed=status==200 and ctype.startswith('text/html') and accepts_gzip(self.headers.get('Accept-Encoding',''))
        if compressed:data=compressed_shell(data)
        self.send_response(status)
        if ctype.startswith('text/html'):self.send_header('Vary','Accept-Encoding')
        if compressed:self.send_header('Content-Encoding','gzip')
        self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)));self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Referrer-Policy','strict-origin-when-cross-origin');self.send_header('Cross-Origin-Resource-Policy','same-origin');self.send_header('Connection','close');self.close_connection=True
        if status in (429,503):self.send_header('Retry-After','60' if status==503 else '600')
        self.send_header('Cache-Control','no-store' if ctype=='application/json' else 'no-cache');self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        route=urlsplit(self.path).path
        if route=='/api/health':return self.reply(200,{'ok':True,'reader':'56.0','build':BUILD,'commit':COMMIT,'max_upload_mb':20})
        routes={'/scan':('index.html','text/html; charset=utf-8'),'/':('index.html','text/html; charset=utf-8'),'/index.html':('index.html','text/html; charset=utf-8'),'/sw.js':('sw.js','application/javascript'),'/manifest.webmanifest':('manifest.webmanifest','application/manifest+json'),'/icon-192.png':('icon-192.png','image/png'),'/icon-512.png':('icon-512.png','image/png')}
        if route not in routes:return self.reply(404,{'error':'Not found'})
        name,ctype=routes[route];data=(ROOT/name).read_bytes()
        if name=='sw.js':
            data=data.replace(b'jsprobasket-v55-game-formats',b'jsprobasket-v60-flexible-college')
            data=data.replace(b'fetch(e.request).catch',b"fetch(e.request,{cache:'no-store'}).catch")
        if name=='index.html':
            data=data.replace(b"m.minutePrecision=m.importFormat==='college'?'whole':'exact'",b"m.minutePrecision=a.minutePrecision==='exact'?'exact':m.importFormat==='college'?'whole':'exact'")
            data=data.replace(b"rounded:m?.importFormat==='college'||m?.minutePrecision==='whole'",b"rounded:m?.minutePrecision==='whole'||(m?.importFormat==='college'&&m?.minutePrecision!=='exact')")
            data=data.replace(b'window.JSP_NATIVE_READER = false;',b'window.JSP_NATIVE_READER = true;',1)
            data=data.replace(b'SMART RECOGNITION \xc2\xb7 V19',b'SMART RECOGNITION \xc2\xb7 V48.0')
            data=data.replace(b"fetch('/api/recognize',{method:'POST'",b"fetch('/api/recognize/58',{method:'POST',cache:'no-store'",1)
            data=data.replace(b'return result.text}\nasync function handle',b"window.JSP_ACTIVE_READER=typeof result.reader==='string'?result.reader:'';return result.text}\nasync function handle",1)
            data=data.replace(b'Processed in your browser',b'Processed by the hosted reader').replace(b'Procesado en tu navegador',b'Procesado por el lector alojado')
            patch="<script>\n(function(){\nconst priorParse=parse;\nparse=function(text){\nconst partial=[],clean=String(text).split('\\n').filter(line=>{\nif(!line.startsWith('JSP_PARTIAL '))return true;\ntry{partial.push(JSON.parse(line.slice(12)))}catch(e){}return false\n}).join('\\n');\nconst m=priorParse(clean);\nfor(const p of partial){\nconst t=m.teams[p.team];\nif(!t||!p.name||t.players.some(x=>(p.number!=null&&x.number===p.number)||x.name===p.name))continue;\ndelete p.team;t.players.push(p);\nm.warnings.push(fast18('Incomplete OCR row — review: ','Fila OCR incompleta — revisar: ')+p.name)\n}\nreturn m;\n};\nconst priorIssues=rowIssues11;\nrowIssues11=function(p){\nconst out=priorIssues(p);\nfor(const k of ['m2','a2','m3','a3','mf','af','oreb','dreb','reb'])if(p[k]==null)out.push(k);\nif(['oreb','dreb','reb'].every(k=>Number.isFinite(p[k]))&&p.oreb+p.dreb!==p.reb)out.push('oreb','dreb','reb');\nreturn [...new Set(out)];\n};\nconst priorChecks23=refreshChecks;\nrefreshChecks=function(){\npriorChecks23();\nfor(const t of state.teams){\nfor(const [k,label] of [['m2','2PM'],['a2','2PA'],['m3','3PM'],['a3','3PA'],['mf','FTM'],['af','FTA']]){\nif(!Number.isFinite(t.total[k])||!t.players.length||!t.players.every(p=>Number.isFinite(p[k])))continue;\nconst sum=t.players.reduce((n,p)=>n+p[k],0);\nif(sum===t.total[k])continue;\nconst message=fast18('Player sum: ','Suma de jugadores: ')+sum+' · '+fast18('Printed team total: ','Total del acta: ')+t.total[k]+' · '+fast18('Review this shooting column against the source.','Comprueba esta columna de tiros con el original.');\n$('warnings').insertAdjacentHTML('beforeend','<div class=\"notice\"><strong>'+esc(t.name)+' · '+label+'</strong><p>'+esc(message)+'</p></div>');\n}\n}\n};\n\n})();\n</script>".encode('utf-8')
            # Insert only before the actual closing body, not HTML in a JS string.
            end=data.rfind(b'</body>')
            if end>=0:
                tag=f'<p style="text-align:center;font-size:11px;opacity:.6">Build {BUILD} · {COMMIT}</p>'.encode()
                data=data[:end]+tag+data[end:];end+=len(tag)
            if end>=0:
                scan_ui="<script>\n(function(){\n\"use strict\";\nconst originalFor=new WeakMap();\nlet current=null, firstCanvas=null, initialFile=null, firstCorners=null;\nconst renderPhoto=paintPreview;\npaintPreview=function(){\n  renderPhoto();\n  const file=originalUpload54, edited=$('readEdited54'), main=$('readPhoto');\n  if(!file||!edited||!main)return;\n  if(file!==initialFile||!firstCanvas){initialFile=file;firstCanvas=scanCanvas;firstCorners=corners?.map(p=>p.slice());}\n  const pointsChanged=()=>!!(corners&&corners.some((p,i)=>p.some((v,j)=>Math.abs(v-fullCorners()[i][j])>.02)));\n  const changed=()=>scanCanvas!==firstCanvas||!!(corners&&firstCorners&&corners.some((p,i)=>p.some((v,j)=>Math.abs(v-firstCorners[i][j])>.002)));\n  const reset=$('resetPhoto');\n  if(reset){const old=reset.onclick;reset.onclick=function(e){initialFile=null;return old?.call(this,e);};}\n  // Preserve the actual file, even if the second button is clicked without edits.\n  edited.onclick=()=>{\n    if(!changed()){main.click();return;}\n    let c=scanCanvas;\n    try{if(pointsChanged())c=rectify(c,corners);}\n    catch(e){failed19(e);return;}\n    c.toBlob(b=>{\n      if(!b||file!==originalUpload54||busy)return;\n      const copy=new File([b],'adjusted-boxscore.png',{type:'image/png'});\n      originalFor.set(copy,file);\n      scanClear();radarInit=false;originalHandle(copy);\n    },'image/png');\n  };\n};\nconst reading=nativeRead19;\nfunction describe(txt){\n  if(typeof txt!=='string')return null;\n  let m;\n  try{m=parse(txt);}catch{return null;}\n  if(!usable19(m))return null;\n  const college=m.importFormat==='college';\n  if(!college)return {m,rank:[1,0],college};\n  const shots=['m2','a2','m3','a3','mf','af'];\n  let failures=0;\n  for(const t of m.teams){\n    for(const k of [...shots,'pts']){\n      if(!Number.isInteger(t.total[k])||t.players.some(p=>!Number.isInteger(p[k]))||t.players.reduce((n,p)=>n+p[k],0)!==t.total[k])failures++;\n    }\n    const checks=minuteChecks55(m,t);\n    if(checks.badPlayer||checks.badTotal)failures++;\n  }\n  return {m,rank:[failures===0?2:1,-failures],college};\n}\nconst sameGame=(a,b)=>a&&b&&a.m.teams.every((t,i)=>t.score===b.m.teams[i].score&&teamKey15(t.name)===teamKey15(b.m.teams[i].name));\nnativeRead19=async function(file,signal){\n  const original=originalFor.get(file);\n  if(!original){const txt=await reading(file,signal);current={file,url:sourceURL,mode:'Original'};return txt;}\n  let first,err;\n  try{first=await reading(file,signal);}catch(e){err=e;}\n  const a=describe(first);\n  if(!signal.aborted&&(!a||!a.m.importFormat||(a.college&&a.rank[0]<2))){\n    try{\n      const second=await reading(original,signal);\n      const b=describe(second);\n      if(b&&(!a||(sameGame(a,b)&&b.rank[0]>a.rank[0]))){\n        current={file:original,url:sourceURL,mode:'Original after retry'};\n        return second;\n      }\n    }catch(e){if(!err)err=e;}\n  }\n  if(first==null)throw err||Error('Photo recognition did not return data.');\n  current={file:original,url:sourceURL,mode:'Adjusted'};\n  return first;\n};\n// Direct input keeps the encoded photo unchanged. The explicit preview option\n// still supports manual rotation, cropping, and contrast for photos that need it.\nconst withPreview=handle, previousHome=home13;\nlet previewRequested=false;\nfunction manualScanOption(){\n  const controls=$('drop')?.querySelector('.actions');\n  if(!controls||$('advancedPhoto58'))return;\n  const btn=document.createElement('button');btn.id='advancedPhoto58';\n  btn.type='button';btn.className='secondary';\n  btn.textContent=fast18('Preview or crop photo','Previsualizar o recortar foto');\n  btn.onclick=()=>{previewRequested=true;$('file').click();};\n  controls.append(btn);\n}\n$('upload').addEventListener('click',()=>{previewRequested=false;},true);\n$('camera').addEventListener('click',()=>{previewRequested=false;},true);\nhome13=function(){previousHome();manualScanOption();};\nmanualScanOption();\nhandle=function(f){\n  const advanced=previewRequested;previewRequested=false;\n  if(!f||busy)return;\n  if(advanced||!(/[.](?:jpg|jpeg|png|webp)$/i.test(f.name)||f.type.startsWith('image/')))return withPreview(f);\n  scanClear();demo13=false;activeSavedKey13=null;radarInit=false;\n  return originalHandle(f);\n};\nconst showReview=renderReview;\nrenderReview=function(){\n  showReview();\n  if(!current||current.url!==sourceURL||!current.file.type.startsWith('image/'))return;\n  const box=$('warnings');\n  const label=document.createElement('p');label.className='caption2';\n  label.textContent=fast18('Reader ','Lector ')+(window.JSP_ACTIVE_READER||'56.0')+' · '+fast18(current.mode,({Original:'Original',Adjusted:'Ajustada','Original after retry':'Original tras reintento'})[current.mode]);\n  if(validate().some(w=>!w.startsWith('Reconocimiento automático'))){\n    const button=document.createElement('button');button.type='button';button.className='secondary';\n    button.textContent=fast18('Re-scan original photo','Volver a escanear original');\n    button.onclick=()=>originalHandle(current.file);\n    label.append(' ',button);\n  }\n  box.prepend(label);\n};\n$('edit').onclick=renderReview;\n})();\n</script>".encode('utf-8')
                data=data[:end]+patch+scan_ui+data[end:]
                data=data.replace(b'nativeRead19(file,abort19.signal),115000',b'nativeRead19(file,abort19.signal),190000',1)
        return self.reply(200,data,ctype)
    def do_POST(self):
        if urlsplit(self.path).path not in ('/api/recognize','/api/recognize/58'):return self.reply(404,{'error':'Not found'})
        if self.headers.get('Sec-Fetch-Site')=='cross-site':
            return self.reply(403,{'error':'Cross-site recognition requests are not allowed.'})
        try:
            n=read_length(self.headers)
            ctype=self.headers.get('Content-Type','').split(';')[0].strip().lower()
            if ctype not in ('','application/octet-stream','application/pdf','image/png','image/jpeg','image/jpg','image/webp'):
                raise Rejected(415,'Use a JPG, PNG, WebP or PDF file.')
        except Rejected as e:return self.reply(e.status,{'error':str(e)})
        if not SLOTS.acquire(blocking=False):return self.reply(503,{'error':'Reader is busy. Please retry in one minute.'})
        try:
            if not LIMITER.allow(client_key(self.client_address[0],self.headers,HOSTED)):
                return self.reply(429,{'error':'Scan limit reached. Try again in ten minutes.'})
            data=read_body(self,n)
            self.connection.settimeout(10)
            CLOCK.deadline=time.monotonic()+READER_SECONDS
            result=recognize(data,ctype);result['reader']='56.0';self.reply(200,result)
        except Rejected as e:self.reply(e.status,{'error':str(e)})
        except subprocess.TimeoutExpired:self.reply(504,{'error':'Recognition took too long. Try one clear page or a digital PDF.'})
        except (ValueError,OSError) as e:self.reply(422,{'error':str(e) if isinstance(e,ValueError) else 'Document could not be processed.'})
        except Exception:self.reply(500,{'error':'Document could not be processed.'})
        finally:
            if hasattr(CLOCK,'deadline'):del CLOCK.deadline
            SLOTS.release()

class BoundedHTTPServer(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=32
    slots=threading.BoundedSemaphore(16)
    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False):
            try:
                request.settimeout(.2)
                request.sendall(b'HTTP/1.0 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\nRetry-After: 60\r\n\r\n')
            except OSError:pass
            self.shutdown_request(request);return
        try:super().process_request(request,address)
        except BaseException:self.slots.release();raise
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self.slots.release()

if __name__=='__main__':
    BoundedHTTPServer(('0.0.0.0',int(os.getenv('PORT','8000'))),Handler).serve_forever()
