"""Identity use cases: login, MFA, sessions, passwords, user administration.

Services commit their own transactions so each use case is atomic together with its audit row.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.config import Settings
from app.core.crypto import DecryptionError, SecretBox
from app.core.errors import AppError, Conflict, NotAuthenticated, NotFound
from app.core.mailer import Mail, Mailer
from app.modules.identity import mfa, passwords, policy
from app.modules.identity.models import (
    MfaRecoveryCode,
    PasswordResetToken,
    Role,
    Session,
    User,
    user_roles,
)
from app.modules.identity.permissions import Role as RoleCode
from app.modules.identity.principal import Principal

MFA_PENDING_TTL = timedelta(minutes=5)
INVITE_TTL = timedelta(hours=72)


# --- errors ----------------------------------------------------------------------------
class InvalidCredentials(AppError):
    status_code, code = 401, "invalid_credentials"
    title = "Email or password is incorrect, or the account is temporarily locked"


class InvalidMfaCode(AppError):
    status_code, code, title = 401, "invalid_mfa_code", "The verification code is not valid"


class WeakPassword(AppError):
    status_code, code, title = 422, "weak_password", "Password does not meet the policy"


class InvalidResetToken(AppError):
    status_code, code, title = 400, "invalid_reset_token", "This link is invalid or has expired"


class LastAdmin(AppError):
    status_code, code, title = 409, "last_admin", "At least one active administrator must remain"


# --- helpers ---------------------------------------------------------------------------
def _box(settings: Settings) -> SecretBox:
    return SecretBox(settings.encryption_keyring)


def _mfa_context(user_id: uuid.UUID) -> str:
    return f"user.mfa:{user_id}"


def _enforce_policy(settings: Settings, password: str, user: User) -> None:
    result = passwords.check_password_policy(
        password, min_length=settings.password_min_length, email=user.email, full_name=user.full_name
    )
    if not result.ok:
        raise WeakPassword(" ".join(result.problems), extra={"problems": list(result.problems)})


def _revoke_sessions(db: DbSession, user_id: uuid.UUID, reason: str, *, keep: uuid.UUID | None = None) -> None:
    stmt = (
        update(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=utcnow(), revoked_reason=reason)
    )
    if keep is not None:
        stmt = stmt.where(Session.id != keep)
    db.execute(stmt)


def _mfa_required(db: DbSession, settings: Settings, user: User) -> bool:
    """Admins and managers always (configuration); everyone else when an administrator says so."""
    if user.role_codes & settings.mfa_required_role_codes:
        return True
    from app.modules.governance.settings import load  # deferred: governance builds on identity

    return load(db).mfa_for_everyone


def _principal(session: Session, ip: str | None) -> Principal:
    user = session.user
    return Principal(
        user_id=user.id,
        session_id=session.id,
        email=user.email,
        full_name=user.full_name,
        stage=session.stage,
        roles=user.role_codes,
        permissions=user.permission_codes,
        must_change_password=user.must_change_password,
        ip=ip,
        mfa_enabled=user.mfa_enabled,
    )


@dataclass(frozen=True, slots=True)
class IssuedSession:
    token: str
    stage: str


def _issue_session(db: DbSession, user: User, stage: str, ip: str | None, ua: str | None) -> IssuedSession:
    token = policy.new_token()
    db.add(Session(user_id=user.id, token_hash=policy.hash_token(token), stage=stage, ip=ip,
                   user_agent=(ua or "")[:300] or None))
    return IssuedSession(token, stage)


def _rotate(db: DbSession, session: Session, new_stage: str) -> IssuedSession:
    """Replace the session token when privilege rises (MFA passed): prevents fixation."""
    session.revoked_at, session.revoked_reason = utcnow(), "rotated"
    return _issue_session(db, session.user, new_stage, session.ip, session.user_agent)


# --- authentication --------------------------------------------------------------------
def login(db: DbSession, settings: Settings, *, email: str, password: str,
          ip: str | None, user_agent: str | None) -> IssuedSession:
    now = utcnow()
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    state = policy.LockoutState(user.failed_logins, user.locked_until) if user else None

    ok = passwords.verify_password(user.password_hash if user else None, password)
    if user is None or state is None:
        raise InvalidCredentials()
    if not user.is_active or policy.is_locked(state, now) or not ok:
        if user.is_active and not ok:
            new = policy.register_failure(
                state, now, max_failures=settings.login_max_failures,
                lockout=timedelta(minutes=settings.login_lockout_minutes),
            )
            user.failed_logins, user.locked_until = new.failed_logins, new.locked_until
            audit.record(db, "auth.login_failed", actor_id=user.id, entity_type="user", entity_id=user.id,
                         after={"locked": new.locked_until is not None}, ip=ip)
            db.commit()
        raise InvalidCredentials()

    user.failed_logins, user.locked_until = 0, None
    if user.password_hash and passwords.needs_rehash(user.password_hash):
        user.password_hash = passwords.hash_password(password)

    if user.mfa_enabled:
        stage = "mfa_pending"
    elif _mfa_required(db, settings, user):
        stage = "mfa_enrol"
    else:
        stage = "active"
        user.last_login_at = now
    issued = _issue_session(db, user, stage, ip, user_agent)
    audit.record(db, "auth.login_password_ok", actor_id=user.id, entity_type="user", entity_id=user.id,
                 after={"stage": stage}, ip=ip)
    db.commit()
    return issued


def authenticate(db: DbSession, settings: Settings, token: str | None, ip: str | None) -> Principal:
    """Resolve a session cookie to a Principal, enforcing idle/absolute/MFA-step expiry."""
    if not token:
        raise NotAuthenticated()
    session = db.scalar(
        select(Session).where(Session.token_hash == policy.hash_token(token), Session.revoked_at.is_(None))
    )
    if session is None:
        raise NotAuthenticated()
    now = utcnow()
    times = policy.SessionTimes(session.created_at, session.last_seen_at)
    absolute = (timedelta(hours=settings.session_absolute_hours) if session.stage == "active"
                else MFA_PENDING_TTL)
    if (not session.user.is_active
            or policy.session_expired(times, now, idle=timedelta(minutes=settings.session_idle_minutes),
                                      absolute=absolute)):
        session.revoked_at, session.revoked_reason = now, "expired"
        db.commit()
        raise NotAuthenticated("Your session has expired. Sign in again.")
    if policy.should_touch(times, now):
        session.last_seen_at = now
        db.commit()
    return _principal(session, ip)


def _load_session(db: DbSession, principal: Principal) -> Session:
    session = db.get(Session, principal.session_id)
    if session is None or session.revoked_at is not None:
        raise NotAuthenticated()
    return session


def logout(db: DbSession, principal: Principal) -> None:
    session = _load_session(db, principal)
    session.revoked_at, session.revoked_reason = utcnow(), "logout"
    audit.record(db, "auth.logout", actor_id=principal.user_id, ip=principal.ip)
    db.commit()


# --- MFA -------------------------------------------------------------------------------
def verify_mfa(db: DbSession, settings: Settings, principal: Principal, *,
               code: str | None, recovery_code: str | None) -> IssuedSession:
    session = _load_session(db, principal)
    if session.stage != "mfa_pending":
        raise Conflict("No two-factor verification is pending for this session.")
    user = session.user
    ok = False
    if code and user.mfa_secret_enc:
        try:
            secret = _box(settings).decrypt(user.mfa_secret_enc, context=_mfa_context(user.id))
        except DecryptionError as exc:
            raise AppError("Two-factor setup is damaged. Ask an administrator to reset it.") from exc
        step = mfa.verify(secret, code, last_used_step=user.mfa_last_step)
        if step is not None:
            user.mfa_last_step, ok = step, True
    elif recovery_code:
        rc = db.scalar(select(MfaRecoveryCode).where(
            MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None),
            MfaRecoveryCode.code_hash == mfa.hash_recovery_code(recovery_code)))
        if rc is not None:
            rc.used_at, ok = utcnow(), True
            audit.record(db, "auth.recovery_code_used", actor_id=user.id, ip=principal.ip)
    if not ok:
        now = utcnow()
        new = policy.register_failure(
            policy.LockoutState(user.failed_logins, user.locked_until), now,
            max_failures=settings.login_max_failures,
            lockout=timedelta(minutes=settings.login_lockout_minutes),
        )
        user.failed_logins, user.locked_until = new.failed_logins, new.locked_until
        if new.locked_until:  # too many wrong codes: end this half-finished login
            session.revoked_at, session.revoked_reason = now, "mfa_lockout"
        audit.record(db, "auth.mfa_failed", actor_id=user.id, ip=principal.ip)
        db.commit()
        raise InvalidMfaCode()
    user.failed_logins, user.last_login_at = 0, utcnow()
    issued = _rotate(db, session, "active")
    audit.record(db, "auth.mfa_ok", actor_id=user.id, ip=principal.ip)
    db.commit()
    return issued


@dataclass(frozen=True, slots=True)
class MfaEnrolment:
    secret: str
    otpauth_uri: str


def start_mfa_enrolment(db: DbSession, settings: Settings, principal: Principal) -> MfaEnrolment:
    session = _load_session(db, principal)
    user = session.user
    if user.mfa_enabled:
        raise Conflict("Two-factor authentication is already enabled.")
    secret = mfa.new_secret()
    user.mfa_secret_enc = _box(settings).encrypt(secret, context=_mfa_context(user.id))
    user.mfa_last_step = None
    db.commit()
    return MfaEnrolment(secret, mfa.provisioning_uri(secret, user.email))


def confirm_mfa_enrolment(db: DbSession, settings: Settings, principal: Principal, *,
                          code: str) -> tuple[IssuedSession | None, list[str]]:
    session = _load_session(db, principal)
    user = session.user
    if user.mfa_enabled or not user.mfa_secret_enc:
        raise Conflict("Start two-factor enrolment first.")
    secret = _box(settings).decrypt(user.mfa_secret_enc, context=_mfa_context(user.id))
    step = mfa.verify(secret, code, last_used_step=None)
    if step is None:
        raise InvalidMfaCode()
    user.mfa_enabled, user.mfa_last_step = True, step
    codes = mfa.new_recovery_codes()
    db.execute(update(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id,
                                             MfaRecoveryCode.used_at.is_(None)).values(used_at=utcnow()))
    for c in codes:
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=mfa.hash_recovery_code(c)))
    issued = None
    if session.stage == "mfa_enrol":
        user.last_login_at = utcnow()
        issued = _rotate(db, session, "active")
    audit.record(db, "auth.mfa_enabled", actor_id=user.id, entity_type="user", entity_id=user.id, ip=principal.ip)
    db.commit()
    return issued, codes


# --- passwords -------------------------------------------------------------------------
def change_password(db: DbSession, settings: Settings, principal: Principal, *,
                    current_password: str, new_password: str) -> None:
    user = _load_session(db, principal).user
    if not passwords.verify_password(user.password_hash, current_password):
        raise InvalidCredentials("Current password is incorrect.")
    if current_password == new_password:
        raise WeakPassword("Choose a password different from the current one.")
    _enforce_policy(settings, new_password, user)
    user.password_hash = passwords.hash_password(new_password)
    user.password_changed_at, user.must_change_password = utcnow(), False
    _revoke_sessions(db, user.id, "password_changed", keep=principal.session_id)
    audit.record(db, "auth.password_changed", actor_id=user.id, entity_type="user", entity_id=user.id,
                 ip=principal.ip)
    db.commit()


def _create_link_token(db: DbSession, user: User, purpose: str, ttl: timedelta) -> str:
    db.execute(update(PasswordResetToken).where(PasswordResetToken.user_id == user.id,
                                                PasswordResetToken.used_at.is_(None))
               .values(used_at=utcnow()))  # only the newest link works
    token = policy.new_token()
    db.add(PasswordResetToken(user_id=user.id, token_hash=policy.hash_token(token), purpose=purpose,
                              expires_at=utcnow() + ttl))
    return token


def _link(settings: Settings, token: str) -> str:
    # Token in the URL fragment: never sent to the server, so it is not in proxy/access logs.
    return f"{settings.base_url.rstrip('/')}/set-password#token={token}"


def request_password_reset(db: DbSession, settings: Settings, mailer: Mailer, *, email: str,
                           ip: str | None) -> None:
    """Always succeeds from the caller's view, so it does not reveal which emails exist."""
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or not user.is_active:
        return
    token = _create_link_token(db, user, "reset", timedelta(minutes=settings.password_reset_minutes))
    audit.record(db, "auth.password_reset_requested", actor_id=None, entity_type="user", entity_id=user.id, ip=ip)
    db.commit()
    mailer.send(Mail(
        to=user.email,
        subject="LeadIC Recruit: reset your password",
        text=(f"Hello {user.full_name},\n\nA password reset was requested for your LeadIC Recruit account.\n"
              f"Open this link within {settings.password_reset_minutes} minutes to choose a new password:\n\n"
              f"{_link(settings, token)}\n\nIf you did not ask for this, ignore this email; "
              "your password stays the same.\n"),
    ))


def complete_password_reset(db: DbSession, settings: Settings, *, token: str, new_password: str,
                            ip: str | None) -> None:
    row = db.scalar(select(PasswordResetToken).where(
        PasswordResetToken.token_hash == policy.hash_token(token)).with_for_update())
    if row is None or row.used_at is not None or row.expires_at <= utcnow():
        raise InvalidResetToken()
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise InvalidResetToken()
    _enforce_policy(settings, new_password, user)
    user.password_hash = passwords.hash_password(new_password)
    user.password_changed_at, user.must_change_password = utcnow(), False
    user.failed_logins, user.locked_until = 0, None
    row.used_at = utcnow()
    _revoke_sessions(db, user.id, "password_reset")
    audit.record(db, f"auth.password_{row.purpose}_completed", actor_id=user.id, entity_type="user",
                 entity_id=user.id, ip=ip)
    db.commit()


# --- user administration ---------------------------------------------------------------
def _roles_by_code(db: DbSession, codes: list[str]) -> list[Role]:
    roles = list(db.scalars(select(Role).where(Role.code.in_(codes))))
    missing = set(codes) - {r.code for r in roles}
    if missing:
        raise NotFound(f"Unknown roles: {', '.join(sorted(missing))}")
    return roles


def _active_admin_count(db: DbSession, excluding: uuid.UUID | None = None) -> int:
    stmt = (select(func.count(func.distinct(User.id))).select_from(User)
            .join(user_roles, user_roles.c.user_id == User.id).join(Role, Role.id == user_roles.c.role_id)
            .where(Role.code == RoleCode.ADMIN, User.is_active.is_(True)))
    if excluding is not None:
        stmt = stmt.where(User.id != excluding)
    return int(db.scalar(stmt) or 0)


def _user_snapshot(user: User) -> dict[str, object]:
    return {"email": user.email, "full_name": user.full_name, "is_active": user.is_active,
            "roles": sorted(user.role_codes), "mfa_enabled": user.mfa_enabled}


def create_user(db: DbSession, settings: Settings, mailer: Mailer, actor: Principal, *,
                email: str, full_name: str, role_codes: list[str]) -> User:
    email = email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise Conflict("A user with this email already exists.")
    user = User(email=email, full_name=full_name.strip(), created_by=actor.user_id,
                roles=_roles_by_code(db, role_codes))
    db.add(user)
    db.flush()
    token = _create_link_token(db, user, "invite", INVITE_TTL)
    audit.record(db, "user.created", actor_id=actor.user_id, entity_type="user", entity_id=user.id,
                 after=_user_snapshot(user), ip=actor.ip)
    db.commit()
    mailer.send(Mail(
        to=user.email,
        subject="You have been invited to LeadIC Recruit",
        text=(f"Hello {user.full_name},\n\n{actor.full_name} created a LeadIC Recruit account for you.\n"
              f"Open this link within 72 hours to set your password:\n\n{_link(settings, token)}\n"),
    ))
    return user


def update_user(db: DbSession, actor: Principal, user_id: uuid.UUID, *, full_name: str | None,
                role_codes: list[str] | None, is_active: bool | None) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found.")
    before = _user_snapshot(user)
    old_roles = set(user.role_codes)
    losing_admin = RoleCode.ADMIN in user.role_codes and user.is_active and (
        (role_codes is not None and RoleCode.ADMIN not in role_codes) or is_active is False)
    if losing_admin and _active_admin_count(db, excluding=user.id) == 0:
        raise LastAdmin()
    if user.id == actor.user_id and is_active is False:
        raise Conflict("You cannot deactivate your own account.")
    if full_name is not None:
        user.full_name = full_name.strip()
    if role_codes is not None:
        user.roles = _roles_by_code(db, role_codes)
    if is_active is not None and is_active != user.is_active:
        user.is_active = is_active
        user.deactivated_at = None if is_active else utcnow()
        if not is_active:
            _revoke_sessions(db, user.id, "deactivated")
    if role_codes is not None and set(role_codes) != old_roles:
        # Sign the user in again so a newly granted role's MFA requirement applies at once.
        _revoke_sessions(db, user.id, "roles_changed")
    audit.record(db, "user.updated", actor_id=actor.user_id, entity_type="user", entity_id=user.id,
                 before=before, after=_user_snapshot(user), ip=actor.ip)
    db.commit()
    return user


def reset_user_mfa(db: DbSession, actor: Principal, user_id: uuid.UUID) -> None:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found.")
    user.mfa_enabled, user.mfa_secret_enc, user.mfa_last_step = False, None, None
    db.execute(update(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id,
                                             MfaRecoveryCode.used_at.is_(None)).values(used_at=utcnow()))
    _revoke_sessions(db, user.id, "mfa_reset")
    audit.record(db, "user.mfa_reset", actor_id=actor.user_id, entity_type="user", entity_id=user.id, ip=actor.ip)
    db.commit()


def resend_invite(db: DbSession, settings: Settings, mailer: Mailer, actor: Principal, user_id: uuid.UUID) -> None:
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise NotFound("User not found.")
    if user.password_hash is not None:
        raise Conflict("This user has already set a password; they can use 'Forgot password'.")
    token = _create_link_token(db, user, "invite", INVITE_TTL)
    audit.record(db, "user.invite_resent", actor_id=actor.user_id, entity_type="user", entity_id=user.id, ip=actor.ip)
    db.commit()
    mailer.send(Mail(
        to=user.email,
        subject="Your LeadIC Recruit invitation",
        text=f"Hello {user.full_name},\n\nSet your password within 72 hours:\n\n{_link(settings, token)}\n",
    ))


def list_active_sessions(db: DbSession, user_id: uuid.UUID) -> list[Session]:
    return list(db.scalars(select(Session).where(Session.user_id == user_id, Session.revoked_at.is_(None),
                                                 Session.stage == "active")
                           .order_by(Session.last_seen_at.desc())))


def revoke_user_sessions(db: DbSession, actor: Principal, user_id: uuid.UUID) -> None:
    _revoke_sessions(db, user_id, "revoked_by_admin")
    audit.record(db, "user.sessions_revoked", actor_id=actor.user_id, entity_type="user", entity_id=user_id,
                 ip=actor.ip)
    db.commit()
