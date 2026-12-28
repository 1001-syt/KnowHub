def test_179_missing_before_sql(tmp_path):
    import json

    import pytest
    from cryptography.fernet import Fernet

    from deploy.snapshot import restore

    key = Fernet.generate_key()
    bundle = {"files": {"versions/sources/1/2/3": "missing"}}
    (tmp_path / "manifest.enc").write_bytes(Fernet(key).encrypt(json.dumps(bundle).encode()))
    with pytest.raises(ValueError, match="versions/sources/1/2/3"):
        restore(None, tmp_path / "target", tmp_path, key)
