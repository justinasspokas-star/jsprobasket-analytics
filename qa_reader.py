"""Offline release checks. Generated cases are not a real-match benchmark."""
import unittest, tempfile, io, re, json, random
from pathlib import Path
from email.message import Message
from reader_guard import *
from reader_formats import normalize_document, fiba_page
from reader_grid import quality

def fixture(seed):
    rnd=random.Random(seed)
    n=5+seed%5
    def side(name):
        players=[]
        totals=[0]*8
        for i in range(n):
            sec=12000//n+(1 if i<12000%n else 0)
            m2=rnd.randrange(5); a2=m2+rnd.randrange(5)
            m3=rnd.randrange(4); a3=m3+rnd.randrange(5)
            mf=rnd.randrange(4); af=mf+rnd.randrange(4)
            nums=[m2+m3,a2+a3,m2,a2,m3,a3,mf,af]
            totals=[x+y for x,y in zip(totals,nums)]
            shots=' '.join(f'{a}/{b} {100*a/b if b else 0:.1f}' for a,b in zip(nums[::2],nums[1::2]))
            pts=2*m2+3*m3+mf
            players.append(f'{i} Player {name} {i} {sec//60}:{sec%60:02d} {shots} 0 0 0 0 0 0 0 0 0 0 {pts}')
        shots=' '.join(f'{a}/{b} {100*a/b if b else 0:.1f}' for a,b in zip(totals[::2],totals[1::2]))
        pts=2*totals[2]+3*totals[4]+totals[6]
        return pts,'\n'.join(players+[f'Totals 200:00 {shots} 0 0 0 0 0 0 0 0 0 0 {pts}'])
    a,x=side('A');b,y=side('B')
    return f'FIBA Box Score\nTeam A {a} - {b} Team B\n{x}\n{y}',[a,b],n

class ReleaseChecks(unittest.TestCase):
    def test_formats_50_generated(self):
        for i in range(50):
            with self.subTest(case=i):
                text,scores,n=fixture(i)
                model=fiba_page(text)
                self.assertIsNotNone(model)
                self.assertEqual([t['score'] for t in model['teams']],scores)
                self.assertEqual([len(t['players']) for t in model['teams']],[n,n])
                self.assertTrue(all(p['val'] is None for t in model['teams'] for p in t['players']))
                self.assertTrue(normalize_document(text).startswith('JSP_GAME44 '))
    def test_partial_and_multiple(self):
        self.assertTrue(normalize_document('TC2P\nTotales 50:00 10\nTotales 50:00 12').startswith('JSP_WARNING44 PARTIAL'))
        page='TC2P\nTotales 200:00 10\nTotales 200:00 12'
        self.assertTrue(normalize_document(page+'\f'+page).startswith('JSP_WARNING44 MULTIPLE'))
        self.assertEqual(normalize_document(page+'\fTC2P\nTotales 50:00 4\nTotales 50:00 5'),page)
    def test_invalid_fiba(self):
        txt,_,_=fixture(0)
        self.assertIsNone(fiba_page(txt.replace('200:00','50:00')))
        self.assertTrue(normalize_document('FIBA Box Score\nbad').startswith('JSP_WARNING44 FIBA_UNVERIFIED'))
    def test_mime(self):
        self.assertEqual(validate_file(b'%PDF-1.7','application/pdf'),'pdf')
        with self.assertRaises(Rejected):validate_file(b'not pdf','application/pdf')
        with self.assertRaises(Rejected):validate_file(b'%PDF-1.7','image/png')
    def test_content_length(self):
        h=Message();h['Content-Length']='100';self.assertEqual(read_length(h),100)
        h['Content-Length']='100'
        with self.assertRaises(Rejected):read_length(h)
        h=Message();h['Content-Length']=str(MAX_BYTES+1)
        with self.assertRaises(Rejected):read_length(h)
        h=Message();h['Content-Length']='100';h['Transfer-Encoding']='chunked'
        with self.assertRaises(Rejected):read_length(h)
    def test_limiter(self):
        clock=[1.]
        l=Limiter(per=2,global_limit=3,window=10,clock=lambda:clock[0])
        self.assertTrue(l.allow('a'));self.assertTrue(l.allow('a'));self.assertFalse(l.allow('a'))
        self.assertTrue(l.allow('b'));self.assertFalse(l.allow('c'))
        clock[0]=12;self.assertTrue(l.allow('a'))
    def test_proxy_header(self):
        self.assertEqual(client_key('127.0.0.1',{'X-Forwarded-For':'1.2.3.4'},False),'127.0.0.1')
        self.assertEqual(client_key('10.0.0.1',{'CF-Connecting-IP':'8.8.8.8'},True),'8.8.8.8')
        self.assertEqual(client_key('8.8.4.4',{'CF-Connecting-IP':'1.2.3.4'},True),'8.8.4.4')
    def test_image(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            raw=io.BytesIO();Image.new('RGB',(800,600),'white').save(raw,format='PNG')
            p=Path(d)/'safe.png';prepare_image(raw.getvalue(),p)
            with Image.open(p) as im:self.assertEqual(im.size,(800,600))
            raw=io.BytesIO();Image.new('1',(10001,100),'white').save(raw,format='PNG')
            with self.assertRaises(Rejected):prepare_image(raw.getvalue(),p)
    def test_ocr_quality(self):
        self.assertGreater(quality('JSP_PARTIAL {}')[0],0)
        self.assertGreater(quality('bad')[0],0)

    def test_shell_compression(self):
        import gzip
        from server import accepts_gzip,compressed_shell
        shell=b'<html>'+b'box score '*1000+b'</html>'
        self.assertTrue(accepts_gzip('br, gzip, deflate'))
        self.assertFalse(accepts_gzip('br, gzip;q=0'))
        self.assertFalse(accepts_gzip('br'))
        packed=compressed_shell(shell)
        self.assertEqual(gzip.decompress(packed),shell)
        self.assertLess(len(packed),len(shell))

    def test_ocr_candidate_selection(self):
        from server import ocr_candidate_rank
        good,_,_=fixture(4)
        self.assertEqual(ocr_candidate_rank(good)[0],3)
        self.assertLess(ocr_candidate_rank('FIBA Box Score\nbad')[0],3)
        self.assertEqual(ocr_candidate_rank('TC2P\nTotales 50:00 10\nTotales 50:00 12')[0],0)
        rows=[]
        for t in range(2):
            for i in range(5):rows.append(f'{i} Player {i} 40:00 2 1/2 50 0/0 0 0/0 0 0 0 0 0 0 0 0 0 0 0 0 0')
            rows.append('Totales 200:00 10 5/10 50 0/0 0 0/0 0 0 0 0 0 0 0 0 0 0 0 0 0')
        text='\n'.join(rows)
        self.assertEqual(ocr_candidate_rank(text),(3,10,0))
        self.assertLess(ocr_candidate_rank(text.replace('200:00 10 5/10','200:00 12 6/10',1))[0],3)

    def test_college_layout(self):
        from reader_formats import college_page
        def side(name):
            rows=[f'{i:02} Player {i} 40 2-4 1-2 1-2 1 2 3 2 1 0 1 2 6' for i in range(5)]
            return '\n'.join([name+' 30 * 1-0','## Player Min FGM-A 3PM-A FTM-A OREB DREB REB AST STL BLK TO PF PTS',*rows,'TMTeam 1 2 3','Totals 200 10-20 5-10 5-10 6 12 18 10 5 0 5 10 30'])
        txt='Basketball Box Score (0:00 4th)\n12/15/2026\n'+side('Team A')+'\n'+side('Team B')
        m=college_page(txt)
        self.assertIsNotNone(m)
        self.assertEqual(m['meta'],'15/12/2026')
        self.assertEqual(m['importFormat'],'college')
        self.assertEqual([len(t['players']) for t in m['teams']],[5,5])
        self.assertEqual(m['teams'][0]['total']['m2'],5)
        self.assertEqual(m['teams'][0]['total']['reb'],18)
        self.assertEqual(m['teams'][0]['players'][0]['min'],'40:00')
        self.assertTrue(normalize_document(txt).startswith('JSP_GAME44 '))
        noisy=txt.replace('40 2-4','40) 2-4',1).replace('Team A 30 * 1-0','Team A 30 1-0').replace('FGM-A','FGM A').replace('3PM-A','3PM_A')
        decoded=college_page(noisy)
        self.assertIsNotNone(decoded)
        self.assertEqual([len(t['players']) for t in decoded['teams']],[5,5])
        self.assertEqual(decoded['teams'][0]['players'][0]['min'],'40:00')
        # Font/lighting on phone photos causes 1 to read as I, l, ], !, or |.
        glyphs=txt.replace('40 2-4 1-2 1-2 1 2 3 2 1 0 1 2 6',
                           '40 2-4 I-2 ]-2 ! 2 3 2 l 0 | 2 6',1)
        glyphs=glyphs.replace('40 2-4 1-2 1-2 1 2 3 2 1 0 1 2 6',
                              '38 4-1] 3-7 0-0 0 3 3 0 1 0 0 3 Il',1)
        mg=college_page(glyphs)
        first,second=mg['teams'][0]['players'][:2]
        self.assertEqual((first['mf'],first['oreb'],first['stl'],first['to']),(1,1,1,1))
        self.assertEqual((second['a2'],second['m3'],second['pts']),(4,3,11))
        self.assertFalse(any('Verify points against shooting totals' in w for w in mg['warnings']))
        inconsistent=college_page(glyphs.replace('0 3 Il','0 3 12',1))
        self.assertIsNone(inconsistent['teams'][0]['players'][1]['pts'])
        self.assertTrue(any('Verify points against shooting totals' in w for w in inconsistent['warnings']))
        # With independent team checks, repair incorrect or unreadable PTS.
        damaged=txt.replace('1 2 6','1 2 16',1).replace('1 2 6','1 2 A',1)
        repaired=college_page(damaged)
        self.assertEqual([p['pts'] for p in repaired['teams'][0]['players']],[6]*5)
        self.assertFalse(any('Verify points against shooting totals' in w for w in repaired['warnings']))
        fused=college_page(txt.replace('1 2 3 2 1 0 1 2 6','1 2 3 2 1 0 1 ee',1))
        first=fused['teams'][0]['players'][0]
        self.assertEqual((first['oreb'],first['reb'],first['ast'],first['stl'],first['to'],first['pts']),(1,3,2,1,1,6))
        self.assertIsNone(first['pf'])
        def part_lines(team):
            # Photo OCR occasionally attaches a period to a shooting-attempt count.
            return team+'\nTOTAL FG% 1st Qtr: 5-10. 50% 2nd Qtr: 5-10 50%\n3-Pt FG% 1st Qtr: 2-4 50% 2nd Qtr: 3-6 50%\nF Throw % 1st Qtr: 2-4 50% 2nd Qtr: 3-6 50%'
        photo=college_page('Basketball Box Score (0:00 2nd Half)\n'+part_lines(side('Team A'))+'\n'+part_lines(side('Team B')))
        self.assertEqual(photo['quarters'],[[14,14],[16,16]])
        conference=txt.split('\n',2)[2].replace('Team A 30 * 1-0','Team A 30 « 5-5, 0-0').replace('Team B 30 * 1-0','Team B 30 © 10-0, 0-0')
        conference=conference.replace('02 Player 2',chr(92)+'2 Player 2',1)
        conference+='\nScore by periods\nTeam A 7 8 7 8 30\nTeam B 8 7 8 7 30'
        parsed=college_page(conference)
        self.assertEqual([(t['name'],t['score']) for t in parsed['teams']],[('Team A',30),('Team B',30)])
        self.assertEqual(parsed['teams'][0]['players'][2]['number'],12)
        self.assertEqual(parsed['quarters'],[[7,8],[8,7],[7,8],[8,7]])
        noisy_pf=txt.replace('1 2 6','1 4 6',1).replace('6 12 18 10 5 0 5 10 30','6 ? 18 @ 5 0 & :10;— 30',1)
        mf=college_page(noisy_pf)
        self.assertEqual(mf['teams'][0]['total']['pf'],10)
        self.assertTrue(any('Verify player fouls' in w for w in mf['warnings']))
        halves=txt.replace('0:00 4th','0:00 2nd Half')+'\nScore by periods\n1st 2nd Total\nTeam A 14 16 30\nTeam B 13 17 30'
        mh=college_page(halves)
        self.assertIsNotNone(mh)
        self.assertEqual(mh['periodType'],'halves')
        self.assertEqual(mh['quarters'],[[14,13],[16,17]])
        self.assertEqual(m['periodType'],'quarters')
        self.assertIsNone(college_page(txt.replace('0:00 4th','5:00 3rd')))
        self.assertTrue(normalize_document(txt+'\f'+txt).startswith('JSP_WARNING44 MULTIPLE'))

if __name__=='__main__':unittest.main(verbosity=2)
