"""Rutas de cuentas: registro, inicio y cierre de sesión."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ...domain.accounts import AccountError, User

router = APIRouter(prefix="/api/auth")
SESSION_COOKIE = "vestia_session"


class RegisterIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    name: str = Field(max_length=60)
    code: str | None = Field(None, max_length=100)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


def _set_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(SESSION_COOKIE, token, max_age=30 * 86400, httponly=True, samesite="lax",
                        secure=request.app.state.secure_cookies, path="/")


def _user(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name}


def current_user(request: Request) -> User | None:
    return request.app.state.accounts.user_for(request.cookies.get(SESSION_COOKIE))


@router.get("/config")
async def config(request: Request):
    return {"login_required": request.app.state.require_login,
            "code_required": request.app.state.accounts.code_required}


@router.get("/me")
async def me(request: Request):
    user = current_user(request)
    if user is None:
        raise HTTPException(401, "No has iniciado sesión")
    return _user(user)


@router.post("/register", status_code=201)
async def register(body: RegisterIn, request: Request, response: Response):
    try:
        user, token = request.app.state.accounts.register(body.email, body.password, body.name, body.code)
    except AccountError as exc:
        raise HTTPException(422, str(exc)) from exc
    _set_cookie(request, response, token)
    return _user(user)


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response):
    # El proxy de Render añade la IP real al final (las anteriores las puede inventar el cliente).
    ip = (request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
          or (request.client.host if request.client else "?"))
    try:
        user, token = request.app.state.accounts.login(body.email, body.password, ip)
    except AccountError as exc:
        raise HTTPException(401, str(exc)) from exc
    _set_cookie(request, response, token)
    return _user(user)


@router.post("/logout", status_code=204)
async def logout(request: Request):
    request.app.state.accounts.logout(request.cookies.get(SESSION_COOKIE))
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response
