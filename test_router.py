import unittest,json,threading
from pathlib import Path
from model_router import *
ROOT=Path(__file__).parent
class RouterTests(unittest.TestCase):
    def setUp(self):self.m=load_registry(ROOT/"MODEL_REGISTRY.json")
    def test_ram(self):self.assertIsNone(plan(self.m,Budget(1024),0,"Ouroboros"))
    def test_budget(self):
        b=Budget(16000,calls=1);m=self.m["q35-08"]
        self.assertTrue(b.reserve(m,"1"));self.assertFalse(b.reserve(m,"2"));b.finish();self.assertFalse(b.reserve(m,"3"))
    def test_replay(self):
        b=Budget(16000);m=self.m["q35-08"];self.assertTrue(b.reserve(m,"1"));b.finish();self.assertFalse(b.reserve(m,"1"))
    def test_escalation(self):
        x=plan(self.m,Budget(16000),0,"Ouroboros",("q25-05",), "QUALITY");self.assertGreater(self.m[x].tier,0)
    def test_fallback(self):
        x=plan(self.m,Budget(16000),2,"Fenrir",("q35-4",),"RESOURCE");self.assertTrue(x.startswith("q25-"))
    def test_no_false_promotion(self):self.assertFalse(promotion_decision(user_approval=True,all_gates=True)["allowed"])
    def test_cas_rollback(self):
        c={"mode":"SHADOW_ONLY","production_auto_switch":False,"selected":None};s=ShadowConfig(c);d=config_digest(c);n={**c,"selected":"q35-2"}
        self.assertTrue(s.cas(d,n));self.assertFalse(s.cas(d,c));self.assertTrue(s.cas(config_digest(n),c));self.assertEqual(s.read(),c)
        self.assertFalse(s.cas(d,{**c,"mode":"PRODUCTION"}))
    def test_concurrent_reservation(self):
        b=Budget(16000);m=self.m["q35-08"];a=[]
        threads=[threading.Thread(target=lambda i=i:a.append(b.reserve(m,str(i)))) for i in range(8)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertEqual(sum(a),1);b.finish()
    def test_120_shadow_cycles(self):
        for i in range(120):
            b=Budget(16000);x=plan(self.m,b,i%4,("Ouroboros","Fenrir","Cerberus")[i%3]);self.assertTrue(b.reserve(self.m[x],str(i)));b.finish()
            self.assertFalse(b.reserve(self.m[x],str(i)));self.assertFalse(promotion_decision()["allowed"])
if __name__=="__main__":unittest.main(verbosity=2)
