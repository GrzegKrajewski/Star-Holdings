from app import auth


def test_password_round_trip() -> None:
    hashed = auth.hash_password("123")
    assert hashed.startswith("$2")
    assert auth.check_password("123", hashed)
    assert not auth.check_password("1234", hashed)


def test_polish_letters_in_password() -> None:
    hashed = auth.hash_password("żółć")
    assert auth.check_password("żółć", hashed)
    assert not auth.check_password("zolc", hashed)


def test_a_non_bcrypt_hash_never_matches() -> None:
    assert not auth.check_password("123", "123")
