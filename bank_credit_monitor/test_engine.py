import unittest
from monitor import interpret, sentences
class EngineTests(unittest.TestCase):
 def test_credit_estimate(self):
  x=interpret('The bank expects to record a $32 million provision for credit losses due to a single borrower default.','','Item 2.06')
  self.assertEqual(x[0],'credit event');self.assertEqual(x[1],1);self.assertIn('$32 million',x[5]);self.assertIn('forward-looking',x[6])
 def test_merger(self):
  x=interpret('The company entered into a definitive merger agreement to acquire ABC Bancorp for $210 million.','','Item 1.01')
  self.assertEqual(x[0],'merger / acquisition');self.assertEqual(x[1],0)
 def test_leadership(self):
  x=interpret('The board appointed Jane Smith as chief financial officer effective January 5, 2026.','','Item 5.02')
  self.assertEqual(x[0],'leadership')
 def test_boilerplate(self):
  x=interpret('Pursuant to section 13 of the Securities Exchange Act of 1934. The bank expects to record a $50 million loan impairment in the fourth quarter.','','Item 2.06')
  self.assertIn('loan impairment',x[3]);self.assertNotIn('Pursuant',x[3])
 def test_exhibit(self):
  x=interpret('Item 2.02 Results of Operations and Financial Condition.','The company reported quarterly net income of $12 million, up from $9 million.','Item 2.02')
  self.assertEqual(x[0],'earnings');self.assertIn('$12 million',x[3])
if __name__=='__main__':unittest.main()
