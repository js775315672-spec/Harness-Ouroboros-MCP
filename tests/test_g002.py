import unittest, pathlib, sys, os
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from evolution.model_adapter import create_adapter, ModelAdapterError
from evolution.mutator import validate_candidate_source, UnsafeMutationError
class G002(unittest.TestCase):
    def test_missing_model(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ModelAdapterError):
                create_adapter('llama_cpp_gguf','qwen').generate_hypotheses({})
    def test_fixture_label(self):
        self.assertEqual(create_adapter('qwen_local_free','qwen').generate_hypotheses({})['inference_mode'],'deterministic_fixture')
    def test_restricted_code(self):
        for src in ['import pathlib\ndef reconcile(r,k): return []','def reconcile(r,k): return r.__class__','def reconcile(r,k): return globals()','def reconcile(r,k):\n while True: pass','@print\ndef reconcile(r,k): return []']:
            with self.subTest(src=src), self.assertRaises(UnsafeMutationError): validate_candidate_source(src)
