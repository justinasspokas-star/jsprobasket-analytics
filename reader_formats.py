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


COL_KEYS=('oreb','dreb','reb','ast','stl','blocks','to','pf','pts')
COL_PAIR=r'([0-9OIl|S]+)\s*[-–—/]\s*([0-9OIl|S]+)'
def colnum(s):
    s=s.strip('.,:;()«»')
    if len(s)>1 and not re.search(r'\d',s):return None
    s=s.translate(str.maketrans('OolI|S]','0011151'))
    return int(s) if re.fullmatch(r'\d{1,3}',s) else None

def college_page(text):
    if not re.search(r'Basketball\s+Box\s+Score',text,re.I) or not re.search(r'FGM\s*[-–_/]\s*A',text,re.I) or not re.search(r'3PM\s*[-–_/]\s*A',text,re.I):return None
    if re.search(r'Basketball\s+Box\s+Score\s*\(\s*(?!0:00\s+(?:4th|OT|\d+OT))\d+:\d+',text,re.I):return None
    groups=[];g=None;warnings=[];periods=[]
    for line in text.splitlines():
        line=line.strip()
        head=re.match(r'^(.+?)\s+(\d{1,3})\s+[+*•·]\s*\d+\s*-\s*\d+\s*
    # A full match must be parsed as a whole; never append per-quarter rosters.
    if re.search(r'Basketball\s+Box\s+Score',text,re.I) and re.search(r'FGM\s*[-–_/]\s*A',text,re.I):
        matches=[college_page(p) for p in text.split('\f')];matches=[m for m in matches if m]
        if len(matches)==1:return 'JSP_GAME44 '+json.dumps(matches[0],ensure_ascii=False,separators=(',',':'))+'\n'+text
        if len(matches)>1:return 'JSP_WARNING44 MULTIPLE\n'+text
        m=college_page(text)
        if m:return 'JSP_GAME44 '+json.dumps(m,ensure_ascii=False,separators=(',',':'))+'\n'+text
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
,line)
        if head and re.search(r'[A-Za-z]',head[1]):
            g={'name':head[1],'score':int(head[2]),'players':[],'total':{},'parts':{},'teamreb':None};groups.append(g);continue
        if g is None:continue
        if re.match(r'^TM\s*Team\b',line,re.I):
            nums=[colnum(x) for x in line.split()[1:]]
            if len(nums)==3 and None not in nums and nums[0]+nums[1]==nums[2]:g['teamreb']=nums
            continue
        label=None
        if re.match(r'^TOTAL\s+FG',line,re.I):label='fg'
        elif re.match(r'^3[- ]P',line,re.I):label='three'
        elif re.match(r'^F\s*Throw',line,re.I):label='ft'
        if label:
            pairs=[(int(a),int(b)) for a,b in re.findall(r'\b(\d{1,3})\s*[-–/]\s*(\d{1,3})\s+\d+(?:[.,]\d+)?\s*%',line)]
            if len(pairs)==4 and all(a<=b for a,b in pairs):g['parts'][label]=pairs
            continue
        shot=re.search(r'\s+([0-9OIl|S\]:]{1,4})\s+'+COL_PAIR+r'[.,]?\s+'+COL_PAIR+r'[.,]?\s+'+COL_PAIR+r'[.,]?\s+(.*)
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
,line)
        if not shot:continue
        name=line[:shot.start()].strip();total=bool(re.fullmatch(r'Totals?',name,re.I));player=re.match(r'^([0-9OIl|S\]]{1,3})\s+(.+?)\s*\*?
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
,name)
        if not total and not player:continue
        minute=colnum(shot[1]);nums=[colnum(x) for x in shot.groups()[1:7]]
        fg,fa,m3,a3,mf,af=nums
        if None in nums or not(0<=m3<=fg<=fa and m3<=a3<=fa and fg-m3<=fa-a3 and mf<=af):continue
        p={'min':f'{minute:02d}:00' if minute is not None and (minute<=300 if total else minute<=60) else '', 'm2':fg-m3,'a2':fa-a3,'m3':m3,'a3':a3,'mf':mf,'af':af}
        tail=shot[8].split();p.update(dict(zip(COL_KEYS,[colnum(x) for x in tail])) if len(tail)==9 else {k:None for k in COL_KEYS})
        expected=2*fg+m3+mf
        if p['pts']!=expected:
            p['pts']=expected if p['pts'] is None else None
            warnings.append('Verify points against shooting totals: '+name)
        if all(p.get(k) is not None for k in ('oreb','dreb','reb')) and p['oreb']+p['dreb']!=p['reb']:
            for k in ('oreb','dreb','reb'):p[k]=None
            warnings.append('Review rebound columns: '+name)
        if total:g['total']=p
        else:
            number=colnum(player[1]);p.update(number=number,name=player[2].strip(' *'))
            if not p['name'] or not re.search(r'[A-Za-z]',p['name']):continue
            if any(x['number']==number for x in g['players']) and number is not None:continue
            g['players'].append(p)
    if len(groups)!=2 or any(len(g['players'])<3 for g in groups):return None
    for g in groups:
        t=g['total'];part=g.pop('parts');tr=g.pop('teamreb');ps=g['players']
        if all(k in part for k in ('fg','three','ft')):
            fg,fa=map(sum,zip(*part['fg']));m3,a3=map(sum,zip(*part['three']));mf,af=map(sum,zip(*part['ft']))
            if 0<=m3<=fg<=fa and m3<=a3<=fa and fg-m3<=fa-a3 and mf<=af and 2*fg+m3+mf==g['score']:
                derived={'m2':fg-m3,'a2':fa-a3,'m3':m3,'a3':a3,'mf':mf,'af':af,'pts':g['score']}
                for k,v in derived.items():
                    if t.get(k) is not None and t[k]!=v:warnings.append('Review printed team shooting totals: '+g['name'])
                    t[k]=v
                periods.append([2*f+th+ft for (f,_),(th,_),(ft,_) in zip(part['fg'],part['three'],part['ft'])])
            else:periods.append(None)
        else:periods.append(None)
        if all(t.get(k) is not None for k in ('m2','m3','mf')) and 2*t['m2']+3*t['m3']+t['mf']!=g['score']:return None
        complete=all(p.get('pts') is not None for p in ps) and sum(p['pts'] for p in ps)==g['score'] and all(t.get(k) is not None and all(p.get(k) is not None for p in ps) and sum(p[k] for p in ps)==t[k] for k in ('m2','a2','m3','a3','mf','af'))
        if complete:
            for k in ('ast','stl','blocks','to','pf'):
                if t.get(k) is None and all(p.get(k) is not None for p in ps):t[k]=sum(p[k] for p in ps)
            if tr is not None and all(p.get(k) is not None for p in ps for k in ('oreb','dreb','reb')):
                for k,extra in zip(('oreb','dreb','reb'),tr):
                    if t.get(k) is None:t[k]=sum(p[k] for p in ps)+extra
        else:warnings.append('Roster shooting totals require review: '+g['name'])
        if not t.get('min') and complete and all(p.get('min') for p in ps):t['min']=f"{sum(int(p['min'].split(':')[0]) for p in ps)}:00"
        t['pts']=g['score']
    qs=list(map(list,zip(*periods))) if len(periods)==2 and all(periods) else []
    if qs and [sum(q[i] for q in qs) for i in range(2)]!=[g['score'] for g in groups]:qs=[]
    meta='';date=re.search(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b',text)
    if date:
        try:meta=datetime.strptime(date[0],'%m/%d/%Y').strftime('%d/%m/%Y')
        except ValueError:pass
    return {'meta':meta,'quarters':qs,'teams':groups,'warnings':warnings[:25],'importFormat':'college'}

def perspective_rows(im):
    """Estimate changing horizontal row angles across a photographed page."""
    import cv2,numpy as np
    h,w=im.shape
    scale=min(1,1024/max(h,w))
    sample=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_LINEAR)
    sh,sw=sample.shape
    lines=cv2.HoughLinesP(cv2.Canny(sample,50,150),1,np.pi/1800,65,minLineLength=max(120,int(round(sw*.2734375))),maxLineGap=25)
    if lines is None:return None
    bins={}
    for x,y,u,v in lines[:,0]:
        if abs(u-x)<=sw*0.2604166666666667 or abs(v-y)>=.09*abs(u-x):continue
        yy=(v+y)/2/sh; slope=(v-y)/(u-x)
        bins.setdefault(int(yy*8),[]).append((yy,slope))
    b=np.array([np.median(v,axis=0) for v in bins.values() if len(v)>=2])
    if len(b)<4 or np.ptp(b[:,0])<.45:return None
    p=np.polyfit(b[:,0],b[:,1],1)
    if not .025<=abs(p[0])<=.16 or np.median(np.abs(b[:,1]-np.polyval(p,b[:,0])))>.018:return None
    y,x=np.indices((h,w),dtype=np.float32)
    dy=(p[0]*y/h+p[1])*(x-w/2)
    out=cv2.remap(im,x,(y+dy).astype(np.float32),cv2.INTER_CUBIC,borderValue=255)
    out=cv2.divide(out,cv2.GaussianBlur(out,(0,0),25),scale=240)
    scale=min(1.5,3400/max(h,w))
    if scale>1:out=cv2.resize(out,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
    return out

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
