import unittest
import pulsedmc as p
class Fake:
 def __init__(self,states,code=204):self.states=iter(states);self.code=code;self.calls=0
 def state(self):return next(self.states)
 def start(self):self.calls+=1;return self.code
class Tests(unittest.TestCase):
 def test_running_no_start(self):
  f=Fake(['running']);p.process(f,lambda _:None);self.assertEqual(f.calls,0)
 def test_offline_start_and_verify(self):
  f=Fake(['offline','starting','running']);p.process(f,lambda _:None);self.assertEqual(f.calls,1)
 def test_starting_wait_no_start(self):
  f=Fake(['starting','running']);p.process(f,lambda _:None);self.assertEqual(f.calls,0)
 def test_unknown_no_start(self):
  f=Fake(['stopping']);
  with self.assertRaises(RuntimeError):p.process(f,lambda _:None)
  self.assertEqual(f.calls,0)
 def test_204_not_running(self):
  f=Fake(['offline']+['offline']*30)
  with self.assertRaises(RuntimeError):p.process(f,lambda _:None)
 def test_rejected(self):
  f=Fake(['offline'],422)
  with self.assertRaises(RuntimeError):p.process(f,lambda _:None)
  self.assertEqual(f.calls,1)
if __name__=='__main__':unittest.main()
