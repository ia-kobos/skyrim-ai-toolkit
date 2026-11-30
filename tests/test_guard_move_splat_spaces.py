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



# Named here as well (not only copied in above), so the mutation inventory finds the symbols its twins select: these
# two checks are the ones that only a root with spaces can fail.
@_mod.pytest.mark.parametrize("cwd", _mod.CWDS)
def test_a_root_in_a_here_string_value_is_move_root(cwd):
    _mod.test_a_root_in_a_here_string_value_is_move_root(cwd)


def test_an_empty_value_beside_a_relative_root_name_is_move_root():
    _mod.test_an_empty_value_beside_a_relative_root_name_is_move_root()
