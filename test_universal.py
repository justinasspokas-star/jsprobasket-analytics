"""Synthetic tests: positioned words, not real box scores."""
import unittest, reader_universal as u

def doc(head,rows):
    words=[];y=0
    for team in ('Alpha','Bravo'):
        for r in [[team],head,*rows]:
            y+=20
            for i,v in enumerate(r):
                if v:words.append((0,i*60,y,i*60+30,y+10,v))
    return words

class T(unittest.TestCase):
    def test_fg_layout_and_missing_cell(self):
        m=u.read(doc(['PLAYER','MIN','FG','3PT','FT','REB','PTS'],
            [['Doncic','30','5-10','2-4','3-3','','15'],['Totals','200','5-10','2-4','3-3','7','15']]))
        p=m['teams'][0]['players'][0]
        self.assertEqual((p['m2'],p['a2'],p['m3'],p['reb'],p['pts']),(3,6,2,None,15))
        self.assertEqual(m['teams'][1]['score'],15)
    def test_spanish_order_without_totals(self):
        m=u.read(doc(['JUGADOR','PT','T2','T3','TL'],[['Núñez','7','2/3','1/2','0/0']]))
        self.assertIsNone(m['teams'][0]['score'])
        self.assertEqual(m['teams'][0]['players'][0]['mf'],0)
    def test_non_box_score(self):
        self.assertIsNone(u.read([(0,0,0,9,9,'Invoice')]))
if __name__=='__main__':unittest.main()
