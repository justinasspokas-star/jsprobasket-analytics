"""Conservative document-layout adapters. Missing printed fields remain null."""
import re, json, statistics, math
from datetime import datetime

PAIR=r'(\d{1,3})\s*/\s*(\d{1,3})'
PERCENT=r'(?:\d{1,3}(?:[.,]\d+)?%?|[-–—])'
FIBA_ROW=re.compile(r'^(.*?)\s+(\d{1,3}:[0-5]\d)\s+'+(PAIR+r'\s+'+PERCENT+r'\s+')*4+r'([+\-\d\s]+)$')
FIELDS=('oreb','dreb','reb','ast','to','stl','blocks','pf','fd','pm')
def fiba_page(text):
    if not re.search(r'\bFIBA\s+Box\s*Score\b',text,re.I):return None
    text=text.replace('−','-').replace('–','-').replace('—','-')
    groups=[];players=[];dnp=[]; warnings=[]
    for line in text.splitlines():
        line=line.strip()
        unused=re.match(r'^\*?\s*(\d{1,2})\s+\*?\s*(.+?)\s+DNP\s*$',line,re.I)
        if unused:
            dnp.append({'number':int(unused[1]),'name':unused[2],'min':'00:00','dnp':True})
            continue
        m=FIBA_ROW.fullmatch(line)
        if not m:continue
        label=m[1].strip()
        total=bool(re.fullmatch(r'Totals?',label,re.I))
        player=re.match(r'^\*?\s*(\d{1,2})\s+\*?\s*(.+)$',label)
        if not total and not player:continue
        if total and int(m[2].split(':')[0])<200:continue
        nums=list(map(int,m.groups()[2:10]))
        tail=[int(x) for x in m[11].split()]
        if len(tail) not in (11,12):continue
        fg,fa,m2,a2,m3,a3,mf,af=nums
        if not (0<=m2<=a2 and 0<=m3<=a3 and 0<=mf<=af and fg==m2+m3 and fa==a2+a3):
            return None
        p={'min':m[2],'m2':m2,'a2':a2,'m3':m3,'a3':a3,'mf':mf,'af':af,**dict(zip(FIELDS,tail[:10])),'pts':tail[-1],'val':tail[10] if len(tail)==12 else None,'blocked':None}
        if p['pts']!=2*m2+3*m3+mf or p['oreb']+p['dreb']!=p['reb']:return None
        if total:
            if len(players)<3:return None
            if sum(x['pts'] for x in players)!=p['pts']:return None
            for key in ('m2','a2','m3','a3','mf','af'):
                if sum(x[key] for x in players)!=p[key]:return None
            seconds=lambda q:int(q['min'].split(':')[0])*60+int(q['min'].split(':')[1])
            if abs(sum(map(seconds,players))-seconds(p))>15:return None
            groups.append({'score':p['pts'],'total':p,'players':players+dnp})
            players=[];dnp=[]
            if len(groups)>2:return None
        else:
            p.update(number=int(player[1]),name=player[2].strip())
            players.append(p)
    if len(groups)!=2:return None
    for line in text.splitlines():
        score=re.match(r'^\s*(.+?)\s+(\d{1,3})\s*-\s*(\d{1,3})\s+(.+?)\s*$',line)
        if score and [int(score[2]),int(score[3])]==[g['score'] for g in groups] and all(re.search(r'[^\W\d_]',score[k]) for k in (1,4)):
            groups[0]['name']=score[1].strip()
            groups[1]['name']=score[4].strip()
            break
    if not all(g.get('name') for g in groups):return None
    qs=[]
    for line in text.splitlines():
        q=re.fullmatch(r'\s*\(\s*\d{1,3}\s*-\s*\d{1,3}(?:\s*,\s*\d{1,3}\s*-\s*\d{1,3}){3,}\s*\)\s*',line)
        if q:
            candidate=[[int(a),int(b)] for a,b in re.findall(r'(\d+)\s*-\s*(\d+)',line)]
            if [sum(q[i] for q in candidate) for i in (0,1)]==[g['score'] for g in groups]:qs=candidate
            break
    meta=''
    date=re.search(r'\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{4})\b',text,re.I)
    if date:
        try:meta=datetime.strptime(' '.join(date.groups()),'%d %b %Y').strftime('%d/%m/%Y')
        except ValueError:pass
    if not meta:
        date=re.search(r'\b\d{1,2}/\d{1,2}/\d{4}\b',text)
        if date:meta=date[0]
    for g in groups:
        for p in g['players']:
            if p.get('dnp'):
                for k in ('pts','m2','a2','m3','a3','mf','af','oreb','dreb','reb','ast','to','stl','val','pm'):p[k]=None
    return {'meta':meta,'quarters':qs,'teams':groups,'warnings':warnings,'importFormat':'fiba'}

def normalize_document(text):
    # A full match must be parsed as a whole; never append per-quarter rosters.
    pages=text.split('\f')
    candidates=[]
    for p in pages:
        if not re.search(r'\bTC2P\b',p,re.I):continue
        totals=re.findall(r'^\s*Totales\s+(\d{1,3}):[0-5]\d\s+(\d+)\b',p,re.M|re.I)
        if len(totals)==2 and all(int(m)>=200 for m,_ in totals):candidates.append(p)
    if len(candidates)==1:
        # Keep non-roster continuation pages only if they contain no additional roster totals.
        keep=[p for p in pages if p==candidates[0] or not re.search(r'^\s*Totales\s+\d+:\d+',p,re.M|re.I)]
        return '\n'.join(keep)
    if len(candidates)>1:return 'JSP_WARNING44 MULTIPLE\n'+text
    if re.search(r'\bFIBA\s+Box\s*Score\b',text,re.I):
        m=fiba_page(text)
        if m:return 'JSP_GAME44 '+json.dumps(m,ensure_ascii=False,separators=(',',':'))+'\n'+text
        return 'JSP_WARNING44 FIBA_UNVERIFIED\n'+text
    totals=re.findall(r'^\s*Totales\s+(\d{1,3}):[0-5]\d\s+\d+\b',text,re.M|re.I)
    if totals and any(int(m)<200 for m in totals):return 'JSP_WARNING44 PARTIAL\n'+text
    if len(totals)>2:return 'JSP_WARNING44 MULTIPLE\n'+text
    return text

def deskew(im):
    """Correct small rotations only when several nearly horizontal lines agree."""
    import cv2, numpy as np
    h,w=im.shape
    scale=min(1,1000/max(h,w))
    sample=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA) if scale<1 else im
    edges=cv2.Canny(sample,60,180)
    lines=cv2.HoughLinesP(edges,1,np.pi/180,threshold=70,minLineLength=max(90,int(sample.shape[1]*.27)),maxLineGap=14)
    if lines is None:return im
    angles=[]
    for x1,y1,x2,y2 in lines[:,0]:
        angle=math.degrees(math.atan2(y2-y1,x2-x1))
        angle=(angle+90)%180-90
        if abs(angle)<=6:angles.append(angle)
    if len(angles)<5:return im
    angle=statistics.median(angles)
    if not .35<=abs(angle)<=5 or sum(abs(x-angle)<=1 for x in angles)<len(angles)*.7:return im
    mat=cv2.getRotationMatrix2D((w/2,h/2),angle,1)
    nw=int(h*abs(mat[0,1])+w*abs(mat[0,0]))+4;nh=int(h*abs(mat[0,0])+w*abs(mat[0,1]))+4
    mat[0,2]+=(nw-w)/2;mat[1,2]+=(nh-h)/2
    return cv2.warpAffine(im,mat,(nw,nh),flags=cv2.INTER_CUBIC,borderValue=255)
