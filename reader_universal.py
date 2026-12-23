"""Fallback reader: header-mapped columns by word position. Unread cells stay null."""
import re, csv, io, json, html
A={'number':'# NO NUM Nº DORSAL','name':'PLAYER NAME JUGADOR NOMBRE','min':'MIN MINS MP',
'pts':'PTS PT PUNTOS PUNTI TP','fg':'FG FGM-A TC','m2':'2PM','a2':'2PA','s2':'2P 2PT 2FG 2PM-A T2',
'm3':'3PM','a3':'3PA','s3':'3P 3PT 3FG 3PM-A T3','fgm':'FGM','fga':'FGA','mf':'FTM','af':'FTA','sf':'FT FTM-A TL',
'oreb':'OR OREB ORB RO RBO','dreb':'DR DREB DRB RD RBD','reb':'REB TRB TR RT TOT','ast':'AST AS A ASIS',
'to':'TO TOV PER BP','stl':'STL ST REC BR','blocks':'BLK BS BLOCKS TAP TF','pf':'PF FC FP','pm':'+/- ±','val':'EFF VAL PIR'}
ALIAS={a:k for k,v in A.items() for a in v.split()}
SHOTS={'fg':('fgm','fga'),'s2':('m2','a2'),'s3':('m3','a3'),'sf':('mf','af')}
STATS='pts m2 a2 m3 a3 mf af oreb dreb reb ast to stl blocks pf pm val'.split()

def pdf_words(xml):
    out=[]
    for n,page in enumerate(re.findall(r'<page\b.*?</page>',xml,re.S)):
        for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>',page):
            out.append((n,*map(float,m.groups()[:4]),html.unescape(m[5])))
    return out

def tsv_words(tsv,page=0):
    out=[]
    for d in csv.DictReader(io.StringIO(tsv),delimiter='\t',quoting=csv.QUOTE_NONE):
        t=(d.get('text') or '').strip().strip('|[]')
        if t:
            x,y,w,h=(float(d[k]) for k in ('left','top','width','height'))
            out.append((page,x,y,x+w,y+h,t))
    return out

def lines(words):
    out=[]
    for w in sorted(words,key=lambda w:(w[0],(w[2]+w[4])/2)):
        c=(w[2]+w[4])/2
        if out and out[-1][0]==w[0] and abs(c-out[-1][1])<(w[4]-w[2])*.6:out[-1][2].append(w)
        else:out.append([w[0],c,[w]])
    return [sorted(l[2],key=lambda w:w[1]) for l in out]

def header(line):
    cols=[((w[1]+w[3])/2,ALIAS[w[5].upper().rstrip('.')]) for w in line if w[5].upper().rstrip('.') in ALIAS]
    keys={k for _,k in cols}
    return cols if len(cols)>=4 and keys&{'pts','fg','s2','fgm'} else None

def num(s):return int(s) if re.fullmatch(r'[+-]?\d{1,3}',s) else None

def row(line,cols):
    stat=[c for c in cols if c[1] not in ('name','number')]
    gaps=[b[0]-a[0] for a,b in zip(stat,stat[1:])]
    step=min(gaps) if gaps else 30
    left=stat[0][0]-max(step*.6,line[0][4]-line[0][2])
    label=[w[5] for w in line if (w[1]+w[3])/2<left]
    cells={}
    for w in line:
        x=(w[1]+w[3])/2
        if x<left:continue
        d,i=min((abs(x-c),i) for i,(c,_) in enumerate(cols))
        if d<=max(step,w[3]-w[1])*.75:cells.setdefault(i,[]).append(w[5])
    p={k:None for k in STATS};p.update(min='',number=None)
    extra={}
    for i,v in cells.items():
        k=cols[i][1];v=''.join(v)
        if k=='min':p['min']=v if re.fullmatch(r'\d{1,3}:[0-5]\d',v) else (v+':00' if num(v) is not None else '')
        elif k in SHOTS:
            m=re.fullmatch(r'(\d{1,3})[/-](\d{1,3})',v)
            if m and int(m[1])<=int(m[2]):extra[SHOTS[k][0]],extra[SHOTS[k][1]]=int(m[1]),int(m[2])
        elif k not in ('name','number'):extra[k]=num(v)
    p.update({k:v for k,v in extra.items() if k in STATS})
    for two,three,fg in (('m2','m3','fgm'),('a2','a3','fga')):
        if p[two] is None and p[three] is not None and extra.get(fg) is not None and extra[fg]>=p[three]:p[two]=extra[fg]-p[three]
    text=' '.join(label).strip()
    m=re.match(r'^\*?\s*#?(\d{1,2})\b[.*\s]*(.*)$',text)
    if m:p['number'],text=int(m[1]),m[2]
    p['name']=text.strip(' *')
    return p,len(cells)

def read(words):
    teams=[];team=None;cols=None;prev=''
    for line in lines(words):
        text=' '.join(w[5] for w in line)
        h=header(line)
        if h:
            cols=h;team={'name':prev or f'Team {len(teams)+1}','score':None,'total':{},'players':[]}
            teams.append(team);continue
        if team is not None:
            p,filled=row(line,cols)
            if re.match(r'(?i)^(team\s+)?total',p['name']):
                team['total']=p;team['score']=p['pts'];team=None
            elif re.search(r'[^\W\d_]{2}',p['name']) and (filled>=3 or re.search(r'(?i)\bDNP\b',text)):
                p['dnp']=bool(re.search(r'(?i)\bDNP\b',text));team['players'].append(p)
        if re.search(r'[^\W\d_]{3}',text) and len(re.findall(r'\d',text))<5:prev=text[:80]
    teams=[t for t in teams if t['players']]
    if len(teams)!=2:return None
    warnings=['Universal reader: check every value against the original.']
    for t in teams:
        if t['score'] is None:warnings.append('Final score not read: '+t['name'])
        for p in t['players']:
            v=[p[k] for k in ('pts','m2','m3','mf')]
            if None not in v and v[0]!=2*v[1]+3*v[2]+v[3]:warnings.append('Points do not match shooting: '+p['name'])
        pts=[p['pts'] for p in t['players'] if not p.get('dnp')]
        if t['score'] is not None and None not in pts and sum(pts)!=t['score']:warnings.append('Player points do not add up to the score: '+t['name'])
    return {'meta':'','quarters':[],'teams':teams,'warnings':warnings[:25],'importFormat':'universal'}

def apply(text,words):
    m=read(words)
    return 'JSP_GAME44 '+json.dumps(m,ensure_ascii=False,separators=(',',':'))+'\n'+text if m else None
