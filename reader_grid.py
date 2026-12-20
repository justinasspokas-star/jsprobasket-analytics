import csv, io, re
import cv2
import numpy as np


def grid_text(im, folder, run):
    h,w=im.shape
    if w<650 or h<250:return None
    bw=cv2.threshold(im,150,255,cv2.THRESH_BINARY_INV)[1]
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
    cols=[0,3,4,5,7,9]+list(range(11,23)); cw,ch=170,66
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
            scale=min(3.5,(ch-12)/a.shape[0],width/a.shape[1])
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
    # Retry only unclear fields, with a bounded number of extra subprocesses.
    retries=0
    def cell(i,k,pattern):
        nonlocal retries
        y1,y2=rows[i];a=im[y1+2:y2-1,xs[k]+2:xs[k+1]-1]
        if a.size==0:return ''
        for scale,th in [(3,False),(9,False),(5,True),(7,True),(5,False)]:
            if retries>=45:return ''
            retries+=1
            variant=cv2.resize(a,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
            if th:variant=cv2.threshold(variant,0,255,cv2.THRESH_BINARY|cv2.THRESH_OTSU)[1]
            b=cv2.copyMakeBorder(variant,14,14,14,14,cv2.BORDER_CONSTANT,value=255)
            p=folder/'cell.png';cv2.imwrite(str(p),b)
            v=run(['tesseract',str(p),'stdout','-l','eng','--psm','7','-c','tessedit_char_whitelist=0123456789:./-'],8).strip().replace(' ','')
            if re.fullmatch(pattern,v):return v
        return ''
    for i,c in enumerate(cells):
        if not re.fullmatch(r'\d{1,3}:\d{2}',c[1]):continue
        if not c[2].isdigit():c[2]=cell(i,cols[2],r'\d+')
        if not c[2].isdigit():continue
        for j in (3,4,5):
            if not re.fullmatch(r'\d+/\d+',c[j]):c[j]=cell(i,cols[j],r'\d+/\d+')
        for j in range(6,18):
            if not re.fullmatch(r'-?\d+',c[j]):c[j]=cell(i,cols[j],r'-?\d+')
        for j in (16,17):
            k=cols[j];y1,y2=rows[i];a=im[y1+2:y2-1,xs[k]+2:xs[k+1]-1]
            if a.size==0:continue
            mask=(a<155).astype(np.uint8);n,_,stats,_=cv2.connectedComponentsWithStats(mask)
            comps=sorted([(x,y,ww,hh,area) for x,y,ww,hh,area in stats[1:] if area>=2],key=lambda t:t[0])
            if len(comps)>1:
                x,y,ww,hh,area=comps[0]
                if ww>=2 and ww>=1.6*hh and x+ww<=comps[1][0]+1 and .25*a.shape[0]<=y<=.8*a.shape[0]:
                    if c[j].isdigit():c[j]='-'+c[j]
    p=folder/'header.png'
    cv2.imwrite(str(p),cv2.resize(im[:ys[0]],None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC))
    head=run(['tesseract',str(p),'stdout','-l','eng','--psm','6'],20)
    result=[head]; count=0
    for c,name in zip(cells,labels):
        num,mins,pts,*rest=c
        if not re.fullmatch(r'\d{1,3}:\d{2}',mins) or not pts.isdigit():continue
        total=mins.startswith('200:') or mins.startswith('225:') or mins.startswith('250:')
        if not total and (not num.isdigit() or not name):continue
        shots=rest[:3];tail=rest[3:]
        if not all(re.fullmatch(r'\d+/\d+',v) for v in shots):continue
        ma=[tuple(map(int,v.split('/'))) for v in shots]
        if any(m>a for m,a in ma) or sum(m*k for (m,a),k in zip(ma,[2,3,1]))!=int(pts):continue
        shottext=' '.join(f'{m}/{a} {100*m/a if a else 0:.1f}' for m,a in ma)
        tailtext=' '.join(tail) if all(re.fullmatch(r'-?\d+',v) for v in tail) else '?'
        result.append(f'{"Totales" if total else num+" "+name} {mins} {pts} {shottext} {tailtext}')
        if not total:count+=1
    return '\n'.join(result) if count>=6 and sum(l.startswith('Totales ') for l in result)>=2 else None
