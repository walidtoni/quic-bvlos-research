"""Menjalankan seluruh tests/test_*.py tanpa pytest (cadangan bila pytest tidak terpasang).
    cd python && python3 tests/run_all.py
"""
import importlib.util
import glob
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ok = fail = 0
for path in sorted(glob.glob(os.path.join(os.path.dirname(__file__), "test_*.py"))):
    spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name in sorted(n for n in dir(mod) if n.startswith("test_")):
        try:
            getattr(mod, name)()
            ok += 1
            print(f"ok    {mod.__name__}.{name}")
        except Exception:  # noqa: BLE001
            fail += 1
            print(f"GAGAL {mod.__name__}.{name}")
            traceback.print_exc()
print(f"\n{ok} lulus, {fail} gagal")
sys.exit(1 if fail else 0)
