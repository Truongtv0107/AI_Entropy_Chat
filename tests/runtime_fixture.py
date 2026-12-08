"""Load the actual shipping entry point; prevent accidental external calls in tests."""
import importlib.util
import sys
from pathlib import Path

NAME='entropy_test_runtime'
if NAME not in sys.modules:
    spec=importlib.util.spec_from_file_location(NAME,Path(__file__).resolve().parents[1]/'AI_chat_Entropy.py')
    runtime=importlib.util.module_from_spec(spec)
    sys.modules[NAME]=runtime
    spec.loader.exec_module(runtime)
else:
    runtime=sys.modules[NAME]
app=runtime.engine
legacy_app=runtime.embedded_module('entropy_legacy_engine_tests',runtime.ENGINE_SOURCE)

def disabled_network(*args,**kwargs):
    raise AssertionError('External network is disabled in the test runtime; use a mocked transport.')

app.urlopen=disabled_network
legacy_app.urlopen=disabled_network
legacy_app.short_term_memory=runtime.short_term_memory
legacy_app.memory_ai_payload=lambda:None
legacy_app.safe_runtime_error=runtime.safe_runtime_error
if runtime.live:
    runtime.live.pancake=disabled_network
