"""tests/test_guard_move_splat.py again, with an install and a settings folder whose paths hold spaces (review of
54a1dae, H3: the review root `C:/Review/Game` hid a bypass that split a protected path on its spaces)."""
import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location("test_guard_move_splat_with_spaces",
                                               pathlib.Path(__file__).with_name("test_guard_move_splat.py"))
_mod = importlib.util.module_from_spec(_spec)
_mod.ROOT_SET = "spaces"
_spec.loader.exec_module(_mod)
assert " " in _mod.ROOT and " " in _mod.CONFIG
globals().update({k: v for k, v in vars(_mod).items() if k.startswith("test_")})
