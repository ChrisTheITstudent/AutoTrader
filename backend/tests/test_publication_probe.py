"""Run the publication evidence checks from the disposable database job on local SQLite."""

from publication_probe import compare_publications


def test_reconfirmed_receipts_survive_restart_and_bind_the_ledger(tmp_path):
    compare_publications(tmp_path)
