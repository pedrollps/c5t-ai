"""Names vulture calls unused that pytest, marimo or http.server call by name.

The gate runs: vulture src scripts <every vulture_whitelist.py> --exclude "*/fixtures/*"
(The bare names never run; they only tell vulture the names are used.)
"""

pytestmark  # pytest reads it from each test module
_no_network  # autouse pytest fixture
pytest_addoption  # pytest hook
pytest_collection_modifyitems  # pytest hook
_.raise_for_status  # stand-in response method the code under test calls
_.do_POST  # http.server calls it
_.log_message  # http.server calls it
__generated_with  # marimo reads it from each notebook page

# HTTPServer dispatches GET by name in candidates/tests/test_perplexity.py.
_.do_GET
# Pytest loads verification/loop/pytest_probe.py as a plugin from the base tree.
pytest_configure
pytest_collectreport
pytest_exception_interact
pytest_runtest_logreport
pytest_sessionfinish
_no_agent_markers  # paper/tests/conftest.py, autouse fixture
_data_dir  # paper/tests/test_book_check.py, autouse fixture
_._print_Add  # SymPy Printer dispatches Add in phys/equations.py
_.LimitFlags  # SetInformationJobObject reads the ctypes structure by address
_.linkname  # TarInfo.tobuf serializes the link target in the archive rejection fixture
