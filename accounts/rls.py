"""Postgres row-level security (security rule 1): the database itself keeps organisations apart.

`accounts.tenancy.scoped()` filters customer queries in the app. Row-level security is the second
lock behind it: even if a view forgets to filter, Postgres returns only the rows of the signed-in
user's organisations, and refuses to write rows for any other organisation.

How it works
- Every table that holds an organisation's data has a `tenant_isolation` policy, created by that
  app's migration with `enable_sql()` below. The policies are FORCED, so they apply to the table
  owner too. Only a database superuser (or a role with BYPASSRLS) skips them, and the site refuses
  to run as one (`core.checks`).
- Each request sets three Postgres settings on its connection (RowLevelSecurityMiddleware):
  `app.user_id`, `app.org_ids` (the user's organisations) and `app.rls_bypass` = off.
  With nothing set, a connection sees no organisation data at all (fail closed).
- A few places legitimately act across organisations: signed webhooks, private token links and
  sign-up (which creates the organisation). They use `system_access()` / `@system_access_view`,
  each with a reason. `accounts/tests/test_rls.py` keeps the list of those places, so a new one
  can't be added without being reviewed.

SQLite (local development without DATABASE_URL) has no row-level security; there these helpers do nothing.
"""
from contextlib import contextmanager
from functools import wraps

from django.db import connection

BYPASS, ORG_IDS, USER_ID = "app.rls_bypass", "app.org_ids", "app.user_id"

# SQL helpers the policies call. They read the per-connection settings; unset means "nothing".
FUNCTIONS_SQL = """
CREATE OR REPLACE FUNCTION app_rls_bypass() RETURNS boolean LANGUAGE sql STABLE AS
$$ SELECT coalesce(current_setting('app.rls_bypass', true), '') = 'on' $$;

CREATE OR REPLACE FUNCTION app_org_ids() RETURNS bigint[] LANGUAGE sql STABLE AS
$$ SELECT coalesce(string_to_array(nullif(current_setting('app.org_ids', true), ''), ',')::bigint[], '{}') $$;

CREATE OR REPLACE FUNCTION app_user_id() RETURNS bigint LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.user_id', true), '')::bigint $$;
"""
FUNCTIONS_REVERSE_SQL = """
DROP FUNCTION IF EXISTS app_rls_bypass();
DROP FUNCTION IF EXISTS app_org_ids();
DROP FUNCTION IF EXISTS app_user_id();
"""

ORG_COLUMN = "organisation_id = ANY (app_org_ids())"


def enable_sql(table: str, using: str = ORG_COLUMN, check: str | None = None) -> str:
    """SQL that turns on (and forces) row-level security for one table.

    `using` decides which rows a request can see, `check` which rows it may write (defaults to `using`).
    """
    check = check or using
    return f"""
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON {table};
CREATE POLICY tenant_isolation ON {table}
    USING (app_rls_bypass() OR ({using}))
    WITH CHECK (app_rls_bypass() OR ({check}));
"""


def disable_sql(table: str) -> str:
    return f"""
DROP POLICY IF EXISTS tenant_isolation ON {table};
ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;
ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;
"""


def _active() -> bool:
    return connection.vendor == "postgresql"


def _set(values: dict[str, str]) -> None:
    names = list(values)
    sql = "SELECT " + ", ".join("set_config(%s, %s, false)" for _ in names)
    params = [p for name in names for p in (name, values[name])]
    with connection.cursor() as cursor:
        cursor.execute(sql, params)


def current() -> dict[str, str]:
    """The connection's current settings (empty strings when unset)."""
    if not _active():
        return {}
    with connection.cursor() as cursor:
        cursor.execute("SELECT coalesce(current_setting(%s, true), ''), coalesce(current_setting(%s, true), ''),"
                       " coalesce(current_setting(%s, true), '')", [BYPASS, ORG_IDS, USER_ID])
        bypass, org_ids, user_id = cursor.fetchone()
    return {BYPASS: bypass, ORG_IDS: org_ids, USER_ID: user_id}


def restore(saved: dict[str, str]) -> None:
    if _active() and saved:
        _set(saved)


def set_user_context(user) -> None:
    """Limit this connection to `user`'s organisations (none for visitors who aren't signed in)."""
    if not _active():
        return
    user_id = user.pk if getattr(user, "is_authenticated", False) else None
    _set({BYPASS: "off", USER_ID: str(user_id or ""), ORG_IDS: ""})
    if user_id is None:
        return
    # Membership rows of the user are visible through `app.user_id`, so this works under the policy.
    from .models import Membership
    org_ids = Membership.objects.filter(user_id=user_id).values_list("organisation_id", flat=True)
    _set({ORG_IDS: ",".join(str(int(i)) for i in org_ids)})


def clear_context() -> None:
    """Back to "nothing visible"."""
    if _active():
        _set({BYPASS: "off", USER_ID: "", ORG_IDS: ""})


@contextmanager
def system_access(reason: str):
    """Act across organisations for a reviewed reason (webhook, private token link, sign-up).

    The previous settings come back afterwards, also when an error is raised.
    """
    if not reason:
        raise ValueError("system_access needs a reason")
    saved = current()
    if _active():
        _set({BYPASS: "on"})
    try:
        yield
    finally:
        restore(saved)


def system_access_view(reason: str):
    """Decorator form of `system_access` for a whole view."""
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            with system_access(reason):
                return view(request, *args, **kwargs)
        return wrapped
    return decorator


class RowLevelSecurityMiddleware:
    """Sets each request's organisation context; must come after AuthenticationMiddleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not _active():
            return self.get_response(request)
        saved = current()
        set_user_context(getattr(request, "user", None))
        try:
            return self.get_response(request)
        finally:
            restore(saved)
