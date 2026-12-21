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
# Confined to already-detected numeric columns of the college layout.
COL_DIGITS=r"[0-9OoIiLl|!S\]]"
COL_PAIR=rf"({COL_DIGITS}{{1,3}})\s*[-–—/]\s*({COL_DIGITS}{{1,3}})"
COL_NUM_TRANSLATION=str.maketrans('OoIiLl|!S]','0011111151')
def colnum(s):
    s=s.strip('.,:;()«»{}')
    s=s.translate(COL_NUM_TRANSLATION)
    return int(s) if re.fullmatch(r'\d{1,3}',s) else None

# College headers may print the overall and conference records after the score.
COL_HEADER=re.compile(r'^(.+?)\s+(\d{1,3})\s+[+*•·.:«»©¢]?\s*\d+\s*[-–]\s*\d+(?:\s*[,;]\s*\d+\s*[-–]\s*\d+)?\s*$')
def college_layout(text):
    title=bool(re.search(r'Basketba[lI]{2}\s+Box\s+Score',text,re.I))
    header=bool(re.search(r'FGM\s*[-–_/ ]*A',text,re.I) and re.search(r'3PM\s*[-–_/ ]*A',text,re.I))
    # A title plus quarter shooting breakdowns and two team roster headings is also evidence.
    records=[m for line in text.splitlines() if (m:=COL_HEADER.fullmatch(line.strip())) and re.search(r'[A-Za-z]',m[1])]
    return (title and (header or (len(records)>=2 and len(re.findall(r'TOTAL\s+FG',text,re.I))>=2))) or (header and len(records)>=2 and (bool(re.search(r'Score\s+by\s+periods',text,re.I)) or len(re.findall(r'TOTAL\s+FG',text,re.I))>=2))

def college_page(text):
    if not college_layout(text):return None
    clock=re.search(r'Basketball\s+Box\s+Score\s*\(\s*(\d+:\d+)\s+([^)]*)\)',text,re.I)
    if clock and (clock[1]!='0:00' or not re.fullmatch(r'(?:4th(?:\s+(?:Qtr|Quarter))?|2nd(?:\s+Half)?|OT|\d+\s*OT)',clock[2].strip(),re.I)):return None
    half=bool(clock and re.fullmatch(r'2nd(?:\s+Half)?',clock[2].strip(),re.I)) or bool(re.search(r'\b1st\s+Half\b.*\b2nd\s+Half\b',text,re.I))
    groups=[];g=None;warnings=[];periods=[]
    for line in text.splitlines():
        line=line.strip()
        head=COL_HEADER.fullmatch(line)
        if head and re.search(r'[A-Za-z]',head[1]):
            g={'name':head[1],'score':int(head[2]),'players':[],'total':{},'parts':{},'teamreb':None,'point_checks':[],'short_tails':[]};groups.append(g);continue
        if g is None:continue
        if re.match(r'^TM\s*Team\b',line,re.I):
            nums=[colnum(x) for x in line.split()[1:]] or [0,0,0]
            if len(nums)==3 and None not in nums and nums[0]+nums[1]==nums[2]:g['teamreb']=nums
            continue
        label=None
        if re.match(r'^TOTAL\s+FG',line,re.I):label='fg'
        elif re.match(r'^3[- ]P',line,re.I):label='three'
        elif re.match(r'^F\s*Throw',line,re.I):label='ft'
        if label:
            pairs=[(int(a),int(b)) for a,b in re.findall(r'\b(\d{1,3})\s*[-–/]\s*(\d{1,3})[.,;:]?\s+\d+(?:[.,]\d+)?\s*%',line)]
            if len(pairs) in (2,3,4,5,6,7,8) and all(a<=b for a,b in pairs):g['parts'][label]=pairs
            continue
        shot=re.search(rf'\s+({COL_DIGITS}{{1,3}})[.,)]?\s+'+COL_PAIR+r'[.,]?\s+'+COL_PAIR+r'[.,]?\s+'+COL_PAIR+r'[.,]?\s+(.*)$',line)
        if not shot:
            # Keep identifiable player rows even if the OCR lost a shot separator.
            partial=re.match(rf'^({COL_DIGITS}{{1,2}})\s+(.+?)\s+({COL_DIGITS}{{1,2}})\s+(.+)total=bool(re.fullmatch(r'Totals?',name,re.I));player=re.match(rf'^({COL_DIGITS}{{1,3}}|\x5c[0-9])\s+(.+?)\s*\*?$',name)
        if not total and not player:continue
        minute=colnum(shot[1]);nums=[colnum(x) for x in shot.groups()[1:7]]
        fg,fa,m3,a3,mf,af=nums
        if None in nums or not(0<=m3<=fg<=fa and m3<=a3<=fa and fg-m3<=fa-a3 and mf<=af):
            if player:
                number=colnum(player[1].replace(chr(92),'1'));label=player[2].strip(' *')
                if re.search(r'[A-Za-zÀ-ÿ]{2}',label) and not any(p['name'].casefold()==label.casefold() for p in g['players']):
                    row={k:None for k in ('m2','a2','m3','a3','mf','af',*COL_KEYS)}
                    row.update(number=number if not any(p['number']==number for p in g['players']) else None,name=label,min=f'{minute:02d}:00' if minute is not None and minute<=60 else '')
                    g['players'].append(row);warnings.append('Review shooting cells: '+label)
            continue
        p={'min':f'{minute:02d}:00' if minute is not None and (minute<=300 if total else minute<=60) else '', 'm2':fg-m3,'a2':fa-a3,'m3':m3,'a3':a3,'mf':mf,'af':af}
        tail=shot[8].split();p.update(dict(zip(COL_KEYS,[colnum(x) for x in tail])) if len(tail)==9 else {k:None for k in COL_KEYS})
        # Recover an independently printed foul total from a noisy tail only
        # when the adjacent score and the shooting columns both match.
        if total and p['pf'] is None:
            last=re.search(r'(?<![\w])([0-9]{1,3})[\W_]+([0-9]{1,3})[.,]?\s*$',shot[8])
            if last and int(last[2])==g['score']==2*fg+m3+mf:
                p['pf']=int(last[1])
        expected=2*fg+m3+mf
        needs_point_check=p['pts']!=expected
        if needs_point_check:p['pts']=None
        if all(p.get(k) is not None for k in ('oreb','dreb','reb')) and p['oreb']+p['dreb']!=p['reb']:
            for k in ('oreb','dreb','reb'):p[k]=None
            warnings.append('Review rebound columns: '+name)
        if total:
            g['total']=p
            g['point_checks']=[c for c in g['point_checks'] if not c[3]]
            if needs_point_check:g['point_checks'].append((p,expected,name,True))
        else:
            number=colnum(player[1].replace(chr(92),'1'));p.update(number=number,name=player[2].strip(' *'))
            if not p['name'] or not re.search(r'[A-Za-z]',p['name']):continue
            # A blurred jersey number can collide with another player (01/11).
            # Never discard a differently named player solely for this reason.
            if any(x['name'].casefold()==p['name'].casefold() for x in g['players']):continue
            if number is not None and any(x['number']==number for x in g['players']):
                p['number']=None
                warnings.append('Verify jersey number: '+p['name'])
            g['players'].append(p)
            if needs_point_check:g['point_checks'].append((p,expected,name,False))
            # The last two columns can fuse into one unreadable OCR token.
            if len(tail)==8 and colnum(tail[-1]) is None:
                prefix=list(map(colnum,tail[:-1]))
                if all(v is not None for v in prefix) and prefix[0]+prefix[1]==prefix[2]:
                    g['short_tails'].append((p,prefix))
    if len(groups)!=2 or any(len(g['players'])<3 for g in groups):return None
    for g in groups:
        t=g['total'];part=g.pop('parts');tr=g.pop('teamreb');ps=g['players']
        if all(k in part for k in ('fg','three','ft')) and len({len(part[k]) for k in ('fg','three','ft')})==1:
            fg,fa=map(sum,zip(*part['fg']));m3,a3=map(sum,zip(*part['three']));mf,af=map(sum,zip(*part['ft']))
            if 0<=m3<=fg<=fa and m3<=a3<=fa and fg-m3<=fa-a3 and mf<=af and 2*fg+m3+mf==g['score']:
                derived={'m2':fg-m3,'a2':fa-a3,'m3':m3,'a3':a3,'mf':mf,'af':af,'pts':g['score']}
                for k,v in derived.items():
                    if t.get(k) is not None and t[k]!=v:warnings.append('Review printed team shooting totals: '+g['name'])
                    t[k]=v
                periods.append([2*f+th+ft for (f,_),(th,_),(ft,_) in zip(part['fg'],part['three'],part['ft'])])
            else:periods.append(None)
        else:periods.append(None)
        if all(t.get(k) is not None for k in ('m2','m3','mf')) and 2*t['m2']+3*t['m3']+t['mf']!=g['score']:
            for k in ('m2','a2','m3','a3','mf','af'):t[k]=None
            warnings.append('Team shooting totals conflict with scoreboard: '+g['name'])
        checks=g.pop('point_checks')
        shots_match=all(t.get(k) is not None and all(p.get(k) is not None for p in ps) and sum(p[k] for p in ps)==t[k] for k in ('m2','a2','m3','a3','mf','af'))
        # Repair a noisy PTS cell only with two independent checks: all printed
        # shooting totals must match the roster, and calculated points must match the scoreboard.
        reconciled=shots_match and sum(2*p['m2']+3*p['m3']+p['mf'] for p in ps)==g['score']
        for p,expected,name,is_total in checks:
            if reconciled and (not is_total or expected==g['score']):p['pts']=expected
            else:warnings.append('Verify points against shooting totals: '+name)
        complete=reconciled and all(p.get('pts') is not None for p in ps) and sum(p['pts'] for p in ps)==g['score']
        short=g.pop('short_tails')
        if complete and len(short)==1:
            row,prefix=short[0]
            # Do not let a short row shift its columns. Restore a value only
            # when the independently read team total confirms that column.
            for j,(k,v) in enumerate(zip(COL_KEYS,prefix)):
                extras=(tr[j] if tr is not None else None) if j<3 else 0
                others=[p[k] for p in ps if p is not row]
                if extras is not None and t.get(k) is not None and all(x is not None for x in others) and sum(others)+v+extras==t[k]:
                    row[k]=v
        if complete:
            for k in ('ast','stl','blocks','to','pf'):
                if t.get(k) is None and all(p.get(k) is not None for p in ps):t[k]=sum(p[k] for p in ps)
            if tr is not None and all(p.get(k) is not None for p in ps for k in ('oreb','dreb','reb')):
                for k,extra in zip(('oreb','dreb','reb'),tr):
                    if t.get(k) is None:t[k]=sum(p[k] for p in ps)+extra
        else:warnings.append('Roster shooting totals require review: '+g['name'])
        if t.get('pf') is not None and all(p.get('pf') is not None for p in ps) and sum(p['pf'] for p in ps)!=t['pf']:
            warnings.append('Verify player fouls against the printed team total: '+g['name'])
        # If team minutes were not printed or recognized, keep them missing.
        t['pts']=g['score']
    qs=list(map(list,zip(*periods))) if len(periods)==2 and all(periods) and len(periods[0])==len(periods[1]) else []
    if qs and [sum(q[i] for q in qs) for i in range(2)]!=[g['score'] for g in groups]:qs=[]
    if not qs:
        lines=text.splitlines()
        for i,line in enumerate(lines):
            if not re.search(r'Score\s+by\s+periods',line,re.I):continue
            for j in range(i+1,min(i+5,len(lines)-1)):
                rows=[]
                for g,ln in zip(groups,lines[j:j+2]):
                    mt=re.match(r'^\s*'+re.escape(g['name'])+r'\s+([\d\s]+)$',ln,re.I)
                    if not mt:break
                    nums=list(map(int,mt[1].split()))
                    if len(nums)<3 or nums[-1]!=g['score'] or sum(nums[:-1])!=g['score']:break
                    rows.append(nums[:-1])
                if len(rows)==2 and len(rows[0])==len(rows[1]):
                    qs=list(map(list,zip(*rows)));break
            if qs:break
    if qs and len(qs)==2:half=True
    meta='';date=re.search(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b',text)
    if date:
        try:meta=datetime.strptime(date[0],'%m/%d/%Y').strftime('%d/%m/%Y')
        except ValueError:pass
    return {'meta':meta,'quarters':qs,'teams':groups,'warnings':warnings[:25],'importFormat':'college','periodType':'halves' if half else 'quarters'}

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
    for x,y,u,v in lines.reshape(-1,4):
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

def photographed_table_retry(im, scale_up=1.5, remove_rules=False, illumination=False):
    """Retry a skewed paper table whose top edge is obscured by a dark object."""
    import cv2,numpy as np
    h,w=im.shape
    scale=min(1.,1024/max(h,w))
    sample=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    sh,sw=sample.shape
    # Keep ordinary screenshots and clean documents on the original reader.
    upper=np.mean(sample[:max(1,int(sh*.10))]<85,axis=1)
    if np.count_nonzero(upper>.37)<sh*.014:return None
    lines=cv2.HoughLinesP(cv2.Canny(sample,50,150),1,np.pi/1800,65,
                          minLineLength=int(sw*.30),maxLineGap=25)
    if lines is None:return None
    rules=[]
    for x,y,u,v in lines.reshape(-1,4):
        span=abs(u-x); yy=(y+v)/2/sh
        if span<sw*.32 or not .075<yy<.74 or abs(v-y)>=.085*span:continue
        rules.append((yy,(v-y)/(u-x),span))
    early=[(y,a,n) for y,a,n in rules if y<=.23 and n>=sw*.58]
    late=[(y,a,n) for y,a,n in rules if y>=.53]
    if len(early)<2 or len(late)<2:return None
    ya,sa,_=np.median(early,axis=0);yb,sb,_=np.median(late,axis=0)
    if yb-ya<.28 or not .018<=abs(sa)<=.078:return None
    a=round(float(np.clip((sb-sa)/(yb-ya),-.07,.07))*.85,3)
    b=round(float(sa-a*ya+np.clip(sa*.50,-.024,.024)),3)
    if illumination:
        # Alternative geometry and local background normalization for photographed
        # college tables: weaker perspective correction avoids warping small digits.
        a=round(float(np.clip((sb-sa)/(yb-ya),-.07,.07))*.75,3)
        b=round(float(sa-a*ya+np.clip(sa*.15,-.012,.012)),3)
        y,x=np.indices((h,w),dtype=np.float32)
        out=cv2.remap(im,x,(y+(a*y/h+b)*(x-w/2)).astype(np.float32),cv2.INTER_CUBIC,borderValue=255)
        top=round(float(np.clip(ya-.025,.035,.115)),3)
        out=out[int(h*top):int(h*.92),int(w*.015):int(w*.96)]
        out=cv2.divide(out,cv2.GaussianBlur(out,(0,0),25),scale=240)
        scale=min(2.,3600/max(out.shape))
        return cv2.resize(out,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC) if scale>1 else out
    y,x=np.indices((h,w),dtype=np.float32)
    out=cv2.remap(im,x,(y+(a*y/h+b)*(x-w/2)).astype(np.float32),cv2.INTER_CUBIC,borderValue=255)
    top=round(float(np.clip(ya-.037,.035,.115)),2)
    # A wider retry avoids clipping tight document margins.
    end_y,end_x=(.97,.985) if remove_rules else (.91,.96)
    out=out[int(h*top):int(h*end_y),int(w*.02):int(w*end_x)]
    if remove_rules:
        ink=cv2.adaptiveThreshold(out,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,35,13)
        rules=cv2.morphologyEx(ink,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(max(75,w//16),1)))
        if cv2.countNonZero(rules):
            rules=cv2.dilate(rules,np.ones((3,3),np.uint8))
            out=cv2.inpaint(out,rules,3,cv2.INPAINT_TELEA)
    scale=min(scale_up,3600/max(out.shape))
    return cv2.resize(out,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC) if scale>1 else out


# Official NCAA / StatCrew-style tables: FG, 3P, FT, OR DR TOT, PF FD,
# TP AS TO ST BS BA +/-; unlike the whole-minute college layout, totals
# omit the minutes cell. Match the schema, not a particular school.
NCAA_HEAD=re.compile(r'^(.+?)\s*[-–—]\s*(\d{1,3})\s+Record\s*[:.]?\s*\d+\s*[-–.]\s*\d+',re.I)
NCAA_KEYS=('oreb','dreb','reb','pf','fd','pts','ast','to','stl','blocks','blocked','pm')
NCAA_SHOTS=re.compile(r'^\s*'+COL_PAIR+r'\s+'+COL_PAIR+r'\s+'+COL_PAIR+r'(?:\s+(.*))?    # A full match must be parsed as a whole; never append per-quarter rosters.
    if college_layout(text):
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
)
def ncaa_page(text):
    if not (re.search(r'\bRecord\s*[:.]',text,re.I) and re.search(r'Shooting\s+By\s+Period|Technical\s+Fouls|Official\s+Basketball\s+Box',text,re.I)):return None
    groups=[];g=None;warnings=[]
    for raw in text.splitlines():
        # Vertical grid strokes often become pipe characters in OCR.
        line=re.sub(r'[|{}\[\]]',' ',raw).strip()
        head=NCAA_HEAD.match(line)
        if head:
            g={'name':head[1].strip(),'score':int(head[2]),'players':[],'total':{}}
            groups.append(g);continue
        if g is None or g['total']:continue
        tot=re.match(r'^Totals?\b\s*(.*)',line,re.I)
        player=re.match(r'^(\d{1,2})[.]?\s+(.+?)\s+(\d{1,2}:[0-5]\d)\s*(.*)',line)
        if not tot and not player:continue
        row={k:None for k in ('m2','a2','m3','a3','mf','af',*NCAA_KEYS)}
        row['min']='' if tot else player[3]
        if player:
            row.update(number=int(player[1]),name=player[2].strip(' *'))
            if not re.search(r'[A-Za-zÀ-ÿ]{2}',row['name']):continue
        rest=tot[1] if tot else player[4]
        # Side-by-side percentage summaries must not enter the player columns.
        rest=re.split(r'\b(?:[1234](?:st|nd|rd|th)\s*(?:FG|3P|FT)|GM\s*FG|3PT%|FT%|Dead\s+Ball)\b',rest,1,flags=re.I)[0].strip()
        shot=NCAA_SHOTS.match(rest)
        if shot:
            fg,fa,m3,a3,mf,af=map(colnum,shot.groups()[:6])
            if None not in (fg,fa,m3,a3,mf,af) and 0<=m3<=fg<=fa and m3<=a3<=fa and fg-m3<=fa-a3 and mf<=af:
                row.update(m2=fg-m3,a2=fa-a3,m3=m3,a3=a3,mf=mf,af=af)
            tail=(shot[7] or '').split()
            # Do not shift later cells into earlier columns if a number is lost.
            if len(tail)==len(NCAA_KEYS):
                for k,v in zip(NCAA_KEYS,tail):
                    row[k]=int(v) if k=='pm' and re.fullmatch(r'[+-]?\d{1,3}',v) else colnum(v)
        if tot:
            row['pts']=g['score']
            g['total']=row
        else:
            if any(p['name'].casefold()==row['name'].casefold() for p in g['players']):continue
            if any(p['number']==row['number'] for p in g['players']):
                row['number']=None;warnings.append('Verify jersey number: '+row['name'])
            g['players'].append(row)
    if len(groups)!=2 or any(len(g['players'])<3 or not g['total'] for g in groups):return None
    for g in groups:
        t=g['total'];ps=g['players'];keys=('m2','a2','m3','a3','mf','af')
        consistent=all(t[k] is not None and all(p[k] is not None for p in ps) and sum(p[k] for p in ps)==t[k] for k in keys)
        expected=lambda p:2*p['m2']+3*p['m3']+p['mf']
        if consistent and sum(map(expected,ps))==g['score']:
            for p in ps:
                if p['pts']!=expected(p):p['pts']=expected(p)
        else:
            warnings.append('Roster shooting totals require review: '+g['name'])
        for p in ps:
            if any(p[k] is None for k in keys) or (p['pts'] is not None and all(p[k] is not None for k in keys) and p['pts']!=expected(p)):
                warnings.append('Review shooting cells: '+p['name'])
        # Missing total minutes are intentionally left blank, not fabricated.
    # NCAA documents commonly identify halves in the right-hand summary.
    half=bool(re.search(r'\b2nd\s*(?:FG|Half|3P)|\b1st\s+2nd\s+TOT\b',text,re.I) and not re.search(r'\b4th\s*(?:FG|Qtr|Quarter)',text,re.I))
    return {'meta':'','quarters':[],'teams':groups,'warnings':warnings[:25],'importFormat':'college','minutePrecision':'exact','periodType':'halves' if half else 'quarters'}

def normalize_document(text):
    ncaa=[m for p in text.split('\f') if (m:=ncaa_page(p))]
    if len(ncaa)==1:return 'JSP_GAME44 '+json.dumps(ncaa[0],ensure_ascii=False,separators=(',',':'))+'\n'+text
    if len(ncaa)>1:return 'JSP_WARNING44 MULTIPLE\n'+text
    # A full match must be parsed as a whole; never append per-quarter rosters.
    if college_layout(text):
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
            if partial and re.search(r'[A-Za-zÀ-ÿ]{2}',partial[2]) and len(re.findall(r'\d',partial[4]))>=7 and not re.match(r'^\s*(?:1st|2nd|3rd|4th|Total|Game)',partial[2],re.I):
                number=colnum(partial[1]);name=partial[2].strip(' *');minute=colnum(partial[3])
                if minute is not None and minute<=60 and not any(p['name'].casefold()==name.casefold() for p in g['players']):
                    row={k:None for k in ('m2','a2','m3','a3','mf','af',*COL_KEYS)}
                    row.update(number=number if not any(p['number']==number for p in g['players']) else None,name=name,min=f'{minute:02d}:00')
                    g['players'].append(row)
                    warnings.append('Incomplete OCR row — review: '+name)
            continue
        name=line[:shot.start()].strip();total=bool(re.fullmatch(r'Totals?',name,re.I));player=re.match(rf'^({COL_DIGITS}{{1,3}}|\x5c[0-9])\s+(.+?)\s*\*?$',name)
        if not total and not player:continue
        minute=colnum(shot[1]);nums=[colnum(x) for x in shot.groups()[1:7]]
        fg,fa,m3,a3,mf,af=nums
        if None in nums or not(0<=m3<=fg<=fa and m3<=a3<=fa and fg-m3<=fa-a3 and mf<=af):continue
        p={'min':f'{minute:02d}:00' if minute is not None and (minute<=300 if total else minute<=60) else '', 'm2':fg-m3,'a2':fa-a3,'m3':m3,'a3':a3,'mf':mf,'af':af}
        tail=shot[8].split();p.update(dict(zip(COL_KEYS,[colnum(x) for x in tail])) if len(tail)==9 else {k:None for k in COL_KEYS})
        # Recover an independently printed foul total from a noisy tail only
        # when the adjacent score and the shooting columns both match.
        if total and p['pf'] is None:
            last=re.search(r'(?<![\w])([0-9]{1,3})[\W_]+([0-9]{1,3})[.,]?\s*$',shot[8])
            if last and int(last[2])==g['score']==2*fg+m3+mf:
                p['pf']=int(last[1])
        expected=2*fg+m3+mf
        needs_point_check=p['pts']!=expected
        if needs_point_check:p['pts']=None
        if all(p.get(k) is not None for k in ('oreb','dreb','reb')) and p['oreb']+p['dreb']!=p['reb']:
            for k in ('oreb','dreb','reb'):p[k]=None
            warnings.append('Review rebound columns: '+name)
        if total:
            g['total']=p
            g['point_checks']=[c for c in g['point_checks'] if not c[3]]
            if needs_point_check:g['point_checks'].append((p,expected,name,True))
        else:
            number=colnum(player[1].replace(chr(92),'1'));p.update(number=number,name=player[2].strip(' *'))
            if not p['name'] or not re.search(r'[A-Za-z]',p['name']):continue
            # A blurred jersey number can collide with another player (01/11).
            # Never discard a differently named player solely for this reason.
            if any(x['name'].casefold()==p['name'].casefold() for x in g['players']):continue
            if number is not None and any(x['number']==number for x in g['players']):
                p['number']=None
                warnings.append('Verify jersey number: '+p['name'])
            g['players'].append(p)
            if needs_point_check:g['point_checks'].append((p,expected,name,False))
            # The last two columns can fuse into one unreadable OCR token.
            if len(tail)==8 and colnum(tail[-1]) is None:
                prefix=list(map(colnum,tail[:-1]))
                if all(v is not None for v in prefix) and prefix[0]+prefix[1]==prefix[2]:
                    g['short_tails'].append((p,prefix))
    if len(groups)!=2 or any(len(g['players'])<3 for g in groups):return None
    for g in groups:
        t=g['total'];part=g.pop('parts');tr=g.pop('teamreb');ps=g['players']
        if all(k in part for k in ('fg','three','ft')) and len({len(part[k]) for k in ('fg','three','ft')})==1:
            fg,fa=map(sum,zip(*part['fg']));m3,a3=map(sum,zip(*part['three']));mf,af=map(sum,zip(*part['ft']))
            if 0<=m3<=fg<=fa and m3<=a3<=fa and fg-m3<=fa-a3 and mf<=af and 2*fg+m3+mf==g['score']:
                derived={'m2':fg-m3,'a2':fa-a3,'m3':m3,'a3':a3,'mf':mf,'af':af,'pts':g['score']}
                for k,v in derived.items():
                    if t.get(k) is not None and t[k]!=v:warnings.append('Review printed team shooting totals: '+g['name'])
                    t[k]=v
                periods.append([2*f+th+ft for (f,_),(th,_),(ft,_) in zip(part['fg'],part['three'],part['ft'])])
            else:periods.append(None)
        else:periods.append(None)
        if all(t.get(k) is not None for k in ('m2','m3','mf')) and 2*t['m2']+3*t['m3']+t['mf']!=g['score']:
            for k in ('m2','a2','m3','a3','mf','af'):t[k]=None
            warnings.append('Team shooting totals conflict with scoreboard: '+g['name'])
        checks=g.pop('point_checks')
        shots_match=all(t.get(k) is not None and all(p.get(k) is not None for p in ps) and sum(p[k] for p in ps)==t[k] for k in ('m2','a2','m3','a3','mf','af'))
        # Repair a noisy PTS cell only with two independent checks: all printed
        # shooting totals must match the roster, and calculated points must match the scoreboard.
        reconciled=shots_match and sum(2*p['m2']+3*p['m3']+p['mf'] for p in ps)==g['score']
        for p,expected,name,is_total in checks:
            if reconciled and (not is_total or expected==g['score']):p['pts']=expected
            else:warnings.append('Verify points against shooting totals: '+name)
        complete=reconciled and all(p.get('pts') is not None for p in ps) and sum(p['pts'] for p in ps)==g['score']
        short=g.pop('short_tails')
        if complete and len(short)==1:
            row,prefix=short[0]
            # Do not let a short row shift its columns. Restore a value only
            # when the independently read team total confirms that column.
            for j,(k,v) in enumerate(zip(COL_KEYS,prefix)):
                extras=(tr[j] if tr is not None else None) if j<3 else 0
                others=[p[k] for p in ps if p is not row]
                if extras is not None and t.get(k) is not None and all(x is not None for x in others) and sum(others)+v+extras==t[k]:
                    row[k]=v
        if complete:
            for k in ('ast','stl','blocks','to','pf'):
                if t.get(k) is None and all(p.get(k) is not None for p in ps):t[k]=sum(p[k] for p in ps)
            if tr is not None and all(p.get(k) is not None for p in ps for k in ('oreb','dreb','reb')):
                for k,extra in zip(('oreb','dreb','reb'),tr):
                    if t.get(k) is None:t[k]=sum(p[k] for p in ps)+extra
        else:warnings.append('Roster shooting totals require review: '+g['name'])
        if t.get('pf') is not None and all(p.get('pf') is not None for p in ps) and sum(p['pf'] for p in ps)!=t['pf']:
            warnings.append('Verify player fouls against the printed team total: '+g['name'])
        if not t.get('min') and complete and all(p.get('min') for p in ps):t['min']=f"{sum(int(p['min'].split(':')[0]) for p in ps)}:00"
        t['pts']=g['score']
    qs=list(map(list,zip(*periods))) if len(periods)==2 and all(periods) and len(periods[0])==len(periods[1]) else []
    if qs and [sum(q[i] for q in qs) for i in range(2)]!=[g['score'] for g in groups]:qs=[]
    if not qs:
        lines=text.splitlines()
        for i,line in enumerate(lines):
            if not re.search(r'Score\s+by\s+periods',line,re.I):continue
            for j in range(i+1,min(i+5,len(lines)-1)):
                rows=[]
                for g,ln in zip(groups,lines[j:j+2]):
                    mt=re.match(r'^\s*'+re.escape(g['name'])+r'\s+([\d\s]+)$',ln,re.I)
                    if not mt:break
                    nums=list(map(int,mt[1].split()))
                    if len(nums)<3 or nums[-1]!=g['score'] or sum(nums[:-1])!=g['score']:break
                    rows.append(nums[:-1])
                if len(rows)==2 and len(rows[0])==len(rows[1]):
                    qs=list(map(list,zip(*rows)));break
            if qs:break
    if qs and len(qs)==2:half=True
    meta='';date=re.search(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b',text)
    if date:
        try:meta=datetime.strptime(date[0],'%m/%d/%Y').strftime('%d/%m/%Y')
        except ValueError:pass
    return {'meta':meta,'quarters':qs,'teams':groups,'warnings':warnings[:25],'importFormat':'college','periodType':'halves' if half else 'quarters'}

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
    for x,y,u,v in lines.reshape(-1,4):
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

def photographed_table_retry(im, scale_up=1.5, remove_rules=False, illumination=False):
    """Retry a skewed paper table whose top edge is obscured by a dark object."""
    import cv2,numpy as np
    h,w=im.shape
    scale=min(1.,1024/max(h,w))
    sample=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    sh,sw=sample.shape
    # Keep ordinary screenshots and clean documents on the original reader.
    upper=np.mean(sample[:max(1,int(sh*.10))]<85,axis=1)
    if np.count_nonzero(upper>.37)<sh*.014:return None
    lines=cv2.HoughLinesP(cv2.Canny(sample,50,150),1,np.pi/1800,65,
                          minLineLength=int(sw*.30),maxLineGap=25)
    if lines is None:return None
    rules=[]
    for x,y,u,v in lines.reshape(-1,4):
        span=abs(u-x); yy=(y+v)/2/sh
        if span<sw*.32 or not .075<yy<.74 or abs(v-y)>=.085*span:continue
        rules.append((yy,(v-y)/(u-x),span))
    early=[(y,a,n) for y,a,n in rules if y<=.23 and n>=sw*.58]
    late=[(y,a,n) for y,a,n in rules if y>=.53]
    if len(early)<2 or len(late)<2:return None
    ya,sa,_=np.median(early,axis=0);yb,sb,_=np.median(late,axis=0)
    if yb-ya<.28 or not .018<=abs(sa)<=.078:return None
    a=round(float(np.clip((sb-sa)/(yb-ya),-.07,.07))*.85,3)
    b=round(float(sa-a*ya+np.clip(sa*.50,-.024,.024)),3)
    if illumination:
        # Alternative geometry and local background normalization for photographed
        # college tables: weaker perspective correction avoids warping small digits.
        a=round(float(np.clip((sb-sa)/(yb-ya),-.07,.07))*.75,3)
        b=round(float(sa-a*ya+np.clip(sa*.15,-.012,.012)),3)
        y,x=np.indices((h,w),dtype=np.float32)
        out=cv2.remap(im,x,(y+(a*y/h+b)*(x-w/2)).astype(np.float32),cv2.INTER_CUBIC,borderValue=255)
        top=round(float(np.clip(ya-.025,.035,.115)),3)
        out=out[int(h*top):int(h*.92),int(w*.015):int(w*.96)]
        out=cv2.divide(out,cv2.GaussianBlur(out,(0,0),25),scale=240)
        scale=min(2.,3600/max(out.shape))
        return cv2.resize(out,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC) if scale>1 else out
    y,x=np.indices((h,w),dtype=np.float32)
    out=cv2.remap(im,x,(y+(a*y/h+b)*(x-w/2)).astype(np.float32),cv2.INTER_CUBIC,borderValue=255)
    top=round(float(np.clip(ya-.037,.035,.115)),2)
    # A wider retry avoids clipping tight document margins.
    end_y,end_x=(.97,.985) if remove_rules else (.91,.96)
    out=out[int(h*top):int(h*end_y),int(w*.02):int(w*end_x)]
    if remove_rules:
        ink=cv2.adaptiveThreshold(out,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,35,13)
        rules=cv2.morphologyEx(ink,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(max(75,w//16),1)))
        if cv2.countNonZero(rules):
            rules=cv2.dilate(rules,np.ones((3,3),np.uint8))
            out=cv2.inpaint(out,rules,3,cv2.INPAINT_TELEA)
    scale=min(scale_up,3600/max(out.shape))
    return cv2.resize(out,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC) if scale>1 else out


# Official NCAA / StatCrew-style tables: FG, 3P, FT, OR DR TOT, PF FD,
# TP AS TO ST BS BA +/-; unlike the whole-minute college layout, totals
# omit the minutes cell. Match the schema, not a particular school.
NCAA_HEAD=re.compile(r'^(.+?)\s*[-–—]\s*(\d{1,3})\s+Record\s*[:.]?\s*\d+\s*[-–.]\s*\d+',re.I)
NCAA_KEYS=('oreb','dreb','reb','pf','fd','pts','ast','to','stl','blocks','blocked','pm')
NCAA_SHOTS=re.compile(r'^\s*'+COL_PAIR+r'\s+'+COL_PAIR+r'\s+'+COL_PAIR+r'(?:\s+(.*))?    # A full match must be parsed as a whole; never append per-quarter rosters.
    if college_layout(text):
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
)
def ncaa_page(text):
    if not (re.search(r'\bRecord\s*[:.]',text,re.I) and re.search(r'Shooting\s+By\s+Period|Technical\s+Fouls|Official\s+Basketball\s+Box',text,re.I)):return None
    groups=[];g=None;warnings=[]
    for raw in text.splitlines():
        # Vertical grid strokes often become pipe characters in OCR.
        line=re.sub(r'[|{}\[\]]',' ',raw).strip()
        head=NCAA_HEAD.match(line)
        if head:
            g={'name':head[1].strip(),'score':int(head[2]),'players':[],'total':{}}
            groups.append(g);continue
        if g is None or g['total']:continue
        tot=re.match(r'^Totals?\b\s*(.*)',line,re.I)
        player=re.match(r'^(\d{1,2})[.]?\s+(.+?)\s+(\d{1,2}:[0-5]\d)\s*(.*)',line)
        if not tot and not player:continue
        row={k:None for k in ('m2','a2','m3','a3','mf','af',*NCAA_KEYS)}
        row['min']='' if tot else player[3]
        if player:
            row.update(number=int(player[1]),name=player[2].strip(' *'))
            if not re.search(r'[A-Za-zÀ-ÿ]{2}',row['name']):continue
        rest=tot[1] if tot else player[4]
        # Side-by-side percentage summaries must not enter the player columns.
        rest=re.split(r'\b(?:[1234](?:st|nd|rd|th)\s*(?:FG|3P|FT)|GM\s*FG|3PT%|FT%|Dead\s+Ball)\b',rest,1,flags=re.I)[0].strip()
        shot=NCAA_SHOTS.match(rest)
        if shot:
            fg,fa,m3,a3,mf,af=map(colnum,shot.groups()[:6])
            if None not in (fg,fa,m3,a3,mf,af) and 0<=m3<=fg<=fa and m3<=a3<=fa and fg-m3<=fa-a3 and mf<=af:
                row.update(m2=fg-m3,a2=fa-a3,m3=m3,a3=a3,mf=mf,af=af)
            tail=(shot[7] or '').split()
            # Do not shift later cells into earlier columns if a number is lost.
            if len(tail)==len(NCAA_KEYS):
                for k,v in zip(NCAA_KEYS,tail):
                    row[k]=int(v) if k=='pm' and re.fullmatch(r'[+-]?\d{1,3}',v) else colnum(v)
        if tot:
            row['pts']=g['score']
            g['total']=row
        else:
            if any(p['name'].casefold()==row['name'].casefold() for p in g['players']):continue
            if any(p['number']==row['number'] for p in g['players']):
                row['number']=None;warnings.append('Verify jersey number: '+row['name'])
            g['players'].append(row)
    if len(groups)!=2 or any(len(g['players'])<3 or not g['total'] for g in groups):return None
    for g in groups:
        t=g['total'];ps=g['players'];keys=('m2','a2','m3','a3','mf','af')
        consistent=all(t[k] is not None and all(p[k] is not None for p in ps) and sum(p[k] for p in ps)==t[k] for k in keys)
        expected=lambda p:2*p['m2']+3*p['m3']+p['mf']
        if consistent and sum(map(expected,ps))==g['score']:
            for p in ps:
                if p['pts']!=expected(p):p['pts']=expected(p)
        else:
            warnings.append('Roster shooting totals require review: '+g['name'])
        for p in ps:
            if any(p[k] is None for k in keys) or (p['pts'] is not None and all(p[k] is not None for k in keys) and p['pts']!=expected(p)):
                warnings.append('Review shooting cells: '+p['name'])
        # Missing total minutes are intentionally left blank, not fabricated.
    # NCAA documents commonly identify halves in the right-hand summary.
    half=bool(re.search(r'\b2nd\s*(?:FG|Half|3P)',text,re.I) and not re.search(r'\b4th\s*(?:FG|Qtr|Quarter)',text,re.I))
    return {'meta':'','quarters':[],'teams':groups,'warnings':warnings[:25],'importFormat':'college','minutePrecision':'exact','periodType':'halves' if half else 'quarters'}

def normalize_document(text):
    ncaa=[m for p in text.split('\f') if (m:=ncaa_page(p))]
    if len(ncaa)==1:return 'JSP_GAME44 '+json.dumps(ncaa[0],ensure_ascii=False,separators=(',',':'))+'\n'+text
    if len(ncaa)>1:return 'JSP_WARNING44 MULTIPLE\n'+text
    # A full match must be parsed as a whole; never append per-quarter rosters.
    if college_layout(text):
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
