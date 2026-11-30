"""Authentication endpoints: /api/v1/auth/*"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.core.config import Settings
from app.core.errors import Conflict, TooManyRequests
from app.core.mailer import MailerDep
from app.core.middleware import set_csrf_cookie
from app.core.ratelimit import RateLimiter, get_rate_limiter
from app.modules.identity import service
from app.modules.identity.deps import (
    AnyStagePrincipal,
    CurrentPrincipal,
    DbDep,
    IpDep,
    SettingsDep,
    get_principal_any_stage,
)
from app.modules.identity.principal import Principal
from app.modules.identity.schemas import (
    LoginIn,
    MeOut,
    MfaEnrolConfirmIn,
    MfaEnrolConfirmOut,
    MfaEnrolStartOut,
    MfaVerifyIn,
    PasswordChangeIn,
    PasswordForgotIn,
    PasswordPolicyOut,
    PasswordResetIn,
    StageOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])

LimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]


def _set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    # No Max-Age: a browser-session cookie. The server enforces idle and absolute expiry.
    response.set_cookie(settings.session_cookie_name, token, httponly=True, secure=settings.cookie_secure,
                        samesite="lax", path="/api")


def _limit(limiter: RateLimiter, key: str, limit: int, window: int) -> None:
    if not limiter.hit(key, limit=limit, window_seconds=window):
        raise TooManyRequests("Too many attempts. Wait a few minutes and try again.")


@router.get("/csrf", status_code=status.HTTP_204_NO_CONTENT)
def csrf(response: Response, settings: SettingsDep) -> None:
    """Issue the CSRF cookie. The SPA calls this before its first state-changing request."""
    set_csrf_cookie(response, settings)


@router.get("/password-policy")
def password_policy(settings: SettingsDep) -> PasswordPolicyOut:
    return PasswordPolicyOut(min_length=settings.password_min_length)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: DbDep, settings: SettingsDep,
          ip: IpDep, limiter: LimiterDep) -> StageOut:
    _limit(limiter, f"login:ip:{ip}", 20, 15 * 60)
    issued = service.login(db, settings, email=body.email, password=body.password, ip=ip,
                           user_agent=request.headers.get("user-agent"))
    _set_session_cookie(response, settings, issued.token)
    set_csrf_cookie(response, settings)  # new token per login
    return StageOut(stage=issued.stage)


@router.post("/mfa/verify")
def mfa_verify(body: MfaVerifyIn, response: Response, principal: AnyStagePrincipal, db: DbDep,
               settings: SettingsDep, limiter: LimiterDep) -> StageOut:
    _limit(limiter, f"mfa:user:{principal.user_id}", 10, 15 * 60)
    issued = service.verify_mfa(db, settings, principal, code=body.code, recovery_code=body.recovery_code)
    _set_session_cookie(response, settings, issued.token)
    return StageOut(stage=issued.stage)


def _enrol_allowed(principal: Annotated[Principal, Depends(get_principal_any_stage)]) -> Principal:
    # A session that only knows the password must not register a new authenticator.
    if principal.stage not in {"mfa_enrol", "active"}:
        raise Conflict("Complete sign-in first.")
    return principal


EnrolPrincipal = Annotated[Principal, Depends(_enrol_allowed)]


@router.post("/mfa/enrol/start")
def mfa_enrol_start(principal: EnrolPrincipal, db: DbDep, settings: SettingsDep) -> MfaEnrolStartOut:
    e = service.start_mfa_enrolment(db, settings, principal)
    return MfaEnrolStartOut(secret=e.secret, otpauth_uri=e.otpauth_uri)


@router.post("/mfa/enrol/confirm")
def mfa_enrol_confirm(body: MfaEnrolConfirmIn, response: Response, principal: EnrolPrincipal,
                      db: DbDep, settings: SettingsDep) -> MfaEnrolConfirmOut:
    issued, codes = service.confirm_mfa_enrolment(db, settings, principal, code=body.code)
    if issued:
        _set_session_cookie(response, settings, issued.token)
    return MfaEnrolConfirmOut(stage=issued.stage if issued else principal.stage, recovery_codes=codes)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response, principal: AnyStagePrincipal, db: DbDep, settings: SettingsDep) -> None:
    service.logout(db, principal)
    response.delete_cookie(settings.session_cookie_name, path="/api")


@router.get("/me")
def me(principal: AnyStagePrincipal) -> MeOut:
    return MeOut(
        id=principal.user_id, email=principal.email, full_name=principal.full_name, stage=principal.stage,
        roles=sorted(principal.roles), must_change_password=principal.must_change_password,
        mfa_enabled=principal.mfa_enabled,
        # Permissions are only meaningful once fully signed in.
        permissions=sorted(principal.permissions) if principal.stage == "active" else [],
    )


@router.post("/password/change", status_code=status.HTTP_204_NO_CONTENT)
def password_change(body: PasswordChangeIn, principal: CurrentPrincipal, db: DbDep,
                    settings: SettingsDep, limiter: LimiterDep) -> None:
    _limit(limiter, f"pwchange:user:{principal.user_id}", 10, 15 * 60)
    service.change_password(db, settings, principal, current_password=body.current_password,
                            new_password=body.new_password)


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
def password_forgot(body: PasswordForgotIn, db: DbDep, settings: SettingsDep, mailer: MailerDep,
                    ip: IpDep, limiter: LimiterDep) -> None:
    _limit(limiter, f"forgot:ip:{ip}", 10, 60 * 60)
    if not limiter.hit(f"forgot:email:{body.email.lower()}", limit=3, window_seconds=60 * 60):
        return  # silently drop: do not reveal anything about the address
    service.request_password_reset(db, settings, mailer, email=body.email, ip=ip)


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT)
def password_reset(body: PasswordResetIn, db: DbDep, settings: SettingsDep, ip: IpDep,
                   limiter: LimiterDep) -> None:
    _limit(limiter, f"reset:ip:{ip}", 20, 60 * 60)
    service.complete_password_reset(db, settings, token=body.token, new_password=body.new_password, ip=ip)
