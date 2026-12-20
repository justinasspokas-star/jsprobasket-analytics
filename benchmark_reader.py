"""Run against original, independently labelled box scores locally, not the public API.
Usage: python3 benchmark_reader.py matches.json results.json
Manifest: [{"id":"official-game-id","competition":"Primera FEB","file":"files/match.pdf",
            "scores":[100,82],"player_counts":[12,11]}]
Use distinct official game IDs. Each entry must have manually verified scores/counts.
This measures recognition and consistency, not field-level OCR accuracy unless truth is supplied.
Optional "truth": [{"number":3,"team":0,"min":"28:11","pts":7,"m2":1,...}, ...].
"""
import argparse,json,re,time,hashlib
from pathlib import Path
from server import recognize,CLOCK
from reader_guard import READER_SECONDS
from reader_formats import fiba_page

def model_from_text(text):
    if text.startswith('JSP_WARNING44 '):raise ValueError(text.splitlines()[0])
    if text.startswith('JSP_GAME44 '):return json.loads(text.splitlines()[0][11:])
    row=re.compile(r'^\s*(.*?)\s+(\d{1,3}:[0-5]\d)\s+(\d{1,3})\s+(\d+)/(\d+)\s+[\d.,]+%?\s+(\d+)/(\d+)\s+[\d.,]+%?\s+(\d+)/(\d+)\s+[\d.,]+%?\s+(.*)$')
    groups=[];players=[];partial=[];fields=['oreb','dreb','reb','ast','stl','to','blocks','blocked','pf','fd','val','pm']
    for line in text.splitlines():
        if line.startswith('JSP_PARTIAL '):
            partial.append(json.loads(line[12:]));continue
        m=row.fullmatch(line)
        if not m:continue
        p=dict(zip(['pts','m2','a2','m3','a3','mf','af'],map(int,m.groups()[2:9])));p['min']=m[2]
        tail=re.findall(r'-?\d+',m[10])
        if len(tail)==12:p.update(dict(zip(fields,map(int,tail))))
        if re.fullmatch('Totales',m[1],re.I):
            groups.append({'score':p['pts'],'total':p,'players':players});players=[]
        else:
            num=re.match(r'^\s*(\d+)\s*\*?\s*(.+)$',m[1])
            if num:p.update(number=int(num[1]),name=num[2]);players.append(p)
    if len(groups)!=2:raise ValueError('Two complete team tables not detected')
    for p in partial:
        i=p.pop('team',None)
        if i in (0,1) and not any(q.get('number')==p.get('number') and p.get('number') is not None for q in groups[i]['players']):groups[i]['players'].append(p)
    return {'teams':groups}

def consistency(model):
    warnings=[]
    for i,t in enumerate(model['teams']):
        p=[x for x in t['players'] if not x.get('dnp')]
        if not p:warnings.append(f'team {i}: empty roster');continue
        for k in ['pts','m2','a2','m3','a3','mf','af']:
            v=t['total'].get(k)
            if v is not None and all(x.get(k) is not None for x in p) and sum(x[k] for x in p)!=v:warnings.append(f'team {i}: {k} mismatch')
        if all(re.fullmatch(r'\d+:[0-5]\d',x.get('min','')) for x in p) and re.fullmatch(r'\d+:[0-5]\d',t['total'].get('min','')):
            sec=lambda x:60*int(x.split(':')[0])+int(x.split(':')[1])
            if abs(sum(sec(x['min']) for x in p)-sec(t['total']['min']))>15:warnings.append(f'team {i}: minute mismatch')
    return warnings

def main():
    ap=argparse.ArgumentParser();ap.add_argument('manifest');ap.add_argument('output');args=ap.parse_args()
    base=Path(args.manifest).resolve();entries=json.loads(base.read_text());seen=set();hashes=set();out=[]
    for e in entries:
        result={'id':str(e['id']),'competition':str(e['competition'])}
        start=time.monotonic()
        try:
            if result['id'] in seen:raise ValueError('Duplicate official match ID')
            seen.add(result['id'])
            data=(base.parent/e['file']).read_bytes()
            digest=hashlib.sha256(data).hexdigest()
            if digest in hashes:raise ValueError('Duplicate document bytes')
            hashes.add(digest)
            if len(e['scores'])!=2 or len(e['player_counts'])!=2:raise ValueError('Independently checked truth required')
            CLOCK.deadline=time.monotonic()+READER_SECONDS
            response=recognize(data,'application/octet-stream');m=model_from_text(response['text'])
            scores=[t['score'] for t in m['teams']];counts=[len(t['players']) for t in m['teams']]
            result.update(method=response['method'],scores_correct=scores==e['scores'],player_counts_correct=counts==e['player_counts'],warnings=consistency(m))
            correct=total=0
            for p in e.get('truth',[]):
                row=next((x for x in m['teams'][p['team']]['players'] if x.get('number')==p['number']),{})
                for k,v in p.items():
                    if k in ('team','number'):continue
                    total+=1;correct+=row.get(k)==v
            result.update(fields_compared=total,fields_correct=correct,passed=scores==e['scores'] and counts==e['player_counts'] and not result['warnings'] and correct==total)
        except Exception as exc:result.update(passed=False,error=str(exc)[:200])
        finally:
            if hasattr(CLOCK,'deadline'):del CLOCK.deadline
        result['seconds']=round(time.monotonic()-start,2);out.append(result)
        print(json.dumps(result,ensure_ascii=False),flush=True)
    Path(args.output).write_text(json.dumps({'distinct_ids':len(seen),'competitions':sorted({x['competition'] for x in out}),'cases':out},indent=2,ensure_ascii=False))

if __name__=='__main__':main()
