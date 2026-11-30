"""What the hook's tests share: an environment no outer git or hook run reaches, a repo to commit in, a cleanup that
cannot finish, and a wait for a process to end."""
import ctypes
import os
import subprocess
import unittest
from pathlib import Path

# The hook runs these tests; its PRE_COMMIT_ variables (an audit's PRE_COMMIT_NO_SKIP, a CI's PRE_COMMIT_JOBS) would
# reach every hook a test starts. No hook a test starts runs this PC's npm. In CLEAN_ENV PRE_COMMIT_NPM names one that
# is not there, and the PATH stays whole, with the git, sh or Python that share npm's folder. A test that wants an npm
# names a stand-in, or unsets PRE_COMMIT_NPM and puts the stand-in first on the PATH; the test of the line without npm
# unsets it on a PATH without the folders that hold one.
NO_NPM = (Path(__file__).resolve().parent / 'no-npm' / 'npm').as_posix()
CLEAN_ENV = {key: value for key, value in os.environ.items() if not key.startswith(('GIT_', 'PRE_COMMIT_'))}
CLEAN_ENV['PRE_COMMIT_NPM'] = NO_NPM


def ended(pid):
    """Whether the Windows process pid ends within ten seconds."""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return True
    try:
        return kernel32.WaitForSingleObject(handle, 10000) == 0
    finally:
        kernel32.CloseHandle(handle)


def init_repo(folder):
    for args in (['init', '-q', '-b', 'main'], ['config', 'user.name', 'Tester'], ['config', 'user.email', 'tester@example.com']):
        subprocess.run(['git', '-C', str(folder), *args], check=True, env=CLEAN_ENV, capture_output=True)


def errors_of_a_test_holding_a_file(test, base):
    """What a run of a case of base reports when a file in its repo stays open through its cleanup. test removes the folder afterwards."""
    class Holding(base):
        def runTest(self):
            self.held = (self.repo / 'held').open('w')

    case = Holding()
    result = unittest.TestResult()
    case.run(result)
    case.held.close()
    test.addCleanup(case.temp_folder.cleanup)
    return ''.join(text for _, text in result.errors)
