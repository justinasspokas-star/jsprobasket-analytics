"""Conservative coordinate-based fallback for official NCAA-style roster grids."""
import csv, io, re, json, statistics

FIELDS=('oreb','dreb','reb','pf','fd','pts','ast','to','stl','blocks','blocked','pm')

def groups(values):
    groups=[]
    for value in map(int,values):
        if groups and value-groups[-1][-1]<=2:groups[-1].append(value)
        else:groups.append([value])
    return [int(statistics.median(g)) for g in groups]

def model_from_cells(tables, evidence):
    if len(tables)!=2:return None
    if not re.search(r'official\s+basketball|shooting\s+by\s+period|technical\s+fouls|\bNCAA\b|\brecord\s*[:.]',evidence,re.I):return None
    result=[];warnings=['NCAA grid fallback: verify every extracted field against the original. Blank cells were not reliably read.']
    for ti,(heading,rows) in enumerate(tables):
        head=re.search(r'^\s*(.+?)\s*[-–—]\s*(\d{1,3})\s+Record\b',heading,re.I|re.M)
        team={'name':head[1].strip() if head else ('Home team' if ti==0 else 'Away team'),'score':int(head[2]) if head else None,'players':[],'total':{}}
        def number(s,signed=False):
            s=s.strip()
            return int(s) if re.fullmatch(r'[+-]?\d{1,3}' if signed else r'\d{1,3}',s) else None
        def pair(s):
            m=re.fullmatch(r'(\d{1,3})\s*[-–—/]\s*(\d{1,3})',s.strip())
            if not m:return None,None
            a,b=map(int,m.groups());return (a,b) if a<=b else (None,None)
        for label,values in rows:
            if len(values)!=16:continue
            total=bool(re.fullmatch(r'\s*Totals?\s*',label,re.I))
            player=re.fullmatch(r'\s*(\d{1,2})\s*[.*]?\s*(.+?)\s*',label)
            if not total and (not player or not re.search(r'[^\W\d_]{2}',player[2],re.U) or re.search(r'\b(?:team|totals?|player|name)\b',player[2],re.I)):continue
            mins=values[0].strip();m=re.fullmatch(r'(\d{1,3}):([0-5]\d)',mins)
            row={k:number(v,k=='pm') for k,v in zip(FIELDS,values[4:])}
            row['min']=mins if m and (total or int(m[1])<=80) else ''
            fg,fa=pair(values[1]);m3,a3=pair(values[2]);mf,af=pair(values[3]);row.update(m2=None,a2=None,m3=m3,a3=a3,mf=mf,af=af)
            if None not in (fg,fa,m3,a3) and fg>=m3 and fa>=a3 and fg-m3<=fa-a3:row.update(m2=fg-m3,a2=fa-a3)
            if row['pts'] is not None and all(row[k] is not None for k in ('m2','m3','mf')) and row['pts']!=2*row['m2']+3*row['m3']+row['mf']:
                warnings.append('Verify points and shooting: '+label)
            if total:
                team['total']=row
                if team['score'] is None:team['score']=row['pts']
                elif row['pts'] is not None and team['score']!=row['pts']:warnings.append('Verify final score: '+team['name'])
                continue
            if not row['min'] and sum(row[k] is not None for k in ('pts','m2','m3','mf','reb','ast'))<2:continue
            row.update(number=int(player[1]),name=player[2].strip(' *'))
            if any(p['number']==row['number'] for p in team['players']):warnings.append('Verify duplicate jersey: '+row['name'])
            team['players'].append(row)
        if not team['players']:return None
        if not head:warnings.append('Verify team name and score: '+team['name'])
        if not team['total']:warnings.append('Printed team totals unreadable: '+team['name'])
        result.append(team)
    if sum(len(t['players']) for t in result)<4:return None
    half=bool(re.search(r'\b(?:2nd\s*(?:FG|Half|3P)|1st\s+2nd\s+TOT)\b',evidence,re.I)) and not re.search(r'\b4th\s*(?:FG|Qtr|Quarter)',evidence,re.I)
    return {'meta':'','quarters':[],'teams':result,'warnings':warnings[:25],'importFormat':'college','minutePrecision':'exact','periodType':'halves' if half else 'quarters','partialReview':True}

def ncaa_grid(im,folder,run,evidence=''):
    import cv2,numpy as np
    h,w=im.shape
    if min(h,w)<500:return None
    scale=min(1.,2200/max(h,w));im=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA) if scale<1 else im
    h,w=im.shape
    norm=cv2.divide(im,cv2.GaussianBlur(im,(0,0),max(9,w/70)),scale=240)
    bw=cv2.adaptiveThreshold(norm,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,31,9)
    hor=cv2.morphologyEx(bw,cv2.MORPH_OPEN,np.ones((1,max(40,w//7)),np.uint8))
    vert=cv2.morphologyEx(bw,cv2.MORPH_OPEN,np.ones((max(24,h//45),1),np.uint8))
    ys=groups(np.where((hor>0).sum(axis=1)>w*.36)[0]);blocks=[]
    for y in ys:
        if blocks and y-blocks[-1][-1]<=max(12,h*.035):blocks[-1].append(y)
        else:blocks.append([y])
    tables=[];headings=[];cw,ch=190,57
    def read(img,name,whitelist=None):
        path=folder/name;cv2.imwrite(str(path),img)
        args=['tesseract',str(path),'stdout','-l','eng','--psm','6','-c','preserve_interword_spaces=1']
        if whitelist:args+=['-c','tessedit_char_whitelist='+whitelist]
        return list(csv.DictReader(io.StringIO(run(args+['tsv'],18)),delimiter='\t'))
    for block in blocks:
        if len(block)<7 or len(block)>32:continue
        y0,y1=block[0],block[-1];height=y1-y0
        xs=groups(np.where((vert[y0:y1]>0).sum(0)>height*.53)[0]);
        # The wide player-label column distinguishes these tables from numeric summaries.
        valid=[]
        for n in (18,19):
            for i in range(len(xs)-n+1):
                x=xs[i:i+n];g=np.diff(x);mid=float(np.median(g[2:]));label=0 if n==18 else 1
                if mid>2 and g[label]>=2.2*mid and x[-1]-x[0]>w*.40 and x[0]<w*.22 and all(.4*mid<=v<=2.6*mid for v in g[label+1:]):valid.append((x,label))
        if len(valid)!=1:continue
        xs,label=valid[0];offset=label+1
        if len(xs)-1-offset!=16:continue
        gaps=np.diff(block);typical=float(np.median(gaps));rows=[(a,b) for a,b in zip(block,block[1:]) if .6*typical<=b-a<=1.65*typical]
        if len(rows)<5:continue
        nums=np.full((ch*len(rows),cw*16),255,np.uint8);names=np.full((ch*len(rows),720),255,np.uint8)
        def place(dest,cell,i,j,width):
            if cell.size==0:return
            yy,xx=np.where(cell<150)
            if not len(xx):return
            cell=cell[max(0,yy.min()-1):yy.max()+2,max(0,xx.min()-1):xx.max()+2]
            factor=min(5.,(ch-10)/cell.shape[0],(width-80 if dest is not names else width-12)/cell.shape[1]);cell=cv2.resize(cell,None,fx=factor,fy=factor,interpolation=cv2.INTER_CUBIC)
            ah,aw=cell.shape;y=i*ch+(ch-ah)//2;x=j*width+6 if dest is names else j*width+(width-aw)//2
            dest[y:y+ah,x:x+aw]=cell
        pad=max(1,int(typical*.06))
        for i,(a,b) in enumerate(rows):
            # Keep jersey and name together, but remove a separating grid line if present.
            label_img=norm[a+pad:b-pad,xs[0]+pad:xs[offset]-pad].copy()
            if label==1:
                z=xs[1]-xs[0]-pad;label_img[:,max(0,z-pad):z+pad+1]=255
            place(names,label_img,i,0,720)
            for j in range(16):place(nums,norm[a+pad:b-pad,xs[offset+j]+pad:xs[offset+j+1]-pad],i,j,cw)
        cells=[['']*16 for _ in rows];labels=['']*len(rows)
        for d in read(nums,'ncaa-numbers.png','0123456789:/-+ '):
            t=d.get('text','').strip()
            if not t or float(d.get('conf','-1'))<45:continue
            i=int((int(d['top'])+int(d['height'])/2)//ch);j=int((int(d['left'])+int(d['width'])/2)//cw)
            if 0<=i<len(rows) and 0<=j<16 and int(d['left'])>=j*cw and int(d['left'])+int(d['width'])<=(j+1)*cw:cells[i][j]+=t
        for d in read(names,'ncaa-names.png'):
            t=d.get('text','').strip()
            if not t or float(d.get('conf','-1'))<40:continue
            i=int((int(d['top'])+int(d['height'])/2)//ch)
            if 0<=i<len(rows):labels[i]+=(' ' if labels[i] else '')+t
        heading_img=norm[max(0,y0-int(typical*2)):y0,xs[0]:xs[-1]]
        path=folder/'ncaa-heading.png';cv2.imwrite(str(path),cv2.resize(heading_img,None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC))
        heading=run(['tesseract',str(path),'stdout','-l','eng','--psm','6'],8)
        tables.append((heading,list(zip(labels,cells))));headings.append(heading)
    return model_from_cells(tables,evidence+'\n'+'\n'.join(headings))
