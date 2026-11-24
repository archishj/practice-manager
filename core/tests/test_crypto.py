"""LocalFileKeyProvider — the envelope-encryption seam used by notes (Phase 4)."""

import pytest

from core.crypto import LocalFileKeyProvider


def test_new_data_key_roundtrip(tmp_path):
    store = tmp_path / "keys.json"
    provider = LocalFileKeyProvider(store)

    data_key, ref = provider.new_data_key()

    assert len(data_key) == 32
    assert ref.startswith("local:")
    assert provider.decrypt_data_key(ref) == data_key


def test_keys_survive_provider_reload(tmp_path):
    store = tmp_path / "keys.json"
    data_key, ref = LocalFileKeyProvider(store).new_data_key()

    reloaded = LocalFileKeyProvider(store)

    assert reloaded.decrypt_data_key(ref) == data_key


def test_data_keys_are_random_per_call(tmp_path):
    provider = LocalFileKeyProvider(tmp_path / "keys.json")

    key_a, ref_a = provider.new_data_key()
    key_b, ref_b = provider.new_data_key()

    assert key_a != key_b
    assert ref_a != ref_b


def test_unknown_reference_raises_keyerror(tmp_path):
    provider = LocalFileKeyProvider(tmp_path / "keys.json")

    with pytest.raises(KeyError):
        provider.decrypt_data_key("local:missing")
