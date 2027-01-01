import os
import subprocess
import sys


def test_verbose_logs_subclass_registration(tmp_path):
    lib_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
    env = os.environ.copy()
    env['HOME'] = str(tmp_path)
    env['PYTHONPATH'] = os.pathsep.join([lib_dir] + [p for p in sys.path if p])

    result = subprocess.run(
        [sys.executable, '-m', 'urlwatch.cli', '--verbose', '--list'],
        env=env,
        capture_output=True,
        text=True,
    )

    assert 'turning on verbose logging mode' in result.stderr
    assert 'util INFO: Registering' in result.stderr
