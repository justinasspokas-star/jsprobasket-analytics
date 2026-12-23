"""Photographed NCAA sheets read with RapidOCR (local, free). Unread cells stay null."""
import re, cv2, numpy as np
KEYS='oreb dreb reb pf fd pts ast to stl blocks blocked pm'.split()
ENGINE=None

def read(path):
    global ENGINE
    from rapidocr_onnxruntime import RapidOCR
    if ENGINE is None:ENGINE=RapidOCR(det_limit_side_len=1280,det_limit_type='max',intra_op_num_threads=1)
    im=cv2.imread(str(path))
    s=1700/im.shape[1];im=cv2.resize(im,None,fx=s,fy=s,interpolation=cv2.INTER_CUBIC)
    res,_=ENGINE(im)
    if not res:return None
    slope=float(np.median([(b[1][1]-b[0][1])/(b[1][0]-b[0][0]) for b,t,c in res if b[1][0]-b[0][0]>150] or [0]))
    # words as (centre x, level y, text, left x)
    W=[]
    for b,t,c in res:
        x=(b[0][0]+b[2][0])/2;W.append((x,(b[0][1]+b[2][1])/2-slope*x,t.strip(),b[0][0]))
    heads=[]
    for x,y,t,l in sorted(W,key=lambda w:w[1]):
        m=re.match(r'^(.{5,}?)\s*[-–]\s*(\d{2,3})(?!\d)',t)
        if m and x<im.shape[1]*.5 and re.search(r'[A-Za-z]{4}',m[1]):heads.append((y,m[1].strip(),int(m[2])))
    if len(heads)!=2:return None
    side=min([w[3] for w in W if w[2].startswith('Shooting')] or [im.shape[1]])-8
    groups=[];warnings=['Photo read: compare with the original before saving.']
    for y0,name,score in heads:
        totals=[w for w in W if w[2].startswith('Total') and w[1]>y0]
        if not totals:return None
        end=min(w[1] for w in totals)
        clocks=sorted([w for w in W if y0<w[1]<end and re.fullmatch(r'\d{1,2}:\d\d',w[2])],key=lambda w:w[1])
        if len(clocks)<5:return None
        left=float(np.median([w[0] for w in clocks]))+25
        rows=[[w for w in W if abs(w[1]-c[1])<11] for c in clocks]+[[w for w in W if abs(w[1]-end)<13]]
        xs=sorted(w[0] for r in rows[:-1] for w in r if left<w[0]<side and len(w[2])<=5)
        for gap in range(20,7,-1):
            cl=[c for c in np.split(np.array(xs),np.flatnonzero(np.diff(xs)>gap)+1) if len(c)>1]
            if len(cl)==15:break
        else:return None
        cols=[float(np.median(c)) for c in cl]
        team={'name':name,'score':score,'players':[],'total':{}}
        for i,row in enumerate(rows):
            total=i==len(clocks);yy=end if total else clocks[i][1]
            cells=['']*15
            for x,y,t,l in row:
                if left<x<side:
                    k=min(range(15),key=lambda j:abs(cols[j]-x))
                    if abs(cols[k]-x)<15:cells[k]=t.replace(' ','')
            for k,x in enumerate(cols):
                if cells[k]:continue
                # Re-read one missed cell without text detection.
                cy=int(yy+slope*x);half=26 if k<3 else 13
                crop=im[max(0,cy-11):cy+11,int(x-half):int(x+half)]
                out,_=ENGINE(crop,use_det=False,use_cls=False,use_rec=True)
                if out and float(out[0][1])>.8:cells[k]=out[0][0].strip()
            p={k:None for k in ('m2','a2','m3','a3','mf','af',*KEYS)}
            if total:p.update(name='Totals',min='')
            else:
                label=' '.join(w[2] for w in sorted(row) if w[0]<left-60)
                m=re.match(r'^(\d{1,2})?\s*(.*)$',label)
                p.update(number=int(m[1]) if m[1] else None,name=m[2].strip() or f'Player {i+1}',min=clocks[i][2])
            fg,th,ft=[(int(m[1]),int(m[2])) if (m:=re.fullmatch(r'(\d{1,2})-(\d{1,2})',v)) and int(m[1])<=int(m[2]) else None for v in cells[:3]]
            if th:p['m3'],p['a3']=th
            if ft:p['mf'],p['af']=ft
            if fg and th and fg[0]>=th[0] and fg[1]>=th[1]:p['m2'],p['a2']=fg[0]-th[0],fg[1]-th[1]
            for k,v in zip(KEYS,cells[3:]):
                if re.fullmatch(r'[+-]?\d{1,3}',v):p[k]=int(v)
            if total:p['pts']=score;team['total']=p
            else:team['players'].append(p)
        # Never keep numbers that contradict basketball arithmetic without saying so.
        for p in team['players']:
            v=[p[k] for k in ('m2','m3','mf','pts')]
            if None not in v and 2*v[0]+3*v[1]+v[2]!=v[3]:warnings.append('Verify points and shooting: '+p['name'])
            if None not in (p['oreb'],p['dreb'],p['reb']) and p['oreb']+p['dreb']!=p['reb']:warnings.append('Verify rebounds: '+p['name'])
        pts=[p['pts'] for p in team['players']]
        if None in pts or sum(pts)!=score:warnings.append('Player points do not add up to the score: '+name)
        groups.append(team)
    return {'meta':'','quarters':[],'teams':groups,'warnings':warnings[:25],'importFormat':'universal','periodType':'halves'}

if __name__=='__main__':
    import sys,json
    print(json.dumps(read(sys.argv[1]),ensure_ascii=False))
