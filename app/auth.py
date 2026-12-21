"""Login (APP_SPEC 3): bcrypt hashes in app.uzytkownik and a signed session cookie."""

from __future__ import annotations

from typing import TypedDict

import bcrypt
from fastapi import Request

from app import db

# Compared against when the login is unknown, so a wrong login costs as long as a wrong password.
_DUMMY_HASH = bcrypt.hashpw(b"brak-uzytkownika", bcrypt.gensalt()).decode("ascii")


class User(TypedDict):
    id: int
    login: str
    name: str


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def check_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("ascii"))
    except ValueError:  # not a bcrypt hash
        return False


def authenticate(login: str, password: str) -> User | None:
    found = db.row(
        "SELECT id, login, imie_nazwisko, haslo_hash FROM app.uzytkownik WHERE lower(login) = lower(%s)",
        (login.strip(),),
    )
    if found is None:
        check_password(password, _DUMMY_HASH)
        return None
    if not check_password(password, found["haslo_hash"]):
        return None
    return User(id=found["id"], login=found["login"], name=found["imie_nazwisko"])


def log_in(request: Request, user: User) -> None:
    request.session.clear()
    request.session["user"] = dict(user)


def log_out(request: Request) -> None:
    request.session.clear()


def current_user(request: Request) -> User | None:
    data = request.session.get("user")
    if not isinstance(data, dict) or not {"id", "login", "name"} <= data.keys():
        return None
    return User(id=data["id"], login=data["login"], name=data["name"])
