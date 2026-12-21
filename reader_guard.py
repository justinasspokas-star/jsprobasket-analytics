"""Bounded OCR admission and file validation. No uploaded content or IPs persisted."""
import os, time, threading, ipaddress, warnings, io, re
from collections import deque, OrderedDict

MAX_BYTES=20*1024*1024
MAX_PIXELS=24_000_000
MAX_SIDE=10000
MAX_OUTPUT=2*1024*1024
REQUEST_SECONDS=25
READER_SECONDS=85
MIME={'pdf':('application/pdf',),'png':('image/png',),'jpeg':('image/jpeg','image/jpg'),'webp':('image/webp',)}
class Rejected(ValueError):
    def __init__(self,status,message):
        super().__init__(message)
        self.status=status

def file_kind(data):
    if data.startswith(b'%PDF-'):return 'pdf'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return 'png'
    if data.startswith(b'\xff\xd8\xff'):return 'jpeg'
    if data[:4]==b'RIFF' and data[8:12]==b'WEBP':return 'webp'
    return None

def validate_file(data,ctype):
    if not 0<len(data)<=MAX_BYTES:raise Rejected(413,'File must be between 1 byte and 20 MB.')
    kind=file_kind(data)
    if kind is None:raise Rejected(415,'Use a JPG, PNG, WebP or PDF file.')
    if ctype and ctype!='application/octet-stream' and ctype not in MIME[kind]:
        raise Rejected(415,'File content does not match its format.')
    return kind

def prepare_image(data, path, native_luma=False):
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as im:
                w,h=im.size
                if min(w,h)<50 or max(w,h)>MAX_SIDE or w*h>MAX_PIXELS:
                    raise Rejected(413,'Image dimensions exceed the supported limit (24 megapixels).')
                if getattr(im,'n_frames',1)!=1:raise Rejected(415,'Animated images are not supported.')
                if native_luma and im.format=='JPEG' and im.mode in ('RGB','L'):
                    im.draft('L',im.size)
                im=ImageOps.exif_transpose(im)
                im.thumbnail((3600,3600),Image.Resampling.LANCZOS)
                if 'A' in im.getbands() or 'transparency' in im.info:
                    rgba=im.convert('RGBA'); base=Image.new('RGBA',rgba.size,'white');base.alpha_composite(rgba);im=base.convert('L')
                else:im=im.convert('L')
                im.save(path,format='PNG')
    except (Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise Rejected(413,'Image dimensions exceed the supported limit.')
    except (UnidentifiedImageError,OSError):
        raise Rejected(422,'The image is damaged or unreadable.')

def client_key(peer, headers, hosted=False):
    # Trust Cloudflare's overwritten header only through the hosted private ingress.
    # No trust in the leftmost X-Forwarded-For value. Global caps still apply.
    try:
        p=ipaddress.ip_address(peer)
        if hosted and p.is_private:
            try:return str(ipaddress.ip_address(headers.get('CF-Connecting-IP','')))
            except ValueError:pass
        return str(p)
    except ValueError:return 'unknown'

class Limiter:
    def __init__(self,per=12,global_limit=60,window=600,keys=4096,clock=time.monotonic):
        self.per=per;self.global_limit=global_limit;self.window=window;self.keys=keys;self.clock=clock
        self.all=deque();self.by=OrderedDict();self.lock=threading.Lock()
    def allow(self,key):
        with self.lock:
            now=self.clock(); cutoff=now-self.window
            while self.all and self.all[0]<=cutoff:self.all.popleft()
            if len(self.all)>=self.global_limit:return False
            q=self.by.get(key)
            if q is None:
                # The global cap bounds churn; reject instead of evicting active keys.
                if len(self.by)>=self.keys:
                    for k,v in list(self.by.items()):
                        if not v or v[-1]<=cutoff:del self.by[k]
                    if len(self.by)>=self.keys:return False
                q=deque();self.by[key]=q
            while q and q[0]<=cutoff:q.popleft()
            if len(q)>=self.per:return False
            q.append(now);self.all.append(now);return True

def read_length(headers):
    if headers.get('Transfer-Encoding'):raise Rejected(400,'Transfer-Encoding is not supported.')
    vals=headers.get_all('Content-Length') or []
    if len(vals)!=1 or not re.fullmatch(r'[0-9]{1,9}',vals[0].strip()):
        raise Rejected(400,'Invalid request length.')
    n=int(vals[0])
    if not 0<n<=MAX_BYTES:raise Rejected(413,'File must be between 1 byte and 20 MB.')
    return n

def read_body(handler,n):
    deadline=time.monotonic()+REQUEST_SECONDS
    out=bytearray()
    while len(out)<n:
        remaining=deadline-time.monotonic()
        if remaining<=0:raise Rejected(408,'Upload took too long.')
        handler.connection.settimeout(min(5,remaining))
        try:
            chunk=handler.rfile.read1(min(65536,n-len(out)))
        except TimeoutError:raise Rejected(408,'Upload took too long.')
        if not chunk:raise Rejected(400,'Incomplete upload.')
        out.extend(chunk)
    return bytes(out)
