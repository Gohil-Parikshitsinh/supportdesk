from app.services.secrets.crypto import decrypt, encrypt, last_four


def test_encrypt_decrypt_round_trips() -> None:
    plaintext = "sk-some-tool-api-key-value"
    ciphertext = encrypt(plaintext)
    assert ciphertext != plaintext
    assert plaintext not in ciphertext
    assert decrypt(ciphertext) == plaintext


def test_last_four() -> None:
    assert last_four("abcd1234") == "1234"
    assert last_four("ab") == "ab"
