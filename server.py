"""Same-origin reader for JSProBasket. Uploaded documents are temporary only."""
import os, json, re, subprocess, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parent
MAX=35*1024*1024
SLOTS=threading.BoundedSemaphore(2)

def run(args, timeout=40):
    p=subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, env={**os.environ,'OMP_THREAD_LIMIT':'1'})
    if p.returncode: raise ValueError('Document reader could not process this file. Check its format and try again.')
    return p.stdout.decode('utf-8','replace')

def photo_ocr(path):
    # Remove printed table borders only when long horizontal AND vertical rules exist.
    # Keeps original file unmodified; no guessing or filling missing cells.
    import cv2
    im=cv2.imread(str(path),cv2.IMREAD_GRAYSCALE)
    if im is None: raise ValueError('Image format not supported. Use JPG or PNG.')
    h,w=im.shape
    scale=min(1,3600/max(w,h))
    if scale<1: im=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    h,w=im.shape
    # Prefer the grid-aware reader for FEB screenshots; bound its wall-clock budget.
    started=time.monotonic()
    def grid_run(args, timeout=40):
        left=65-(time.monotonic()-started)
        if left<=0:raise subprocess.TimeoutExpired(args,65)
        return run(args,max(1,min(timeout,left)))
    try:
        from reader_grid import grid_text
        text=grid_text(im,path.parent,grid_run)
        if text:return text
    except (subprocess.TimeoutExpired,ValueError,OSError,cv2.error):
        pass
    bw=cv2.threshold(im,0,255,cv2.THRESH_BINARY_INV|cv2.THRESH_OTSU)[1]
    horiz=cv2.morphologyEx(bw,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(max(35,w//35),1)))
    vert=cv2.morphologyEx(bw,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,max(35,h//65))))
    if cv2.countNonZero(horiz)>w*4 and cv2.countNonZero(vert)>h:
        bw=cv2.bitwise_and(bw,cv2.bitwise_not(cv2.bitwise_or(horiz,vert)))
        cleaned=path.parent/(path.stem+'-clean.png');cv2.imwrite(str(cleaned),cv2.bitwise_not(bw));path=cleaned
    return run(['tesseract',str(path),'stdout','-l','eng','--psm','6','-c','preserve_interword_spaces=1'],max(15,min(70,100-int(time.monotonic()-started))))

def recognize(data,ctype):
    with tempfile.TemporaryDirectory(prefix='jsp-') as td:
        folder=Path(td)
        if data[:5]==b'%PDF-' or ctype=='application/pdf':
            path=folder/'box.pdf';path.write_bytes(data)
            info=run(['pdfinfo',str(path)],8);m=re.search(r'^Pages:\s+(\d+)',info,re.M)
            if not m: raise ValueError('Could not determine PDF page count.')
            pages=int(m.group(1))
            if pages>10: raise ValueError('PDF contains more than 10 pages. Upload the pages for one match only.')
            full=run(['pdftotext','-layout',str(path),'-'],12)
            texts=full.split('\f')[:pages];texts+=['']*(pages-len(texts))
            scanned=[i for i,t in enumerate(texts,1) if len(re.findall(r'\w+',t))<15]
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
            return {'text':'\n'.join(texts),'method':'ocr' if used_ocr else 'digital_pdf'}
        if not (data.startswith(b'\x89PNG\r\n\x1a\n') or data.startswith(b'\xff\xd8\xff') or (data[:4]==b'RIFF' and data[8:12]==b'WEBP')):raise ValueError('Use a JPG, PNG, WebP or PDF file.')
        path=folder/'image';path.write_bytes(data)
        return {'text':photo_ocr(path),'method':'ocr'}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,format,*args): pass # no filenames/content or IPs logged
    def reply(self,status,data,ctype='application/json'):
        if isinstance(data,dict): data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)));self.send_header('X-Content-Type-Options','nosniff');self.send_header('Cache-Control','no-store' if ctype=='application/json' else 'no-cache');self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        route=urlsplit(self.path).path
        if route=='/api/health':return self.reply(200,{'ok':True,'reader':'23.0'})
        routes={'/':('index.html','text/html; charset=utf-8'),'/index.html':('index.html','text/html; charset=utf-8'),'/sw.js':('sw.js','application/javascript'),'/manifest.webmanifest':('manifest.webmanifest','application/manifest+json'),'/icon-192.png':('icon-192.png','image/png'),'/icon-512.png':('icon-512.png','image/png')}
        if route not in routes:return self.reply(404,{'error':'Not found'})
        name,ctype=routes[route];data=(ROOT/name).read_bytes()
        if name=='index.html':
            data=data.replace(b'window.JSP_NATIVE_READER = false;',b'window.JSP_NATIVE_READER = true;',1)
            data=data.replace(b'SMART RECOGNITION \xc2\xb7 V19',b'SMART RECOGNITION \xc2\xb7 V23.0')
            data=data.replace(b'Processed in your browser',b'Processed by the hosted reader').replace(b'Procesado en tu navegador',b'Procesado por el lector alojado')
            patch="<script>\n(function(){\nconst priorParse=parse;\nparse=function(text){\nconst partial=[],clean=String(text).split('\\n').filter(line=>{\nif(!line.startsWith('JSP_PARTIAL '))return true;\ntry{partial.push(JSON.parse(line.slice(12)))}catch(e){}return false\n}).join('\\n');\nconst m=priorParse(clean);\nfor(const p of partial){\nconst t=m.teams[p.team];\nif(!t||!p.name||t.players.some(x=>(p.number!=null&&x.number===p.number)||x.name===p.name))continue;\ndelete p.team;t.players.push(p);\nm.warnings.push(fast18('Incomplete OCR row — review: ','Fila OCR incompleta — revisar: ')+p.name)\n}\nreturn m;\n};\nconst priorIssues=rowIssues11;\nrowIssues11=function(p){\nconst out=priorIssues(p);\nfor(const k of ['m2','a2','m3','a3','mf','af','oreb','dreb','reb'])if(p[k]==null)out.push(k);\nif(['oreb','dreb','reb'].every(k=>Number.isFinite(p[k]))&&p.oreb+p.dreb!==p.reb)out.push('oreb','dreb','reb');\nreturn [...new Set(out)];\n};\nconst priorChecks23=refreshChecks;\nrefreshChecks=function(){\npriorChecks23();\nfor(const t of state.teams){\nfor(const [k,label] of [['m2','2PM'],['a2','2PA'],['m3','3PM'],['a3','3PA'],['mf','FTM'],['af','FTA']]){\nif(!Number.isFinite(t.total[k])||!t.players.length||!t.players.every(p=>Number.isFinite(p[k])))continue;\nconst sum=t.players.reduce((n,p)=>n+p[k],0);\nif(sum===t.total[k])continue;\nconst message=fast18('Player sum: ','Suma de jugadores: ')+sum+' · '+fast18('Printed team total: ','Total del acta: ')+t.total[k]+' · '+fast18('Review this shooting column against the source.','Comprueba esta columna de tiros con el original.');\n$('warnings').insertAdjacentHTML('beforeend','<div class=\"notice\"><strong>'+esc(t.name)+' · '+label+'</strong><p>'+esc(message)+'</p></div>');\n}\n}\n};\n\n})();\n</script>".encode('utf-8')
            # Insert only before the actual closing body, not HTML in a JS string.
            end=data.rfind(b'</body>')
            if end>=0:
                data=data[:end]+patch+data[end:]
        return self.reply(200,data,ctype)
    def do_POST(self):
        if urlsplit(self.path).path!='/api/recognize':return self.reply(404,{'error':'Not found'})
        try:n=int(self.headers.get('Content-Length','0'))
        except ValueError:return self.reply(400,{'error':'Invalid request length.'})
        if not 0<n<=MAX:return self.reply(413,{'error':'File must be between 1 byte and 35 MB.'})
        if not SLOTS.acquire(blocking=False):return self.reply(503,{'error':'Reader is busy. Please retry.'})
        try:
            self.connection.settimeout(25);data=self.rfile.read(n)
            if len(data)!=n:raise ValueError('Incomplete upload.')
            result=recognize(data,self.headers.get('Content-Type','').split(';')[0]);self.reply(200,result)
        except subprocess.TimeoutExpired:self.reply(504,{'error':'Recognition took too long. Try one clear page or a digital PDF.'})
        except (ValueError,OSError) as e:self.reply(422,{'error':str(e)})
        except Exception:self.reply(500,{'error':'Document could not be processed.'})
        finally:SLOTS.release()

if __name__=='__main__':
    ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8000'))),Handler).serve_forever()
