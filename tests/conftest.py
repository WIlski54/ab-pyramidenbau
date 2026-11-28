"""Gemeinsame Test-Einstellungen: Die Tests bekommen eine eigene Wegwerf-Datenbank.

Ohne das würden sie data/ab.db der laufenden App benutzen – beim Import von app.py werden dort alle Schülerdaten
gelöscht (clear_all_data), und die Test-Schüler („T…“) erscheinen im Lehrer-Dashboard.
pytest lädt diese Datei vor allen Testmodulen, also bevor irgendein Test app.py importiert.
"""
import os
import shutil
import tempfile

_ORDNER = tempfile.mkdtemp(prefix='ab_tests_')
os.environ['AB_DB_PATH'] = os.path.join(_ORDNER, 'ab_test.db')


def pytest_unconfigure(config):
    shutil.rmtree(_ORDNER, ignore_errors=True)
