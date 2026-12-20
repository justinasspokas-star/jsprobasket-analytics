import csv, io, re, subprocess, json
import cv2
import numpy as np


def _grid_text(im, folder, run, variant=0):
    h,w=im.shape
    if w<500 or h<220:return None
    if w<850:
        scale=850/w;im=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC);h,w=im.shape
    bw=cv2.threshold(im,150,255,cv2.THRESH_BINARY_INV)[1] if variant==0 else cv2.adaptiveThreshold(im,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,31,11)
    ho=cv2.morphologyEx(bw,cv2.MORPH_OPEN,np.ones((1,max(40,w//15)),np.uint8))
    ve=cv2.morphologyEx(bw,cv2.MORPH_OPEN,np.ones((max(25,h//32),1),np.uint8))
    def groups(a):return [int(np.mean(g)) for g in np.split(a,np.where(np.diff(a)>1)[0]+1) if len(g)]
    ys=groups(np.where((ho>0).sum(1)>w*.55)[0]);xs=groups(np.where((ve>0).sum(0)>h*.2)[0])
    # Only use this layout for the 23-column FEB grid.
    if len(xs)!=24 or len(ys)<12 or xs[3]-xs[2]<3*np.median(np.diff(xs)):return None
    gaps=np.diff(ys); small=[g for g in gaps if h*.009<g<h*.04]
    if not small:return None
    typical=np.median(small)
    rows=[(a,b) for a,b in zip(ys,ys[1:]) if .65*typical<=b-a<=1.28*typical or 1.45*typical<=b-a<=2.1*typical]
    if not 8<=len(rows)<=45:return None
    cols=[0,3,4,5,7,9]+list(range(11,23)); cw,ch=(170,66) if variant==0 else (200,76)
    out=np.full((ch*len(rows),cw*len(cols)),255,np.uint8)
    names=np.full((ch*len(rows),900),255,np.uint8)
    for i,(y1,y2) in enumerate(rows):
        for j,k in enumerate(cols+[2]):
            a=im[y1+2:y2-1,xs[k]+2:xs[k+1]-1]
            if a.size==0:continue
            yy,xx=np.where(a<180)
            if not len(xx):continue
            a=a[max(0,yy.min()-1):yy.max()+2,max(0,xx.min()-1):xx.max()+2]
            width=850 if k==2 else cw-20
            scale=min(3.5 if variant==0 else 4.5,(ch-12)/a.shape[0],width/a.shape[1])
            a=cv2.resize(a,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
            ah,aw=a.shape; y=i*ch+(ch-ah)//2
            if k==2:names[y:y+ah,20:20+aw]=a
            else:
                x=j*cw+(cw-aw)//2;out[y:y+ah,x:x+aw]=a
    def read_mosaic(img,name,whitelist=None):
        p=folder/name;cv2.imwrite(str(p),img)
        args=['tesseract',str(p),'stdout','-l','eng','--psm','6','-c','preserve_interword_spaces=1']
        if whitelist:args+=['-c','tessedit_char_whitelist='+whitelist]
        return csv.DictReader(io.StringIO(run(args+['tsv'],50)),delimiter='\t')
    cells=[['']*len(cols) for _ in rows]; labels=['']*len(rows)
    for d in read_mosaic(out,'numbers.png','0123456789:./- '):
        t=d.get('text','').strip()
        if not t:continue
        i=int((int(d['top'])+int(d['height'])/2)//ch);j=int((int(d['left'])+int(d['width'])/2)//cw)
        if 0<=i<len(rows) and 0<=j<len(cols):cells[i][j]+=t
    for d in read_mosaic(names,'names.png'):
        t=d.get('text','').strip()
        if not t:continue
        i=int((int(d['top'])+int(d['height'])/2)//ch)
        if 0<=i<len(rows):labels[i]+=(' ' if labels[i] else '')+t
    # Re-read incomplete or inconsistent rows rather than silently dropping players.
    retries=0
    def candidates(i,k,pattern,original='',limit=4):
        nonlocal retries
        vals=[original] if re.fullmatch(pattern,original) else []
        y1,y2=rows[i];a=im[y1+2:y2-1,xs[k]+2:xs[k+1]-1]
        if a.size==0:return vals
        for scale,th,mode in [(3,False,'7'),(9,False,'7'),(5,True,'7'),(7,True,'7'),(5,False,'7'),(6,True,'8'),(8,True,'13')][:limit if original else 7]:
            if retries>=100:break
            retries+=1
            variant=cv2.resize(a,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
            if th:variant=cv2.threshold(variant,0,255,cv2.THRESH_BINARY|cv2.THRESH_OTSU)[1]
            b=cv2.copyMakeBorder(variant,14,14,14,14,cv2.BORDER_CONSTANT,value=255)
            p=folder/'cell.png';cv2.imwrite(str(p),b)
            args=['tesseract',str(p),'stdout','-l','eng','--psm',mode]
            if k!=2:args+=['-c','tessedit_char_whitelist=0123456789:./-']
            v=run(args,8).strip();v=re.sub(r'\s+',' ' if k==2 else '',v)
            if re.fullmatch(pattern,v) and v not in vals:vals.append(v)
            if not original and vals:break
        return vals
    def cell(i,k,pattern):
        vals=candidates(i,k,pattern);return vals[0] if vals else ''
    from itertools import product
    minute=r'\d{1,3}:[0-5]\d'; integer=r'\d{1,3}'; shot=r'\d{1,3}/\d{1,3}'
    def shot_ok(v):
        if not re.fullmatch(integer,v[0]) or not all(re.fullmatch(shot,x) for x in v[1:]):return False
        ma=[tuple(map(int,x.split('/'))) for x in v[1:]]
        return all(m<=a for m,a in ma) and sum(m*k for (m,a),k in zip(ma,[2,3,1]))==int(v[0])
    for i,c in enumerate(cells):
        if not (re.fullmatch(minute,c[1]) or (c[0].isdigit() and re.search(r'[A-Za-z]{2}',labels[i])) or (re.search(r'[A-Za-z]{2}',labels[i]) and sum('/' in x for x in c[3:6])>=2)):continue
        if not re.fullmatch(minute,c[1]):c[1]=cell(i,cols[1],minute)
        if not re.fullmatch(minute,c[1]):continue
        total=int(c[1].split(':')[0])>=200
        if not total and not c[0].isdigit():c[0]=cell(i,cols[0],r'\d{1,2}')
        if not total and not re.search(r'[A-Za-z]{2}',labels[i]):labels[i]=cell(i,2,r'[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ .’\-]{2,}')
        for j,pat in [(2,integer),(3,shot),(4,shot),(5,shot)]:
            if not re.fullmatch(pat,c[j]):c[j]=cell(i,cols[j],pat)
        if not shot_ok(c[2:6]):
            opts=[candidates(i,cols[j],pat,c[j],3) for j,pat in [(2,integer),(3,shot),(4,shot),(5,shot)]]
            valid=[x for x in product(*opts) if shot_ok(x)]
            if len(valid)==1:c[2:6]=list(valid[0])
        for j in range(6,18):
            if not re.fullmatch(r'-?\d+',c[j]):c[j]=cell(i,cols[j],r'-?\d+')
        if all(c[j].isdigit() for j in (6,7,8)) and int(c[6])+int(c[7])!=int(c[8]):
            opts=[candidates(i,cols[j],integer,c[j],3) for j in (6,7,8)]
            valid=[x for x in product(*opts) if int(x[0])+int(x[1])==int(x[2])]
            if len(valid)==1:c[6:9]=list(valid[0])
        for j in (16,17):
            k=cols[j];y1,y2=rows[i];a=im[y1+2:y2-1,xs[k]+2:xs[k+1]-1]
            if a.size==0:continue
            mask=(a<155).astype(np.uint8);n,_,stats,_=cv2.connectedComponentsWithStats(mask)
            comps=sorted([(x,y,ww,hh,area) for x,y,ww,hh,area in stats[1:] if area>=2],key=lambda t:t[0])
            if len(comps)>1:
                x,y,ww,hh,area=comps[0]
                if ww>=2 and ww>=1.6*hh and x+ww<=comps[1][0]+1 and .25*a.shape[0]<=y<=.8*a.shape[0]:
                    if c[j].isdigit():c[j]='-'+c[j]
    # Re-read the affected shooting column when player and team totals disagree.
    team_rows=[]
    for i,c in enumerate(cells):
        if not re.fullmatch(minute,c[1]):continue
        if int(c[1].split(':')[0])<200:
            if c[0].isdigit() and re.search(r'[A-Za-z]{2}',labels[i]):team_rows.append(i)
            continue
        group=team_rows+[i];team_rows=[]
        if len(group)<3:continue
        for j in (3,4,5):
            old=[cells[r][j] for r in group]
            if not all(re.fullmatch(shot,v) for v in old):continue
            pairs=[tuple(map(int,v.split('/'))) for v in old]
            if all(sum(v[k] for v in pairs[:-1])==pairs[-1][k] for k in (0,1)):continue
            hh,ww=88,340
            canvas=np.full((hh*len(group),ww),255,np.uint8)
            k=cols[j]
            for pos,r in enumerate(group):
                y1,y2=rows[r];a=im[y1+2:y2-1,xs[k]+2:xs[k+1]-1]
                if a.size==0:continue
                yy,xx=np.where(a<180)
                if not len(xx):continue
                a=a[max(0,yy.min()-1):yy.max()+2,max(0,xx.min()-1):xx.max()+2]
                scale=min(6,(hh-18)/a.shape[0],(ww-40)/a.shape[1]);a=cv2.resize(a,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
                ah,aw=a.shape;y=pos*hh+(hh-ah)//2;x=(ww-aw)//2
                canvas[y:y+ah,x:x+aw]=a
            reread=['']*len(group)
            try:
                for d in read_mosaic(canvas,'shot_recheck.png','0123456789/'):
                    v=d.get('text','').strip()
                    if not v:continue
                    pos=int((int(d['top'])+int(d['height'])/2)//hh)
                    if 0<=pos<len(group):reread[pos]+=v
            except (ValueError,OSError,subprocess.TimeoutExpired):continue
            proposed=[v if re.fullmatch(shot,v) else old[n] for n,v in enumerate(reread)]
            pp=[tuple(map(int,v.split('/'))) for v in proposed]
            if not all(sum(v[k] for v in pp[:-1])==pp[-1][k] for k in (0,1)):continue
            if not all(shot_ok(cells[r][2:j]+[v]+cells[r][j+1:6]) for r,v in zip(group,proposed)):continue
            for r,v in zip(group,proposed):cells[r][j]=v
    p=folder/'header.png'
    cv2.imwrite(str(p),cv2.resize(im[:ys[0]],None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC))
    head=run(['tesseract',str(p),'stdout','-l','eng','--psm','6'],20)
    result=[head]; count=0; team=0; partial=[]
    def numval(v):
        return int(v) if re.fullmatch(r'-?\d+',v) else None
    for c,name in zip(cells,labels):
        num,mins,pts,*rest=c
        total=bool(re.fullmatch(minute,mins) and int(mins.split(':')[0])>=200)
        identified=bool(re.search(r'[A-Za-z]{2}',name) and (num.isdigit() or (re.fullmatch(minute,mins) and sum('/' in x for x in rest[:3])>=2)))
        shots=rest[:3];tail=rest[3:]
        if not (total or identified):continue
        if not re.fullmatch(minute,mins) or not shot_ok([pts,*shots]) or (not total and not num.isdigit()):
            if not total and team<2:
                p={'team':team,'name':name,'number':numval(num),'min':mins if re.fullmatch(minute,mins) else '', 'pts':numval(pts)}
                for mk,ak,v in zip(('m2','m3','mf'),('a2','a3','af'),shots):
                    p[mk],p[ak]=tuple(map(int,v.split('/'))) if re.fullmatch(shot,v) else (None,None)
                for k,v in zip(('oreb','dreb','reb','ast','stl','to','blocks','blocked','pf','fd','val','pm'),tail):p[k]=numval(v)
                partial.append('JSP_PARTIAL '+json.dumps(p,ensure_ascii=False))
            continue
        ma=[tuple(map(int,v.split('/'))) for v in shots]
        shottext=' '.join(f'{m}/{a} {100*m/a if a else 0:.1f}' for m,a in ma)
        tailtext=' '.join(tail) if all(re.fullmatch(r'-?\d+',v) for v in tail) else '?'
        result.append(f'{"Totales" if total else num+" "+name} {mins} {pts} {shottext} {tailtext}')
        if total:team+=1
        else:count+=1
    return '\n'.join(result+partial) if count>=6 and team==2 else None



def quality(text):
    if not text:return (999999,0)
    rows=[]; errors=0; count=0; teams=0; partial=0
    for line in text.splitlines():
        if line.startswith('JSP_PARTIAL '):partial+=1;continue
        m=re.match(r'^(.*) (\d{1,3}):([0-5]\d) (\d+) (\d+)/(\d+) [\d.]+ (\d+)/(\d+) [\d.]+ (\d+)/(\d+) [\d.]+ (.*)$',line)
        if not m:continue
        values=[int(m[2])*60+int(m[3]),*map(int,m.groups()[3:10])]
        pts,m2,a2,m3,a3,mf,af=values[1:]
        if not (m2<=a2 and m3<=a3 and mf<=af and pts==2*m2+3*m3+mf):errors+=20
        tail=m[11].split()
        if len(tail)!=12 or not all(re.fullmatch(r'-?\d+',x) for x in tail):errors+=5
        elif int(tail[0])+int(tail[1])!=int(tail[2]):errors+=5
        if m[1]=='Totales':
            teams+=1
            if len(rows)<3:errors+=100
            errors+=max(0,abs(sum(row[0] for row in rows)-values[0])-15)//5
            errors+=sum(abs(sum(row[k] for row in rows)-v) for k,v in enumerate(values[1:],1))
            rows=[]
        else:
            count+=1;rows.append(values)
    errors+=10*partial+20*len(rows)
    return (errors+10000*abs(2-teams),-count)

def grid_text(im,folder,run):
    first=None
    try:first=_grid_text(im,folder,run)
    except (ValueError,OSError,cv2.error,subprocess.TimeoutExpired):pass
    if first is not None and quality(first)[0]==0:return first
    try:second=_grid_text(im,folder,run,1)
    except (ValueError,OSError,cv2.error,subprocess.TimeoutExpired):return first
    return second if quality(second)<quality(first) else first
