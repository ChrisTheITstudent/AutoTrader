"""Exercise the CI fault sequence against separate local SQLite files."""

from saved_risk_probe import compare_ledgers


def test_saved_journals_survive_write_faults_and_reconnects(tmp_path):
    compare_ledgers(tmp_path, "a" * 40)
