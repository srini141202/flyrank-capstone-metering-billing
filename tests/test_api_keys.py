from app.logic.api_keys import generate_api_key, hash_api_key


def test_generated_key_is_not_empty():
    assert generate_api_key() != ""


def test_generated_key_is_long_enough():
    # 32 random bytes become 43 characters of text.
    assert len(generate_api_key()) >= 43


def test_generated_keys_are_different():
    keys = {generate_api_key() for _ in range(100)}

    # A set keeps only one copy of each value, so a repeat would make it smaller.
    assert len(keys) == 100


def test_hash_matches_a_known_sha256_example():
    # Worked out with a separate tool, not with our own code:
    #   printf 'abc' | shasum -a 256
    expected = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"

    assert hash_api_key("abc") == expected


def test_different_keys_have_different_hashes():
    assert hash_api_key("asha-key-1") != hash_api_key("asha-key-2")
